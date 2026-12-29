# RTL mutation testing

478 possible mutants of loom_core.v and loom_lcu.v (operators swapped, constants flipped, ~ or ! dropped, if-conditions negated); 250 chosen at random (seed 2027); all compiled.

- First pass, 23 fast runs: **191 of 250 killed**.
- The 59 survivors against the rest of the regression, 32 more random programs and 3 directed scenarios: **16 more killed**.
- In all: **207 of 250 killed (82.8 %)**; 43 survive.

Second-pass kills, by the run that caught them:

- usbdrift: 7
- random: 4
- dali: 3
- events: 1
- replay1: 1

Survivors, each classified in docs/verification.md:

- `loom_core.v:102`: `loom_sram pmem (.clk(clk), .en(1'b1), .we(h_pw_we), .addr((h_pw_we | h_pr_re) ? h_pw_a : pc[ft]),` → `loom_sram pmem (.clk(clk), .en(1'b1), .we(h_pw_we), .addr((h_pw_we & h_pr_re) ? h_pw_a : pc[ft]),`
- `loom_core.v:293`: `gmask = 36'd0; y = 16'd0; gv = 16'd0; wmask = 17'd0; gsh = 36'd0; gs32 = 32'd0; timeout = 1'b0; cond = 1'b0; qi = 3'd0; maddr = 9'd0;` → `gmask = 36'd0; y = 16'd0; gv = 16'd0; wmask = 17'd0; gsh = 36'd0; gs32 = 32'd0; timeout = 1'b0; cond = 1'b1; qi = 3'd0; maddr = 9'd0;`
- `loom_lcu.v:351`: `if (code == 2'd1) begin b = (lvl == n_rx_level); n_rx_level = lvl; end` → `if (code == 2'd1) begin b = (lvl != n_rx_level); n_rx_level = lvl; end`
- `loom_lcu.v:224`: `n_ov_cv = 1'b0; n_ov_clvl = 1'b0; n_ov_cod = 1'b0; n_ov_cpin = 5'd0;` → `n_ov_cv = 1'b0; n_ov_clvl = 1'b1; n_ov_cod = 1'b0; n_ov_cpin = 5'd0;`
- `loom_core.v:457`: `n_pl_on = 1'b0; n_pl_applied = 1'b0; n_pl_state = PL_DONE;` → `n_pl_on = 1'b1; n_pl_applied = 1'b0; n_pl_state = PL_DONE;`
- `loom_lcu.v:407`: `n_ctop = n_cmask ^ {1'b0, n_cmask[31:1]};` → `n_ctop = n_cmask ^ {1'b1, n_cmask[31:1]};`
- `loom_core.v:298`: `dm_en = 1'b0; dm_we = 1'b0; dm_a = 9'd0; dm_d = 32'd0; dm_bm = 32'd0;` → `dm_en = 1'b1; dm_we = 1'b0; dm_a = 9'd0; dm_d = 32'd0; dm_bm = 32'd0;`
- `loom_core.v:531`: `h_dm_gnt = 1'b1;` → `h_dm_gnt = 1'b0;`
- `loom_lcu.v:225`: `top = 1'b0; b = 1'b0; lvl = 1'b0; prv = 1'b0; sym = 1'b0; sym_v = 1'b0;` → `top = 1'b0; b = 1'b0; lvl = 1'b0; prv = 1'b1; sym = 1'b0; sym_v = 1'b0;`
- `loom_core.v:288`: `ex_v = 1'b0; done = 1'b0; npc = pc[t]; n_link = link[t];` → `ex_v = 1'b0; done = 1'b1; npc = pc[t]; n_link = link[t];`
- `loom_core.v:530`: `if (h_dm_req && !dm_en) begin` → `if (h_dm_req && dm_en) begin`
- `loom_lcu.v:362`: `if (b != ((stuffm == 2'd1) ? 1'b0 : ~n_rx_last)) n_stuff_err = 1'b1;` → `if (b != ((stuffm == 2'd1) ? 1'b0 : n_rx_last)) n_stuff_err = 1'b1;`
- `loom_lcu.v:367`: `else if (stuffm == 2'd2) begin` → `else if (stuffm != 2'd2) begin`
- `loom_core.v:497`: `n_cap_full = 1'b1; n_cap_on = 1'b0;` → `n_cap_full = 1'b0; n_cap_on = 1'b0;`
- `loom_lcu.v:144`: `pin_level = (i < 5'd20) ? s[i] : 1'b0;` → `pin_level = (i < 5'd20) ? s[i] : 1'b1;`
- `loom_lcu.v:224`: `n_ov_cv = 1'b0; n_ov_clvl = 1'b0; n_ov_cod = 1'b0; n_ov_cpin = 5'd0;` → `n_ov_cv = 1'b0; n_ov_clvl = 1'b0; n_ov_cod = 1'b1; n_ov_cpin = 5'd0;`
- `loom_lcu.v:352`: `if (n_rx_count < n_n) begin` → `if (n_rx_count <= n_n) begin`
- `loom_lcu.v:225`: `top = 1'b0; b = 1'b0; lvl = 1'b0; prv = 1'b0; sym = 1'b0; sym_v = 1'b0;` → `top = 1'b0; b = 1'b1; lvl = 1'b0; prv = 1'b0; sym = 1'b0; sym_v = 1'b0;`
- `loom_lcu.v:368`: `n_rx_run = (b == n_rx_last) ? inc4(n_rx_run) : 4'd1;` → `n_rx_run = (b != n_rx_last) ? inc4(n_rx_run) : 4'd1;`
- `loom_lcu.v:280`: `n_dp_v = 1'b0; n_edge_v = 1'b0;` → `n_dp_v = 1'b1; n_edge_v = 1'b0;`
- `loom_core.v:474`: `dm_en = 1'b1; dm_we = 1'b0; dm_a = rb[8:0];` → `dm_en = 1'b0; dm_we = 1'b0; dm_a = rb[8:0];`
- `loom_lcu.v:367`: `else if (stuffm == 2'd2) begin` → `else if (!(stuffm == 2'd2)) begin`
- `loom_lcu.v:64`: `if (!rst_n) begin` → `if (!(!rst_n)) begin`
- `loom_core.v:140`: `assign h_pop_v = !ho_empty[h_pop_t];` → `assign h_pop_v = ho_empty[h_pop_t];`
- `loom_core.v:574`: `wb_v <= 1'b0; wb_ldm <= 1'b0; wb_half <= 1'b0; wb_idx <= 5'd0; wb_val <= 16'd0;` → `wb_v <= 1'b0; wb_ldm <= 1'b0; wb_half <= 1'b1; wb_idx <= 5'd0; wb_val <= 16'd0;`
- `loom_core.v:574`: `wb_v <= 1'b0; wb_ldm <= 1'b0; wb_half <= 1'b0; wb_idx <= 5'd0; wb_val <= 16'd0;` → `wb_v <= 1'b0; wb_ldm <= 1'b1; wb_half <= 1'b0; wb_idx <= 5'd0; wb_val <= 16'd0;`
- `loom_core.v:571`: `pl_on <= 1'b0; pl_applied <= 1'b0; pl_state <= PL_DONE; pl_ptr <= 9'd0;` → `pl_on <= 1'b0; pl_applied <= 1'b1; pl_state <= PL_DONE; pl_ptr <= 9'd0;`
- `loom_lcu.v:236`: `n_tx_level = 1'b1; n_rx_level = 1'b1; n_tx_run = 4'd0; n_tx_last = 1'b1;` → `n_tx_level = 1'b1; n_rx_level = 1'b1; n_tx_run = 4'd0; n_tx_last = 1'b0;`
- `loom_core.v:135`: `.pop(h_pop && h_pop_t == gi), .head(ho_head[gi]), .empty(ho_empty[gi]),` → `.pop(h_pop || h_pop_t == gi), .head(ho_head[gi]), .empty(ho_empty[gi]),`
- `loom_lcu.v:225`: `top = 1'b0; b = 1'b0; lvl = 1'b0; prv = 1'b0; sym = 1'b0; sym_v = 1'b0;` → `top = 1'b0; b = 1'b0; lvl = 1'b0; prv = 1'b0; sym = 1'b1; sym_v = 1'b0;`
- `loom_lcu.v:280`: `n_dp_v = 1'b0; n_edge_v = 1'b0;` → `n_dp_v = 1'b0; n_edge_v = 1'b1;`
- `loom_lcu.v:253`: `if (d_cancel) begin n_active = 1'b0; n_hold_v = 1'b0; n_just_ended = 1'b0; end` → `if (d_cancel) begin n_active = 1'b0; n_hold_v = 1'b0; n_just_ended = 1'b1; end`
- `loom_lcu.v:237`: `n_rx_run = 4'd0; n_rx_last = 1'b1; n_stuff_err = 1'b0;` → `n_rx_run = 4'd0; n_rx_last = 1'b0; n_stuff_err = 1'b0;`
- `loom_lcu.v:200`: `else n_overrun = 1'b1; \` → `else n_overrun = 1'b0; \`
- `loom_lcu.v:310`: `n_first = 1'b0;` → `n_first = 1'b1;`
- `loom_lcu.v:223`: `n_ov_dv = 1'b0; n_ov_dlvl = 1'b0; n_ov_dod = 1'b0; n_ov_dpin = 5'd0;` → `n_ov_dv = 1'b0; n_ov_dlvl = 1'b1; n_ov_dod = 1'b0; n_ov_dpin = 5'd0;`
- `loom_lcu.v:65`: `d_cfg_we <= 1'b0; d_req <= 1'b0; d_cancel <= 1'b0;` → `d_cfg_we <= 1'b0; d_req <= 1'b1; d_cancel <= 1'b0;`
- `loom_core.v:530`: `if (h_dm_req && !dm_en) begin` → `if (h_dm_req || !dm_en) begin`
- `loom_lcu.v:169`: `n_cur_is_stuff = 1'b1; \` → `n_cur_is_stuff = 1'b0; \`
- `loom_lcu.v:238`: `n_active = 1'b0; n_hold_v = 1'b0; n_just_ended = 1'b0;   // abort` → `n_active = 1'b0; n_hold_v = 1'b0; n_just_ended = 1'b1;   // abort`
- `loom_lcu.v:65`: `d_cfg_we <= 1'b0; d_req <= 1'b0; d_cancel <= 1'b0;` → `d_cfg_we <= 1'b1; d_req <= 1'b0; d_cancel <= 1'b0;`
- `loom_lcu.v:225`: `top = 1'b0; b = 1'b0; lvl = 1'b0; prv = 1'b0; sym = 1'b0; sym_v = 1'b0;` → `top = 1'b0; b = 1'b0; lvl = 1'b1; prv = 1'b0; sym = 1'b0; sym_v = 1'b0;`
- `loom_core.v:293`: `gmask = 36'd0; y = 16'd0; gv = 16'd0; wmask = 17'd0; gsh = 36'd0; gs32 = 32'd0; timeout = 1'b0; cond = 1'b0; qi = 3'd0; maddr = 9'd0;` → `gmask = 36'd0; y = 16'd0; gv = 16'd0; wmask = 17'd0; gsh = 36'd0; gs32 = 32'd0; timeout = 1'b1; cond = 1'b0; qi = 3'd0; maddr = 9'd0;`
