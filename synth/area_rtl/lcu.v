// Area model of one line-coding unit: same state and datapath widths as the golden
// model (sw/loom/model.py, class LCU).  Not functionally verified: for area only.
module lcu (
    input clk, input rst_n,
    input        cfg_we, input [2:0] cfg_idx, input [15:0] cfg_d,
    input        req, input [1:0] req_kind, input [15:0] req_w, input [3:0] req_n,
    input [19:0] pins_sync,
    output reg   busy, output reg done, output reg [15:0] rx_word,
    output [31:0] crc_o,
    output [19:0] ov_en, output [19:0] ov_out, output [19:0] ov_oe,
    output [15:0] rxbuf_o, output [5:0] status
);
    reg [15:0] pinsr, brd, mode; reg [31:0] poly, init, crc; reg [10:0] aux;
    reg [1:0] hkind; reg [15:0] hw; reg [3:0] hn; reg hvalid, hnoedge;
    reg active; reg [1:0] kind; reg [15:0] txw; reg [4:0] nbits, txi, rxc;
    reg [15:0] off; reg [15:0] rxw; reg [2:0] trun, rrun; reg tlast, rlast, tlvl, rlvl;
    reg [1:0] cur_sym, prev_sym; reg cur_stuff, first, contig, just_ended;
    reg wait_edge, edge_prev, dp_prev, stuff_err, overrun; reg [15:0] rxbuf; reg rxbuf_v;

    wire [4:0] dout = pinsr[4:0], din = pinsr[9:5], ck = pinsr[14:10];
    wire msb = mode[0], clkm = mode[1], cpol = mode[2], cpha = mode[3];
    wire [1:0] code = mode[5:4], stuff = mode[7:6]; wire [2:0] K = mode[10:8];
    wire crc_en = mode[11], odd = mode[12], odc = mode[13], stretch = mode[14], inv = mode[15];
    wire [5:0] crcw = aux[5:0];
    wire [15:0] h = {1'b0, brd[15:1]}, q = {2'b0, brd[15:2]};
    wire sin = pins_sync[din] ^ inv, sck = pins_sync[ck];

    // CRC: variable width LFSR
    wire [31:0] cmask = (32'hFFFFFFFF >> (6'd32 - crcw));
    wire top = crc[crcw - 6'd1];
    function [31:0] crcnext(input [31:0] c, input b);
        crcnext = (((c << 1) & cmask) ^ ((top ^ b) ? (poly & cmask) : 32'd0));
    endfunction

    wire stuff_due_tx = (stuff != 0) && (K != 0) && (trun >= K);
    wire stuff_due_rx = (stuff != 0) && (K != 0) && (rrun >= K);
    wire data_bit = msb ? txw[nbits - 5'd1 - txi] : txw[txi];
    wire nb = stuff_due_tx ? ((stuff == 2'd1) ? 1'b0 : ~tlast) : data_bit;
    wire nlvl = (code == 2'd1) ? (nb ? tlvl : ~tlvl) : nb;
    wire [1:0] nsym = (code == 2'd2) ? {~nb, nb} : {nlvl, nlvl};

    wire first_half = off < h;
    wire cklvl = cpha ? (first_half ? ~cpol : cpol) : (first_half ? cpol : ~cpol);
    wire dsym = clkm ? ((off >= q) ? cur_sym[1] : prev_sym[1]) : (first_half ? cur_sym[1] : cur_sym[0]);
    wire dvalid = active && kind != 2'd1 && !(clkm && first && !contig && off < q);
    wire hold_clk = clkm && stretch && off == h && !sck;
    wire [15:0] samp = (code == 2'd2) ? (h + q) : h;
    wire do_sample = active && !hold_clk && off == samp && kind != 2'd0;
    wire bit_last = (off + 16'd1 >= brd);
    wire rxbit = (code == 2'd1) ? (sin == rlvl) : sin;

    genvar p;
    generate for (p = 0; p < 20; p = p + 1) begin : ov
        wire isd = dvalid && dout == p, isc = active && clkm && ck == p;
        wire lv = isc ? cklvl : (dsym ^ inv);
        wire od = isc ? odc : odd;
        assign ov_en[p] = isd | isc;
        assign ov_out[p] = od ? 1'b0 : lv;
        assign ov_oe[p] = od ? ~lv : 1'b1;
    end endgenerate
    assign crc_o = crc;
    assign rxbuf_o = rxbuf;
    assign status = {overrun, stuff_err, rxbuf_v, busy, active, hvalid};

    always @(posedge clk or negedge rst_n) if (!rst_n) begin
        {pinsr, brd, mode, poly, init, crc, aux} <= 0; {hvalid, active, busy, done} <= 0;
        {trun, rrun, tlast, rlast, tlvl, rlvl, stuff_err, overrun, rxbuf_v} <= 0;
    end else begin
        if (cfg_we) case (cfg_idx)
            0: pinsr <= cfg_d; 1: brd <= cfg_d; 2: begin mode <= cfg_d; trun <= 0; rrun <= 0; tlvl <= 1; rlvl <= 1; end
            3: poly[15:0] <= cfg_d; 4: poly[31:16] <= cfg_d;
            5: begin init[15:0] <= cfg_d; crc <= {init[31:16], cfg_d} & cmask; end
            6: init[31:16] <= cfg_d; 7: aux <= cfg_d[10:0];
        endcase
        if (req) begin hvalid <= 1; hkind <= req_kind; hw <= req_w; hn <= req_n; hnoedge <= 0; end
        done <= 0;
        busy <= active | hvalid;
        if (!active && hvalid) begin
            active <= 1; kind <= hkind; txw <= hw; nbits <= hn + 5'd1; txi <= 0; rxc <= 0; rxw <= 0;
            off <= 0; first <= 1; contig <= just_ended; hvalid <= 0;
            wait_edge <= pinsr[15] && hkind != 0 && !hnoedge;
            cur_sym <= nsym; cur_stuff <= stuff_due_tx;
        end else if (active) begin
            if (wait_edge) begin
                edge_prev <= sin;
                if (edge_prev && !sin) begin wait_edge <= 0; off <= 0; end
            end else begin
                dp_prev <= sin;
                if (aux[10] && dp_prev != sin && off != 0) off <= 0;
                else if (!hold_clk) off <= bit_last ? 16'd0 : off + 16'd1;
                if (do_sample) begin
                    if (stuff_due_rx) begin
                        rrun <= 0; stuff_err <= stuff_err | (rxbit != ((stuff == 1) ? 1'b0 : ~rlast));
                    end else begin
                        rrun <= rxbit ? rrun + 3'd1 : 3'd0; rlast <= rxbit; rxc <= rxc + 5'd1;
                        rxw <= msb ? {rxw[14:0], rxbit} : (rxw | ({15'd0, rxbit} << rxc));
                        if (crc_en && kind == 2'd1) crc <= crcnext(crc, rxbit);
                    end
                    if (code == 2'd1) rlvl <= sin;
                end
                if (bit_last && !hold_clk) begin
                    first <= 0; prev_sym <= cur_sym;
                    if ((kind == 2'd1 && rxc >= nbits && !stuff_due_rx) || (kind != 2'd1 && txi >= nbits && !stuff_due_tx)) begin
                        active <= 0; done <= 1; just_ended <= 1;
                        if (aux[8] && kind == 2'd1) begin
                            if (rxbuf_v) overrun <= 1; else begin rxbuf <= rxw; rxbuf_v <= 1; end
                            hvalid <= 1; hkind <= 1; hnoedge <= aux[9];
                        end else rx_word <= rxw;
                    end else begin
                        cur_sym <= nsym; cur_stuff <= stuff_due_tx;
                        if (!stuff_due_tx) begin txi <= txi + 5'd1; if (crc_en) crc <= crcnext(crc, nb); end
                        trun <= stuff_due_tx ? 3'd0 : (nb ? trun + 3'd1 : 3'd0); tlast <= nb;
                        if (code == 2'd1) tlvl <= nlvl;
                    end
                end
            end
        end else just_ended <= 0;
    end
endmodule
