(* A second, independent simulator for LOOM's RTL: the Verilog in src/ is read into Hardcaml
   with hardcaml_of_verilog (through yosys) and run in Hardcaml's cycle simulator, Cyclesim.
   It replays the same scenarios as verif/tb_core.v (written by verif/gen_core_vectors.py from
   the Python golden model) and compares, every cycle, the 20 pin outputs and enables and which
   instruction each thread executed; at the end, every word the threads sent to the host and
   all 32 registers.

   usage: loom_tb.exe SRC_DIR VECTOR_DIR [VECTOR_DIR ...] *)

open Base
open Stdio
open Hardcaml

let circuit src =
  let open Hardcaml_of_verilog in
  let file f = Stdlib.Filename.concat src f in
  (* yosys turns the Verilog into a netlist of the word-level cells that hardcaml_of_verilog
     knows: small memories become registers (memory_map), the two 512-word SRAMs stay
     memories and are rewritten from yosys's $mem_v2 cell to the $mem cell that
     hardcaml_of_verilog reads (mem_v1.py), flip-flops with enables or synchronous resets
     become plain ones with a multiplexer in front (dffunmap), and write_json -compat-int
     writes parameters as numbers, which is what hardcaml_of_verilog v0.16 reads (yosys writes
     bit strings by default since 0.10) *)
  let json = Stdlib.Filename.temp_file "loom_hardcaml_" ".json" in
  let ys = Stdlib.Filename.temp_file "loom_hardcaml_" ".ys" in
  let script =
    String.concat
      ~sep:"\n"
      [ "read_verilog -DLOOM_FF_STORAGE " ^ file "loom_latch_mem.v"
      ; "read_verilog -DLOOM_BEHAV_SRAM " ^ file "loom_sram.v"
      ; "read_verilog -DLOOM_BEHAV_SRAM " ^ file "loom_lcu.v"
      ; "read_verilog -DLOOM_BEHAV_SRAM " ^ file "loom_core.v"
      ; "hierarchy -top loom_core"
      ; "proc"
      ; "flatten"
      ; "memory -nomap"
      ; "memory_map m:* m:pmem.mem m:dmem.mem %d %d"
      ; "opt -fast"
      ; "dffunmap"
      ; "opt_clean"
      ; "write_json -compat-int " ^ json
      ]
  in
  Out_channel.write_all ys ~data:script;
  if Stdlib.Sys.command (Printf.sprintf "yosys -q -s %s > %s.log 2>&1" ys ys) <> 0
  then failwith (Printf.sprintf "yosys failed, see %s.log" ys);
  let mem_v1 = file "../verif/hardcaml/mem_v1.py" in
  if Stdlib.Sys.command (Printf.sprintf "python3 %s %s" mem_v1 json) <> 0
  then failwith "mem_v1.py failed";
  let netlist =
    In_channel.read_all json
    |> Expert.Yosys_netlist.of_string
    |> Or_error.ok_exn
    |> Netlist.of_yosys_netlist
    |> Or_error.ok_exn
  in
  Verilog_circuit.create netlist ~top_name:"loom_core"
  |> Or_error.ok_exn
  |> Verilog_circuit.to_hardcaml_circuit
  |> Or_error.ok_exn
;;

let hex s = Int.of_string ("0x" ^ s)
let words line = String.split line ~on:' ' |> List.filter ~f:(Fn.non String.is_empty)

let read_hex_lines f =
  In_channel.read_lines f |> List.filter ~f:(Fn.non String.is_empty) |> List.map ~f:hex
;;

let run_dir sim dir =
  let path f = Stdlib.Filename.concat dir f in
  let inp name = Cyclesim.in_port sim name in
  let out name = Cyclesim.out_port sim name in
  let before name = Cyclesim.out_port ~clock_edge:Before sim name in
  let width name = Bits.width !(inp name) in
  let set name v = inp name := Bits.of_int ~width:(width name) v in
  let get r = Bits.to_int !r in
  let inputs =
    [ "rst_n"; "pin_in"; "h_start"; "h_stop"; "h_pc_we"; "h_pc_t"; "h_pc"; "h_pw_we"; "h_pr_re"
    ; "h_pw_a"; "h_pw_d"; "h_dm_req"; "h_dm_we"; "h_dm_a"; "h_dm_d"; "h_pins_we"
    ; "h_pins_out"; "h_pins_oe"; "h_ev_set"; "h_ev_clr"; "dbg_pc_t"; "h_push"; "h_push_t"
    ; "h_push_d"; "h_pop"; "h_pop_t"; "dbg_r_idx" ]
  in
  List.iter inputs ~f:(fun n -> set n 0);
  set "pin_in" 0xFFFFF;
  let cycle () = Cyclesim.cycle sim in
  (* reset, then load both memories through the host ports, then reset again so nothing of
     the loading is left in the core's state. Cyclesim applies an asynchronous reset only
     through Cyclesim.reset (rst_n low on a clock edge does nothing), which is also what
     tb_core.v does: a reset pulse between clock edges. rst_n stays high. *)
  set "rst_n" 1;
  Cyclesim.reset sim;
  List.iteri (read_hex_lines (path "prog.hex")) ~f:(fun a w ->
    set "h_pw_we" 1;
    set "h_pw_a" a;
    set "h_pw_d" w;
    cycle ());
  set "h_pw_we" 0;
  let gnt = before "h_dm_gnt" in
  List.iteri (read_hex_lines (path "dmem.hex")) ~f:(fun a w ->
    set "h_dm_req" 1;
    set "h_dm_we" 1;
    set "h_dm_a" a;
    set "h_dm_d" w;
    let rec go n =
      cycle ();
      if get gnt = 0 then if n > 100 then failwith "dmem write never granted" else go (n + 1)
    in
    go 0);
  set "h_dm_req" 0;
  set "h_dm_we" 0;
  cycle ();
  Cyclesim.reset sim;
  let entry, prelude, mask, ncyc =
    match In_channel.read_all (path "setup.txt") |> String.strip |> words |> List.map ~f:hex with
    | [ e0; e1; e2; e3; p; m; n ] -> [| e0; e1; e2; e3 |], p, m, n
    | _ -> failwith "setup.txt"
  in
  let pin_out = out "pin_out"
  and pin_oe = out "pin_oe"
  and ex_v = before "dbg_ex_v"
  and ex_t = before "dbg_ex_t"
  and ex_pc = before "dbg_ex_pc"
  and ex_done = before "dbg_ex_done"
  and push_ok = before "h_push_ok"
  and pop_d = before "h_pop_d"
  and q_counts = out "q_counts" in
  let got = Array.init 4 ~f:(fun _ -> Queue.create ()) in
  let errs = ref 0 in
  let err fmt =
    Int.incr errs;
    Printf.ksprintf (fun s -> if !errs <= 10 then print_endline s) fmt
  in
  (* the host pops one word a cycle, from the first thread (from c % 4 on) with one waiting;
     the FIFO counts are read after the previous edge, as tb_core.v reads them *)
  let pick c =
    let counts = get q_counts in
    List.find (List.init 4 ~f:(fun k -> (c + k) % 4)) ~f:(fun t ->
      (counts lsr (12 + (3 * t))) land 7 <> 0)
  in
  let pop_into c =
    match pick c with
    | Some t ->
      set "h_pop" 1;
      set "h_pop_t" t;
      Some t
    | None ->
      set "h_pop" 0;
      set "h_pop_t" (c % 4);
      None
  in
  let cyc = In_channel.read_lines (path "cyc.txt") |> List.filter ~f:(Fn.non String.is_empty) in
  List.iteri cyc ~f:(fun c line ->
    match words line |> List.map ~f:hex with
    | [ lv; pv; pt; pd; eo; ee; exv; ext; expc; exd ] ->
      set "pin_in" lv;
      set "h_pc_we" (if c < 4 then 1 else 0);
      set "h_pc_t" (c % 4);
      set "h_pc" entry.(c % 4);
      set "h_start" (if c = prelude - 1 then mask land 0xF else 0);
      set "h_stop" (if c = ncyc - 1 then 0xF else 0);
      set "h_push" pv;
      set "h_push_t" pt;
      set "h_push_d" pd;
      let popped = pop_into c in
      cycle ();
      if pv = 1 && get push_ok = 0 then err "cycle %d: host push refused" c;
      let v = get ex_v in
      if v <> exv
         || (exv = 1 && (get ex_t <> ext || get ex_pc <> expc || get ex_done <> exd))
      then
        err
          "cycle %d EXEC  hardcaml v%d t%d pc %03x done %d | model v%d t%d pc %03x done %d"
          c v (get ex_t) (get ex_pc) (get ex_done) exv ext expc exd;
      Option.iter popped ~f:(fun t -> Queue.enqueue got.(t) (get pop_d));
      if get pin_out <> eo || get pin_oe <> ee
      then
        err "cycle %d PINS  hardcaml out %05x oe %05x | model out %05x oe %05x" c
          (get pin_out) (get pin_oe) eo ee
    | _ -> failwith ("cyc.txt: " ^ line));
  (* stop, let the last write-back land, drain the host-out FIFOs *)
  List.iter [ "h_push"; "h_start"; "h_pc_we"; "h_stop" ] ~f:(fun n -> set n 0);
  for n = 0 to 39 do
    let popped = pop_into n in
    (match popped with
     | Some _ -> ()
     | None -> set "h_pop" 0);
    cycle ();
    Option.iter popped ~f:(fun t -> Queue.enqueue got.(t) (get pop_d))
  done;
  set "h_pop" 0;
  let want = Array.init 4 ~f:(fun _ -> Queue.create ()) in
  In_channel.read_lines (path "hout.txt")
  |> List.iter ~f:(fun l ->
    match words l |> List.map ~f:hex with
    | [ t; w ] -> Queue.enqueue want.(t) w
    | _ -> ());
  for t = 0 to 3 do
    let g = Queue.to_list got.(t) and w = Queue.to_list want.(t) in
    if List.length g <> List.length w
    then err "host-out thread %d: hardcaml %d words, model %d" t (List.length g) (List.length w)
    else
      List.iteri (List.zip_exn g w) ~f:(fun i (a, b) ->
        if a <> b then err "host-out thread %d word %d: hardcaml %04x model %04x" t i a b)
  done;
  List.iteri (read_hex_lines (path "regs.txt")) ~f:(fun i w ->
    set "dbg_r_idx" i;
    Cyclesim.cycle_check sim;
    Cyclesim.cycle_before_clock_edge sim;
    let v = Bits.to_int !(Cyclesim.out_port ~clock_edge:Before sim "dbg_r_val") in
    if v <> w then err "r%d of thread %d: hardcaml %04x model %04x" (i % 8) (i / 8) v w;
    Cyclesim.cycle_at_clock_edge sim;
    Cyclesim.cycle_after_clock_edge sim);
  printf "%s: %d cycles compared, %d errors\n%!" (Stdlib.Filename.basename dir)
    (List.length cyc) !errs;
  !errs
;;

let () =
  match Array.to_list (Sys.get_argv ()) with
  | _ :: src :: (_ :: _ as dirs) ->
    let sim = Cyclesim.create (circuit src) in
    let total = List.sum (module Int) dirs ~f:(run_dir sim) in
    print_endline (if total = 0 then "HARDCAML: ALL PASS" else "HARDCAML: FAIL");
    Stdlib.exit (if total = 0 then 0 else 1)
  | _ ->
    eprintf "usage: loom_tb.exe SRC_DIR VECTOR_DIR [VECTOR_DIR ...]\n";
    Stdlib.exit 2
;;
