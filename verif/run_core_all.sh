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
  run swd $s 25000; run jtag $s 40000; run i2c_target $s 40000; run spi_target $s 40000
  run sbus $s 120000; run midi $s 30000; run dali $s 40000; run sent $s 60000
  run dht22 $s 260000; run sr04 $s 100000; run servo $s 120000
  run dsi $s 40000; run i2s $s 20000; run sdcard $s 60000; run avr_pdi $s 60000
  run eth10 $s 20000; run usbtx $s 40000
  run nes $s 60000; run tdm $s 12000; run mdio $s 30000; run microwire $s 120000; run usbpd $s 60000
  run usbdrift $s 20000; run events $s 4000; run replay1 $s 20000
done
# NEC and Wiegand keep their real timings (one frame is millions of cycles): one seed each
run nec 1 2400000
run wiegand 1 1900000
# RC5, SIRC and SDI-12 keep their real timings too: one whole frame or command each
run rc5 1 900000
run sirc 1 700000
run sdi12 1 2500000
run capidle 1 140000
run eth10idle 1 700000
run cec 1 3200000
run rc6 1 1200000
for s in $(seq 1 $N); do run random $s $C; done
echo "$total runs, $fail failing"
[ $fail = 0 ] && echo "ALL PASS"
