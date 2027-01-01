// Replays vectors from gen_lcu_vectors.py into loom_lcu and compares every output, every cycle.
`timescale 1ns/1ps
module tb_lcu;
    reg clk = 0, rst_n = 1;
    reg cfg_we, req, take_done, take_buf, abort;
    reg [2:0] cfg_idx; reg [15:0] cfg_d, req_w; reg [1:0] req_kind; reg [4:0] req_n;
    reg [19:0] sync;
    wire [19:0] ov_en, ov_out, ov_oe;
    wire o_dv, o_dlvl, o_dod, o_cv, o_clvl, o_cod;
    wire [4:0] o_dpin, o_cpin;
    loom_ovdec dec(.dv(o_dv), .dpin(o_dpin), .dlvl(o_dlvl), .dod(o_dod), .cv(o_cv), .cpin(o_cpin),
                   .clvl(o_clvl), .cod(o_cod), .en(ov_en), .out(ov_out), .oe(ov_oe));
    wire active, hold_v, done_v, buf_v, stuff_err, overrun, rxcont;
    wire [15:0] done_word, rx_buf; wire [31:0] crc;
    loom_lcu dut(.clk(clk), .rst_n(rst_n), .cfg_we(cfg_we), .cfg_idx(cfg_idx), .cfg_sel(8'd0), .cfg_d(cfg_d),
        .req(req), .req_kind(req_kind), .req_w(req_w), .req_n(req_n), .take_done(take_done),
        .take_buf(take_buf), .cancel(abort), .sync(sync), .ov_dv(o_dv), .ov_dpin(o_dpin), .ov_dlvl(o_dlvl), .ov_dod(o_dod),
        .ov_cv(o_cv), .ov_cpin(o_cpin), .ov_clvl(o_clvl), .ov_cod(o_cod),
        .active(active), .hold_v(hold_v), .done_v(done_v), .done_word(done_word), .buf_v(buf_v),
        .rx_buf(rx_buf), .crc(crc), .stuff_err(stuff_err), .overrun(overrun), .rxcont(rxcont));

    integer fd, r, cyc, errs;
    reg [31:0] i_we, i_idx, i_d, i_req, i_k, i_w, i_n, i_td, i_tb, i_ab, i_sync;
    reg [31:0] e_en, e_out, e_oe, e_act, e_hold, e_dv, e_dw, e_bv, e_buf, e_crc, e_se, e_ov;
    reg bad;
    initial begin
        fd = $fopen("lcu_vectors.txt", "r");
        if (fd == 0) begin $display("no vector file"); $finish; end
        {cfg_we, req, take_done, take_buf, abort, cfg_idx, cfg_d, req_w, req_kind, req_n} = 0;
        sync = 20'hFFFFF;
        #1 rst_n = 0; #4 rst_n = 1;
        cyc = 0; errs = 0;
        while (!$feof(fd)) begin
            r = $fscanf(fd, "%h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h %h\n",
                i_we, i_idx, i_d, i_req, i_k, i_w, i_n, i_td, i_tb, i_ab, i_sync,
                e_en, e_out, e_oe, e_act, e_hold, e_dv, e_dw, e_bv, e_buf, e_crc, e_se, e_ov);
            if (r == 23) begin
                cfg_we = i_we; cfg_idx = i_idx; cfg_d = i_d; req = i_req; req_kind = i_k;
                req_w = i_w; req_n = i_n; take_done = i_td; take_buf = i_tb; abort = i_ab; sync = i_sync;
                #5 clk = 1; #1;
                bad = (ov_en !== e_en[19:0]) || ((ov_out & ov_en) !== (e_out[19:0] & e_en[19:0]))
                    || ((ov_oe & ov_en) !== (e_oe[19:0] & e_en[19:0]))
                    || (active !== e_act[0]) || (hold_v !== e_hold[0]) || (done_v !== e_dv[0])
                    || (done_v && done_word !== e_dw[15:0]) || (buf_v !== e_bv[0])
                    || (buf_v && rx_buf !== e_buf[15:0]) || (crc !== e_crc)
                    || (stuff_err !== e_se[0]) || (overrun !== e_ov[0]);
                if (bad) begin
                    errs = errs + 1;
                    if (errs <= 10)
                        $display("cycle %0d MISMATCH en %h/%h out %h/%h oe %h/%h act %b/%0d hold %b/%0d done %b:%h/%0d:%h buf %b:%h/%0d:%h crc %h/%h se %b/%0d ov %b/%0d",
                            cyc, ov_en, e_en[19:0], ov_out & ov_en, e_out[19:0] & e_en[19:0],
                            ov_oe & ov_en, e_oe[19:0] & e_en[19:0], active, e_act, hold_v, e_hold,
                            done_v, done_word, e_dv, e_dw[15:0], buf_v, rx_buf, e_bv, e_buf[15:0],
                            crc, e_crc, stuff_err, e_se, overrun, e_ov);
                end
                #4 clk = 0;
                cyc = cyc + 1;
            end
        end
        $display("LCU: %0d cycles compared, %0d mismatching cycles", cyc, errs);
        if (errs == 0) $display("PASS"); else $display("FAIL");
        $finish;
    end
endmodule
