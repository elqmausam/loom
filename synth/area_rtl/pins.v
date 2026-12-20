// Input synchroniser and output combine: registers < replay overlay < LCU overlays.
module pins #(parameter NT = 4) (
    input clk, input rst_n, input [19:0] pin_in, output reg [19:0] sync,
    input [19:0] rout, input [19:0] roe, input [15:0] play_en, input [15:0] play_v,
    input [20*NT-1:0] ov_en, input [20*NT-1:0] ov_out, input [20*NT-1:0] ov_oe,
    output reg [19:0] pout, output reg [19:0] poe);
    reg [19:0] s1; integer t, p;
    reg [19:0] o, e;
    always @* begin
        o = rout; e = roe;
        for (p = 0; p < 16; p = p + 1) if (play_en[p]) begin o[p] = play_v[p]; e[p] = 1; end
        for (t = NT - 1; t >= 0; t = t - 1)
            for (p = 0; p < 20; p = p + 1) if (ov_en[20*t + p]) begin o[p] = ov_out[20*t + p]; e[p] = ov_oe[20*t + p]; end
    end
    always @(posedge clk or negedge rst_n) if (!rst_n) begin s1 <= ~0; sync <= ~0; pout <= 0; poe <= 0; end
    else begin s1 <= pin_in; sync <= s1; pout <= o; poe <= e; end
endmodule
