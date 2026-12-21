#!/bin/bash
# usage: run_core.sh SCENARIO SEED CYCLES   -> compares loom_core with the model
cd "$(dirname "$0")"
D=/tmp/loomcore_$1_$2
python3 gen_core_vectors.py $1 $2 $3 $D || exit 1
[ -f tb_core.vvp ] && [ tb_core.vvp -nt ../loom_core.v ] && [ tb_core.vvp -nt ../loom_lcu.v ] && [ tb_core.vvp -nt tb_core.v ] || \
  iverilog -g2012 -o tb_core.vvp tb_core.v ../loom_core.v ../loom_lcu.v ../loom_sram.v || exit 1
echo "$1 seed $2: $(vvp -n tb_core.vvp +dir=$D | grep -E 'CORE:|cycle|thread|^r' | head -12)"
