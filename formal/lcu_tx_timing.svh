// Formal properties of loom_lcu: exact bit timing on transmit.  Included at the end of
// loom_lcu when FORMAL_LCU_TX is defined (formal/lcu_tx_timing.sby); ignored otherwise.
//
// Claim, proven for every bit period BRD (2..65535), every length n (1..16), every data word,
// MSB or LSB first, inverted or not, open drain or not, and any configuration written before:
// a TX issued in cycle e puts bit k of the word on the data pin for exactly the cycles
//   e + 2 + k*BRD  ..  e + 2 + (k+1)*BRD - 1,
// then releases the pin, and drives nothing at any other time. With DIFF set, the clock pin
// carries the complement for exactly the same cycles (a differential pair), and otherwise
// the clock pin is never driven. With DIFF and EOP set, the transfer goes on with a USB end
// of packet: two bit times with both pins low (SE0), then one bit time of J (data pin at
// its idle level, the clock pin at the opposite level), and only then releases the pins.
// (Unclocked NRZ without bit stuffing; the timing of the other modes is checked against the
// golden model in simulation.)

    reg        f_past = 1'b0;
    always @(posedge clk) f_past <= 1'b1;
    always @(*) if (!f_past) assume (!rst_n);
    always @(*) if (f_past) assume (rst_n);

    // what the program has configured, seen at the thread interface
    reg [15:0] f_brd = 16'd4, f_mode = 16'd0, f_pins = 16'd0;
    always @(posedge clk) if (rst_n && cfg_we) case (cfg_idx)
        3'd0: f_pins <= cfg_d;
        3'd1: f_brd <= (cfg_d < 16'd2) ? 16'd2 : cfg_d;
        3'd2: f_mode <= cfg_d;
        default: ;
    endcase

    // the one TX under test
    reg        f_s1 = 1'b0, f_act = 1'b0, f_eop = 1'b0, f_fin = 1'b0;
    reg [15:0] f_w = 16'd0, f_ph = 16'd0;
    reg [4:0]  f_n = 5'd0, f_bi = 5'd0;
    wire       f_after = f_s1 || f_act || f_eop || f_fin;
    wire       f_eopm = f_mode[2] && f_mode[3];         // DIFF and EOP (unclocked, assumed)
    wire       f_endbit = {1'b0, f_ph} + 17'd1 == {1'b0, f_brd};
    always @(*) if (rst_n) begin
        assume (!(req && f_after));                      // a single request
        if (req) begin
            assume (req_kind == TX && req_n >= 5'd1 && req_n <= 5'd16);
            assume (f_mode[1] == 1'b0 && f_mode[5:4] == 2'd0);   // unclocked NRZ
            assume (f_mode[7:6] == 2'd0 || f_mode[7:6] == 2'd3);  // no bit stuffing
            assume (f_pins[4:0] < 5'd20);
        end
        if (req || f_after) assume (!cfg_we && !cancel); // nothing else touches the unit
    end
    always @(posedge clk) if (rst_n) begin
        f_s1 <= req;
        if (req) begin f_w <= req_w; f_n <= req_n; end
        if (f_s1) begin f_act <= 1'b1; f_ph <= 16'd0; f_bi <= 5'd0; end
        else if (f_act) begin
            if (f_endbit) begin
                f_ph <= 16'd0;
                if (f_bi + 5'd1 == f_n) begin
                    f_act <= 1'b0; f_bi <= 5'd0;
                    if (f_eopm) f_eop <= 1'b1; else f_fin <= 1'b1;
                end else f_bi <= f_bi + 5'd1;
            end else f_ph <= f_ph + 16'd1;
        end else if (f_eop) begin
            if (f_endbit) begin
                f_ph <= 16'd0;
                if (f_bi == 5'd2) begin f_eop <= 1'b0; f_fin <= 1'b1; end
                else f_bi <= f_bi + 5'd1;
            end else f_ph <= f_ph + 16'd1;
        end
    end
    function f_bit(input [4:0] k);
        f_bit = f_w[f_mode[0] ? (f_n - 5'd1 - k) : k];
    endfunction

    // ---- the claim
    always @(*) if (rst_n) begin
        assert (ov_dv == (f_act || f_eop));
        assert (ov_cv == ((f_act || f_eop) && f_mode[2] && f_pins[14:10] < 5'd20));
        if (f_act) begin
            assert (ov_dpin == f_pins[4:0]);
            assert (ov_dlvl == (f_bit(f_bi) ^ f_mode[15]));
            assert (ov_dod == f_mode[12]);
            if (ov_cv) assert (ov_cpin == f_pins[14:10] && ov_clvl == !ov_dlvl && ov_cod == f_mode[13]);
        end
        if (f_eop) begin
            assert (ov_dpin == f_pins[4:0] && ov_dod == f_mode[12]);
            assert (ov_dlvl == ((f_bi == 5'd2) ? !f_mode[15] : 1'b0));     // SE0, SE0, J
            if (ov_cv) assert (ov_cpin == f_pins[14:10] && ov_cod == f_mode[13]
                               && ov_clvl == ((f_bi == 5'd2) ? f_mode[15] : 1'b0));
        end
    end

    // ---- helper invariants (how the unit's own counters line up with the claim)
    always @(*) if (rst_n) begin
        assert (d_req == f_s1);
        assert (!(f_s1 && f_act) && !(f_s1 && f_fin) && !(f_act && f_fin));
        assert (!(f_eop && (f_s1 || f_act || f_fin)));
        if (f_after) assert (!d_cfg_we && !d_cancel);
        if (!f_act && !f_s1 && !f_eop) assert (!active && !hold_v);
        if (f_s1) assert (!active && !hold_v && d_req_kind == TX && d_req_n == f_n && d_req_w == f_w);
        // the monitor's copy of the configuration equals the unit's, one cycle ahead
        if (!d_cfg_we || d_cfg_idx > 3'd2) assert (brd == f_brd && mode == f_mode && pins == f_pins);
        else if (d_cfg_idx == 3'd0) assert (f_pins == d_cfg_d && brd == f_brd && mode == f_mode);
        else if (d_cfg_idx == 3'd1) assert (f_brd == ((d_cfg_d < 16'd2) ? 16'd2 : d_cfg_d)
                                            && mode == f_mode && pins == f_pins);
        else assert (f_mode == d_cfg_d && brd == f_brd && pins == f_pins);
        assert (brd >= 16'd2 && f_brd >= 16'd2);
        if (f_s1 || f_act || f_eop) assert (f_mode[1] == 1'b0 && f_mode[5:4] == 2'd0
                                   && (f_mode[7:6] == 2'd0 || f_mode[7:6] == 2'd3)
                                   && f_pins[4:0] < 5'd20);
        if (f_act) begin
            assert (kind == TX && n == f_n && txw == f_w);
            if (!(f_endbit && f_bi + 5'd1 == f_n && f_eopm)) assert (!hold_v);
            assert (f_bi < f_n && f_n >= 5'd1 && f_n <= 5'd16 && {1'b0, f_ph} < {1'b0, f_brd});
            if ({1'b0, f_ph} + 17'd1 < {1'b0, f_brd})
                assert (active && off == f_ph + 16'd1 && txi == f_bi + 5'd1
                        && cur0 == f_bit(f_bi) && cur1 == f_bit(f_bi));
            else if (f_bi + 5'd1 < f_n)
                assert (active && off == 16'd0 && txi == f_bi + 5'd2
                        && cur0 == f_bit(f_bi + 5'd1) && cur1 == f_bit(f_bi + 5'd1));
            else if (f_eopm)
                assert (!active && hold_v && hold_kind == EOPK && hold_n == 5'd3 && hold_w == 16'd4);
            else
                assert (!active);
        end
        if (f_eop) begin
            assert (kind == EOPK && n == 5'd3 && txw == 16'd4 && !hold_v);
            assert (f_bi <= 5'd2 && {1'b0, f_ph} < {1'b0, f_brd});
            if (!f_endbit)
                assert (active && off == f_ph + 16'd1 && txi == f_bi + 5'd1
                        && cur0 == (f_bi == 5'd2) && cur1 == (f_bi == 5'd2));
            else if (f_bi < 5'd2)
                assert (active && off == 16'd0 && txi == f_bi + 5'd2
                        && cur0 == (f_bi == 5'd1) && cur1 == (f_bi == 5'd1));
            else
                assert (!active);
        end
        if (f_fin) assert (!active && !hold_v);
    end

    // ---- non-vacuity: a whole transfer can happen
    always @(*) if (rst_n) cover (f_fin);
    always @(*) if (rst_n) cover (f_eop && f_bi == 5'd2);
