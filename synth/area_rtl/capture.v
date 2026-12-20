// Capture / replay engine (memory is the data SRAM macro).
module capture (input clk, input rst_n, input [19:0] sync,
    input cap_start, input [15:0] cap_mask, input [8:0] cap_base, input stop,
    input play_start, input [15:0] play_count, input [8:0] play_addr, input [15:0] play_mask,
    output reg mem_we, output reg mem_re, output reg [8:0] mem_a, output reg [31:0] mem_d, input [31:0] mem_q,
    output reg cap_on, output reg play_on, output reg full, output reg [8:0] ptr,
    output [15:0] play_en, output reg [15:0] play_v);
    reg [15:0] mask, last, dt, left, wait_c, pmask; reg holding;
    wire [15:0] v = sync[15:0] & mask;
    assign play_en = holding ? pmask : 16'd0;
    always @(posedge clk or negedge rst_n) if (!rst_n) begin
        {cap_on, play_on, full, holding, mem_we, mem_re} <= 0; ptr <= 0;
    end else begin
        mem_we <= 0; mem_re <= 0;
        if (cap_start) begin cap_on <= 1; play_on <= 0; holding <= 0; mask <= cap_mask; ptr <= cap_base; dt <= 0; last <= sync[15:0] & cap_mask; full <= 0;
            mem_we <= 1; mem_a <= cap_base; mem_d <= {sync[15:0] & cap_mask, 16'd0}; end
        else if (play_start) begin cap_on <= 0; play_on <= play_count != 0; holding <= 1; left <= play_count; ptr <= play_addr; pmask <= play_mask; wait_c <= 0; end
        else if (stop) begin cap_on <= 0; play_on <= 0; holding <= 0; end
        else if (cap_on) begin
            dt <= dt + 1;
            if (v != last || dt == 16'hFFFE) begin
                if (ptr == 9'h1FF) begin full <= 1; cap_on <= 0; end
                mem_we <= 1; mem_a <= ptr + 1; mem_d <= {v, dt + 16'd1}; ptr <= ptr + 1; last <= v; dt <= 0;
            end
        end else if (play_on) begin
            mem_re <= 1; mem_a <= ptr;
            if (wait_c == 0) begin play_v <= mem_q[31:16]; ptr <= ptr + 1; left <= left - 1; wait_c <= mem_q[15:0]; if (left == 1) play_on <= 0; end
            else wait_c <= wait_c - 1;
        end
    end
endmodule
