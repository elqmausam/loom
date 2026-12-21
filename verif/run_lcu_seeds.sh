#!/bin/bash
# usage: run_lcu_seeds.sh FIRST LAST CYCLES  -> compares RTL vs model for each seed
cd "$(dirname "$0")"
iverilog -g2012 -o tb_lcu.vvp tb_lcu.v ../src/loom_lcu.v || exit 1
fail=0
for s in $(seq $1 $2); do
  python3 gen_lcu_vectors.py $s $3 > lcu_vectors.txt
  res=$(vvp -n tb_lcu.vvp | grep -E "cycles compared")
  echo "seed $s: $res"
  echo "$res" | grep -q " 0 mismatching" || fail=1
done
[ $fail = 0 ] && echo "ALL SEEDS PASS" || echo "SOME SEEDS FAIL"
