// Barrel pipeline: per-thread PC/link/timer/delay, decode, ALU, branch unit.
// Instruction comes from the program SRAM (separate macro).
module core #(parameter NT = 4, TW = 2) (
    input clk, input rst_n,
    input [31:0] insn, output [8:0] fetch_pc,
    input [15:0] qa, input [15:0] qb, output [2:0] ra, output [2:0] rb, output [TW-1:0] rt,
    output reg we, output reg [TW-1:0] wt, output reg [2:0] wa, output reg [15:0] wd,
    input [19:0] pins_sync, input [NT-1:0] run, input [NT-1:0] block,
    output reg [19:0] pout, output reg [19:0] poe,
    output reg lcu_cfg_we, output reg [TW-1:0] lcu_sel, output reg [15:0] lcu_d, output reg [2:0] lcu_idx,
    output reg q_push, output reg q_pull, output reg [2:0] q_sel, output reg [7:0] events);
    reg [TW-1:0] slot, ex_t; reg [8:0] pc [0:NT-1]; reg [8:0] link [0:NT-1];
    reg [15:0] timer [0:NT-1]; reg [15:0] dly [0:NT-1];
    reg [31:0] ir; reg [8:0] ex_pc;
    wire [5:0] op = ir[31:26]; wire [3:0] d = ir[25:22]; wire [15:0] imm = ir[15:0];
    assign fetch_pc = pc[slot]; assign rt = ex_t; assign ra = ir[21:19]; assign rb = ir[18:16];
    wire [15:0] y = op[4] ? (imm[2:0] == 0 ? qa : qb) : imm;   // rt read via port b in RRR
    wire [4:0] sh = y[4:0];
    reg [15:0] alu; integer i;
    always @* begin
        case (op[2:0])
            0: alu = qb + y; 1: alu = qb - y; 2: alu = qb & y; 3: alu = qb | y; 4: alu = qb ^ y;
            5: alu = sh[4] ? 0 : qb << sh[3:0]; 6: alu = sh[4] ? 0 : qb >> sh[3:0];
            default: begin alu = 0; for (i = 0; i < 16; i = i + 1) if (i < sh) alu[i] = qb[sh - 1 - i]; end
        endcase
    end
    wire eq = qa == qb, lt = qa < qb;
    wire pinv = pins_sync[imm[13:9]];
    reg take; reg [8:0] npc;
    always @* begin
        case (op)
            6'h1B: take = (qa - 1) != 0; 6'h1C: take = eq; 6'h1D: take = !eq; 6'h1E: take = lt; 6'h1F: take = !lt;
            6'h20: take = qa == imm[15:9]; 6'h21: take = qa != imm[15:9];
            6'h22: take = qa[imm[12:9]]; 6'h23: take = !qa[imm[12:9]];
            6'h24: take = pinv; 6'h25: take = !pinv; 6'h26: take = timer[ex_t] == 0;
            6'h18, 6'h19: take = 1; default: take = 0;
        endcase
        npc = (op == 6'h1A) ? link[ex_t] : (take ? imm[8:0] : ex_pc + 9'd1);
    end
    wire stall = block[ex_t] || (op == 6'h2C && pins_sync[imm[4:0]] != imm[5] && !(imm[6] && timer[ex_t] == 0))
                 || (op == 6'h34 && timer[ex_t] != 0);
    wire [19:0] gm = ((20'd1 << (imm[8:5] + 1)) - 1) << imm[4:0];
    always @(posedge clk or negedge rst_n) if (!rst_n) begin
        slot <= 0; ex_t <= 0; ir <= 0; pout <= 0; poe <= 0; events <= 0; we <= 0;
        for (i = 0; i < NT; i = i + 1) begin pc[i] <= 0; link[i] <= 0; timer[i] <= 0; dly[i] <= 0; end
    end else begin
        slot <= slot + 1'b1; ex_t <= slot; ir <= insn; ex_pc <= pc[slot];
        we <= 0; lcu_cfg_we <= 0; q_push <= 0; q_pull <= 0;
        if (timer[ex_t] != 0) timer[ex_t] <= timer[ex_t] - 1;
        if (run[ex_t]) begin
            if (dly[ex_t] != 0) dly[ex_t] <= dly[ex_t] - 1;
            else if (!stall) begin
                pc[ex_t] <= npc; dly[ex_t] <= (op == 6'h30) ? imm + d : (op == 6'h31) ? qb + d : d;
                if (op == 6'h19) link[ex_t] <= ex_pc + 9'd1;
                if (op == 6'h32) timer[ex_t] <= imm; if (op == 6'h33) timer[ex_t] <= qb;
                we <= (op == 6'h02) | (op[5:4] == 2'b01) | (op == 6'h1B) | (op == 6'h2B) | (op == 6'h35);
                wt <= ex_t; wa <= ir[21:19];
                wd <= (op == 6'h02) ? imm : (op == 6'h1B) ? qa - 1 : (op == 6'h2B) ? (pins_sync >> imm[4:0]) & gm[15:0] : alu;
                if (op == 6'h28) pout[imm[4:0]] <= imm[5]; if (op == 6'h29) poe[imm[4:0]] <= imm[5];
                if (op == 6'h2A) pout <= (pout & ~gm) | ((qa << imm[4:0]) & gm);
                if (op == 6'h2D) poe <= (poe & ~gm) | ((qa << imm[4:0]) & gm);
                if (op == 6'h03) events[imm[2:0]] <= 1; if (op == 6'h04) events[imm[2:0]] <= 0;
                lcu_cfg_we <= op[5:1] == 5'b11100; lcu_sel <= ex_t; lcu_idx <= ir[21:19]; lcu_d <= op[0] ? qb : imm;
                q_push <= op == 6'h3D; q_pull <= op == 6'h3E; q_sel <= imm[2:0];
            end
        end
    end
endmodule
