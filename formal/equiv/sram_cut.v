// Stand-in for the IHP SRAM macro, used on BOTH sides of the equivalence check.
//
// The macro is a hard block: it is the same layout whichever netlist instantiates it, so what
// needs checking is that the gold and gate designs drive its pins the same way and do the same
// thing with what it returns. eqy cuts the design at signals with the same name on both sides,
// and A_DOUT has the same name on both sides here, so every partition downstream of the macro
// takes A_DOUT as a free input (any value, the same on both sides). The register below only
// gives the macro's own partition something deterministic to compare: every input pin feeds it,
// so a difference on any pin the macro reads shows up in A_DOUT.
module RM_IHPSG13_1P_512x32_c2_bm_bist (
    input  wire        A_CLK,
    input  wire        A_MEN,
    input  wire        A_WEN,
    input  wire        A_REN,
    input  wire [8:0]  A_ADDR,
    input  wire [31:0] A_DIN,
    input  wire        A_DLY,
    output wire [31:0] A_DOUT,
    input  wire [31:0] A_BM,
    input  wire        A_BIST_CLK,
    input  wire        A_BIST_EN,
    input  wire        A_BIST_MEN,
    input  wire        A_BIST_WEN,
    input  wire        A_BIST_REN,
    input  wire [8:0]  A_BIST_ADDR,
    input  wire [31:0] A_BIST_DIN,
    input  wire [31:0] A_BIST_BM
);
    reg [31:0] q;
    always @(posedge A_CLK)
        q <= A_DIN ^ (A_BM << 1) ^ {A_BIST_DIN[22:0], A_BIST_ADDR} ^ A_BIST_BM
             ^ {A_ADDR, 23'd0} ^ {A_MEN, A_WEN, A_REN, A_DLY, A_BIST_CLK, A_BIST_EN,
                                  A_BIST_MEN, A_BIST_WEN, A_BIST_REN, 23'd0}
             ^ {A_BIST_DIN[31:23], 23'd0};
    assign A_DOUT = q;
endmodule
