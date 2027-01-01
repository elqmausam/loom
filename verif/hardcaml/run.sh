#!/bin/bash
# Runs LOOM's RTL in Hardcaml (see loom_tb.ml) on the same scenarios as the iverilog lockstep
# bench, against the Python golden model.
# usage: ./run.sh [RANDOM_PROGRAMS] [CYCLES]        (needs yosys on PATH and the opam switch)
set -e
cd "$(dirname "$0")"
N=${1:-20}; C=${2:-5000}
dune build ./loom_tb.exe
V=$(mktemp -d /tmp/loom_hardcaml.XXXX)
dirs=()
gen() { python3 ../gen_core_vectors.py $1 $2 $3 $V/$1_$2 >/dev/null; dirs+=($V/$1_$2); }
for sc in uart spi i2c usb crc capture; do gen $sc 1 8000; done
gen bridge 1 30000; gen replay 1 30000; gen ws2812 1 40000
for sc in can lin modbus dshot dmx512 ps2kbd; do gen $sc 1 60000; done
gen swd 1 25000; gen jtag 1 40000; gen i2c_target 1 40000; gen spi_target 1 40000
gen i2s 1 20000; gen sdcard 1 60000
gen eth10 1 20000; gen usbtx 1 40000
gen nes 1 60000; gen tdm 1 12000; gen mdio 1 30000; gen microwire 1 120000; gen usbpd 1 60000
for s in $(seq 1 $N); do gen random $s $C; done
./_build/default/loom_tb.exe ../../src "${dirs[@]}"
rm -rf $V
