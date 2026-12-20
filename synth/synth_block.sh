#!/bin/bash
# usage: synth_block.sh file.v top [NT TW]   -> prints cell area in um^2
LIB=${LIB:?set LIB to the sg13g2 typical liberty}
F=$1; TOP=$2; NT=${3:-}; TW=${4:-}
CHP=""; [ -n "$NT" ] && CHP="-chparam NT $NT -chparam TW $TW"
yosys -q -l /tmp/ys_${TOP}_${NT}.log -p "
read_verilog -sv $F
hierarchy -top $TOP $CHP
synth -top $TOP -flatten
dfflibmap -liberty $LIB
abc -liberty $LIB -D 16667
opt_clean
stat -liberty $LIB
" >/dev/null 2>&1
grep "Chip area" /tmp/ys_${TOP}_${NT}.log | tail -1 | awk '{print $NF}'
