/*
 * Copyright (c) 2026 Saniya Kureshi
 * SPDX-License-Identifier: Apache-2.0
 *
 * LOOM: a barrel-threaded reprogrammable protocol processor.
 *
 * Pins (docs/isa.md):
 *   ui_in[0]  host SPI CS (active low)     uo_out[0]   host SPI MISO
 *   ui_in[1]  host SPI SCK                 uo_out[7:1] LOOM pins p13..p19 (outputs)
 *   ui_in[2]  host SPI MOSI                uio[7:0]    LOOM pins p0..p7 (bidirectional)
 *   ui_in[7:3] LOOM pins p8..p12 (inputs)
 */
`default_nettype none

module tt_um_loom (
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
    // reset: asynchronous assert, synchronous release
    reg [1:0] rs;
    always @(posedge clk or negedge rst_n)
        if (!rst_n) rs <= 2'b00; else rs <= {rs[0], 1'b1};
    wire rstn = rs[1];

    wire [19:0] pin_out, pin_oe;
    // output-only pins read back what they drive, as the model's pin resolution does
    wire [19:0] pin_in = {pin_out[19:13], ui_in[7:3], uio_in};

    wire [3:0]  h_start, h_stop, running, halted;
    wire        h_pc_we, h_pw_we, h_pr_re, h_dm_req, h_dm_we, h_dm_gnt, h_push, h_push_ok;
    wire        h_pop, h_pop_v, h_pins_we, miso;
    wire [1:0]  h_pc_t, h_push_t, h_pop_t, dbg_pc_t;
    wire [8:0]  h_pc, h_pw_a, h_dm_a, dbg_pc;
    wire [31:0] h_pw_d, h_p_q, h_dm_d, h_dm_q;
    wire [15:0] h_push_d, h_pop_d, dbg_r_val;
    wire [19:0] h_pins_out, h_pins_oe;
    wire [7:0]  h_ev_set, h_ev_clr, ev_out;
    wire [23:0] q_counts;
    wire [4:0]  dbg_r_idx;
    wire        dbg_ex_v, dbg_ex_done;
    wire [1:0]  dbg_ex_t;
    wire [8:0]  dbg_ex_pc;

    loom_core core (
        .clk(clk), .rst_n(rstn), .pin_in(pin_in), .pin_out(pin_out), .pin_oe(pin_oe),
        .h_start(h_start), .h_stop(h_stop), .h_pc_we(h_pc_we), .h_pc_t(h_pc_t), .h_pc(h_pc),
        .h_pw_we(h_pw_we), .h_pr_re(h_pr_re), .h_pw_a(h_pw_a), .h_pw_d(h_pw_d), .h_p_q(h_p_q),
        .h_dm_req(h_dm_req), .h_dm_we(h_dm_we), .h_dm_a(h_dm_a), .h_dm_d(h_dm_d),
        .h_dm_gnt(h_dm_gnt), .h_dm_q(h_dm_q),
        .h_pins_we(h_pins_we), .h_pins_out(h_pins_out), .h_pins_oe(h_pins_oe),
        .h_ev_set(h_ev_set), .h_ev_clr(h_ev_clr), .ev_out(ev_out), .q_counts(q_counts),
        .dbg_pc_t(dbg_pc_t), .dbg_pc(dbg_pc),
        .h_push(h_push), .h_push_t(h_push_t), .h_push_d(h_push_d), .h_push_ok(h_push_ok),
        .h_pop(h_pop), .h_pop_t(h_pop_t), .h_pop_v(h_pop_v), .h_pop_d(h_pop_d),
        .running(running), .halted(halted),
        .dbg_ex_v(dbg_ex_v), .dbg_ex_t(dbg_ex_t), .dbg_ex_pc(dbg_ex_pc), .dbg_ex_done(dbg_ex_done),
        .dbg_r_idx(dbg_r_idx), .dbg_r_val(dbg_r_val));

    loom_host host (
        .clk(clk), .rst_n(rstn), .cs_n(ui_in[0]), .sck(ui_in[1]), .mosi(ui_in[2]), .miso(miso),
        .h_start(h_start), .h_stop(h_stop), .h_pc_we(h_pc_we), .h_pc_t(h_pc_t), .h_pc(h_pc),
        .h_pw_we(h_pw_we), .h_pr_re(h_pr_re), .h_pw_a(h_pw_a), .h_pw_d(h_pw_d), .h_p_q(h_p_q),
        .h_dm_req(h_dm_req), .h_dm_we(h_dm_we), .h_dm_a(h_dm_a), .h_dm_d(h_dm_d),
        .h_dm_gnt(h_dm_gnt), .h_dm_q(h_dm_q),
        .h_push(h_push), .h_push_t(h_push_t), .h_push_d(h_push_d),
        .h_pop(h_pop), .h_pop_t(h_pop_t), .h_pop_v(h_pop_v), .h_pop_d(h_pop_d),
        .h_pins_we(h_pins_we), .h_pins_out(h_pins_out), .h_pins_oe(h_pins_oe),
        .h_ev_set(h_ev_set), .h_ev_clr(h_ev_clr),
        .running(running), .halted(halted), .events(ev_out), .q_counts(q_counts),
        .dbg_r_idx(dbg_r_idx), .dbg_r_val(dbg_r_val), .dbg_pc_t(dbg_pc_t), .dbg_pc(dbg_pc));

    assign uo_out = {pin_out[19:13], miso};
    assign uio_out = pin_out[7:0];
    assign uio_oe = pin_oe[7:0];

    wire _unused = &{ena, pin_oe[19:8], pin_out[12:8], h_push_ok, dbg_ex_v, dbg_ex_done, dbg_ex_t,
                     dbg_ex_pc, 1'b0};
endmodule
`default_nettype wire
