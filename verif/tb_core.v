// Replays a scenario from gen_core_vectors.py into loom_core and compares, every cycle, the
// pin outputs and which instruction each thread executed; at the end the host-out words
// and all registers.
`timescale 1ns/1ps
module tb_core;
    reg clk = 0, rst_n = 1;
    reg [19:0] pin_in = 20'hFFFFF;
    reg [3:0] h_start = 0, h_stop = 0;
    reg h_pc_we = 0, h_pw_we = 0, h_push = 0, h_pop = 0;
    reg [1:0] h_pc_t = 0, h_push_t = 0, h_pop_t = 0;
    reg [8:0] h_pc = 0, h_pw_a = 0;
    reg [31:0] h_pw_d = 0;
    reg [15:0] h_push_d = 0;
    reg [4:0] dbg_r_idx = 0;
    wire [19:0] pin_out, pin_oe;
    wire h_push_ok, h_pop_v, dbg_ex_v, dbg_ex_done;
    wire [15:0] h_pop_d, dbg_r_val;
    wire [3:0] running, halted;
    wire [1:0] dbg_ex_t;
    wire [8:0] dbg_ex_pc;
    loom_core dut(.clk(clk), .rst_n(rst_n), .pin_in(pin_in), .pin_out(pin_out), .pin_oe(pin_oe),
        .h_start(h_start), .h_stop(h_stop), .h_pc_we(h_pc_we), .h_pc_t(h_pc_t), .h_pc(h_pc),
        .h_pw_we(h_pw_we), .h_pr_re(1'b0), .h_pw_a(h_pw_a), .h_pw_d(h_pw_d), .h_p_q(),
        .h_dm_req(1'b0), .h_dm_we(1'b0), .h_dm_a(9'd0), .h_dm_d(32'd0), .h_dm_gnt(), .h_dm_q(),
        .h_pins_we(1'b0), .h_pins_out(20'd0), .h_pins_oe(20'd0), .h_ev_set(8'd0), .h_ev_clr(8'd0),
        .ev_out(), .q_counts(), .dbg_pc_t(2'd0), .dbg_pc(), .h_push(h_push), .h_push_t(h_push_t),
        .h_push_d(h_push_d), .h_push_ok(h_push_ok), .h_pop(h_pop), .h_pop_t(h_pop_t),
        .h_pop_v(h_pop_v), .h_pop_d(h_pop_d), .running(running), .halted(halted),
        .dbg_ex_v(dbg_ex_v), .dbg_ex_t(dbg_ex_t), .dbg_ex_pc(dbg_ex_pc), .dbg_ex_done(dbg_ex_done),
        .dbg_r_idx(dbg_r_idx), .dbg_r_val(dbg_r_val));

    reg [8:0] entry [0:3];
    reg [31:0] prelude, mask, ncyc;
    reg [15:0] got [0:3][0:4095];
    integer ngot [0:3];
    integer cnt [0:3];
    integer fd, r, c, errs, i, k, n, want;
    reg [31:0] lv, pv, pt, pd, eo, ee, exv, ext, expc, exd;
    reg [15:0] word;
    reg bad;
    reg [256*8-1:0] dir;
    integer dumpf;
    task tick; begin #5 clk = 1; #5 clk = 0; end endtask
    initial begin
        if (!$value$plusargs("dir=%s", dir)) dir = ".";
        dumpf = $test$plusargs("dump") ? $fopen({dir, "/rtl_dump.txt"}, "w") : 0;
        $readmemh({dir, "/prog.hex"}, dut.pmem.mem);
        fd = $fopen({dir, "/setup.txt"}, "r");
        r = $fscanf(fd, "%h %h %h %h %h %h %h", entry[0], entry[1], entry[2], entry[3], prelude, mask, ncyc);
        $fclose(fd);
        for (i = 0; i < 4; i = i + 1) ngot[i] = 0;
        #1 $readmemh({dir, "/dmem.hex"}, dut.dmem.mem);
        rst_n = 0; #4 rst_n = 1;
        fd = $fopen({dir, "/cyc.txt"}, "r");
        c = 0; errs = 0;
        while (!$feof(fd)) begin
            r = $fscanf(fd, "%h %h %h %h %h %h %h %h %h %h\n", lv, pv, pt, pd, eo, ee, exv, ext, expc, exd);
            if (r == 10) begin
                pin_in = lv[19:0];
                h_pc_we = (c < 4); h_pc_t = c[1:0]; h_pc = entry[c[1:0]];
                h_start = (c == prelude - 1) ? mask[3:0] : 4'd0;
                h_stop = (c == ncyc - 1) ? 4'hF : 4'd0;     // nothing runs after the last cycle
                h_push = pv[0]; h_push_t = pt[1:0]; h_push_d = pd[15:0];
                h_pop = 0; h_pop_t = c % 4;
                for (k = 0; k < 4; k = k + 1)
                    if (!h_pop && !dut.ho_empty[(c + k) % 4]) begin h_pop_t = (c + k) % 4; h_pop = 1; end
                #1;
                if (dumpf) $fwrite(dumpf, "%0d %h %h %b %0d %h %b\n", c, pin_out, pin_oe, dbg_ex_v, dbg_ex_t, dbg_ex_pc, dbg_ex_done);
                if (h_push && !h_push_ok) begin
                    errs = errs + 1; $display("cycle %0d: host push refused", c);
                end
                bad = (dbg_ex_v !== exv[0]) || (exv[0] && (dbg_ex_t !== ext[1:0] || dbg_ex_pc !== expc[8:0]
                        || dbg_ex_done !== exd[0]));
                if (bad) begin
                    errs = errs + 1;
                    if (errs <= 10) $display("cycle %0d EXEC  rtl v%b t%0d pc %h done %b | model v%0d t%0d pc %h done %0d",
                        c, dbg_ex_v, dbg_ex_t, dbg_ex_pc, dbg_ex_done, exv, ext, expc, exd);
                end
                if (h_pop) begin
                    got[h_pop_t][ngot[h_pop_t]] = h_pop_d; ngot[h_pop_t] = ngot[h_pop_t] + 1;
                end
                #4 clk = 1; #1;
                if (pin_out !== eo[19:0] || pin_oe !== ee[19:0]) begin
                    errs = errs + 1;
                    if (errs <= 10) $display("cycle %0d PINS  rtl out %h oe %h | model out %h oe %h",
                        c, pin_out, pin_oe, eo[19:0], ee[19:0]);
                end
                #4 clk = 0;
                c = c + 1;
            end
        end
        $fclose(fd);
        // stop the threads, let the last write-back land, drain host-out FIFOs
        h_push = 0; h_start = 0; h_pc_we = 0; h_stop = 4'd0;
        for (n = 0; n < 40; n = n + 1) begin
            h_pop = 0;
            for (k = 0; k < 4; k = k + 1)
                if (!h_pop && !dut.ho_empty[k]) begin h_pop_t = k; h_pop = 1; end
            #1;
            if (h_pop) begin got[h_pop_t][ngot[h_pop_t]] = h_pop_d; ngot[h_pop_t] = ngot[h_pop_t] + 1; end
            #4 clk = 1; #5 clk = 0;
        end
        h_pop = 0;
        // host-out words: lines "thread word"
        fd = $fopen({dir, "/hout.txt"}, "r");
        for (i = 0; i < 4; i = i + 1) cnt[i] = 0;
        while (!$feof(fd)) begin
            r = $fscanf(fd, "%h %h\n", pt, pd);
            if (r == 2) begin
                i = pt;
                if (cnt[i] >= ngot[i] || got[i][cnt[i]] !== pd[15:0]) begin
                    errs = errs + 1;
                    if (errs <= 20) $display("host-out thread %0d word %0d: rtl %h model %h", i, cnt[i], got[i][cnt[i]], pd[15:0]);
                end
                cnt[i] = cnt[i] + 1;
            end
        end
        $fclose(fd);
        for (i = 0; i < 4; i = i + 1)
            if (cnt[i] != ngot[i]) begin
                errs = errs + 1; $display("host-out thread %0d: rtl %0d words, model %0d", i, ngot[i], cnt[i]);
            end
        // registers
        fd = $fopen({dir, "/regs.txt"}, "r");
        for (i = 0; i < 32; i = i + 1) begin
            r = $fscanf(fd, "%h", word);
            dbg_r_idx = i; #1;
            if (dbg_r_val !== word) begin
                errs = errs + 1;
                if (errs <= 30) $display("r%0d of thread %0d: rtl %h model %h", i % 8, i / 8, dbg_r_val, word);
            end
        end
        $display("CORE: %0d cycles compared, %0d errors", c, errs);
        $display(errs == 0 ? "PASS" : "FAIL");
        $finish;
    end
endmodule
