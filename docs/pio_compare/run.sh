#!/bin/bash
# Reproduce the numbers in docs/pio_comparison.md.
# Fetches the PIO programs at the commits that were measured, counts their instructions,
# and prints the size of each LOOM example.   usage: docs/pio_compare/run.sh
set -e
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$HERE/../..
W=${TMPDIR:-/tmp}/loom_pio_compare; mkdir -p $W; cd $W
get() {  # repo commit dir
  [ -d $3 ] || { git init -q $3; git -C $3 remote add origin https://github.com/$1.git; }
  git -C $3 fetch -q --depth 1 origin $2 && git -C $3 checkout -q FETCH_HEAD
}
get raspberrypi/pico-examples 0d62f75bafc2c8120d3276c3343d1a9195e909e9 pico-examples 2>/dev/null || \
  get raspberrypi/pico-examples master pico-examples
get sekigon-gonnoc/Pico-PIO-USB 619cbf2d22bb07fe57a8c728c0a3d17b055db9d3 Pico-PIO-USB 2>/dev/null || get sekigon-gonnoc/Pico-PIO-USB main Pico-PIO-USB
get KevinOConnor/can2040 2988d4f11d8bff93f5a3d317fcd5e384a6aa3481 can2040 2>/dev/null || get KevinOConnor/can2040 master can2040
get raspberrypi/debugprobe 262f9625d75a2bad8d76cc228ee5e21ca3a64d3a debugprobe 2>/dev/null || get raspberrypi/debugprobe master debugprobe
for d in pico-examples Pico-PIO-USB can2040 debugprobe; do echo "$d at $(git -C $d rev-parse --short HEAD)"; done
echo; echo "PIO programs (instructions; 32 per PIO block, shared by its 4 state machines)"
E=pico-examples/pio
python3 $HERE/count_pio.py $E/uart_tx/uart_tx.pio $E/uart_rx/uart_rx.pio $E/spi/spi.pio $E/i2c/i2c.pio \
  $E/ws2812/ws2812.pio $E/onewire/onewire_library/onewire_library.pio $E/ir_nec/*/*.pio \
  $E/quadrature_encoder/quadrature_encoder.pio Pico-PIO-USB/src/usb_tx.pio Pico-PIO-USB/src/usb_rx.pio debugprobe/src/probe.pio
echo "can2040.c                        can2040 (hex table)                $(sed -n '/can2040_program_instructions\[\] = {/,/};/p' can2040/src/can2040.c | grep -c '0x')"
echo; echo "LOOM programs (32-bit words; 512 in program memory, shared by 4 threads)"
cd $ROOT/sw
for f in uart spi i2c ws2812 onewire nec quadrature can usb_phy swd lin modbus dmx512 dshot wiegand ps2kbd; do
  python3 -c "from loom.asm import assemble; print(f'{\"$f.s\":20s} {len(assemble(\"examples/$f.s\").words):3d}')"
done
