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
| Clock | 33.3 MHz, met after layout at the slowest corner; about 56 MHz at the typical corner (see below) |
| Per thread | 8 × 16-bit registers, timer, delay, link register, line-coding unit |
| Line coding | NRZ, NRZI, Manchester; clocked modes 0–3; open drain with clock stretching; USB/CAN bit stuffing; CRC/LFSR of any polynomial up to 32 bits |
| Memory | 512 × 32 program SRAM, 512 × 32 data/capture SRAM (IHP macros) |
| Threads talk via | 4 hardware channels, 8 event flags, the host FIFOs |
| Pins | 20 protocol pins (8 bidirectional), any thread can use any pin |
| Host | SPI target, driven by the Tiny Tapeout demo board's RP2350 |

## What it runs today

Every example below is a plain assembly program in [`sw/examples/`](sw/examples), checked on the
cycle-exact model against reference devices, and on the RTL cycle by cycle against the model.
Sixteen protocols in all, plus a CRC engine and record-and-replay.

| Program | What it shows | Size |
|---|---|---|
| [`uart.s`](sw/examples/uart.s) | UART 8N1 transmitter and receiver on two threads, framing errors reported | 26 words |
| [`spi.s`](sw/examples/spi.s) | SPI controller, any mode, MSB first | 21 words |
| [`i2c.s`](sw/examples/i2c.s) | I²C controller, open drain, clock stretching, NACK and repeated start | 60 words |
| [`usb_phy.s`](sw/examples/usb_phy.s) | USB low-speed line coding: NRZI + bit stuffing, receiver that stays locked across bytes | 16 words |
| [`crc.s`](sw/examples/crc.s) | Any CRC up to 32 bits, polynomial and width chosen by the host | 25 words |
| [`bridge.s`](sw/examples/bridge.s) | **Four protocols at once:** UART in → SPI out and I²C out, plus an exact heartbeat | 59 words |
| [`replay.s`](sw/examples/replay.s) | **Record and replay:** record any signal on one pin, play it back on another as often as asked, exact to the clock cycle | 45 words |

### Protocols it was not designed for

Everything in this table was written **after the RTL was frozen and hardened**, using only the
existing instruction set. None of them needed a change to the chip. Each one is checked by a
decoder written from the protocol's own specification, in nanoseconds, that sees nothing but the
pins ([`sw/loom/decoders.py`](sw/loom/decoders.py), [`sw/loom/devices.py`](sw/loom/devices.py)).

| Program | Protocol | How LOOM does it | Size |
|---|---|---|---|
| [`ws2812.s`](sw/examples/ws2812.s) | WS2812 / NeoPixel LEDs | each bit is three equal thirds on the line-coding unit, `100` or `110`, so 0.4 / 0.8 µs pulses come out exact | 39 words |
| [`onewire.s`](sw/examples/onewire.s) | 1-Wire (DS18B20 etc.) | 480 µs reset, 6 / 60 µs write pulses, read sampled 14 µs into the slot, all from the thread timer | 53 words |
| [`can.s`](sw/examples/can.s) | CAN 2.0A transmit | the line-coding unit's bit stuffing (5 equal bits → complement) runs across words from SOF to CRC; CRC-15 in firmware; ACK slot sampled and reported | 66 words |
| [`lin.s`](sw/examples/lin.s) | LIN 2.x controller | 13-bit break, sync, protected ID parity and enhanced checksum in firmware | 62 words |
| [`modbus.s`](sw/examples/modbus.s) | Modbus RTU over RS-485 | CRC-16/MODBUS in firmware, driver-enable pin wrapped around the frame, 3.5-character silence | 51 words |
| [`dmx512.s`](sw/examples/dmx512.s) | DMX512 stage lighting | 120 µs break, 16 µs mark-after-break, 250 kbit/s slots read from data memory | 37 words |
| [`dshot.s`](sw/examples/dshot.s) | DShot600 drone ESCs | bits as 7 eighths on the line-coding unit, so the 0.625 / 1.25 µs pulses are exact; 4-bit CRC | 34 words |
| [`nec.s`](sw/examples/nec.s) | NEC infrared remote | the 38 kHz carrier is made in firmware, with frames and repeat codes | 55 words |
| [`wiegand.s`](sw/examples/wiegand.s) | Wiegand 26-bit (card readers) | two open-drain lines, 50 µs pulses every 2 ms, both parity bits | 55 words |
| [`ps2kbd.s`](sw/examples/ps2kbd.s) | PS/2 keyboard (device side) | the keyboard drives the clock: clocked open-drain mode, odd parity, and it waits while the host holds the clock low | 30 words |
| [`quadrature.s`](sw/examples/quadrature.s) | Quadrature encoder input | Gray-code decoding, position up and down, and a count of steps that came too fast to follow | 28 words |

The decoders are tested too: given a frame with a flipped parity bit, a wrong CRC, a bad LIN
checksum, a too-short DMX break or a driver-enable pin released early, they report the error
(`test_checkers_reject_bad_frames` and friends in `sw/tests/`).

**Record and replay** goes one step further: LOOM doesn't need to know the protocol at all.
`replay.s` records whatever arrives on a pin (with cycle timestamps, into data memory), moves
it to another pin and plays it back. The tests replay a random waveform with pulses from 1 to
150,000 cycles long and get every interval back identical, and clone a UART stream three times
for a receiver that was never told about it.

LIN, Modbus, DMX512 and CAN need their usual transceiver chip between LOOM and the bus.

## How it is verified

The short version: a cycle-exact Python model came first, the Verilog is compared with it on every
output in every cycle, and the chip is tested again on its real pins, before and after layout.

| Check | Result |
|---|---|
| Model tests against pin-level reference devices and spec decoders | 125 / 125 |
| Line-coding unit vs model, constrained random | 1.5 M cycles, 0 mismatches |
| Whole core vs model (examples + 150 random programs) | 204 runs (≈7.6 M cycles), 0 errors, all 62 instructions covered |
| Formal proofs (SymbiYosys, unbounded) | thread isolation and exact bit timing: both proven |
| Planted bugs caught | 8 / 8 in simulation, 8 / 8 by the proofs |
| cocotb through the chip's pins | 6 / 6 on RTL and on the gate-level netlist |
| Layout | 0 DRC violations, LVS match, Tiny Tapeout precheck pass |

Details, including how the layout was made to route: [docs/verification.md](docs/verification.md).

### About the clock number

33.3 MHz is the speed LOOM is **guaranteed** to meet: the slowest corner (1.08 V, 125 °C), after
layout, with +1.6 ns to spare. The same timing run gives +12.3 ns of slack at the typical corner
(1.2 V, 25 °C), so a typical chip should run at about 56 MHz. I quote the slow-corner number
because a protocol chip that is only right on a good day is not much use. The limit is the
program SRAM macro (6.8 ns from clock to data at the slow corner), not the logic.

At 33.3 MHz one bit time can be set in 30 ns steps from 120 ns up, which is enough for every
protocol above, including USB low speed (1.5 Mbit/s), DShot600 and CAN at 1 Mbit/s.

## Run it yourself

Python 3, `pytest`, Icarus Verilog and cocotb are all you need.

```
cd sw && python3 -m pytest -q                    # golden model and examples: 125 passed
python3 -m loom.asm examples/i2c.s -l            # assemble with a listing

cd verif && ./run_lcu_seeds.sh 1 30 50000        # line-coding unit vs model
./run_core_all.sh 150 5000                       # whole core vs model, ~12 minutes

cd test && make                                  # cocotb through the chip's pins

cd formal && sby -f core_isolation.sby           # proofs (Yosys, SymbiYosys, z3)
sby -f lcu_tx_timing.sby && ./mutate.sh
```

## On the demo board

[`host/loom_board.py`](host/loom_board.py) runs on the demo board's RP2350 (MicroPython):
it loads an assembled program over LOOM's SPI port, starts threads and exchanges data, with
ready-made demos for UART, WS2812, 1-Wire and record-and-replay. See [host/README.md](host/README.md).

## How it came about

I wanted to know if one small chip could speak protocols that nobody had told it about when it
was made. Microcontrollers do it with bit-banging, but then an interrupt or a second protocol
ruins the timing. The RP2040's PIO fixes the timing, but its four state machines share 32
instructions and can't add, so a CRC or a checksum goes back to the CPU. I counted this on real
programs: CAN and USB each fill a whole PIO block and still leave bit stuffing and the CRC to
the ARM core ([docs/pio_comparison.md](docs/pio_comparison.md)). LOOM's answer is the barrel:
four threads that each get exactly one instruction every four cycles, so the timing of one
thread can't be touched by the others, and a small line-coding unit per thread for the
bit-level work that firmware is too slow for.

I froze the instruction set against a Python model before writing any Verilog, and every
program was debugged on the model first. The RTL is then compared with the model on every pin in
every cycle. The hard part turned out to be the layout, not the logic: the default synthesis
added more than 8,000 buffers, global routing pushed wires over the SRAM macros and shorted
them, and the slow corner missed 40 MHz because of the SRAM's access time. Each fix is written
down in [docs/verification.md](docs/verification.md#getting-it-to-route).

After hardening I kept writing firmware for protocols I had not planned for (the second table
above) to check the claim in the first line of this page. None of them needed a change to the
chip.

## Documents

- [docs/architecture.md](docs/architecture.md): why LOOM is built this way, and how it compares
  with the RP2040 PIO and the TI PRU
- [docs/pio_comparison.md](docs/pio_comparison.md): LOOM against real RP2040 PIO programs
  (official examples, can2040, Pico-PIO-USB), protocol by protocol, including where PIO wins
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
