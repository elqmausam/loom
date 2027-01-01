// LOOM host port: SPI target, mode 0 (sample on SCK rising, change on falling), MSB first.
//
// The SPI lines are oversampled by the core clock (2-flop synchronisers), so everything runs
// in one clock domain.  SCK must stay below clk/10 (3.3 MHz at 33.3 MHz), and the first SCK edge
// must come at least 10 clk cycles after CS falls.
//
// Every transaction starts with a command byte; while it is shifted in, the target returns
// {halted[3:0], running[3:0]}.  Multi-byte values are big-endian.  "dummy" bytes give the
// target time to fetch; their returned value means nothing.
//   01 addr16 {word32}...              write program memory (stop the threads first)
//   02 addr16 dummy {word32}...        read program memory  (stop the threads first)
//   03 addr16 {word32}...              write data memory (any time)
//   04 addr16 dummy {word32}...        read data memory  (any time)
//   10 mask                            threads in mask run, the others stop
//   11 thread addr16                   set a thread's PC
//   20 thread {word16}...              push to the thread's host-in FIFO; each returned byte is
//                                      its free space (a push into a full FIFO is lost)
//   21 thread dummy {v hi lo}...       pop from the thread's host-out FIFO; v = 1: a word came
//   30 -> run/halt, events, host-in counts (2 bytes), host-out counts (2 bytes), 0x4C ('L')
//   31 thread dummy -> pc16, r0..r7 (16 bit each)
//   40 out24 oe24                      write the pin registers (low 20 bits of each)
//   50 set8 clear8                     set / clear event flags
`default_nettype none

module loom_host (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        cs_n,
    input  wire        sck,
    input  wire        mosi,
    output reg         miso,
    // to the core
    output reg  [3:0]  h_start,
    output reg  [3:0]  h_stop,
    output reg         h_pc_we,
    output wire [1:0]  h_pc_t,
    output reg  [8:0]  h_pc,
    output reg         h_pw_we,
    output reg         h_pr_re,
    output reg  [8:0]  h_pw_a,
    output wire [31:0] h_pw_d,
    input  wire [31:0] h_p_q,
    output reg         h_dm_req,
    output reg         h_dm_we,
    output reg  [8:0]  h_dm_a,
    output wire [31:0] h_dm_d,
    input  wire        h_dm_gnt,
    input  wire [31:0] h_dm_q,
    output reg         h_push,
    output wire [1:0]  h_push_t,
    output wire [15:0] h_push_d,
    output reg         h_pop,
    output wire [1:0]  h_pop_t,
    input  wire        h_pop_v,
    input  wire [15:0] h_pop_d,
    output reg         h_pins_we,
    output wire [19:0] h_pins_out,
    output wire [19:0] h_pins_oe,
    output reg  [7:0]  h_ev_set,
    output reg  [7:0]  h_ev_clr,
    input  wire [3:0]  running,
    input  wire [3:0]  halted,
    input  wire [7:0]  events,
    input  wire [23:0] q_counts,
    output wire [4:0]  dbg_r_idx,
    input  wire [15:0] dbg_r_val,
    output wire [1:0]  dbg_pc_t,
    input  wire [8:0]  dbg_pc
);
    // ---------------------------------------------------------------- SPI bits
    reg [2:0] cs_sn, sck_s;   // cs_sn: cs_s stored complemented, so it resets to 0
    wire [2:0] cs_s = ~cs_sn;
    reg [1:0] mosi_s;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin cs_sn <= 3'b000; sck_s <= 3'b000; mosi_s <= 2'b00; end
        else begin
            cs_sn <= ~{cs_s[1:0], cs_n}; sck_s <= {sck_s[1:0], sck}; mosi_s <= {mosi_s[0], mosi};
        end
    wire sel = !cs_s[1];
    wire cs_fall = cs_s[2] && !cs_s[1];
    wire rise = sel && !sck_s[2] && sck_s[1];
    wire fall = sel && sck_s[2] && !sck_s[1];

    reg [2:0]  bitn;
    reg [6:0]  rsh;
    reg        byte_done;          // byte number `bi` just completed, its value in `rx`
    reg [7:0]  rx;
    reg [7:0]  bi;                 // saturates at 255: long streams only need `grp`
    reg [7:0]  tsh, tx_next;
    reg        new_byte;           // the next falling edge starts byte bi+1 with tx_next

    // ---------------------------------------------------------------- transaction state
    reg [7:0]  cmd;
    reg [1:0]  thr;
    reg [8:0]  addr;
    reg [47:0] acc;                // incoming bytes; also holds a popped word
    reg [31:0] nxw;                // memory read data
    reg        p_land, d_land;
    reg [1:0]  grp;                // position inside a 3- or 4-byte group
    reg [3:0]  rsel;               // THREAD read: byte index into r0..r7

    assign h_pc_t = thr;
    assign h_push_t = thr;
    assign h_pop_t = thr;
    assign dbg_pc_t = thr;
    assign dbg_r_idx = {thr, rsel[3:1]};

    wire [7:0] status = {halted, running};
    // strobes are registered at the byte edge that also shifts acc, so the data is ready with them
    assign h_pw_d = acc[31:0];
    assign h_dm_d = acc[31:0];
    assign h_push_d = acc[15:0];
    assign h_pins_out = acc[43:24];
    assign h_pins_oe = acc[19:0];

    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            bitn <= 3'd0; rsh <= 7'd0; byte_done <= 1'b0; rx <= 8'd0; bi <= 8'd0;
            tsh <= 8'd0; tx_next <= 8'd0; new_byte <= 1'b0; miso <= 1'b0;
            cmd <= 8'd0; thr <= 2'd0; addr <= 9'd0; acc <= 48'd0; nxw <= 32'd0;
            p_land <= 1'b0; d_land <= 1'b0;
            grp <= 2'd0; rsel <= 4'd0;
            h_start <= 4'd0; h_stop <= 4'd0; h_pc_we <= 1'b0; h_pc <= 9'd0;
            h_pw_we <= 1'b0; h_pr_re <= 1'b0; h_pw_a <= 9'd0;
            h_dm_req <= 1'b0; h_dm_we <= 1'b0; h_dm_a <= 9'd0;
            h_push <= 1'b0; h_pop <= 1'b0;
            h_pins_we <= 1'b0;
            h_ev_set <= 8'd0; h_ev_clr <= 8'd0;
        end else begin
            h_start <= 4'd0; h_stop <= 4'd0; h_pc_we <= 1'b0; h_pw_we <= 1'b0; h_pr_re <= 1'b0;
            h_push <= 1'b0; h_pop <= 1'b0; h_pins_we <= 1'b0; h_ev_set <= 8'd0; h_ev_clr <= 8'd0;
            byte_done <= 1'b0;

            // reads land one cycle after they are issued (or granted)
            p_land <= h_pr_re;
            if (p_land) nxw <= h_p_q;
            d_land <= h_dm_req && h_dm_gnt && !h_dm_we;
            if (d_land) nxw <= h_dm_q;
            if (h_dm_req && h_dm_gnt) h_dm_req <= 1'b0;

            // ---- bit level
            if (cs_fall) begin
                bitn <= 3'd0; bi <= 8'hFF; new_byte <= 1'b0;
                tsh <= status; miso <= status[7];
            end
            if (rise) begin
                rsh <= {rsh[5:0], mosi_s[1]};
                bitn <= bitn + 3'd1;
                if (bitn == 3'd7) begin
                    rx <= {rsh, mosi_s[1]};
                    byte_done <= 1'b1;
                    if (bi != 8'hFE) bi <= bi + 8'd1;
                end
            end
            if (fall) begin
                if (new_byte) begin
                    miso <= tx_next[7]; tsh <= tx_next; new_byte <= 1'b0;
                end else begin
                    miso <= tsh[6]; tsh <= {tsh[6:0], 1'b0};
                end
            end

            // ---- byte level: act on byte bi, prepare byte bi+1
            if (byte_done) begin
                new_byte <= 1'b1;
                tx_next <= 8'd0;
                if (bi == 8'd0) begin
                    cmd <= rx;
                    grp <= 2'd0;
                    rsel <= 4'd0;
                    if (rx == 8'h30) tx_next <= status;
                end else begin
                    case (cmd)
                    8'h01, 8'h03: begin                         // memory write
                        if (bi == 8'd1) addr[8] <= rx[0];
                        else if (bi == 8'd2) addr[7:0] <= rx;
                        else begin
                            acc <= {acc[39:0], rx};
                            grp <= grp + 2'd1;
                            if (grp == 2'd3) begin
                                if (cmd == 8'h01) begin
                                    h_pw_we <= 1'b1; h_pw_a <= addr;
                                end else begin
                                    h_dm_req <= 1'b1; h_dm_we <= 1'b1; h_dm_a <= addr;
                                end
                                addr <= addr + 9'd1;
                            end
                        end
                    end
                    8'h02, 8'h04: begin                         // memory read
                        if (bi == 8'd1) addr[8] <= rx[0];
                        else if (bi == 8'd2) begin               // prefetch word 0
                            if (cmd == 8'h02) begin h_pr_re <= 1'b1; h_pw_a <= {addr[8], rx}; end
                            else begin h_dm_req <= 1'b1; h_dm_we <= 1'b0; h_dm_a <= {addr[8], rx}; end
                            addr <= {addr[8], rx} + 9'd1;
                        end else begin                           // bi >= 3: prepare a data byte
                            grp <= grp + 2'd1;
                            case (grp)
                                2'd0: tx_next <= nxw[31:24];
                                2'd1: tx_next <= nxw[23:16];
                                2'd2: tx_next <= nxw[15:8];
                                default: begin
                                    // last byte latched: fetch the next word (lands in 2 cycles)
                                    tx_next <= nxw[7:0];
                                    if (cmd == 8'h02) begin h_pr_re <= 1'b1; h_pw_a <= addr; end
                                    else begin h_dm_req <= 1'b1; h_dm_we <= 1'b0; h_dm_a <= addr; end
                                    addr <= addr + 9'd1;
                                end
                            endcase
                        end
                    end
                    8'h10: if (bi == 8'd1) begin h_start <= rx[3:0]; h_stop <= ~rx[3:0]; end
                    8'h11: begin
                        if (bi == 8'd1) thr <= rx[1:0];
                        else if (bi == 8'd2) addr[8] <= rx[0];
                        else if (bi == 8'd3) begin h_pc_we <= 1'b1; h_pc <= {addr[8], rx}; end
                    end
                    8'h20: begin                                 // push
                        if (bi == 8'd1) thr <= rx[1:0];
                        else begin
                            grp[0] <= ~grp[0];
                            acc <= {acc[39:0], rx};
                            if (grp[0]) h_push <= 1'b1;
                        end
                        tx_next <= 8'd4 - {5'd0, q_counts[3 * (bi == 8'd1 ? rx[1:0] : thr) +: 3]};
                    end
                    8'h21: begin                                 // pop (byte 2 is dummy)
                        if (bi == 8'd1) thr <= rx[1:0];
                        else begin
                            grp <= (grp == 2'd2) ? 2'd0 : grp + 2'd1;
                            case (grp)
                                2'd0: if (h_pop_v) begin
                                          h_pop <= 1'b1; acc[15:0] <= h_pop_d; tx_next <= 8'd1;
                                      end else tx_next <= 8'd0;
                                2'd1: tx_next <= acc[15:8];
                                default: tx_next <= acc[7:0];
                            endcase
                        end
                    end
                    8'h30: case (bi)
                        8'd1: tx_next <= events;
                        8'd2: tx_next <= {1'b0, q_counts[5:3], 1'b0, q_counts[2:0]};
                        8'd3: tx_next <= {1'b0, q_counts[11:9], 1'b0, q_counts[8:6]};
                        8'd4: tx_next <= {1'b0, q_counts[17:15], 1'b0, q_counts[14:12]};
                        8'd5: tx_next <= {1'b0, q_counts[23:21], 1'b0, q_counts[20:18]};
                        8'd6: tx_next <= 8'h4C;
                        default: tx_next <= 8'd0;
                    endcase
                    8'h31: begin                                 // thread state (byte 2 dummy)
                        if (bi == 8'd1) thr <= rx[1:0];
                        else if (bi == 8'd2) tx_next <= {7'd0, dbg_pc[8]};
                        else if (bi == 8'd3) tx_next <= dbg_pc[7:0];
                        else begin                               // r0 hi, r0 lo, ... r7 lo
                            tx_next <= rsel[0] ? dbg_r_val[7:0] : dbg_r_val[15:8];
                            rsel <= rsel + 4'd1;
                        end
                    end
                    8'h40: begin                                 // pin registers
                        if (bi <= 8'd6) acc <= {acc[39:0], rx};
                        if (bi == 8'd6) h_pins_we <= 1'b1;
                    end
                    8'h50: begin
                        if (bi == 8'd1) h_ev_set <= rx;
                        if (bi == 8'd2) h_ev_clr <= rx;
                    end
                    default: ;
                    endcase
                end
            end
        end
    end
    wire _unused = &{tsh[7], acc[47:44], 1'b0};
endmodule
`default_nettype wire
