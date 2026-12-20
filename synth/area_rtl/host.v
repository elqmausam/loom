// Host SPI target (mode 0) with command decoder; SCK domain + 2-flop handshake.
module host (input clk, input rst_n, input cs_n, input sck, input mosi, output reg miso,
    output reg [7:0] cmd, output reg [15:0] addr, output reg [31:0] wdata, output reg wr_stb,
    input [31:0] rdata, output reg [3:0] run, output reg [3:0] step);
    reg [5:0] bitc; reg [31:0] sh; reg [2:0] s_sync; reg tog, tog_s1, tog_s2, tog_s3;
    always @(posedge sck or posedge cs_n) if (cs_n) begin bitc <= 0; end
    else begin
        sh <= {sh[30:0], mosi}; bitc <= bitc + 1;
        if (bitc == 7) cmd <= {sh[6:0], mosi};
        if (bitc == 23) addr <= {sh[14:0], mosi};
        if (bitc == 55) begin wdata <= {sh[30:0], mosi}; tog <= ~tog; end
    end
    always @(negedge sck) miso <= rdata[~bitc[4:0]];
    always @(posedge clk or negedge rst_n) if (!rst_n) begin {tog_s1, tog_s2, tog_s3, wr_stb} <= 0; run <= 0; step <= 0; end
    else begin
        tog_s1 <= tog; tog_s2 <= tog_s1; tog_s3 <= tog_s2; wr_stb <= tog_s2 ^ tog_s3;
        if (wr_stb && cmd == 8'h10) run <= wdata[3:0];
        step <= (wr_stb && cmd == 8'h40) ? wdata[3:0] : 4'd0;
    end
endmodule
