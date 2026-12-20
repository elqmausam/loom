// Barrel register file: NT threads x 8 x 16 bit, two reads and one write per cycle.
module regs #(parameter NT = 4, TW = 2) (
    input clk, input we, input [TW-1:0] wt, input [2:0] wa, input [15:0] wd,
    input [TW-1:0] rt, input [2:0] ra, input [2:0] rb, output [15:0] qa, output [15:0] qb);
    reg [15:0] r [0:NT*8-1];
    always @(posedge clk) if (we) r[{wt, wa}] <= wd;
    assign qa = r[{rt, ra}];
    assign qb = r[{rt, rb}];
endmodule
