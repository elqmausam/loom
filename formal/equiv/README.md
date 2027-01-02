# Netlist equivalence: the chip's gates do what the RTL says

**Status (branch area1, latch storage): passing on a local synthesis of the branch, 5,825 of
5,825; the GDS build's netlist is to be checked.** On v1.7's 48 MHz build (20.8 ns,
`final/nl/tt_um_loom.nl.v`), all **3,567** paired flip-flops and outputs were proven equal to
the RTL.

The simulations and proofs elsewhere in this repository are about the RTL in `src/`. What gets
made is the gate-level netlist that the GDS build writes after synthesis, placement, clock-tree
buffering and timing repair. The gate-level cocotb run (`test/`, Tiny Tapeout `gl_test`)
simulates that netlist; this folder proves that the two are the same circuit, with yosys's own
equivalence passes (`equiv.ys`).

How it works:

- **Matching.** Every flip-flop output and top-level port is paired by name between the RTL
  (gold) and the netlist (gate). On the RTL side only flip-flop outputs keep their names, with
  every alias their net goes by, so the designs are cut only at state: synthesis is free to
  share combinational logic, and a cut at a combinational signal would be a free input on one
  side only.
- **Proof.** `equiv_simple` proves each flip-flop's next state and each output, assuming the
  flip-flops it reads are already equal; `equiv_induct` takes what is left by induction.
- **Cells.** The standard cells' logic is read from the IHP PDK's Liberty file. Power pins and
  cells with no logic (fill, decap, tap, antenna) are removed first by `strip_power.py`.
- **Latches.** The RTL side is read as the chip is built (`-DLOOM_ASIC`), where the register
  file and FIFO storage are IHP latch and clock-gate cells instantiated by name. Those two cell
  types stay boxes (`latch_cells_bb.v`) on both sides and `expose -evert` cuts each one into
  ports: its output pins (`….lt.Q`, `….cg.GCLK`) become inputs, its input pins outputs, paired
  by instance name like everything else. So this checks that every latch and clock gate gets
  the same data, enable, clock and reset as in the RTL (through any clock-tree or hold
  buffers); that the cells then hold what the flip-flop version of the RTL would is proven
  separately by `formal/latch_mem_eq.sby`, on a model of the cells written from their Liberty
  functions (a latch
  transparent while GATE is high, cleared while RESET_B is low; a clock gate whose enable is
  latched while CLK is low and GCLK = CLK and enable). With the 1,024 latches' and 64 clock
  gates' input pins in place of the flip-flops they replace, there are 5,825 pairs on a local
  synthesis of the branch, all proven. Swapping one latch's data pin to the neighbouring bit
  in that netlist leaves exactly that pin unproven.
- **SRAM macros.** Both sides use the stand-in in `sram_cut.v`, so what is checked is that the
  macro's pins are driven the same way and that both designs do the same with what it returns.

How it got there:

- Place-and-route adds buffers (`fanout…`, `hold…`, `net…`) whose pin names would take over the
  flip-flops' nets, so the netlist's standard cells are flattened with a separator of their own
  and their internal names hidden. That took the first try on the chip's netlist from 97 to
  2,568 of 3,496 proven.
- Almost all the rest were 71 registers that reset to 1. The IHP flip-flop only resets to 0, so
  synthesis stored them complemented under generated names, with no partner. The RTL now
  stores them XORed with their reset value (`brd_x`, `crcw_x`, `prev0_n`, `s1_n`, ...), so
  every flip-flop resets to 0 and keeps its name; the host FIFOs' entries became one flat
  register instead of a Verilog memory. Same behaviour, checked by the full lockstep
  regression, both proofs, the planted bugs, cocotb and Hardcaml.
- The reset synchroniser's second stage needs three cycles of history (the netlist separates
  its flip-flops with hold buffers), so a second `equiv_simple -seq 3` pass follows the first.

## Run it

You need the netlist from a passing GDS build. In WSL, from the repository:

```bash
id=$(gh run list --workflow gds.yaml --branch main --status success --limit 1 --json databaseId --jq '.[0].databaseId')
rm -rf /tmp/tts && gh run download $id -n tt_submission -D /tmp/tts
find /tmp/tts -name '*.v'                      # the netlist, tt_um_loom.v
# (if the artifact is named differently, gh run view $id lists the artifacts)
cd formal/equiv && ./run.sh /tmp/tts/tt_um_loom.v
```

`run.sh` fetches the Liberty file from the IHP PDK repository the first time (or set
`LIB=/path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib`), runs for about ten minutes, and ends with `PASS` or
with how many pairs are unproven; the full log is `equiv.log`.
