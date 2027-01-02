// Latch-based storage for the register file and the FIFOs (v1.7 area branch).
//
// A write presented in cycle W (we, wa, wd) is registered at the end of W and written into
// the addressed word while the clock is low in cycle W+1, through one clock gate per word.
// Reads are combinational from the latches. Every value read at a rising clock edge is the
// same as with flip-flops written at the end of W: a reader sampling at the end of W still
// sees the old word, and from the end of W+1 on it sees the new one.
//
// Three builds of the same behaviour:
//   LOOM_ASIC         IHP cells: sg13cmos5l_lgcp_1 clock gates and sg13cmos5l_dlhrq_1 latches
//                     (what the GDS build synthesises; its Verilator lint, which cannot read
//                     the PDK's UDP cell models, sees the behavioural build instead)
//   LOOM_FF_STORAGE   flip-flops written at the end of W (for the formal proofs and Hardcaml,
//                     whose tools take one clock edge per cycle); formal/latch_mem_eq.sby
//                     proves the latch build gives the same values at every rising edge
//   (neither)         behavioural latches and clock gates, for event-driven simulation
`ifdef LOOM_ASIC
`ifndef VERILATOR
`define LOOM_LATCH_CELLS
`endif
`endif
module loom_latch_mem #(parameter WORDS = 32, WIDTH = 16, AW = 5) (
    input  wire                   clk,
    input  wire                   rst_n,
    input  wire                   we,
    input  wire [AW-1:0]          wa,
    input  wire [WIDTH-1:0]       wd,
    output wire [WORDS*WIDTH-1:0] q       // word k is q[k*WIDTH +: WIDTH]
);
`ifdef LOOM_FF_STORAGE
    reg [WORDS*WIDTH-1:0] m;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) m <= {WORDS*WIDTH{1'b0}};
        else if (we) m[wa*WIDTH +: WIDTH] <= wd;
    assign q = m;
`else
    reg            we_q;
    reg [AW-1:0]    wa_q;
    reg [WIDTH-1:0] wd_q;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) begin we_q <= 1'b0; wa_q <= {AW{1'b0}}; wd_q <= {WIDTH{1'b0}}; end
        else begin we_q <= we; wa_q <= wa; wd_q <= wd; end
    wire clk_n = ~clk;
`ifdef LOOM_LATCH_EQ
    // formal/latch_mem_eq.sby: the latch build against the flip-flop semantics (f_m, the same
    // three lines as the LOOM_FF_STORAGE build), with the clock as a free input (multiclock)
    reg [WORDS*WIDTH-1:0] f_m;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) f_m <= {WORDS*WIDTH{1'b0}};
        else if (we) f_m[wa*WIDTH +: WIDTH] <= wd;
    reg f_init = 1'b1, f_seen_high = 1'b0, p_clk = 1'b0, p_rst_n = 1'b0, p_we = 1'b0;
    reg [AW-1:0] p_wa = 0;
    reg [WIDTH-1:0] p_wd = 0;
    always @($global_clock) begin
        f_init <= 1'b0; p_clk <= clk; p_rst_n <= rst_n; p_we <= we; p_wa <= wa; p_wd <= wd;
        if (clk && rst_n) f_seen_high <= 1'b1;
    end
    wire rose = clk && !p_clk;
    always @(*) begin
        if (f_init) assume (!rst_n && !clk);                 // start in reset, clock low
        if (!f_init) assume (clk == !p_clk);                 // a free-running clock
        if (!f_init && p_rst_n) assume (rst_n);              // reset is never asserted again...
        if (!f_init && !p_rst_n && rst_n) assume (!clk && !p_clk);   // ...and let go while the clock is low
        if (!f_init && !rose) assume (we == p_we && wa == p_wa && wd == p_wd);  // inputs change at edges
        if (rst_n) assume (wa < WORDS);
        if (!f_init && f_seen_high) assert (rst_n);          // (reset stays let go)
        // what a reader samples is the value just before a rising edge, while the clock is
        // low: from the first clock high on, the latches then equal the flip-flops
        if (!f_init && rst_n && f_seen_high && !clk) assert (q == f_m);
    end
`endif
    genvar k;
    generate for (k = 0; k < WORDS; k = k + 1) begin : w
        wire en = we_q && wa_q == k;
        wire g;                                   // high while clk is low, if word k is written
  `ifdef LOOM_LATCH_CELLS
        sg13cmos5l_lgcp_1 cg (.CLK(clk_n), .GATE(en), .GCLK(g));
        genvar b;
        for (b = 0; b < WIDTH; b = b + 1) begin : l
            sg13cmos5l_dlhrq_1 lt (.D(wd_q[b]), .GATE(g), .RESET_B(rst_n), .Q(q[k*WIDTH + b]));
        end
  `else
        // latches on purpose: the same as the cells above
        /* verilator lint_off LATCH */
        reg en_l;                                 // the clock gate's latch: follows en while clk is high
        always @(*) if (clk) en_l = en;
        assign g = clk_n & en_l;
        reg [WIDTH-1:0] v;
        always @(*) if (!rst_n) v = {WIDTH{1'b0}}; else if (g) v = wd_q;
        /* verilator lint_on LATCH */
        assign q[k*WIDTH +: WIDTH] = v;
    `ifdef LOOM_LATCH_EQ
        // the clock gate's latch holds the same enable as its input once the clock has been high
        always @(*) if (!f_init && f_seen_high && rst_n) assert (en_l == en);
        // the flip-flop semantics is the latch contents with the registered write applied
        always @(*) if (!f_init && rst_n)
            assert (f_m[k*WIDTH +: WIDTH] == (en ? wd_q : v));
    `endif
  `endif
    end endgenerate
`endif
endmodule
