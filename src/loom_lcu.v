// LOOM line-coding unit (one per thread).
//
// Cycle-exact with class LCU in sw/loom/model.py.  The combinational block below follows
// LCU.step() line by line: in each cycle the thread's actions from the previous cycle
// (config write, new request, cancel) and this cycle's takes are applied first, then the
// unit steps.  All outputs are
// registered, so the overlay computed in cycle c drives the pins in cycle c+1, as in the model.
//
// kind: 0 = TX, 1 = RX, 2 = TRX
`default_nettype none

module loom_lcu #(
    parameter REG_IN = 1     // 1: register config/request/cancel here; 0: the core already did
) (
    input  wire        clk,
    input  wire        rst_n,
    // thread side, same cycle as the instruction
    input  wire        cfg_we,
    input  wire [2:0]  cfg_idx,
    input  wire [7:0]  cfg_sel,      // REG_IN = 0 only: registered one-hot cfg_we << cfg_idx
    input  wire [15:0] cfg_d,
    input  wire        req,          // start or queue a transfer
    input  wire [1:0]  req_kind,
    input  wire [15:0] req_w,
    input  wire [4:0]  req_n,        // 1..16
    input  wire        take_done,    // RX/TRX issued or retired: clear done word
    input  wire        take_buf,     // RX in RXCONT mode took the buffered word
    input  wire        cancel,       // RX/TRX timed out: cancel the transfer
    input  wire [19:0] sync,         // synchronised pin levels (level of cycle c-2)
    // registered outputs
    // pin overlay, compact: a data pin and a clock pin, each with level and open-drain flag
    // (loom_ovdec turns it into per-pin enables; data wins if both name the same pin)
    output reg         ov_dv,
    output reg  [4:0]  ov_dpin,
    output reg         ov_dlvl,
    output reg         ov_dod,
    output reg         ov_cv,
    output reg  [4:0]  ov_cpin,
    output reg         ov_clvl,
    output reg         ov_cod,
    output reg         active,
    output reg         hold_v,
    output reg         done_v,
    output reg  [15:0] done_word,
    output reg         buf_v,
    output reg  [15:0] rx_buf,
    output reg  [31:0] crc,
    output reg         stuff_err,
    output reg         overrun,
    output reg         rxcont
);
    localparam TX = 2'd0, RX = 2'd1, TRX = 2'd2, EOPK = 2'd3;   // EOPK: USB end of packet

    // ---------------------------------------------------------------- thread actions
    // Config writes, requests and cancels reach the unit one cycle after the instruction
    // (a register here keeps instruction decode and this unit in separate cycles).
    // Taking a received word stays immediate.
    // d_sel: which setting is written this cycle, one-hot. Decoded before the register (in the
    // core when REG_IN = 0), so the slowest path through this unit doesn't start with it.
    reg        d_cfg_we, d_req, d_cancel;
    reg [2:0]  d_cfg_idx;
    reg [7:0]  d_sel;
    wire       _unused_cfg = &{1'b0, d_cfg_we, d_cfg_idx};   // kept for the formal harness
    reg [15:0] d_cfg_d, d_req_w;
    reg [1:0]  d_req_kind;
    reg [4:0]  d_req_n;
    generate if (REG_IN) begin : regin
        always @(posedge clk or negedge rst_n) begin
            if (!rst_n) begin
                d_cfg_we <= 1'b0; d_req <= 1'b0; d_cancel <= 1'b0; d_sel <= 8'd0;
                d_cfg_idx <= 3'd0; d_cfg_d <= 16'd0; d_req_w <= 16'd0; d_req_kind <= 2'd0;
                d_req_n <= 5'd0;
            end else begin
                d_cfg_we <= cfg_we; d_cfg_idx <= cfg_idx; d_cfg_d <= cfg_d;
                d_sel <= cfg_we ? (8'd1 << cfg_idx) : 8'd0;
                d_req <= req; d_req_kind <= req_kind; d_req_w <= req_w; d_req_n <= req_n;
                d_cancel <= cancel;
            end
        end
    end else begin : nreg
        always @* begin
            d_cfg_we = cfg_we; d_cfg_idx = cfg_idx; d_cfg_d = cfg_d; d_sel = cfg_sel;
            d_req = req; d_req_kind = req_kind; d_req_w = req_w; d_req_n = req_n;
            d_cancel = cancel;
        end
    end endgenerate

    // ---------------------------------------------------------------- state
    reg [15:0] pins, mode;
    // Registers whose reset value is not 0 are stored XORed with it (brd_x, crcw_x, ...), so
    // every flip-flop resets to 0: the IHP flip-flop has only a reset-to-0 input, and a register
    // that resets to 1 would otherwise be stored complemented under a generated name, which
    // keeps the netlist equivalence check (formal/equiv) from pairing it with the RTL.
    reg [15:0] brd_x;
    wire [15:0] brd = brd_x ^ 16'd4;
    reg [31:0] poly;
    reg [15:0] init_hi;           // INIT_LO loads {init_hi, value} straight into the CRC
    reg [5:0]  crcw_x;
    wire [5:0] crcw = crcw_x ^ 6'd16;
    reg        seamless, resync;
    reg        tx_level_n, rx_level_n, tx_last_n, rx_last_n;
    wire       tx_level = ~tx_level_n, rx_level = ~rx_level_n;
    wire       tx_last = ~tx_last_n, rx_last = ~rx_last_n;
    reg [3:0]  tx_run, rx_run;
    reg [1:0]  hold_kind;
    reg [15:0] hold_w;
    reg [4:0]  hold_n;
    reg        hold_noedge;
    reg [1:0]  kind;
    reg [15:0] txw;
    reg [4:0]  txi, n, rx_count;
    reg [15:0] rx_word, off;
    reg        first, contig, wait_edge, estart_xfer;
    reg        dp_prev, dp_v, edge_prev, edge_v;
    reg        cur_is_stuff, cur_v, cur0, cur1, prev0_n, prev1_n;
    wire       prev0 = ~prev0_n, prev1 = ~prev1_n;
    reg        just_ended;

    // ---------------------------------------------------------------- next state
    reg [15:0] n_pins, n_brd, n_mode;
    reg [31:0] n_poly, n_crc;
    reg [15:0] n_init_hi;
    reg [5:0]  n_crcw;
    reg        n_rxcont, n_seamless, n_resync;
    reg        n_tx_level, n_rx_level, n_tx_last, n_rx_last, n_stuff_err;
    reg [3:0]  n_tx_run, n_rx_run;
    reg        n_hold_v;
    reg [1:0]  n_hold_kind;
    reg [15:0] n_hold_w;
    reg [4:0]  n_hold_n;
    reg        n_hold_noedge;
    reg        n_active;
    reg [1:0]  n_kind;
    reg [15:0] n_txw;
    reg [4:0]  n_txi, n_n, n_rx_count;
    reg [15:0] n_rx_word, n_off;
    reg        n_first, n_contig, n_wait_edge, n_estart_xfer;
    reg        n_dp_prev, n_dp_v, n_edge_prev, n_edge_v;
    reg        n_cur_is_stuff, n_cur_v, n_cur0, n_cur1, n_prev0, n_prev1;
    reg        n_done_v, n_buf_v, n_overrun, n_just_ended;
    reg [15:0] n_done_word, n_rx_buf;
    reg        n_ov_dv, n_ov_dlvl, n_ov_dod, n_ov_cv, n_ov_clvl, n_ov_cod;
    reg [4:0]  n_ov_dpin, n_ov_cpin;

    // scratch
    reg [15:0] h, q, sample_at;
    reg        clocked, inv, msb, lvl, prv, sym, sym_v, advance, stop, b, top;
    reg        crc_go, crc_in;
    reg [31:0] n_cmask, n_ctop;
    reg [1:0]  code, stuffm;
    reg [2:0]  K;
    reg [4:0]  dout, din, ck, bidx;

    // -- helpers (combinational functions of the next-state variables) -----------
    function [31:0] mask_of(input [5:0] w);
        mask_of = (w >= 6'd32) ? 32'hFFFF_FFFF : ((32'd1 << w) - 32'd1);
    endfunction

    function pin_level(input [19:0] s, input [4:0] i);
        pin_level = (i < 5'd20) ? s[i] : 1'b0;
    endfunction

    // stuff_due for TX / RX given run counters
    function due(input [1:0] st, input [2:0] k, input [3:0] run);
        due = (st == 2'd1 || st == 2'd2) && (k != 3'd0) && (run >= {1'b0, k});
    endfunction

    function [3:0] inc4(input [3:0] v);
        inc4 = (v == 4'hF) ? v : v + 4'd1;
    endfunction

    // At most one CRC bit per cycle (a transfer start, a sample and the next bit never
    // coincide), so record it here and apply a single update at the end of the cycle.
    `define CRC_BIT(x) \
        begin crc_go = n_mode[11]; crc_in = (x); end

    // LCU.next_bit(): choose the symbol of the bit that starts now
    `define NEXT_BIT \
        n_cur_is_stuff = 1'b0; \
        if (n_kind == RX) begin \
            n_cur_v = 1'b0; \
        end else if (n_kind == EOPK) begin \
            b = n_txw[n_txi[3:0]]; \
            n_txi = n_txi + 5'd1; \
            n_cur_v = 1'b1; n_cur0 = b; n_cur1 = b;   /* 0 = SE0, 1 = J */ \
        end else begin \
            if (due(stuffm, K, n_tx_run)) begin \
                b = (stuffm == 2'd1) ? 1'b0 : ~n_tx_last; \
                n_cur_is_stuff = 1'b1; \
                if (stuffm == 2'd1) n_tx_run = 4'd0; \
            end else begin \
                bidx = msb ? (n_n - 5'd1 - n_txi) : n_txi; \
                b = n_txw[bidx[3:0]]; \
                n_txi = n_txi + 5'd1; \
                `CRC_BIT(b) \
            end \
            /* emit_tx */ \
            if (stuffm == 2'd1) n_tx_run = (b && !n_cur_is_stuff) ? inc4(n_tx_run) : 4'd0; \
            else if (stuffm == 2'd2) begin \
                n_tx_run = (b == n_tx_last) ? inc4(n_tx_run) : 4'd1; \
                n_tx_last = b; \
            end \
            n_cur_v = 1'b1; \
            if (code == 2'd1) begin \
                if (!b) n_tx_level = ~n_tx_level; \
                n_cur0 = n_tx_level; n_cur1 = n_tx_level; \
            end else if (code == 2'd2) begin \
                n_cur0 = ~b; n_cur1 = b; \
            end else begin \
                n_cur0 = b; n_cur1 = b; \
            end \
        end

    // LCU.finish()
    `define FINISH \
        n_active = 1'b0; \
        n_just_ended = 1'b1; \
        if (n_kind == RX && n_rxcont) begin \
            if (!n_buf_v) begin n_rx_buf = n_rx_word; n_buf_v = 1'b1; end \
            else n_overrun = 1'b1; \
            n_hold_v = 1'b1; n_hold_kind = RX; n_hold_w = 16'd0; n_hold_n = n_n; \
            n_hold_noedge = n_seamless; \
        end else if (n_kind == RX || n_kind == TRX) begin \
            n_done_word = n_rx_word; n_done_v = 1'b1; \
        end else if (n_kind == TX && n_mode[2] && n_mode[3] && !clocked && !n_hold_v) begin \
            /* EOP: the pair goes on with SE0, SE0, J after the last queued word */ \
            n_hold_v = 1'b1; n_hold_kind = EOPK; n_hold_w = 16'd4; n_hold_n = 5'd3; \
            n_hold_noedge = 1'b0; \
        end

    always @* begin
        // defaults: hold state
        n_pins = pins; n_brd = brd; n_mode = mode; n_poly = poly; n_init_hi = init_hi; n_crc = crc;
        n_crcw = crcw; n_rxcont = rxcont; n_seamless = seamless; n_resync = resync;
        n_tx_level = tx_level; n_rx_level = rx_level; n_tx_last = tx_last; n_rx_last = rx_last;
        n_tx_run = tx_run; n_rx_run = rx_run; n_stuff_err = stuff_err;
        n_hold_v = hold_v; n_hold_kind = hold_kind; n_hold_w = hold_w; n_hold_n = hold_n;
        n_hold_noedge = hold_noedge;
        n_active = active; n_kind = kind; n_txw = txw; n_txi = txi; n_n = n;
        n_rx_count = rx_count; n_rx_word = rx_word; n_off = off;
        n_first = first; n_contig = contig; n_wait_edge = wait_edge; n_estart_xfer = estart_xfer;
        n_dp_prev = dp_prev; n_dp_v = dp_v; n_edge_prev = edge_prev; n_edge_v = edge_v;
        n_cur_is_stuff = cur_is_stuff; n_cur_v = cur_v; n_cur0 = cur0; n_cur1 = cur1;
        n_prev0 = prev0; n_prev1 = prev1;
        n_done_v = done_v; n_done_word = done_word; n_buf_v = buf_v; n_rx_buf = rx_buf;
        n_overrun = overrun; n_just_ended = just_ended;
        n_ov_dv = 1'b0; n_ov_dlvl = 1'b0; n_ov_dod = 1'b0; n_ov_dpin = 5'd0;
        n_ov_cv = 1'b0; n_ov_clvl = 1'b0; n_ov_cod = 1'b0; n_ov_cpin = 5'd0;
        top = 1'b0; b = 1'b0; lvl = 1'b0; prv = 1'b0; sym = 1'b0; sym_v = 1'b0;
        advance = 1'b1; stop = 1'b0; bidx = 5'd0;
        crc_go = 1'b0; crc_in = 1'b0; n_cmask = 32'd0; n_ctop = 32'd0;

        // ---- thread actions (LCU.write_cfg, request, take) -------------------------
        if (d_sel[0]) n_pins = d_cfg_d;
        if (d_sel[1]) n_brd = (d_cfg_d < 16'd2) ? 16'd2 : d_cfg_d;
        if (d_sel[2]) begin
            n_mode = d_cfg_d;
            n_tx_level = 1'b1; n_rx_level = 1'b1; n_tx_run = 4'd0; n_tx_last = 1'b1;
            n_rx_run = 4'd0; n_rx_last = 1'b1; n_stuff_err = 1'b0;
            n_active = 1'b0; n_hold_v = 1'b0; n_just_ended = 1'b0;   // abort
        end
        if (d_sel[3]) n_poly[15:0] = d_cfg_d;
        if (d_sel[4]) n_poly[31:16] = d_cfg_d;
        if (d_sel[5]) n_crc = {n_init_hi, d_cfg_d} & mask_of(n_crcw);
        if (d_sel[6]) n_init_hi = d_cfg_d;
        if (d_sel[7]) begin
            n_crcw = (d_cfg_d[5:0] == 6'd0) ? 6'd1 : (d_cfg_d[5:0] > 6'd32) ? 6'd32 : d_cfg_d[5:0];
            n_rxcont = d_cfg_d[8]; n_seamless = d_cfg_d[9]; n_resync = d_cfg_d[10];
            n_buf_v = 1'b0; n_overrun = 1'b0;
        end
        if (d_cancel) begin n_active = 1'b0; n_hold_v = 1'b0; n_just_ended = 1'b0; end
        if (take_done) n_done_v = 1'b0;
        if (take_buf) n_buf_v = 1'b0;
        if (d_req) begin
            n_hold_v = 1'b1; n_hold_kind = d_req_kind; n_hold_w = d_req_w; n_hold_n = d_req_n;
            n_hold_noedge = 1'b0;
        end

        msb = n_mode[0]; clocked = n_mode[1]; inv = n_mode[15];
        code = n_mode[5:4]; stuffm = n_mode[7:6]; K = n_mode[10:8];
        dout = n_pins[4:0]; din = n_pins[9:5]; ck = n_pins[14:10];
        h = {1'b0, n_brd[15:1]}; q = {2'b0, n_brd[15:2]};
        sample_at = (code == 2'd2) ? h + q : h;

        // ---- LCU.step() ----------------------------------------------------------------
        if (!n_active && n_hold_v) begin                       // start()
            n_hold_v = 1'b0;
            n_active = 1'b1;
            n_kind = n_hold_kind;
            n_txw = n_hold_w;
            n_txi = 5'd0;
            n_n = n_hold_n;
            n_rx_word = 16'd0; n_rx_count = 5'd0; n_off = 16'd0;
            n_first = 1'b1;
            n_contig = n_just_ended;
            n_wait_edge = n_pins[15] && (n_hold_kind == RX || n_hold_kind == TRX) && !n_hold_noedge;
            if (n_hold_kind == EOPK) begin n_tx_level = 1'b1; n_tx_run = 4'd0; n_tx_last = 1'b1; end
            n_estart_xfer = n_wait_edge;
            n_dp_v = 1'b0; n_edge_v = 1'b0;
            `NEXT_BIT
        end

        if (!n_active) begin
            n_just_ended = 1'b0;
            stop = 1'b1;
        end

        if (!stop && n_wait_edge) begin                        // ESTART
            lvl = pin_level(sync, din) ^ inv;
            prv = n_edge_prev;
            if (!(n_edge_v && prv && !lvl)) begin
                n_edge_prev = lvl; n_edge_v = 1'b1;
                n_just_ended = 1'b0;
                stop = 1'b1;
            end else begin
                n_edge_prev = lvl; n_edge_v = 1'b1;
                n_wait_edge = 1'b0;
                n_off = 16'd0;
            end
        end

        if (!stop && n_kind == RX && n_resync && !clocked && code != 2'd2) begin   // RESYNC
            lvl = pin_level(sync, din) ^ inv;
            if (n_dp_v && lvl != n_dp_prev && n_off != 16'd0) begin
                if (n_off < h) begin
                    n_off = 16'd0;
                end else begin
                    n_off = 16'd0;
                    n_first = 1'b0;
                    if (n_rx_count >= n_n && !due(stuffm, K, n_rx_run)) begin
                        `FINISH
                        stop = 1'b1;
                    end
                end
            end
            n_dp_prev = lvl; n_dp_v = 1'b1;
        end

        if (!stop) begin
            // clock overlay
            if (clocked && ck < 5'd20) begin
                lvl = (n_off < h) ? (n_mode[3] ? ~n_mode[2] : n_mode[2])
                                  : (n_mode[3] ? n_mode[2] : ~n_mode[2]);
                n_ov_cv = 1'b1; n_ov_cpin = ck; n_ov_clvl = lvl; n_ov_cod = n_mode[13];
            end
            // data overlay (wins over the clock if both are on one pin)
            if (n_kind != RX) begin
                sym_v = 1'b1;
                if (clocked) begin
                    if (n_off >= q) sym = n_cur0;
                    else if (n_first && !n_contig) sym_v = 1'b0;
                    else sym = n_prev0;
                end else begin
                    sym = (n_off < h) ? n_cur0 : n_cur1;
                end
                // DIFF (CPOL in an unclocked mode): the clock pin carries the complement
                if (sym_v && !clocked && n_mode[2] && ck < 5'd20) begin
                    n_ov_cv = 1'b1; n_ov_cpin = ck; n_ov_cod = n_mode[13];
                    n_ov_clvl = (n_kind == EOPK && !sym) ? 1'b0 : ~(sym ^ inv);
                end
                if (sym_v && dout < 5'd20) begin
                    n_ov_dv = 1'b1; n_ov_dpin = dout; n_ov_dod = n_mode[12];
                    n_ov_dlvl = (n_kind == EOPK && !sym) ? 1'b0 : sym ^ inv;   // SE0: both low
                end
            end

            // clock stretching
            if (n_off == h && clocked && n_mode[14] && !pin_level(sync, ck)) advance = 1'b0;

            // sampling
            if (advance && n_off == sample_at && (n_kind == RX || n_kind == TRX)) begin
                lvl = pin_level(sync, din) ^ inv;
                if (n_kind == TRX) begin
                    if (!n_cur_is_stuff) begin
                        b = lvl;
                        if (code == 2'd1) begin b = (lvl == n_rx_level); n_rx_level = lvl; end
                        if (n_rx_count < n_n) begin
                            if (msb) n_rx_word = {n_rx_word[14:0], b};
                            else n_rx_word = n_rx_word | ({15'd0, b} << n_rx_count);
                            n_rx_count = n_rx_count + 5'd1;
                        end
                    end
                end else begin
                    b = lvl;
                    if (code == 2'd1) begin b = (lvl == n_rx_level); n_rx_level = lvl; end
                    if (due(stuffm, K, n_rx_run)) begin
                        if (b != ((stuffm == 2'd1) ? 1'b0 : ~n_rx_last)) n_stuff_err = 1'b1;
                        if (stuffm == 2'd1) n_rx_run = 4'd0;
                        else begin n_rx_run = 4'd1; n_rx_last = b; end
                    end else begin
                        if (stuffm == 2'd1) n_rx_run = b ? inc4(n_rx_run) : 4'd0;
                        else if (stuffm == 2'd2) begin
                            n_rx_run = (b == n_rx_last) ? inc4(n_rx_run) : 4'd1;
                            n_rx_last = b;
                        end
                        `CRC_BIT(b)
                        if (n_rx_count < n_n) begin
                            if (msb) n_rx_word = {n_rx_word[14:0], b};
                            else n_rx_word = n_rx_word | ({15'd0, b} << n_rx_count);
                            n_rx_count = n_rx_count + 5'd1;
                        end
                    end
                end
                if (n_kind == RX && n_estart_xfer && !n_seamless && n_rx_count >= n_n
                        && !due(stuffm, K, n_rx_run)) begin
                    `FINISH
                    stop = 1'b1;
                end
            end
        end

        if (!stop) begin
            if (advance) n_off = n_off + 16'd1;
            n_just_ended = 1'b0;
            if (n_off >= n_brd) begin                        // end of a bit
                n_off = 16'd0;
                n_first = 1'b0;
                if (n_cur_v) begin n_prev0 = n_cur0; n_prev1 = n_cur1; end
                if (n_kind == RX) begin
                    if (n_rx_count >= n_n && !due(stuffm, K, n_rx_run)) begin
                        `FINISH
                    end
                end else if (n_txi >= n_n && !due(stuffm, K, n_tx_run)) begin
                    `FINISH
                end else begin
                    `NEXT_BIT
                end
            end
        end
        if (crc_go) begin
            n_cmask = mask_of(n_crcw);
            n_ctop = n_cmask ^ {1'b0, n_cmask[31:1]};
            top = |(n_crc & n_ctop);
            n_crc = ((n_crc << 1) & n_cmask) ^ ((top ^ crc_in) ? (n_poly & n_cmask) : 32'd0);
        end
    end

    // ---------------------------------------------------------------- registers
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            pins <= 0; brd_x <= 0; mode <= 0; poly <= 0; init_hi <= 0; crc <= 0; crcw_x <= 0;
            rxcont <= 0; seamless <= 0; resync <= 0;
            tx_level_n <= 0; rx_level_n <= 0; tx_last_n <= 0; rx_last_n <= 0; tx_run <= 0; rx_run <= 0;
            stuff_err <= 0;
            hold_v <= 0; hold_kind <= 0; hold_w <= 0; hold_n <= 0; hold_noedge <= 0;
            active <= 0; kind <= 0; txw <= 0; txi <= 0; n <= 0; rx_count <= 0; rx_word <= 0;
            off <= 0; first <= 0; contig <= 0; wait_edge <= 0; estart_xfer <= 0;
            dp_prev <= 0; dp_v <= 0; edge_prev <= 0; edge_v <= 0;
            cur_is_stuff <= 0; cur_v <= 0; cur0 <= 0; cur1 <= 0; prev0_n <= 0; prev1_n <= 0;
            done_v <= 0; done_word <= 0; buf_v <= 0; rx_buf <= 0; overrun <= 0; just_ended <= 0;
            ov_dv <= 0; ov_dpin <= 0; ov_dlvl <= 0; ov_dod <= 0;
            ov_cv <= 0; ov_cpin <= 0; ov_clvl <= 0; ov_cod <= 0;
        end else begin
            pins <= n_pins; brd_x <= n_brd ^ 16'd4; mode <= n_mode; poly <= n_poly; init_hi <= n_init_hi;
            crc <= n_crc; crcw_x <= n_crcw ^ 6'd16; rxcont <= n_rxcont; seamless <= n_seamless;
            resync <= n_resync;
            tx_level_n <= ~n_tx_level; rx_level_n <= ~n_rx_level; tx_last_n <= ~n_tx_last;
            rx_last_n <= ~n_rx_last; tx_run <= n_tx_run; rx_run <= n_rx_run; stuff_err <= n_stuff_err;
            hold_v <= n_hold_v; hold_kind <= n_hold_kind; hold_w <= n_hold_w; hold_n <= n_hold_n;
            hold_noedge <= n_hold_noedge;
            active <= n_active; kind <= n_kind; txw <= n_txw; txi <= n_txi; n <= n_n;
            rx_count <= n_rx_count; rx_word <= n_rx_word; off <= n_off;
            first <= n_first; contig <= n_contig; wait_edge <= n_wait_edge;
            estart_xfer <= n_estart_xfer;
            dp_prev <= n_dp_prev; dp_v <= n_dp_v; edge_prev <= n_edge_prev; edge_v <= n_edge_v;
            cur_is_stuff <= n_cur_is_stuff; cur_v <= n_cur_v; cur0 <= n_cur0; cur1 <= n_cur1;
            prev0_n <= ~n_prev0; prev1_n <= ~n_prev1;
            done_v <= n_done_v; done_word <= n_done_word; buf_v <= n_buf_v; rx_buf <= n_rx_buf;
            overrun <= n_overrun; just_ended <= n_just_ended;
            ov_dv <= n_ov_dv; ov_dpin <= n_ov_dpin; ov_dlvl <= n_ov_dlvl; ov_dod <= n_ov_dod;
            ov_cv <= n_ov_cv; ov_cpin <= n_ov_cpin; ov_clvl <= n_ov_clvl; ov_cod <= n_ov_cod;
        end
    end

    wire _unused = &{bidx[4], 1'b0};
    `undef CRC_BIT
    `undef NEXT_BIT
    `undef FINISH
`ifdef FORMAL_LCU_TX
`include "lcu_tx_timing.svh"
`endif
endmodule
`default_nettype wire

// Compact LCU overlay -> per-pin enable / out / oe (data pin wins over clock pin).
`default_nettype none
module loom_ovdec (
    input  wire        dv, input wire [4:0] dpin, input wire dlvl, input wire dod,
    input  wire        cv, input wire [4:0] cpin, input wire clvl, input wire cod,
    output reg  [19:0] en, output reg [19:0] out, output reg [19:0] oe
);
    integer p;
    always @* begin
        en = 20'd0; out = 20'd0; oe = 20'd0;
        for (p = 0; p < 20; p = p + 1) begin
            if (dv && dpin == p[4:0]) begin
                en[p] = 1'b1; out[p] = dod ? 1'b0 : dlvl; oe[p] = dod ? ~dlvl : 1'b1;
            end else if (cv && cpin == p[4:0]) begin
                en[p] = 1'b1; out[p] = cod ? 1'b0 : clvl; oe[p] = cod ? ~clvl : 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
