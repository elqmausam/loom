#!/bin/bash
# Plant bugs in the RTL and check that each one breaks a formal proof.
# usage: ./mutate.sh          (about 7 minutes)
cd "$(dirname "$0")"
pass=0; total=0
mutate() {   # proof (sby file), source file, description, text to find, replacement
  local sby=$1 src=$2 name=$3
  total=$((total + 1))
  rm -rf mut && mkdir mut
  python3 - "../src/$src" "mut/$src" "$4" "$5" <<'PY'
import sys
s = open(sys.argv[1]).read()
assert sys.argv[3] in s, "pattern not found: " + sys.argv[3]
open(sys.argv[2], "w").write(s.replace(sys.argv[3], sys.argv[4], 1))
PY
  sed -e "s#../src/$src#mut/$src#" -e 's/^prove: depth .*/prove: depth 16/' $sby > mut/m.sby
  res=$(sby -f mut/m.sby ${TASK:-prove} 2>&1 | grep -oE "DONE \((PASS|FAIL|ERROR|UNKNOWN)" | tail -1)
  case "$res" in
    "DONE (FAIL")    echo "caught (counterexample): $name"; pass=$((pass + 1)) ;;
    "DONE (UNKNOWN") echo "caught (proof fails):    $name"; pass=$((pass + 1)) ;;
    "DONE (PASS")    echo "NOT CAUGHT:              $name" ;;
    *)               echo "ERROR (did not build):   $name" ;;
  esac
}
C=core_isolation.sby; L=lcu_tx_timing.sby
mutate $C loom_core.v "another thread's halt flag gates execution" \
  "c_halt   <= h_start[ft] ? 1'b0 : halt_r[ft];" "c_halt   <= h_start[ft] ? 1'b0 : halt_r[ft + 2'd1];"
mutate $C loom_core.v "a thread's pc written in the next thread's slot" \
  "pc[t] <= npc;" "pc[t + 2'd1] <= npc;"
mutate $C loom_core.v "write-back tagged with the wrong thread" \
  "wb_idx <= {t, fa};" "wb_idx <= {t + 2'd1, fa};"
mutate $C loom_core.v "another thread's timer counts down too" \
  "timer[t] <= n_timer;" "timer[t] <= n_timer; timer[t + 2'd2] <= timer[t + 2'd2] - 16'd1;"
mutate $L loom_lcu.v "bit one cycle too long" \
  "if (n_off >= n_brd) begin" "if (n_off > n_brd) begin"
mutate $L loom_lcu.v "MSB/LSB order swapped" \
  "bidx = msb ? (n_n - 5'd1 - n_txi) : n_txi;" "bidx = msb ? n_txi : (n_n - 5'd1 - n_txi);"
mutate $L loom_lcu.v "last bit dropped" \
  "end else if (n_txi >= n_n && !due(stuffm, K, n_tx_run)) begin" \
  "end else if (n_txi + 5'd1 >= n_n && !due(stuffm, K, n_tx_run)) begin"
mutate $L loom_lcu.v "BRD clamp wrong (minimum 3)" \
  "if (d_sel[1]) n_brd = (d_cfg_d < 16'd2) ? 16'd2 : d_cfg_d;" "if (d_sel[1]) n_brd = (d_cfg_d < 16'd3) ? 16'd3 : d_cfg_d;"
mutate $L loom_lcu.v "differential pin not inverted" \
  "n_ov_clvl = (n_kind == EOPK && !sym) ? 1'b0 : ~(sym ^ inv);" "n_ov_clvl = (n_kind == EOPK && !sym) ? 1'b0 : (sym ^ inv);"
mutate $L loom_lcu.v "differential pin also driven without DIFF" \
  "if (sym_v && !clocked && n_mode[2] && ck < 5'd20) begin" "if (sym_v && !clocked && ck < 5'd20) begin"
mutate $L loom_lcu.v "end of packet drives J instead of SE0" \
  "n_ov_dlvl = (n_kind == EOPK && !sym) ? 1'b0 : sym ^ inv;" "n_ov_dlvl = sym ^ inv;"
mutate $L loom_lcu.v "end of packet only one bit of SE0" \
  "n_hold_v = 1'b1; n_hold_kind = EOPK; n_hold_w = 16'd4; n_hold_n = 5'd3;" "n_hold_v = 1'b1; n_hold_kind = EOPK; n_hold_w = 16'd2; n_hold_n = 5'd2;"
# the latch storage against its flip-flop model (the smallest instance, a 2-entry FIFO)
M=latch_mem_eq.sby
TASK=fifo2 mutate $M loom_latch_mem.v "latch written from the unregistered address" \
  "wire en = we_q && wa_q == k;" "wire en = we && wa == k;"
TASK=fifo2 mutate $M loom_latch_mem.v "latch loads the unregistered data" \
  "else if (g) v = wd_q;" "else if (g) v = wd;"
rm -rf mut
echo "$pass of $total planted bugs caught"
