// LOOM core: 4 barrel threads, program and data SRAMs, 4 line-coding units, queues, events,
// pins, capture and replay.  Everything except the host SPI port.
//
// Cycle-exact with class Loom in sw/loom/model.py (see docs/isa.md for the rules):
//   * thread t executes in cycles c with c mod 4 == t; its instruction was fetched in c-2 and
//     registered, with its two source registers, at the end of c-1
//   * register writes land in c+1 (no thread reads its registers again before c+4)
//   * every pin output is computed from registers, so what is decided in cycle c is on the
//     pins in cycle c+1
//   * the exec block below follows Loom.exec_slot()/execute(); the capture and replay blocks
//     follow capture_step()/replay_step()
`default_nettype none

module loom_core (
    input  wire        clk,
    input  wire        rst_n,
    // pins (20 protocol pins, see docs/isa.md)
    input  wire [19:0] pin_in,
    output wire [19:0] pin_out,
    output wire [19:0] pin_oe,
    // host side
    input  wire [3:0]  h_start,      // run these threads (and clear halted)
    input  wire [3:0]  h_stop,       // pause these threads
    input  wire        h_pc_we,
    input  wire [1:0]  h_pc_t,
    input  wire [8:0]  h_pc,
    input  wire        h_pw_we,      // program memory write (threads should be stopped)
    input  wire        h_pr_re,      // program memory read at h_pw_a; data on h_p_q next cycle
    input  wire [8:0]  h_pw_a,
    input  wire [31:0] h_pw_d,
    output wire [31:0] h_p_q,
    input  wire        h_dm_req,     // data memory access, served in a cycle the core leaves free
    input  wire        h_dm_we,
    input  wire [8:0]  h_dm_a,
    input  wire [31:0] h_dm_d,
    output reg         h_dm_gnt,     // this cycle; read data on h_dm_q next cycle
    output wire [31:0] h_dm_q,
    input  wire        h_pins_we,    // write the pin registers (safe levels before starting)
    input  wire [19:0] h_pins_out,
    input  wire [19:0] h_pins_oe,
    input  wire [7:0]  h_ev_set,
    input  wire [7:0]  h_ev_clr,
    output wire [7:0]  ev_out,
    output wire [23:0] q_counts,     // {host-out count t3..t0, host-in count t3..t0}, 3 bits each
    input  wire [1:0]  dbg_pc_t,
    output wire [8:0]  dbg_pc,
    input  wire        h_push,       // push to a thread's host-in FIFO
    input  wire [1:0]  h_push_t,
    input  wire [15:0] h_push_d,
    output wire        h_push_ok,
    input  wire        h_pop,        // pop from a thread's host-out FIFO
    input  wire [1:0]  h_pop_t,
    output wire        h_pop_v,
    output wire [15:0] h_pop_d,
    output wire [3:0]  running,
    output wire [3:0]  halted,
    // debug / verification
    output wire        dbg_ex_v,     // a thread executed (or retried) an instruction
    output wire [1:0]  dbg_ex_t,
    output wire [8:0]  dbg_ex_pc,
    output wire        dbg_ex_done,
    input  wire [4:0]  dbg_r_idx,    // {thread, reg}
    output wire [15:0] dbg_r_val
);
    localparam [5:0]
        HALT = 6'h01, LI = 6'h02, EVSET = 6'h03, EVCLR = 6'h04, EVWAIT = 6'h05,
        LDM = 6'h06, STM = 6'h07, JMP = 6'h18, CALL = 6'h19, RET = 6'h1A, DJNZ = 6'h1B,
        BEQ = 6'h1C, BNE = 6'h1D, BLT = 6'h1E, BGE = 6'h1F, BEQI = 6'h20, BNEI = 6'h21,
        BBS = 6'h22, BBC = 6'h23, BPS = 6'h24, BPC = 6'h25, BTZ = 6'h26, BQE = 6'h27,
        PSET = 6'h28, POE = 6'h29, OUTP = 6'h2A, INP = 6'h2B, WAITP = 6'h2C, OEP = 6'h2D,
        WAIT = 6'h30, WAITR = 6'h31, TSET = 6'h32, TSETR = 6'h33, TWAIT = 6'h34, GETS = 6'h35,
        CAP = 6'h36, CAPSTOP = 6'h37, CFGI = 6'h38, CFG = 6'h39, TX = 6'h3A, RX = 6'h3B,
        TRX = 6'h3C, PUSH = 6'h3D, PULL = 6'h3E, PLAY = 6'h3F;
    localparam [1:0] PL_DONE = 2'd0, PL_RD = 2'd1, PL_COUNT = 2'd2;

    // ------------------------------------------------------------------ cycle / slot
    reg [31:0] cyc;
    wire [1:0] t = cyc[1:0];
    always @(posedge clk or negedge rst_n)
        if (!rst_n) cyc <= 32'd0; else cyc <= cyc + 32'd1;

    // ------------------------------------------------------------------ input synchroniser
    // stored complemented so that they reset to 0 (see loom_lcu.v, brd_x)
    reg [19:0] s1_n, s2_n;
    wire [19:0] s1 = ~s1_n, s2 = ~s2_n;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin s1_n <= 20'd0; s2_n <= 20'd0; end
        else begin s1_n <= ~pin_in; s2_n <= s1_n; end
    wire [19:0] s = s2;                       // = pin levels of cycle c-2

    // ------------------------------------------------------------------ thread state
    reg [8:0]  pc   [0:3];
    reg [8:0]  link [0:3];
    reg [15:0] timer[0:3];
    reg [16:0] dly  [0:3];
    reg [3:0]  run_r, halt_r, issued;
    // the register file: 32 words in latches (loom_latch_mem); regs(k) reads word k
    wire [511:0] rf_q;
    wire [15:0] rf_wd;
    assign running = run_r;
    assign halted = halt_r;
    assign dbg_r_val = rf_q[16*dbg_r_idx +: 16];

    // ------------------------------------------------------------------ program memory
    // Fetch runs two cycles ahead of execute. In cycle c-2 the SRAM reads the instruction of the
    // thread that executes in cycle c; in cycle c-1 it is on the SRAM output, the two source
    // registers are read with it, and both are registered for cycle c. This keeps the SRAM's
    // clock-to-data time (6.8 ns at the slow corner) and the register-file read out of the
    // execute cycle. It is invisible from outside: a thread's pc is final one cycle after its
    // slot and its registers two cycles after, both before the next fetch (see docs/isa.md).
    wire [1:0]  ft  = t + 2'd1;               // thread that executes next cycle
    wire [1:0]  ft2 = t + 2'd2;               // thread that executes the cycle after
    wire [31:0] p_q;
    loom_sram pmem (.clk(clk), .en(1'b1), .we(h_pw_we), .addr((h_pw_we | h_pr_re) ? h_pw_a : pc[ft2]),
                    .din(h_pw_d), .bm(32'hFFFF_FFFF), .dout(p_q));
    assign h_p_q = p_q;
    // The executing thread's own state, selected one cycle early from the arrays (for the
    // thread that executes next cycle) so the execute cycle doesn't start with a 4-way select
    // driven by the thread counter. Only that thread's own slot and the host write these
    // arrays, and the thread's own write lands before this select, so the copy always equals
    // the array entry; host writes in the selecting cycle are applied to the copy too.
    reg  [8:0]  c_pc, c_link;
    reg  [15:0] c_timer;
    reg  [16:0] c_dly;
    reg         c_run, c_halt, c_issued;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
            c_pc <= 9'd0; c_link <= 9'd0; c_timer <= 16'd0; c_dly <= 17'd0;
            c_run <= 1'b0; c_halt <= 1'b0; c_issued <= 1'b0;
        end else begin
            c_pc     <= (h_pc_we && h_pc_t == ft) ? h_pc : pc[ft];
            c_link   <= link[ft];
            c_timer  <= timer[ft];
            c_dly    <= dly[ft];
            c_issued <= issued[ft];
            c_run    <= h_stop[ft] ? 1'b0 : (h_start[ft] ? 1'b1 : run_r[ft]);
            c_halt   <= h_start[ft] ? 1'b0 : halt_r[ft];
        end
    // two read ports: register-form ALU ops (0x10-0x17) never read r[a] (a is their
    // destination), so port A reads rt for them
    wire [2:0]  p_pa = (p_q[31:29] == 3'b010) ? p_q[2:0] : p_q[21:19];
    reg  [31:0] insn;
    reg  [15:0] ra, rb;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin insn <= 32'd0; ra <= 16'd0; rb <= 16'd0; end
        else begin insn <= p_q; ra <= rf_q[16*{ft, p_pa} +: 16]; rb <= rf_q[16*{ft, p_q[18:16]} +: 16]; end

    // ------------------------------------------------------------------ data memory
    reg        dm_en, dm_we;
    reg [8:0]  dm_a;
    reg [31:0] dm_d, dm_bm;
    wire [31:0] dm_q;
    loom_sram dmem (.clk(clk), .en(dm_en), .we(dm_we), .addr(dm_a), .din(dm_d), .bm(dm_bm),
                    .dout(dm_q));
    assign h_dm_q = dm_q;

    // ------------------------------------------------------------------ queues
    // q 0-3: shared channels; host-in and host-out FIFOs per thread
    reg  [3:0]  ch_push, ch_pop, hi_pop, ho_push;
    reg  [15:0] q_wd;
    wire [15:0] ch_head [0:3];
    wire [15:0] hi_head [0:3];
    wire [15:0] ho_head [0:3];
    wire [3:0]  ch_empty, ch_full, hi_empty, hi_full, ho_empty, ho_full;
    genvar gi;
    wire [2:0] hi_cnt [0:3];
    wire [2:0] ho_cnt [0:3];
    generate for (gi = 0; gi < 4; gi = gi + 1) begin : q
        wire [2:0] c0;
        wire _unused_c0 = &{c0, 1'b0};
        loom_fifo ch (.clk(clk), .rst_n(rst_n), .push(ch_push[gi]), .din(q_wd), .pop(ch_pop[gi]),
                      .head(ch_head[gi]), .empty(ch_empty[gi]), .full(ch_full[gi]), .count(c0));
        loom_fifo #(.DEPTH(2), .AW(1)) hi (.clk(clk), .rst_n(rst_n), .push(h_push && h_push_t == gi), .din(h_push_d),
                      .pop(hi_pop[gi]), .head(hi_head[gi]), .empty(hi_empty[gi]),
                      .full(hi_full[gi]), .count(hi_cnt[gi]));
        loom_fifo #(.DEPTH(2), .AW(1)) ho (.clk(clk), .rst_n(rst_n), .push(ho_push[gi]), .din(q_wd),
                      .pop(h_pop && h_pop_t == gi), .head(ho_head[gi]), .empty(ho_empty[gi]),
                      .full(ho_full[gi]), .count(ho_cnt[gi]));
    end endgenerate
    assign h_push_ok = !hi_full[h_push_t] || hi_pop[h_push_t];
    assign q_counts = {ho_cnt[3], ho_cnt[2], ho_cnt[1], ho_cnt[0], hi_cnt[3], hi_cnt[2], hi_cnt[1], hi_cnt[0]};
    assign h_pop_v = !ho_empty[h_pop_t];
    assign h_pop_d = ho_head[h_pop_t];

    // ------------------------------------------------------------------ line-coding units
    reg  [3:0]  l_cfg_we, l_req, l_take_done, l_take_buf, l_cancel;
    reg  [2:0]  l_cfg_idx;
    reg  [15:0] l_cfg_d, l_req_w;
    reg  [1:0]  l_req_kind;
    reg  [4:0]  l_req_n;
    wire [19:0] ov_en [0:3];
    wire [19:0] ov_out[0:3];
    wire [19:0] ov_oe [0:3];
    // thread -> LCU config writes, requests and cancels reach the LCU one cycle later. Each LCU
    // has its own copy of the registered word, index and length: one shared copy has to drive
    // all four LCUs across the chip, and that long wire was the slowest path after layout.
    reg  [3:0]  a_cfg_we, a_req, a_cancel;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin a_cfg_we <= 4'd0; a_req <= 4'd0; a_cancel <= 4'd0; end
        else begin a_cfg_we <= l_cfg_we; a_req <= l_req; a_cancel <= l_cancel; end
    wire [3:0]  l_active, l_hold, l_done_v, l_buf_v, l_serr, l_ovr, l_rxcont;
    wire [15:0] l_done_w [0:3];
    wire [15:0] l_buf    [0:3];
    wire [31:0] l_crc    [0:3];
    generate for (gi = 0; gi < 4; gi = gi + 1) begin : lcu
        wire dv, dlvl, dod, cv, clvl, cod;
        wire [4:0] dpin, cpin;
        reg [2:0]  a_cfg_idx;
        reg [7:0]  a_cfg_sel;              // which setting is written next cycle, one-hot
        reg [15:0] a_cfg_d, a_req_w;
        reg [1:0]  a_req_kind;
        reg [4:0]  a_req_n;
        always @(posedge clk or negedge rst_n)
            if (!rst_n) begin
                a_cfg_idx <= 3'd0; a_cfg_sel <= 8'd0; a_cfg_d <= 16'd0; a_req_w <= 16'd0; a_req_kind <= 2'd0; a_req_n <= 5'd0;
            end else begin
                // loaded only when this LCU is addressed: the LCU reads them only then, and
                // the different enables stop synthesis from merging the four copies into one
                a_cfg_sel <= l_cfg_we[gi] ? (8'd1 << l_cfg_idx) : 8'd0;
                if (l_cfg_we[gi]) begin a_cfg_idx <= l_cfg_idx; a_cfg_d <= l_cfg_d; end
                if (l_req[gi]) begin a_req_w <= l_req_w; a_req_kind <= l_req_kind; a_req_n <= l_req_n; end
            end
        loom_lcu #(.REG_IN(0)) u (.clk(clk), .rst_n(rst_n),
            .cfg_we(a_cfg_we[gi]), .cfg_idx(a_cfg_idx), .cfg_sel(a_cfg_sel), .cfg_d(a_cfg_d),
            .req(a_req[gi]), .req_kind(a_req_kind), .req_w(a_req_w), .req_n(a_req_n),
            .take_done(l_take_done[gi]), .take_buf(l_take_buf[gi]), .cancel(a_cancel[gi]),
            .sync(s), .ov_dv(dv), .ov_dpin(dpin), .ov_dlvl(dlvl), .ov_dod(dod),
            .ov_cv(cv), .ov_cpin(cpin), .ov_clvl(clvl), .ov_cod(cod),
            .active(l_active[gi]), .hold_v(l_hold[gi]), .done_v(l_done_v[gi]),
            .done_word(l_done_w[gi]), .buf_v(l_buf_v[gi]), .rx_buf(l_buf[gi]), .crc(l_crc[gi]),
            .stuff_err(l_serr[gi]), .overrun(l_ovr[gi]), .rxcont(l_rxcont[gi]));
        loom_ovdec dec (.dv(dv), .dpin(dpin), .dlvl(dlvl), .dod(dod), .cv(cv), .cpin(cpin),
                        .clvl(clvl), .cod(cod), .en(ov_en[gi]), .out(ov_out[gi]), .oe(ov_oe[gi]));
    end endgenerate

    // ------------------------------------------------------------------ pins, events, capture, replay
    reg [19:0] out_r, oe_r;
    reg [7:0]  events;
    reg        cap_on, cap_full;
    reg [15:0] cap_mask, cap_last, cap_dt;
    reg [9:0]  cap_ptr;
    reg        pl_on, pl_applied;
    reg [1:0]  pl_state;
    reg [8:0]  pl_ptr;
    reg [15:0] pl_left, pl_mask, pl_cur, pl_wait;
    reg [31:0] pl_buf;
    reg [15:0] pl_ov_en, pl_ov_v;
    // register write-back, one cycle after execute
    reg        wb_v, wb_ldm, wb_half;
    reg [4:0]  wb_idx;
    reg [15:0] wb_val;

    // ------------------------------------------------------------------ execute (combinational)
    wire [31:0] w = insn;
    wire [5:0]  op = w[31:26];
    wire [3:0]  dfield = w[25:22];
    wire [2:0]  fa = w[21:19];
    wire        _unused_fb = &{1'b0, w[18:16]};   // rb was read with the fetch
    wire [15:0] imm = w[15:0];
    wire [8:0]  tgt = imm[8:0];
    wire [15:0] rt = ra;                      // ra, rb: read in the fetch stage, above
    wire        l_busy = l_active[t] | l_hold[t];

    function pin_level(input [19:0] v, input [4:0] i);
        pin_level = (i < 5'd20) ? v[i] : 1'b0;
    endfunction

    function [15:0] alu(input [2:0] f, input [15:0] x, input [15:0] y);
        integer k;
        reg [4:0] n;
        /* verilator lint_off UNUSEDSIGNAL */
        reg [4:0] ri;
        /* verilator lint_on UNUSEDSIGNAL */
        begin
            case (f)
                3'd0: alu = x + y;
                3'd1: alu = x - y;
                3'd2: alu = x & y;
                3'd3: alu = x | y;
                3'd4: alu = x ^ y;
                3'd5: alu = (y[4:0] >= 5'd16) ? 16'd0 : (x << y[3:0]);
                3'd6: alu = (y[4:0] >= 5'd16) ? 16'd0 : (x >> y[3:0]);
                default: begin
                    n = (y[4:0] > 5'd16) ? 5'd16 : y[4:0];
                    alu = 16'd0;
                    ri = 5'd0;
                    for (k = 0; k < 16; k = k + 1)
                        if (k < {27'd0, n}) begin ri = n - 5'd1 - k[4:0]; alu[ri[3:0]] = x[k]; end
                end
            endcase
        end
    endfunction

    reg        ex_v, done;
    reg [8:0]  npc, n_link;
    reg [15:0] n_timer;
    reg [16:0] n_dly, extra;
    reg        n_run, n_halt, n_issued;
    reg        rw_v, rw_ldm, rw_half;
    reg [15:0] rw_val;
    reg [19:0] n_out, n_oe;
    reg [7:0]  n_events;
    reg [35:0] gmask;
    reg [15:0] y, gv;
    reg [16:0] wmask;
    reg [35:0] gsh;
    reg [31:0] gs32;
    reg        timeout, cond;
    reg [2:0]  qi;
    reg [8:0]  maddr;
    // capture / replay next state
    reg        n_cap_on, n_cap_full, n_pl_on, n_pl_applied;
    reg [15:0] n_cap_mask, n_cap_last, n_cap_dt, cv, n_pl_left, n_pl_mask, n_pl_cur, n_pl_wait;
    reg [9:0]  n_cap_ptr;
    reg [1:0]  n_pl_state;
    reg [8:0]  n_pl_ptr;
    reg [31:0] n_pl_buf, e;
    reg [15:0] pdly;
    reg        apply;

    // replay: apply an entry (Loom.replay_apply); also issues the next read this cycle
    `define PL_APPLY(ent) \
        begin \
            n_pl_cur = ent[31:16]; n_pl_applied = 1'b1; n_pl_left = n_pl_left - 16'd1; \
            n_pl_ptr = n_pl_ptr + 9'd1; \
            if (n_pl_left != 16'd0) begin \
                n_pl_state = PL_RD; dm_en = 1'b1; dm_we = 1'b0; dm_a = n_pl_ptr; \
            end else n_pl_state = PL_DONE; \
        end

    always @* begin
        // ---- defaults
        ex_v = 1'b0; done = 1'b0; npc = c_pc; n_link = c_link;
        n_timer = c_timer; n_dly = c_dly; extra = 17'd0;
        n_run = c_run; n_halt = c_halt; n_issued = c_issued;
        rw_v = 1'b0; rw_ldm = 1'b0; rw_half = 1'b0; rw_val = 16'd0;
        n_out = out_r; n_oe = oe_r; n_events = events;
        gmask = 36'd0; y = 16'd0; gv = 16'd0; wmask = 17'd0; gsh = 36'd0; gs32 = 32'd0; timeout = 1'b0; cond = 1'b0; qi = 3'd0; maddr = 9'd0;
        ch_push = 4'd0; ch_pop = 4'd0; hi_pop = 4'd0; ho_push = 4'd0; q_wd = rb;
        l_cfg_we = 4'd0; l_req = 4'd0; l_take_done = 4'd0; l_take_buf = 4'd0; l_cancel = 4'd0;
        l_cfg_idx = fa; l_cfg_d = imm; l_req_kind = 2'd0; l_req_w = 16'd0;
        l_req_n = {1'b0, imm[3:0]} + 5'd1;
        dm_en = 1'b0; dm_we = 1'b0; dm_a = 9'd0; dm_d = 32'd0; dm_bm = 32'd0;
        n_cap_on = cap_on; n_cap_full = cap_full; n_cap_mask = cap_mask; n_cap_last = cap_last;
        n_cap_dt = cap_dt; n_cap_ptr = cap_ptr; cv = 16'd0;
        n_pl_on = pl_on; n_pl_applied = pl_applied; n_pl_state = pl_state; n_pl_ptr = pl_ptr;
        n_pl_left = pl_left; n_pl_mask = pl_mask; n_pl_cur = pl_cur; n_pl_wait = pl_wait;
        n_pl_buf = pl_buf; e = 32'd0; pdly = 16'd0; apply = 1'b0;

        // ---- Loom.exec_slot()
        if (c_run && !c_halt) begin
            if (c_timer != 16'd0) n_timer = c_timer - 16'd1;
            if (c_dly != 17'd0) begin
                n_dly = c_dly - 17'd1;
            end else begin
                ex_v = 1'b1;
                npc = c_pc + 9'd1;
                done = 1'b1;
                // ---- Loom.execute()
                case (op)
                    HALT: begin n_halt = 1'b1; n_run = 1'b0; end
                    LI:   begin rw_v = 1'b1; rw_val = imm; end
                    JMP:  npc = tgt;
                    CALL: begin n_link = c_pc + 9'd1; npc = tgt; end
                    RET:  npc = c_link;
                    DJNZ: begin
                        rw_v = 1'b1; rw_val = ra - 16'd1;
                        if (ra - 16'd1 != 16'd0) npc = tgt;
                    end
                    BEQ, BNE, BLT, BGE: begin
                        case (op)
                            BEQ: cond = ra == rb;  BNE: cond = ra != rb;
                            BLT: cond = ra < rb;   default: cond = ra >= rb;
                        endcase
                        if (cond) npc = tgt;
                    end
                    BEQI: if (ra == {9'd0, imm[15:9]}) npc = tgt;
                    BNEI: if (ra != {9'd0, imm[15:9]}) npc = tgt;
                    BBS:  if (ra[imm[12:9]]) npc = tgt;
                    BBC:  if (!ra[imm[12:9]]) npc = tgt;
                    BPS:  if (pin_level(s, imm[13:9])) npc = tgt;
                    BPC:  if (!pin_level(s, imm[13:9])) npc = tgt;
                    BTZ:  if (n_timer == 16'd0) npc = tgt;
                    BQE: begin
                        qi = imm[11:9];
                        cond = (qi == 3'd4) ? hi_empty[t] : ch_empty[qi[1:0]];
                        if (cond) npc = tgt;
                    end
                    PSET: if (imm[4:0] < 5'd20) n_out[imm[4:0]] = imm[5];
                    POE:  if (imm[4:0] < 5'd20) n_oe[imm[4:0]] = imm[5];
                    OUTP, OEP, INP: begin
                        gmask = ((36'd1 << ({1'b0, imm[8:5]} + 5'd1)) - 36'd1) << imm[4:0];
                        gsh = {20'd0, ra} << imm[4:0];
                        if (op == INP) begin
                            rw_v = 1'b1;
                            wmask = (17'd1 << ({1'b0, imm[8:5]} + 5'd1)) - 17'd1;
                            gs32 = {12'd0, s} >> imm[4:0];
                            rw_val = gs32[15:0] & wmask[15:0];
                        end else if (op == OUTP)
                            n_out = (out_r & ~gmask[19:0]) | (gsh[19:0] & gmask[19:0]);
                        else
                            n_oe = (oe_r & ~gmask[19:0]) | (gsh[19:0] & gmask[19:0]);
                    end
                    WAITP: begin
                        if (!(pin_level(s, imm[4:0]) == imm[5] || (imm[6] && n_timer == 16'd0)))
                            done = 1'b0;
                    end
                    WAIT:  extra = {1'b0, imm};
                    WAITR: extra = {1'b0, rb};
                    TSET:  n_timer = imm;
                    TSETR: n_timer = rb;
                    TWAIT: if (n_timer != 16'd0) done = 1'b0;
                    GETS: begin
                        rw_v = 1'b1;
                        case (imm[3:0])
                            4'd0: rw_val = {14'd0, t};
                            4'd1: rw_val = n_timer;
                            4'd2: rw_val = l_crc[t][15:0];
                            4'd3: rw_val = l_crc[t][31:16];
                            4'd4: rw_val = {6'd0, cap_ptr};
                            4'd5: rw_val = {10'd0, l_ovr[t], l_serr[t], l_busy, cap_full,
                                            pl_on && pl_state != PL_DONE, cap_on};
                            4'd6: rw_val = s[15:0];
                            4'd7: rw_val = {12'd0, s[19:16]};
                            4'd8: rw_val = cyc[15:0];
                            4'd9: rw_val = cyc[31:16];
                            4'd10: rw_val = {8'd0, events};
                            default: rw_val = 16'd0;
                        endcase
                    end
                    CFGI, CFG: begin
                        l_cfg_we[t] = 1'b1;
                        l_cfg_d = (op == CFG) ? rb : imm;
                    end
                    TX: begin
                        if (l_hold[t]) done = 1'b0;
                        else begin l_req[t] = 1'b1; l_req_kind = 2'd0; l_req_w = rb; end
                    end
                    RX, TRX: begin
                        timeout = imm[4] && n_timer == 16'd0;
                        if (op == RX && l_rxcont[t]) begin
                            if (l_buf_v[t]) begin
                                rw_v = 1'b1; rw_val = l_buf[t]; l_take_buf[t] = 1'b1;
                            end else if (timeout) begin
                                l_cancel[t] = 1'b1;
                            end else begin
                                done = 1'b0;
                                if (!l_busy) begin l_req[t] = 1'b1; l_req_kind = 2'd1; end
                            end
                        end else if (c_issued && !l_busy && l_done_v[t]) begin
                            rw_v = 1'b1; rw_val = l_done_w[t]; l_take_done[t] = 1'b1;
                            n_issued = 1'b0;
                        end else if (timeout) begin
                            l_cancel[t] = 1'b1; n_issued = 1'b0;
                        end else begin
                            done = 1'b0;
                            if (!c_issued && !l_busy) begin
                                l_req[t] = 1'b1;
                                l_req_kind = (op == RX) ? 2'd1 : 2'd2;
                                l_req_w = (op == TRX) ? rb : 16'd0;
                                l_take_done[t] = 1'b1;
                                n_issued = 1'b1;
                            end
                        end
                    end
                    PUSH: begin
                        qi = imm[2:0];
                        cond = (qi == 3'd4) ? ho_full[t] : ch_full[qi[1:0]];
                        if (cond) done = 1'b0;
                        else if (qi == 3'd4) ho_push[t] = 1'b1;
                        else ch_push[qi[1:0]] = 1'b1;
                    end
                    PULL: begin
                        qi = imm[2:0];
                        cond = (qi == 3'd4) ? hi_empty[t] : ch_empty[qi[1:0]];
                        if (cond) done = 1'b0;
                        else begin
                            rw_v = 1'b1;
                            if (qi == 3'd4) begin rw_val = hi_head[t]; hi_pop[t] = 1'b1; end
                            else begin rw_val = ch_head[qi[1:0]]; ch_pop[qi[1:0]] = 1'b1; end
                        end
                    end
                    EVSET:  n_events[imm[2:0]] = 1'b1;
                    EVCLR:  n_events[imm[2:0]] = 1'b0;
                    EVWAIT: if (events[imm[2:0]] != imm[3]) done = 1'b0;
                    LDM, STM: begin
                        if (cap_on || (pl_on && pl_state != PL_DONE)) done = 1'b0;
                        else begin
                            maddr = rb[8:0] + imm[9:1];
                            dm_en = 1'b1; dm_a = maddr;
                            if (op == LDM) begin
                                rw_v = 1'b1; rw_ldm = 1'b1; rw_half = imm[0];
                            end else begin
                                dm_we = 1'b1;
                                dm_d = {ra, ra};
                                dm_bm = imm[0] ? 32'hFFFF_0000 : 32'h0000_FFFF;
                            end
                        end
                    end
                    CAP: begin
                        cv = s[15:0] & rb;
                        n_pl_on = 1'b0; n_pl_applied = 1'b0; n_pl_state = PL_DONE;
                        n_cap_on = 1'b1; n_cap_full = 1'b0; n_cap_mask = rb; n_cap_last = cv;
                        n_cap_dt = 16'd0;
                        dm_en = 1'b1; dm_we = 1'b1; dm_a = imm[8:0]; dm_d = {cv, 16'd0};
                        dm_bm = 32'hFFFF_FFFF;
                        n_cap_ptr = {1'b0, imm[8:0]} + 10'd1;
                    end
                    CAPSTOP: begin
                        n_cap_on = 1'b0;
                        n_pl_on = 1'b0; n_pl_applied = 1'b0; n_pl_state = PL_DONE;
                    end
                    PLAY: begin
                        n_cap_on = 1'b0;
                        n_pl_on = 1'b1; n_pl_applied = 1'b0; n_pl_ptr = rb[8:0]; n_pl_left = ra;
                        n_pl_mask = imm; n_pl_wait = 16'd0; n_pl_cur = 16'd0; n_pl_buf = 32'd0;
                        if (ra != 16'd0) begin
                            // PLAY reads entry 0 now; the replay step below sees it next cycle
                            dm_en = 1'b1; dm_we = 1'b0; dm_a = rb[8:0];
                            n_pl_state = PL_RD;
                        end else n_pl_state = PL_DONE;
                    end
                    default: begin
                        if (op[5:3] == 3'b001 || op[5:3] == 3'b010) begin   // ALU 0x08-0x17
                            y = op[4] ? rt : imm;
                            rw_v = 1'b1; rw_val = alu(op[2:0], rb, y);
                        end
                        // NOP and unassigned opcodes: nothing
                    end
                endcase
                if (done) n_dly = {13'd0, dfield} + extra;
                else npc = c_pc;
            end
        end

        // ---- Loom.capture_step()  (a CAP this cycle already set dt = 0 and wrote entry 0)
        if (n_cap_on) begin
            cv = s[15:0] & n_cap_mask;
            n_cap_dt = n_cap_dt + 16'd1;
            if (cv != n_cap_last || n_cap_dt == 16'hFFFF) begin
                if (n_cap_ptr >= 10'd512) begin
                    n_cap_full = 1'b1; n_cap_on = 1'b0;
                end else begin
                    dm_en = 1'b1; dm_we = 1'b1; dm_a = n_cap_ptr[8:0]; dm_d = {cv, n_cap_dt};
                    dm_bm = 32'hFFFF_FFFF;
                    n_cap_ptr = n_cap_ptr + 10'd1;
                end
                n_cap_last = cv; n_cap_dt = 16'd0;
            end
        end

        // ---- Loom.replay_step()  (a PLAY this cycle only issued its read)
        if (n_pl_on && pl_on && !(ex_v && done && (op == PLAY || op == CAP || op == CAPSTOP))) begin
            case (pl_state)
                PL_RD: begin
                    e = dm_q;
                    if (!pl_applied) apply = 1'b1;
                    else begin
                        pdly = (e[15:0] == 16'd0) ? 16'd1 : e[15:0];
                        if (pdly == 16'd1) apply = 1'b1;
                        else begin n_pl_buf = e; n_pl_wait = pdly - 16'd2; n_pl_state = PL_COUNT; end
                    end
                end
                PL_COUNT: begin
                    if (pl_wait == 16'd0) begin apply = 1'b1; e = pl_buf; end
                    else n_pl_wait = pl_wait - 16'd1;
                end
                default: ;
            endcase
            if (apply) `PL_APPLY(e)
        end

        // ---- host access to the data memory, only when the core leaves the port free
        h_dm_gnt = 1'b0;
        if (h_dm_req && !dm_en) begin
            h_dm_gnt = 1'b1;
            dm_en = 1'b1; dm_we = h_dm_we; dm_a = h_dm_a; dm_d = h_dm_d; dm_bm = 32'hFFFF_FFFF;
        end
    end

    // ------------------------------------------------------------------ outputs
    // Model: registers, then replay overlay, then LCU overlays (lowest thread wins).
    reg [19:0] vo, ve;
    integer p, k;
    always @* begin
        vo = out_r; ve = oe_r;
        for (p = 0; p < 16; p = p + 1)
            if (pl_ov_en[p]) begin vo[p] = pl_ov_v[p]; ve[p] = 1'b1; end
        for (k = 3; k >= 0; k = k - 1)
            for (p = 0; p < 20; p = p + 1)
                if (ov_en[k][p]) begin vo[p] = ov_out[k][p]; ve[p] = ov_oe[k][p]; end
    end
    assign pin_out = vo;
    assign pin_oe = ve;

    wire _unused = &{gmask[35:20], wmask[16], gv, gsh[35:20], gs32[31:16], 1'b0};
    assign dbg_ex_v = ex_v;
    assign ev_out = events;
    assign dbg_pc = pc[dbg_pc_t];
    assign dbg_ex_t = t;
    assign dbg_ex_pc = c_pc;
    assign dbg_ex_done = done;

    // ------------------------------------------------------------------ registers
    integer i;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            for (i = 0; i < 4; i = i + 1) begin
                pc[i] <= 9'd0; link[i] <= 9'd0; timer[i] <= 16'd0; dly[i] <= 17'd0;
            end
            run_r <= 4'd0; halt_r <= 4'd0; issued <= 4'd0;
            out_r <= 20'd0; oe_r <= 20'd0; events <= 8'd0;
            cap_on <= 1'b0; cap_full <= 1'b0; cap_mask <= 16'd0; cap_last <= 16'd0;
            cap_dt <= 16'd0; cap_ptr <= 10'd0;
            pl_on <= 1'b0; pl_applied <= 1'b0; pl_state <= PL_DONE; pl_ptr <= 9'd0;
            pl_left <= 16'd0; pl_mask <= 16'd0; pl_cur <= 16'd0; pl_wait <= 16'd0;
            pl_buf <= 32'd0; pl_ov_en <= 16'd0; pl_ov_v <= 16'd0;
            wb_v <= 1'b0; wb_ldm <= 1'b0; wb_half <= 1'b0; wb_idx <= 5'd0; wb_val <= 16'd0;
        end else begin
            // the executing thread
            pc[t] <= npc; link[t] <= n_link; timer[t] <= n_timer; dly[t] <= n_dly;
            issued[t] <= n_issued;
            run_r[t] <= n_run; halt_r[t] <= n_halt;
            // host thread control (applies on top; threads are normally stopped meanwhile)
            for (i = 0; i < 4; i = i + 1) begin
                if (h_start[i]) begin run_r[i] <= 1'b1; halt_r[i] <= 1'b0; end
                if (h_stop[i]) run_r[i] <= 1'b0;
            end
            if (h_pc_we) pc[h_pc_t] <= h_pc;
            // register write-back pipeline
            wb_v <= ex_v && done && rw_v; wb_ldm <= rw_ldm; wb_half <= rw_half;
            wb_idx <= {t, fa}; wb_val <= rw_val;
            out_r <= h_pins_we ? h_pins_out : n_out;
            oe_r <= h_pins_we ? h_pins_oe : n_oe;
            events <= (n_events | h_ev_set) & ~h_ev_clr;
            cap_on <= n_cap_on; cap_full <= n_cap_full; cap_mask <= n_cap_mask;
            cap_last <= n_cap_last; cap_dt <= n_cap_dt; cap_ptr <= n_cap_ptr;
            pl_on <= n_pl_on; pl_applied <= n_pl_applied; pl_state <= n_pl_state;
            pl_ptr <= n_pl_ptr; pl_left <= n_pl_left; pl_mask <= n_pl_mask; pl_cur <= n_pl_cur;
            pl_wait <= n_pl_wait; pl_buf <= n_pl_buf;
            pl_ov_en <= (n_pl_on && n_pl_applied) ? n_pl_mask : 16'd0;
            pl_ov_v <= n_pl_cur;
        end
    end
    `undef PL_APPLY
`ifdef FORMAL
`include "core_isolation.svh"
`endif
    assign rf_wd = wb_ldm ? (wb_half ? dm_q[31:16] : dm_q[15:0]) : wb_val;
    loom_latch_mem #(.WORDS(32), .WIDTH(16), .AW(5)) rf (.clk(clk), .rst_n(rst_n),
        .we(wb_v), .wa(wb_idx), .wd(rf_wd), .q(rf_q));
endmodule
`default_nettype wire
