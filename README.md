![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg)

# LOOM: a barrel-threaded protocol processor

**LOOM is a tiny chip that speaks protocols in firmware.** Four hardware threads take turns in one
pipeline, so each thread's timing is exact and can never be disturbed by the others. Each thread
has a line-coding unit for the bit-level work that firmware is too slow for, and a capture and
replay engine records unknown signals so firmware can study, replay or answer them.

Nothing protocol-specific is built into the silicon. Bit order, clocking, line code, bit
stuffing, CRC polynomial and timing all come from the program, so LOOM can learn protocols after
it is made.

Entry for the [Jane Street Protocol Emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
built for Tiny Tapeout on IHP 130 nm (SG13CMOS5L), 8×4 tiles.

| | |
|---|---|
| Threads | 4, round-robin, one instruction each every 4 cycles, no stalls between threads |
| Clock | 33.3 MHz (timing met at every corner after layout) |
| Per thread | 8 × 16-bit registers, timer, delay, link register, line-coding unit |
| Line coding | NRZ, NRZI, Manchester; clocked modes 0–3; open drain with clock stretching; USB/CAN bit stuffing; CRC/LFSR of any polynomial up to 32 bits |
| Memory | 512 × 32 program SRAM, 512 × 32 data/capture SRAM (IHP macros) |
| Threads talk via | 4 hardware channels, 8 event flags, the host FIFOs |
| Pins | 20 protocol pins (8 bidirectional), any thread can use any pin |
| Host | SPI target, driven by the Tiny Tapeout demo board's RP2350 |

## What it runs today

Every example below is a plain assembly program in [`sw/examples/`](sw/examples), checked on the
cycle-exact model against reference devices, and on the RTL cycle by cycle against the model.

| Program | What it shows | Size |
|---|---|---|
| [`uart.s`](sw/examples/uart.s) | UART 8N1 transmitter and receiver on two threads, framing errors reported | 26 words |
| [`spi.s`](sw/examples/spi.s) | SPI controller, any mode, MSB first | 21 words |
| [`i2c.s`](sw/examples/i2c.s) | I²C controller, open drain, clock stretching, NACK and repeated start | 60 words |
| [`usb_phy.s`](sw/examples/usb_phy.s) | USB low-speed line coding: NRZI + bit stuffing, receiver that stays locked across bytes | 16 words |
| [`crc.s`](sw/examples/crc.s) | Any CRC up to 32 bits, polynomial and width chosen by the host | 25 words |
| [`bridge.s`](sw/examples/bridge.s) | **Four protocols at once:** UART in → SPI out and I²C out, plus an exact heartbeat | 59 words |
| [`ws2812.s`](sw/examples/ws2812.s) | WS2812 / NeoPixel LED strip, colours read from data memory | 39 words |
| [`onewire.s`](sw/examples/onewire.s) | 1-Wire controller: reset and presence, read a sensor's ROM code, write commands | 53 words |
| [`replay.s`](sw/examples/replay.s) | **Record and replay:** record any signal on one pin, play it back on another as often as asked, exact to the clock cycle | 45 words |

CAN-style bit stuffing and Manchester coding are also covered by the model tests
(`sw/tests/test_linecode.py`).

### Protocols it was not designed for

WS2812 and 1-Wire were written **after the RTL was frozen and hardened**, using only the
existing instruction set. Neither needed a change to the chip:

- **WS2812** encodes data in pulse *width* (0.4 µs high for a 0, 0.8 µs for a 1). The program
  sends each bit as three equal thirds on the line-coding unit, `100` or `110`, so the pulse
  widths come out exact to the clock cycle with no special hardware.
- **1-Wire** is a timed open-drain protocol: 480 µs resets, 6 µs and 60 µs write pulses, a
  sample 14 µs into each read slot. The program makes every pulse with the thread's timer and
  never touches the line-coding unit.

**Record and replay** goes one step further: LOOM doesn't need to know the protocol at all.
`replay.s` records whatever arrives on a pin (with cycle timestamps, into data memory), moves
it to another pin and plays it back. The tests replay a random waveform with pulses from 1 to
150,000 cycles long and get every interval back identical, and clone a UART stream three times
for a receiver that was never told about it.

WS2812 and 1-Wire are checked by reference devices that know only the datasheet timing in nanoseconds
(`sw/tests/test_ws2812.py`, `sw/tests/test_onewire.py`), with negative tests showing that the
checkers do reject out-of-spec timing, and on the RTL cycle by cycle against the model.

## How it is verified

The short version: a cycle-exact Python model came first, the Verilog is compared with it on every
output in every cycle, and the chip is tested again on its real pins, before and after layout.

| Check | Result |
|---|---|
| Model tests against pin-level reference devices | 108 / 108 |
| Line-coding unit vs model, constrained random | 1.5 M cycles, 0 mismatches |
| Whole core vs model (examples + 150 random programs) | 181 runs (≈2.2 M cycles), 0 errors, all 62 instructions covered |
| Formal proofs (SymbiYosys, unbounded) | thread isolation and exact bit timing: both proven |
| Planted bugs caught | 8 / 8 in simulation, 8 / 8 by the proofs |
| cocotb through the chip's pins | 6 / 6 on RTL and on the gate-level netlist |
| Layout | 0 DRC violations, LVS match, Tiny Tapeout precheck pass |

Details, including how the layout was made to route: [docs/verification.md](docs/verification.md).

## Run it yourself

Python 3, `pytest`, Icarus Verilog and cocotb are all you need.

```
cd sw && python3 -m pytest -q                    # golden model and examples: 108 passed
python3 -m loom.asm examples/i2c.s -l            # assemble with a listing

cd verif && ./run_lcu_seeds.sh 1 30 50000        # line-coding unit vs model
./run_core_all.sh 150 5000                       # whole core vs model, ~2.5 minutes

cd test && make                                  # cocotb through the chip's pins

cd formal && sby -f core_isolation.sby           # proofs (Yosys, SymbiYosys, z3)
sby -f lcu_tx_timing.sby && ./mutate.sh
```

## On the demo board

[`host/loom_board.py`](host/loom_board.py) runs on the demo board's RP2350 (MicroPython):
it loads an assembled program over LOOM's SPI port, starts threads and exchanges data, with
ready-made demos for UART, WS2812, 1-Wire and record-and-replay. See [host/README.md](host/README.md).

## Documents

- [docs/architecture.md](docs/architecture.md): why LOOM is built this way, and how it compares
  with the RP2040 PIO and the TI PRU
- [docs/isa.md](docs/isa.md): the full instruction set (v1.1)
- [docs/verification.md](docs/verification.md): verification and hardening
- [docs/info.md](docs/info.md): pinout and host commands (the Tiny Tapeout datasheet page)
- [synth/area_report.md](synth/area_report.md): area, timing and the hardening history
- [sw/README.md](sw/README.md): model, assembler and examples

## Repository map

```
src/      Verilog: tt_um_loom (top), loom_host (SPI), loom_core, loom_lcu, loom_sram
sw/       golden model, assembler, reference devices, examples, tests
host/     MicroPython driver for the demo board
verif/    RTL-vs-model benches, coverage, regression scripts
formal/   SymbiYosys proofs: thread isolation, exact bit timing
test/     cocotb tests through the Tiny Tapeout pins (RTL and gate level)
docs/     architecture, ISA, verification, datasheet
synth/    area and timing reports
```

## Pins

| Pins | Use |
|---|---|
| `ui_in[0..2]`, `uo_out[0]` | host SPI: CS, SCK, MOSI, MISO |
| `uio[7:0]` | protocol pins p0–p7, bidirectional (open drain capable) |
| `ui_in[7:3]` | protocol pins p8–p12, inputs |
| `uo_out[7:1]` | protocol pins p13–p19, outputs |

Use pull-ups on `uio` pins used for I²C or as idle-high outputs (SPI CS, UART TX).

## Author

Saniya Kureshi, M.S. in Artificial Intelligence, Boston University.
Built on the [Tiny Tapeout IHP template](https://github.com/TinyTapeout/ttihp-verilog-template).
Licensed under Apache 2.0.
