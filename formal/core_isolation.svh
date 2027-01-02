// Formal properties of loom_core: thread isolation.  Included at the end of loom_core when
// FORMAL is defined (SymbiYosys, formal/core_isolation.sby); ignored by synthesis.
//
// Claims, proven for every reachable state (k-induction):
//  1. In cycle c the only thread that can execute is t = c mod 4, and it executes exactly
//     when run[t] && !halted[t] && delay[t] == 0: its own state, nothing else.
//  2. A thread's private state (pc, link, timer, delay counter, issued flag, run/halt) changes
//     only in that thread's own slot, or by a host command naming that thread.
//  3. A thread's registers r0..r7 are written only by that thread's own instructions.
// So the cycles in which a thread issues instructions depend only on its own program and
// state; other threads can affect it only through the shared resources it explicitly uses
// (queues, events, pins, memory), never by taking its slot.

    reg f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @(*) if (!f_past) assume (!rst_n);         // start in reset
    always @(*) if (f_past) assume (rst_n);           // then never reset again

    // (1) who executes
    always @(*) if (rst_n) assert (ex_v == (run_r[t] && !halt_r[t] && dly[t] == 17'd0));
    assert property (dbg_ex_t == cyc[1:0]);

    // the executing thread's state copy (selected a cycle early) equals its array entries
    always @(*) if (rst_n) begin
        assert (c_pc == pc[t] && c_link == link[t] && c_timer == timer[t] && c_dly == dly[t]);
        assert (c_run == run_r[t] && c_halt == halt_r[t] && c_issued == issued[t]);
    end

    // the write-back register always belongs to the thread of the previous cycle
    always @(*) if (rst_n && wb_v) assert (wb_idx[4:3] == t - 2'd1);

    genvar fi, fk;
    generate for (fi = 0; fi < 4; fi = fi + 1) begin : f_thread
        always @(posedge clk) if (f_past && $past(rst_n) && rst_n && $past(t) != fi) begin
            // (2) private state is frozen outside the thread's slot
            if (!$past(h_pc_we && h_pc_t == fi)) assert (pc[fi] == $past(pc[fi]));
            assert (link[fi]   == $past(link[fi]));
            assert (timer[fi]  == $past(timer[fi]));
            assert (dly[fi]    == $past(dly[fi]));
            assert (issued[fi] == $past(issued[fi]));
            if (!$past(h_start[fi] || h_stop[fi])) begin
                assert (run_r[fi]  == $past(run_r[fi]));
                assert (halt_r[fi] == $past(halt_r[fi]));
            end
        end
        // (3) a register of thread fi changes only through write-back of thread fi's own
        //     instruction (write-back carries the executing thread's number, see above)
        for (fk = 0; fk < 8; fk = fk + 1) begin : f_reg
            always @(posedge clk) if (f_past && $past(rst_n) && rst_n)
                if (rf_q[16 * (fi * 8 + fk) +: 16] != $past(rf_q[16 * (fi * 8 + fk) +: 16]))
                    assert ($past(wb_v) && $past(wb_idx) == fi * 8 + fk);
        end
    end endgenerate

    // non-vacuity: every thread can run an instruction to completion
    generate for (fi = 0; fi < 4; fi = fi + 1) begin : f_cov
        always @(*) if (rst_n) cover (ex_v && done && t == fi);
    end endgenerate
