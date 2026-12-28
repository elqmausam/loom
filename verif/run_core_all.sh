#!/bin/bash
# Full core regression: example scenarios with their devices, then random programs.
# usage: run_core_all.sh [RANDOM_SEEDS] [CYCLES]
cd "$(dirname "$0")"
N=${1:-100}; C=${2:-5000}
fail=0; total=0
run() { out=$(./run_core.sh "$@"); total=$((total+1)); echo "$out" | grep -q " 0 errors" || { fail=$((fail+1)); echo "$out"; }; }
for s in 1 2 3; do
  for sc in uart spi i2c usb crc capture; do run $sc $s 8000; done
  run bridge $s 30000
  run ws2812 $s 40000
  run onewire $s 300000
  run replay $s 30000
  for sc in dshot dmx512 lin modbus can ps2kbd; do run $sc $s 60000; done
  run quadrature $s 12000
done
# NEC and Wiegand keep their real timings (one frame is millions of cycles): one seed each
run nec 1 2400000
run wiegand 1 1900000
run capidle 1 140000
for s in $(seq 1 $N); do run random $s $C; done
echo "$total runs, $fail failing"
[ $fail = 0 ] && echo "ALL PASS"
