module fifo #(parameter W = 16, D = 4) (
    input clk, input rst_n, input push, input [W-1:0] din, input pop,
    output [W-1:0] dout, output empty, output full);
    reg [W-1:0] m [0:D-1]; reg [2:0] wp, rp;
    assign dout = m[rp[1:0]]; assign empty = wp == rp; assign full = (wp - rp) == D;
    always @(posedge clk or negedge rst_n) if (!rst_n) begin wp <= 0; rp <= 0; end
    else begin
        if (push && !full) begin m[wp[1:0]] <= din; wp <= wp + 1; end
        if (pop && !empty) rp <= rp + 1;
    end
endmodule
module queues #(parameter NT = 4) (
    input clk, input rst_n, input [NT+4-1:0] push, input [NT+4-1:0] pop, input [16*(NT+4)-1:0] din,
    output [16*(NT+4)-1:0] dout, output [NT+4-1:0] empty, output [NT+4-1:0] full,
    input [NT-1:0] hpush, input [NT-1:0] hpop, input [16*NT-1:0] hdin, output [16*NT-1:0] hdout,
    output [NT-1:0] hempty, output [NT-1:0] hfull);
    // 4 shared channels + NT host-in FIFOs (written by host, read by thread)
    // + NT host-out FIFOs (written by thread, read by host)
    genvar i;
    generate for (i = 0; i < NT + 4; i = i + 1) begin : q
        fifo f(clk, rst_n, push[i], din[16*i +: 16], pop[i], dout[16*i +: 16], empty[i], full[i]);
    end
    for (i = 0; i < NT; i = i + 1) begin : hq
        fifo f(clk, rst_n, hpush[i], hdin[16*i +: 16], hpop[i], hdout[16*i +: 16], hempty[i], hfull[i]);
    end endgenerate
endmodule
