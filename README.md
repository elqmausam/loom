![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/oracles/badge.svg)

# LOOM: a barrel-threaded protocol processor

**LOOM is a tiny chip that speaks protocols in firmware.** Four hardware threads take turns in one
pipeline, so each thread's timing is exact and can never be disturbed by the others. Each thread
has a line-coding unit for the bit-level work that firmware is too slow for, and a capture and
replay engine records unknown signals so firmware can study, replay or answer them.

Nothing protocol-specific is built into the silicon. Bit order, clocking, line code, bit
stuffing, CRC polynomial and timing all come from the program, so LOOM can learn protocols after
it is made.

**What is new, and what isn't.** Chips like the Ubicom IP2022 and XMOS xCORE already did
protocols in software with bit-level hardware help. LOOM's line-coding unit has no protocol
modes: its features (NRZ/NRZI/Manchester, stuffing after K ones or K equal bits, any CRC,
differential pairs, open drain, end of packet) combine freely, which is how one unit carries
40 protocols. Its timing guarantees are formally proven, and so is the chip's post-route
netlist against the RTL. How it compares, and where dedicated controllers are smaller:
[prior art](docs/architecture.md#prior-art-and-what-is-new), [area](synth/area_report.md).

Entry for the [Jane Street Protocol Emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/),
built for Tiny Tapeout on IHP 130 nm (SG13CMOS5L), 8×4 tiles.

| | |
|---|---|
| Threads | 4, round-robin, one instruction each every 4 cycles, no stalls between threads |
| Clock | 48 MHz (20.8 ns), met after layout at the slowest corner; about 78 MHz at the typical corner (see below) |
| Per thread | 8 × 16-bit registers, timer, delay, link register, line-coding unit |
| Line coding | NRZ, NRZI, Manchester; clocked modes 0–3; differential pairs; open drain with clock stretching; USB/CAN bit stuffing; CRC/LFSR of any polynomial up to 32 bits |
| Memory | 512 × 32 program SRAM, 512 × 32 data/capture SRAM (IHP macros) |
| Threads talk via | 4 hardware channels, 8 event flags, the host FIFOs |
| Pins | 20 protocol pins (8 bidirectional), any thread can use any pin |
| Host | SPI target, driven by the Tiny Tapeout demo board's RP2350 |

## What it runs today

Every example below is a plain assembly program in [`sw/examples/`](sw/examples), checked on the
cycle-exact model against reference devices, and on the RTL cycle by cycle against the model.
40 protocols in all (4 of them drawn at random, see below), I²C and SPI from both sides, plus a
CRC engine and record-and-replay. Every protocol that sigrok has a decoder for is also checked
by that decoder, which this project did not write.

| Program | What it shows | Size |
|---|---|---|
| [`uart.s`](sw/examples/uart.s) | UART 8N1 transmitter and receiver on two threads, framing errors reported | 26 words |
| [`spi.s`](sw/examples/spi.s) | SPI controller, any mode, MSB first | 21 words |
| [`i2c.s`](sw/examples/i2c.s) | I²C controller, open drain, clock stretching, NACK and repeated start | 60 words |
| [`usb_phy.s`](sw/examples/usb_phy.s) | USB low-speed line coding: NRZI + bit stuffing, receiver that stays locked across bytes | 16 words |
| [`usb_tx.s`](sw/examples/usb_tx.s) | USB full speed (12 Mbit/s, at 36 or 48 MHz) and low speed packets on a real D+/D− pair: SYNC, PID, payload, CRC16 from a second thread's CRC unit, end of packet | 81 words |
| [`crc.s`](sw/examples/crc.s) | Any CRC up to 32 bits, polynomial and width chosen by the host | 25 words |
| [`bridge.s`](sw/examples/bridge.s) | **Four protocols at once:** UART in → SPI out and I²C out, plus an exact heartbeat | 59 words |
| [`replay.s`](sw/examples/replay.s) | **Record and replay:** record any signal on one pin, play it back on another as often as asked, exact to the clock cycle | 45 words |

### Protocols it was not designed for

Everything below was written **after the RTL was frozen and hardened**, using only the
existing instruction set. None of them needed a change to the chip. Each one is checked against
a device model or decoder written from the protocol's own specification or datasheet, which
sees nothing but the pins ([`sw/loom/decoders.py`](sw/loom/decoders.py),
[`sw/loom/devices.py`](sw/loom/devices.py)). The models check the bus as well as answering on
it: an SWD target flags a host that drives the line in a turnaround, a JTAG chain runs the full
IEEE 1149.1 TAP state machine, a DALI gear rejects edges off the bit grid.

**Buses and serial links**

| Program | Protocol | How LOOM does it | Size |
|---|---|---|---|
| [`can.s`](sw/examples/can.s) | CAN 2.0A transmit | the line-coding unit's bit stuffing (5 equal bits → complement) runs across words from SOF to CRC; CRC-15 in firmware; ACK slot sampled and reported | 66 words |
| [`lin.s`](sw/examples/lin.s) | LIN 2.x controller | 13-bit break, sync, protected ID parity, and the checksum in firmware: enhanced, or classic for the diagnostic frames 0x3C/0x3D | 65 words |
| [`sent.s`](sw/examples/sent.s) | SENT (SAE J2716) automotive sensor | each nibble is a time between falling edges, exact to the slot; J2716 CRC-4 worked out per frame; pause pulse hides the build time | 93 words |
| [`modbus.s`](sw/examples/modbus.s) | Modbus RTU over RS-485 | CRC-16/MODBUS in firmware, driver-enable pin wrapped around the frame, 3.5-character silence | 51 words |
| [`sdi12.s`](sw/examples/sdi12.s) | SDI-12 environmental sensors | break, marking, 7E1 inverted, parity made and checked in firmware; the sensor answers on the same wire | 75 words |
| [`dali.s`](sw/examples/dali.s) | DALI lighting (IEC 62386) | Manchester both ways on the line-coding unit, open drain; waits for a backward frame in the 7–22 Te window | 32 words |
| [`dmx512.s`](sw/examples/dmx512.s) | DMX512 stage lighting | 120 µs break, 16 µs mark-after-break, 250 kbit/s slots read from data memory | 37 words |
| [`midi.s`](sw/examples/midi.s) | MIDI 1.0 in and out | message lengths, running status both ways, real-time bytes inside messages, SysEx skipped | 104 words |
| [`sbus.s`](sw/examples/sbus.s) | SBUS (RC receivers) | inverted 8E2 at 100 kbaud, frames found by silence, 16 × 11-bit channels unpacked across byte boundaries | 70 words |
| [`ws2812.s`](sw/examples/ws2812.s) | WS2812 / NeoPixel LEDs | each bit is three equal thirds on the line-coding unit, `100` or `110`, so 0.4 / 0.8 µs pulses come out exact | 39 words |
| [`onewire.s`](sw/examples/onewire.s) | 1-Wire (DS18B20 etc.) | 480 µs reset, 6 / 60 µs write pulses, read sampled 14 µs into the slot, all from the thread timer | 53 words |

**Debug ports, and LOOM as the device**

![SWD read](docs/img/swd.png)

| Program | Protocol | How LOOM does it | Size |
|---|---|---|---|
| [`swd.s`](sw/examples/swd.s) | ARM Serial Wire Debug host | line reset and JTAG-to-SWD switch, request parity, turnarounds, ACK, 32-bit data with parity; reads a Cortex-M's DPIDR and AP IDR | 76 words |
| [`jtag.s`](sw/examples/jtag.s) | JTAG (IEEE 1149.1) host | walks the TAP states, finds every device in a chain and its IDCODE, shifts any IR and DR | 101 words |
| [`i2c_target.s`](sw/examples/i2c_target.s) | I²C target (peripheral) | 256 registers with a pointer; START, STOP and data told apart from one sample of both pins; clock stretching; 100 and 400 kHz | 87 words |
| [`spi_target.s`](sw/examples/spi_target.s) | SPI target (peripheral) | register file, read and write with auto-increment; CS, SCK and MOSI read in one instruction; up to 250 kHz | 42 words |
| [`ps2kbd.s`](sw/examples/ps2kbd.s) | PS/2 keyboard (device side) | the keyboard drives the clock: clocked open-drain mode, odd parity, and it waits while the host holds the clock low | 30 words |

**Motors, sensors and infrared**

![four servos](docs/img/servos.png)

| Program | Protocol | How LOOM does it | Size |
|---|---|---|---|
| [`servo.s`](sw/examples/servo.s) | 4 RC servos | the same code on all four threads, each finds its pin from its thread number; pulses exact to 60 ns | 24 words |
| [`dshot.s`](sw/examples/dshot.s) | DShot600 drone ESCs | bits as 7 eighths on the line-coding unit, so the 0.625 / 1.25 µs pulses are exact; 4-bit CRC | 34 words |
| [`quadrature.s`](sw/examples/quadrature.s) | Quadrature encoder input | Gray-code decoding, position up and down, and a count of steps that came too fast to follow | 28 words |
| [`dht22.s`](sw/examples/dht22.s) | DHT22 / AM2302 humidity sensor | times every pulse with the thread timer, checks the checksum, says what went wrong | 64 words |
| [`sr04.s`](sw/examples/sr04.s) | HC-SR04 ultrasonic ranger | counts the echo in millimetre steps, so the answer comes back in mm | 27 words |
| [`nec.s`](sw/examples/nec.s) | NEC infrared remote | the 38 kHz carrier is made in firmware, with frames and repeat codes | 55 words |
| [`rc5.s`](sw/examples/rc5.s) | Philips RC5 infrared | 36 kHz carrier and Manchester timing in firmware; toggle bit and extended commands | 40 words |
| [`sirc.s`](sw/examples/sirc.s) | Sony SIRC infrared | 40 kHz carrier, pulse-width coded bits | 33 words |
| [`wiegand.s`](sw/examples/wiegand.s) | Wiegand 26-bit (card readers) | two open-drain lines, 50 µs pulses every 2 ms, both parity bits | 55 words |

### Four protocols drawn at random

Writing firmware for protocols I picked myself shows less than it seems: I could pick ones that
suit the chip. So after all of the above, four protocols were **drawn at random** and then
written. The pool is every decoder in sigrok's library that is a wire protocol LOOM didn't
already have and that fits its speed and pins (27 of them); the seed is the run ID of the
passing v1.5 build, which existed before the draw ([sw/oracles/held_out.md](sw/oracles/held_out.md),
reproducible with `draw_held_out.py`). The draw:

| Program | Protocol | How LOOM does it | Size | sigrok |
|---|---|---|---|---|
| [`sdcard.s`](sw/examples/sdcard.s) | SD card, SD (native) mode | brings a card up: CMD0, CMD8, ACMD41 until ready, CID, RCA; CRC7 made for every command and checked on every answer that has one; R2's 136 bits | 117 words | `sdcard_sd` agrees |
| [`dsi.s`](sw/examples/dsi.s) | DSI lighting (Tridonic) | the uncoded start bit from the pin, the data bits as inverted Manchester from the line-coding unit | 31 words | `dsi` agrees |
| [`i2s.s`](sw/examples/i2s.s) | I²S stereo audio | samples back to back on the line-coding unit; the timer puts every WS change one bit before the MSB, exact to the cycle | 51 words | `i2s` agrees |
| [`avr_pdi.s`](sw/examples/avr_pdi.s) | AVR PDI (XMEGA programming) | 12-bit frames with even parity both ways on one wire, guard time, NVM key; reads the device ID | 68 words | `avr_pdi` agrees |

None needed a change to the chip. DSI took a second try: the first version used DALI's line
polarity, and the Tridonic specification says DSI's is the other way round.

The checkers are tested too: given a frame with a flipped parity bit, a wrong CRC, a bad LIN
checksum, a driver-enable pin released early, an RC5 frame that isn't Manchester, a SENT period
off the tick grid or an SWD host driving the turnaround, they report it (`sw/tests/`).

### Seven more, chosen for what a tester would plug in

Added in v1.7, each read back by sigrok's own decoder: [`tests/test_protocols5.py`](sw/tests/test_protocols5.py).

| Program | Protocol | How LOOM does it | Size | sigrok |
|---|---|---|---|---|
| [`nes.s`](sw/examples/nes.s) | NES / SNES gamepad | latch pulse, 8 clocks, buttons shifted in on the line-coding unit | 22 words | `nes_gamepad` agrees |
| [`tdm.s`](sw/examples/tdm.s) | TDM8 audio (8 × 16-bit slots) | one continuous bit stream from a table; the frame sync is on exactly one clock edge per frame, placed by the timer | 84 words | `tdm_audio` agrees |
| [`mdio.s`](sw/examples/mdio.s) | MDIO (Ethernet PHY management, clause 22) | preamble, header, turnaround handed to the PHY on a bidirectional pin; reads and writes | 29 words | `mdio` agrees |
| [`microwire.s`](sw/examples/microwire.s) | Microwire 93C46 EEPROM | READ, EWEN / WRITE / EWDS, then waits for the ready bit on DO with a timeout | 44 words | `eeprom93xx` agrees |
| [`cec.s`](sw/examples/cec.s) | HDMI-CEC | one open-drain wire, 2.4 ms bits, the follower's ACK read back in each bit's safe sample point | 60 words | `cec` agrees |
| [`rc6.s`](sw/examples/rc6.s) | Philips RC-6 infrared (mode 0) | 36 kHz carrier, leader, double-width toggle bit, Manchester at 444 µs | 55 words | `ir_rc6` agrees |
| [`usb_pd.s`](sw/examples/usb_pd.s) | USB Power Delivery (BMC on CC) | 4b5b from a table, BMC on the line-coding unit, CRC-32 from a second thread, SOP and EOP; sends Source_Capabilities and Request | 148 words | `usb_power_delivery` agrees, CRC and EOP checked |

Three of these needed the decoder's own limits written down rather than a change to LOOM:
sigrok's RC-6 decoder can't close a frame whose last bit is 1, its 93xx decoder assumes the host
samples on falling edges (LOOM gives one extra clock and the decoder notes it), and its CEC
decoder closes a message when the next one starts.

### 10BASE-T Ethernet, and the one chip change it needed

[`eth10_tx.s`](sw/examples/eth10_tx.s) sends real 10 Mbit/s Ethernet frames on two pins (TD+ and
TD−, through resistors to an Ethernet transformer or magjack): a link test pulse every 16 ms
while idle, then preamble, start delimiter, the frame in Manchester code, the CRC-32 FCS and the
end-of-frame pulse (TP_IDL). Two threads share the work. Thread 0 drives the wire. Thread 1 runs
the same bytes through its own line-coding unit's CRC at twice the speed, with no pins attached,
so the FCS is ready before thread 0 reaches the end of the frame. 101 words.

It is checked by a decoder written from IEEE 802.3 clause 14, which sees only the voltage
across the pair; the FCS by `zlib.crc32`; and the frames by **Wireshark** (`tshark`), which
finds the FCS, IPv4 and UDP checksums good ([sw/tests/test_eth10.py](sw/tests/test_eth10.py),
[sw/oracles/eth.py](sw/oracles/eth.py)). It works with a 20 MHz clock (2 cycles per bit) on every
chip, or 40 MHz (4 cycles per bit).

Unlike everything above, this one needed the chip changed, in two small ways:

- **Bits down to 2 cycles** (it was 4). A 10BASE-T half bit is 50 ns, one cycle at 20 MHz.
- **A differential output (`DIFF`)**: the line-coding unit can drive its spare clock pin with the
  complement of the data pin, for exactly the same cycles. Two threads can't do this between
  them, because each thread acts one cycle after the one before it.

Both are in the formal timing proof, which now covers every bit period from 2 cycles and the
second pin of the pair, and the planted-bug check gained two bugs for the new pin. Receive is
not done.

### USB full speed and low speed

The same pair drives USB. [`usb_tx.s`](sw/examples/usb_tx.s) sends SYNC, PID, payload and CRC16
on D+/D− with NRZI and bit stuffing done by the line-coding unit; a second thread runs the payload
through its own CRC unit first. USB also needs an end of packet, two bit times with both lines
low and then one of J, and getting that exact from software was not possible: the bit stuffing
makes the end of a packet data dependent. So the line-coding unit got one more small mode,
`EOP`, which appends it in hardware and is in the timing proof as well (every bit period:
exactly two bit times of SE0, one of J, then the pins are let go).

Full speed (12 Mbit/s) needs 3 cycles per bit at 36 MHz or 4 at 48 MHz; low speed works at any
clock. sigrok's `usb_signalling` and `usb_packet` decoders read every packet back with good
CRC5 and CRC16 and no errors, including 30 random DATA packets full of stuffed bits, and the
SE0 length is checked against the USB 2.0 limits (full speed 160–175 ns, low speed
1.25–1.5 µs) ([sw/tests/test_usb_tx.py](sw/tests/test_usb_tx.py)). Transmit only: receive with
end-of-packet detection is not done.

**Record and replay** goes one step further: LOOM doesn't need to know the protocol at all.
`replay.s` records whatever arrives on a pin (with cycle timestamps, into data memory), moves
it to another pin and plays it back. The tests replay a random waveform with pulses from 1 to
150,000 cycles long and get every interval back identical, and clone a UART stream three times
for a receiver that was never told about it.

CAN, LIN, Modbus, DMX512, DALI and SDI-12 need their usual transceiver or interface between
LOOM and the bus.

## Checked by decoders we didn't write

A decoder I wrote and a program I wrote can share the same misreading of a specification.
So every protocol that [sigrok](https://sigrok.org)'s decoder library covers is also run
through that decoder: the model's pin recordings become a VCD file and `sigrok-cli` decodes it
([sw/oracles/](sw/oracles)). For receivers, LOOM's own result is compared with what sigrok read
off the same wire. **34 of 34 agree**, and Wireshark checks the 10BASE-T frames, in CI too ([oracles workflow](.github/workflows/oracles.yaml)).

It was worth it. sigrok found two real bugs that my own tests had missed:

- **The I²C target answered late at 400 kHz.** My controller model sampled SDA in the middle of
  SCL's high time; sigrok samples at the rising edge, as the I²C specification says, and saw a
  NACK. The fix uses I²C's own mechanism: LOOM now holds SCL low after each byte while it decides,
  which the specification allows (clock stretching). The controller model is now as strict as
  sigrok, and fails the old firmware.

![I2C clock stretching](docs/img/i2c_stretch.png)

- **LIN diagnostic frames had the wrong checksum.** LIN 2.x uses the enhanced checksum except
  for frames 0x3C and 0x3D, which keep the classic one. My firmware, my decoder and my test all
  got this wrong together, which is exactly the risk a second decoder is for.

LOOM's exact timing also found two off-by-one bugs in sigrok itself: its PS/2 decoder waits for
a 12th clock in an 11-bit frame, and its DMX512 decoder skips a slot that follows the previous
one with no gap. Both are fixed in copies under new names, with the reason written next to each
change ([sw/oracles/decoders/](sw/oracles/decoders)).

## How it is verified

The short version: a cycle-exact Python model came first, the Verilog is compared with it on every
output in every cycle, and the chip is tested again on its real pins, before and after layout.

| Check | Result |
|---|---|
| Model tests against pin-level reference devices and spec decoders | 261 / 261 |
| Independent decoders (sigrok, and Wireshark for 10BASE-T), every protocol they cover | 42 / 42 agree |
| Protocols drawn at random, then written in firmware | 4 / 4 work, all 4 confirmed by sigrok |
| Line-coding unit vs model, constrained random | 1.5 M cycles, 0 mismatches |
| Whole core vs model (examples + 150 random programs) | 285 runs (≈21 M cycles), 0 errors, all 62 instructions covered |
| Second simulator: the RTL in Hardcaml (OCaml) vs the same model | 48 runs (1.18 M cycles), 0 errors |
| Netlist equivalence: the chip's post-route netlist vs the RTL, formally | 3,567 / 3,567 flip-flops and outputs proven |
| Formal proofs (SymbiYosys, unbounded) | thread isolation, exact bit timing, latch storage = flip-flop storage: all proven |
| Planted bugs caught | 8 / 8 in simulation, 14 / 14 by the proofs |
| Mutation testing of the RTL (250 random one-token changes) | 207 / 250 killed; every survivor classified ([verif/mutants.md](verif/mutants.md)) |
| cocotb through the chip's pins | 6 / 6 on RTL and on the gate-level netlist |
| Layout | 0 DRC violations, LVS match, Tiny Tapeout precheck pass |

Details, including how the layout was made to route: [docs/verification.md](docs/verification.md).

### About the clock number

48 MHz (a 20.8 ns clock) is the speed LOOM is **guaranteed** to meet: the slowest corner
(1.08 V, 125 °C), after layout, with +0.52 ns to spare and hold met at every corner. The same
run gives +8.0 ns of slack at the typical corner (1.2 V, 25 °C), so a typical chip should run at
about 78 MHz. I quote the slow-corner number because a protocol chip that is only right on a
good day is not much use.

How it got from 33.3 MHz (v1.6) to 48 MHz: instructions are fetched two cycles ahead, which takes
the program SRAM off the critical path (27.5 ns); then the layout settings. The build now
places cells for timing (`PL_TIMING_DRIVEN`), repairs slow edges again after global routing
(`RUN_POST_GRT_DESIGN_REPAIR`), and buffers any wire over 400 µm. Without those the same RTL
missed 20.8 ns by 2.3 ns. No signal edge is now slower than the cell library is characterised
for. 20 ns missed by 0.17 ns, so 20.8 ns is the build target.

48 MHz covers USB full speed at 48 MHz (4 cycles per bit, the standard USB clock) and
10BASE-T at 40 MHz on every chip. The example programs and tests use a 33.3 MHz reference clock
(`info.yaml`), where one bit time can be set in 30 ns steps from 60 ns up.

## Run it yourself

Python 3, `pytest`, Icarus Verilog and cocotb are all you need.

```
cd sw && python3 -m pytest -q                    # golden model, examples and sigrok checks: 261 passed (about 20 minutes)
python3 -m loom.asm examples/i2c.s -l            # assemble with a listing

cd verif && ./run_lcu_seeds.sh 1 30 50000        # line-coding unit vs model
./run_core_all.sh 150 5000                       # whole core vs model, ~50 minutes
cd hardcaml && ./run.sh                          # the same RTL in Hardcaml (needs OCaml, see its README)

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

After hardening I kept writing firmware for protocols I had not planned for (the tables
above) to check the claim in the first line of this page. None of them needed a change to the
chip. Then, so I couldn't pick protocols that suit it, I drew four at random from sigrok's
decoder library and wrote those too, and ran everything I could through sigrok's decoders.
That found two bugs my own tests had missed, and two in sigrok.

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
verif/    RTL-vs-model benches, coverage, regression scripts; hardcaml/: the RTL in Hardcaml (OCaml)
formal/   SymbiYosys proofs: thread isolation, exact bit timing; equiv/: netlist vs RTL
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
