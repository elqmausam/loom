// 512 x 32 single-port SRAM with bit-write mask: the IHP macro RM_IHPSG13_1P_512x32_c2_bm_bist.
// The macro instance is called "mem": config.json places core.pmem.mem and core.dmem.mem.
// Read data appears in the cycle after the read and holds until the next read.
// LOOM_BEHAV_SRAM swaps in a plain behavioural array with the same timing (used by the fast
// model-comparison benches in verif/; the cocotb tests use IHP's own macro model).
`default_nettype none

module loom_sram (
    input  wire        clk,
    input  wire        en,
    input  wire        we,
    input  wire [8:0]  addr,
    input  wire [31:0] din,
    input  wire [31:0] bm,       // bit-write mask (1 = write this bit)
    output wire [31:0] dout
);
`ifndef LOOM_BEHAV_SRAM
    RM_IHPSG13_1P_512x32_c2_bm_bist mem (
        .A_CLK(clk), .A_MEN(en), .A_WEN(en & we), .A_REN(en & ~we), .A_ADDR(addr),
        .A_DIN(din), .A_DLY(1'b1), .A_DOUT(dout), .A_BM(bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(9'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
`else
    reg [31:0] mem [0:511];
    reg [31:0] q;
    integer i;
    initial begin
        for (i = 0; i < 512; i = i + 1) mem[i] = 32'd0;
        q = 32'd0;
    end
    always @(posedge clk) begin
        if (en) begin
            if (we) mem[addr] <= (mem[addr] & ~bm) | (din & bm);
            else q <= mem[addr];
        end
    end
    assign dout = q;
`endif
endmodule

// Depth-4 FIFO, 16 bit.  A push into a full FIFO is accepted when a pop happens in the same
// cycle (the model pops first).
module loom_fifo (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        push,
    input  wire [15:0] din,
    input  wire        pop,
    output wire [15:0] head,
    output wire        empty,
    output wire        full,
    output wire [2:0]  count
);
    reg [15:0] m0, m1, m2, m3;
    reg [1:0]  rp;
    reg [2:0]  n;
    wire do_pop = pop && n != 3'd0;
    wire do_push = push && (n != 3'd4 || do_pop);
    wire [1:0] wp = rp + n[1:0];
    assign head = (rp == 2'd0) ? m0 : (rp == 2'd1) ? m1 : (rp == 2'd2) ? m2 : m3;
    assign empty = n == 3'd0;
    assign full = n == 3'd4;
    assign count = n;
    always @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
            rp <= 2'd0; n <= 3'd0; m0 <= 16'd0; m1 <= 16'd0; m2 <= 16'd0; m3 <= 16'd0;
        end else begin
            if (do_push) begin
                case (wp)
                    2'd0: m0 <= din; 2'd1: m1 <= din; 2'd2: m2 <= din; default: m3 <= din;
                endcase
            end
            if (do_pop) rp <= rp + 2'd1;
            n <= n + {2'd0, do_push} - {2'd0, do_pop};
        end
    end
endmodule
`default_nettype wire
