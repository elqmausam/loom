# Verifying LOOM

This page explains how LOOM was checked, from the instruction set down to the layout, and what
each check would have caught. Every number here can be reproduced with the commands shown.

## Summary

| Level | Check | Result |
|---|---|---|
| Specification | Cycle-exact Python golden model, 261 tests against reference devices and specification decoders that only watch pins (42 of them through sigrok or Wireshark) | 261 / 261 pass |
| Independent decoders | sigrok's protocol decoders (libsigrokdecode, written by other people) on the model's pin recordings, every protocol they cover; for receivers, LOOM's result vs what sigrok reads off the same wire; Wireshark (tshark) for 10BASE-T frames | 42 / 42 agree; found 2 LOOM bugs (fixed) and 2 sigrok bugs |
| Flexibility | 4 protocols drawn at random from sigrok's library after the freeze, then written in firmware | 4 / 4 work, confirmed by sigrok |
| Line-coding unit | RTL against the model, every output compared every cycle, constrained-random | 30 seeds × 50,000 cycles = 1.5 M cycles, 0 mismatches |
| Whole core | RTL against the model, every pin output and every executed instruction compared every cycle | 285 runs (≈21 M cycles), 0 errors |
| Second simulator | The same RTL read into Hardcaml (OCaml) with `hardcaml_of_verilog` and run in Cyclesim, against the same model vectors | 48 runs (28 example scenarios, 20 random programs, 1.18 M cycles), 0 errors |
| Coverage | Every one of the 62 instructions completes; stalls exercised on every blocking instruction | 0 instructions never executed |
| Formal proofs | Thread isolation (core) and exact transmit bit timing (LCU), SymbiYosys k-induction, unbounded | both proven; 12 / 12 planted bugs break a proof |
| Test strength | Planted bugs (mutation tests) | 8 / 8 caught (LCU 3, core 5) |
| Test strength | Automatic RTL mutation: operators, constants, conditions, against the lockstep runs | 207 / 250 killed (82.8 %); the 43 survivors classified, none hides a bug in a path that is used |
| Chip top level | cocotb drives the real Tiny Tapeout pins through the SPI host port | 6 / 6 pass on RTL |
| Gate level | The same cocotb tests on the hardened netlist (Tiny Tapeout `gl_test`) | pass |
| Lint | Verilator `-Wall` | clean |
| Layout | Detailed routing DRC, LVS, Tiny Tapeout precheck | 0 violations; LVS match (27,500 devices, 27,336 nets); precheck pass |
| Timing | Static timing after layout, 3 corners, 27.5 ns (36.4 MHz) | setup slack +3.8 ns (slow), +12.7 ns (typical), +17.8 ns (fast); hold met at all corners |

## 1. The golden model comes first

`sw/loom/model.py` is a cycle-exact model of the whole chip: the four-thread barrel, the
instruction set, the line-coding units, the channels, events, capture and replay. The
instruction set was frozen against this model before any Verilog was written, and every example
program was written and debugged on it.

The model is only useful if it is right, so its tests (`sw/tests/`) never trust it about itself.
The reference devices in `sw/loom/devices.py` (UART monitor and driver, SPI target, I²C target
with clock stretching, a logic recorder) see nothing but pin levels, cycle by cycle, like a real
peripheral or a logic analyser. A wrong line-coding unit cannot pass by agreeing with itself.

What the 261 tests cover:

- **Instruction set** (`test_isa.py`): every instruction's result, flags and timing, including
  the barrel rule that a thread runs exactly once every 4 cycles.
- **Line coding** (`test_linecode.py`, `test_isa.py`): NRZI with USB bit stuffing against a
  reference encoder, a USB receiver locked to a transmitter with a clock error, Manchester and
  CAN-style stuffing loopbacks; CRC-5 (USB), CRC-8, CRC-16 (XMODEM, CCITT-FALSE) and CRC-32
  against published check values; receive timeout; cancel by a MODE write; bit periods of 2
  and 3 cycles (NRZ, and Manchester with a one-cycle half bit); `DIFF` pairs in NRZ, Manchester,
  inverted and NRZI-with-stuffing modes, complementary on every cycle and released together.
- **10BASE-T** (`test_eth10.py`): see section 7b.
- **Protocols** (`test_uart.py`, `test_spi.py`, `test_i2c.py`): the example programs against the
  reference devices: UART at every byte value, exact bit timing, tolerance to baud error and
  framing errors; SPI in all four modes; I²C writes and reads with and without clock stretching,
  address NACK, and SDA changing only while SCL is low.
- **Protocols added after the RTL was frozen** (`test_ws2812.py`, `test_onewire.py`): a WS2812B
  strip decoder and a 1-Wire target, both written from the datasheet timing in nanoseconds
  (30 ns per cycle). They check every pulse width, low time and slot length; the 1-Wire target
  is tried with 0 bits held for 15, 30 and 60 µs (15 µs is the datasheet minimum) and must
  return a ROM code whose Dallas CRC-8 checks (`crc8_dallas` reproduces Maxim application
  note 27's example, 0xA2). Two negative tests show the checkers are not just accepting
  whatever LOOM sends: 0.24 µs WS2812 pulses are flagged, and a 1-Wire target that holds its
  0 bits for only 10 µs is read wrongly.
- **Seven more in v1.7** (`test_protocols5.py`, runners in `oracles/proto5.py`): NES gamepad
  against a 4021 shift-register model, TDM8 audio (frame sync on exactly one rising clock edge
  per frame), MDIO against a clause-22 PHY model (and an absent PHY, read as all ones), a 93C46
  Microwire EEPROM model with write-busy time, HDMI-CEC against a follower that ACKs its own
  address, RC-6 mode 0, and USB Power Delivery; all seven are also read back by sigrok
  (`nes_gamepad`, `tdm_audio`, `mdio`, `eeprom93xx`, `cec`, `ir_rc6`, `usb_power_delivery`,
  which checks PD's CRC-32 and EOP). Five run on the RTL in lockstep with several seeds, CEC and
  RC-6 once each because a frame is millions of cycles.
- **Eleven more protocols, firmware only** (`test_protocols2.py`): CAN 2.0A, LIN, Modbus RTU,
  DMX512, DShot600, NEC infrared, Wiegand, PS/2 keyboard and a quadrature encoder (with WS2812
  and 1-Wire above). Each is checked by a decoder in `sw/loom/decoders.py` written from the
  protocol's specification, in microseconds, at 30 ns per cycle: the CAN receiver
  (`CanNode`) removes stuff bits, checks the CRC-15, the fixed-form bits and the end of frame,
  and drives the ACK slot; the LIN decoder needs a break of at least 13 bit times and checks the
  protected ID and the enhanced checksum; the Modbus decoder checks CRC-16/MODBUS, the
  3.5-character silence and that driver-enable covers the whole frame; DMX512 checks break and
  mark-after-break lengths; DShot600 the pulse widths and the 4-bit CRC; NEC the 9 ms / 4.5 ms
  leader, the 38 kHz carrier and the inverted bytes; Wiegand both parity bits; PS/2 the clock
  period, odd parity and stop bit, and that the keyboard waits while the host holds the clock
  low. The decoders' own CRCs and checksums reproduce published check values
  (CRC-16/MODBUS 0x4B37, the Modbus specification's read-holding-registers frame, LIN 2.x PIDs),
  and `test_checkers_reject_bad_frames` gives them broken frames (a flipped parity bit, a wrong
  CRC, a bad checksum, driver-enable released early) to show they report them. The quadrature
  test also runs the encoder faster than the program can poll and checks that it counts the
  missed steps instead of miscounting silently.
- **Debug ports and target modes** (`test_protocols3.py`): SWD against an ADIv5 SW-DP model
  (`SwdTarget`: line reset, JTAG-to-SWD, request parity, turnaround and read-back checks, posted
  AP reads, WAIT, lockout after a protocol error until a line reset); JTAG against a chain of
  TAPs running the IEEE 1149.1 state machine (random chains of 1-5 devices, with and without
  IDCODE, IR and DR shifts checked against Update-IR/DR, an empty chain and a stuck TDO);
  LOOM as an I²C target driven by an `I2CController` from the I²C specification (100 and
  400 kHz, repeated START, another device's address; the controller honours clock stretching) and as an SPI
  target driven by an `SpiController` (100 and 250 kHz). SBUS frames with injected parity and
  stop-bit errors; MIDI in, compared with a reference MIDI 1.0 parser on random streams with
  running status, real-time bytes inside messages and SysEx; MIDI out checked for running status.
- **Lighting, automotive, IR and sensors** (`test_protocols4.py`): DALI against a control-gear
  model that decodes forward frames with edge-timing checks and answers queries; SENT against a
  J2716 decoder (tick from the sync pulse, whole-tick periods, CRC-4) at two tick lengths; RC5
  and Sony SIRC against IR decoders that find the carrier bursts and check the carrier period;
  SDI-12 against a sensor model (break, marking, parity, answers on the same wire); DHT22 and
  HC-SR04 against datasheet models, including a bad checksum, a reading cut short, no sensor and
  no echo; four servos at once, each pulse within 0.04 µs and each period 20 ms.
- **Record and replay** (`test_replay.py`): `replay.s` records a random waveform (pulses from 1
  to 150,000 cycles, so the recording includes overflow entries) and plays it back on another
  pin with every interval between edges identical; a UART stream is cloned three times and
  decoded by a UART receiver from every copy.
- **System** (`test_system.py`): four protocols at once (the `bridge.s` example); a thread's
  timing does not change when the other three threads are busy; capture, edit and replay of a
  recorded signal; the exact replay timing rule.

```
cd sw && python3 -m pytest -q        # 261 passed, about 20 minutes (some need sigrok-cli, tshark and scapy, and skip without them)
```

Writing the model first also found design problems early, while they were cheap to fix:
back-to-back UART frames needed a receiver that re-arms itself (RXCONT) and starts on the edge
(ESTART); USB needed a bit clock that runs across words (SEAMLESS) and re-aligns on edges
(RESYNC); a stuck line-coding unit needed a receive timeout and a cancel; one stuffing mode code
had no defined meaning and is now "off"; replay timing was changed to suit a real SRAM.

## 2. RTL against the model, cycle by cycle

The Verilog in `src/` is checked against the model by replaying recorded vectors: the model
writes down every input and every output for every cycle, a Verilog testbench feeds the same
inputs to the RTL and compares every output, every cycle. Any difference, even one cycle early or
late, is a failure. The benches are in `verif/` (Icarus Verilog).

### Line-coding unit

`verif/gen_lcu_vectors.py` drives the model's line-coding unit with constrained-random
configurations, transfers, cancels and pin activity, at the chip's real rate of one thread action
every 4 cycles. `verif/tb_lcu.v` compares all outputs every cycle: pin drive, busy flags, the
received word, the receive buffer, the CRC and the error flags.

```
cd verif && ./run_lcu_seeds.sh 1 30 50000     # ALL SEEDS PASS, about a minute
python3 coverage.py 7 40000 /tmp/v.txt        # which LCU paths one seed exercises
```

The random generator had to be tuned to reach the hard corners. It caps very long bit periods so
that transfers finish, keeps edge-start receives on real pins, keeps the clock pin separate from
the data pin, and forces the clock idle level only when the pins differ.

### Whole core

`verif/gen_core_vectors.py` runs the whole model (everything except the SPI host port) and
records, every cycle, the input pins, the host traffic, the output pins and which instruction
each thread executed. `verif/tb_core.v` replays this into `loom_core` and compares, every cycle,
the pin outputs and the executed instruction (thread, program counter, completed or stalled). At
the end it also compares every word the threads sent to the host and all 32 registers.

Scenarios:

- the six example programs with their reference devices (`uart`, `spi`, `i2c`, `usb`, `crc`,
  `capture`), 3 seeds each, 8,000 cycles;
- `bridge`: four protocols at once, 3 seeds, 30,000 cycles;
- `ws2812`: 2–5 LEDs with random colours preloaded in data memory, two frames, 3 seeds,
  40,000 cycles;
- `onewire`: reset, READ ROM and eight read slots, then SKIP ROM and CONVERT T, 3 seeds,
  300,000 cycles;
- `replay`: record a UART stream, stop, move it to another pin and replay it twice, 3 seeds,
  30,000 cycles;
- the protocols added in firmware: `can` (with a CAN receiver that acknowledges some frames and
  not others), `lin`, `modbus`, `dmx512`, `dshot`, `ps2kbd` (with the host inhibiting the
  keyboard for a random time first) and `quadrature`, 3 seeds each, 60,000 cycles (12,000 for
  `quadrature`), with bit rates from the host lowered so whole frames fit; `nec` and `wiegand`
  at their real timings, one whole frame each (2.4 M and 1.9 M cycles);
- the third batch: `swd`, `jtag` (random chains), `i2c_target` (400 kHz), `spi_target`
  (250 kHz), `sbus`, `midi` (both threads), `dali`, `sent`, `dht22`, `sr04` and `servo` (all
  four threads), 3 seeds each, with the bit rates and time units that come from the host scaled
  down where a frame would not fit; `rc5`, `sirc` and `sdi12` at their real timings, one whole
  frame or command each (0.9 M, 0.7 M and 2.5 M cycles);
- the held-out draw: `dsi`, `i2s`, `sdcard` (with the SD card model) and `avr_pdi` (with the
  XMEGA PDI model), 3 seeds each;
- three directed scenarios written because of mutation testing (section 3b): `usbdrift` (the
  USB receiver 8 % slower than its sender), `events` (EVWAIT/EVSET/EVCLR between threads, both
  levels), `replay1` (record and replay of edges 1-3 cycles apart), 3 seeds each;
- `capidle`: a 140,000-cycle capture that must write overflow entries;
- `random`: constrained-random programs on all four threads with random pin activity and random
  host traffic, 150 seeds, 5,000 cycles each;
- the seven protocols added in v1.7: `nes`, `tdm`, `mdio`, `microwire`, `usbpd` with 3 seeds
  each, and `cec` (3.2 M cycles) and `rc6` (1.2 M cycles) once, at their real timings.

```
cd verif && ./run_core_all.sh 150 5000        # 285 runs, 0 failing, about 50 minutes
```

### A second simulator, in another language: Hardcaml

`verif/hardcaml/` runs the same RTL in [Hardcaml](https://github.com/janestreet/hardcaml),
Jane Street's hardware library for OCaml. `hardcaml_of_verilog` reads the Verilog through
yosys into a Hardcaml circuit, and Hardcaml's cycle simulator (Cyclesim) replays the vectors
that `gen_core_vectors.py` writes from the Python model, comparing exactly what `tb_core.v`
compares: the 20 pin outputs and enables and the executed instruction every cycle, then the
host-out words and all registers. Memories are loaded through the core's own host ports.

So the RTL is checked by two simulators that share no code (iverilog's event-driven Verilog,
and yosys's synthesis read into OCaml), against a model in a third language. Result:
28 example scenarios (every protocol family, including 10BASE-T, USB full speed and USB PD)
and 20 random programs, 1.18 M cycles, 0 errors. As a check that it can fail, two of the
planted line-coding bugs (a bit one cycle too long, MSB and LSB swapped) give hundreds of
mismatches in the first UART and SPI scenarios.

```
cd verif/hardcaml && ./run.sh 20 5000         # install steps in verif/hardcaml/README.md
```

### Coverage

`verif/core_coverage.py` counts, over the random seeds, how often each instruction completes and
stalls. All 62 instructions complete; in a 20-seed sample the rarest are `HALT` (4 times), `WAITR` (19)
and `TSETR` (27). Every blocking instruction is also seen stalling
(`EVWAIT`, `LDM`, `STM`, `PUSH`, `PULL`, `WAITP`, `TRX`, `RX`), which is where pipeline bugs hide.

```
python3 core_coverage.py 20 5000    # "never completed: []"
```

### Do the tests find bugs? Mutation testing

A test bench that never fails proves little, so bugs were planted in the RTL on purpose and the
benches were run against them. All 8 were caught.

| Planted bug | Caught by | Bad cycles |
|---|---|---|
| Manchester sample point one cycle off | LCU bench | 9,107 |
| Clocked data changing one cycle late | LCU bench | 463 |
| Continuous receive losing its SEAMLESS flag | LCU bench | 4,554 |
| Wait instruction losing its extra slots | core bench | caught |
| Replay step of 0 not counting as 1 | core bench | caught |
| `SHR` by 16 or more | core bench | caught |
| `BTZ` reading the timer before its decrement | core bench, random seed 8 | caught |
| Capture missing its overflow entry | core bench, `capidle` | caught |

Two of the core bugs were not caught at first. Adding a bias towards small timer values in the
random generator caught the `BTZ` bug, and the long `capidle` scenario caught the overflow bug.
Both changes stayed in the regression.

## 3. Formal proofs

Simulation shows the claims hold for the cases we ran. For the two claims LOOM rests on, the
proofs in [`formal/`](../formal) show they hold in every reachable state (SymbiYosys,
k-induction, unbounded):

- **Thread isolation** (`core_isolation.sby`). In cycle c only thread c mod 4 can execute,
  and it executes exactly when its own run flag, halt flag and delay counter allow. A
  thread's pc, link, timer, delay, run/halt state and registers change only in its own slot
  or by a host command naming it; register write-back always carries the executing thread's
  number. The line-coding units and SRAMs are replaced by unconstrained values, so this holds
  whatever they do. It is the formal form of ISA rule 6: other threads can never take a
  thread's slot or touch its state; they can only affect it through shared resources it
  chooses to use.
- **Exact bit timing** (`lcu_tx_timing.sby`). A TX issued in cycle e drives bit k of the
  word for exactly cycles e+2+k·BRD to e+2+(k+1)·BRD−1, then releases the pin, for every BRD
  from 2 to 65,535, every length from 1 to 16, every data word, MSB or LSB first, inverted
  or not, open drain or not. With `DIFF` the clock pin carries the complement for exactly the
  same cycles; without it the clock pin is never driven.

Each proof also has a `cover` run showing it is not vacuous. `formal/mutate.sh` plants 12 bugs
(4 in the core, 8 in the LCU), and each one makes a proof fail with a counterexample.

```
cd formal && sby -f core_isolation.sby && sby -f lcu_tx_timing.sby && ./mutate.sh
```

The timing proof covers unclocked NRZ transmit without stuffing; the other modes are
checked against the model in simulation.

## 3b. Mutation testing of the RTL

`verif/mutate_rtl.py` makes every one-token change of six kinds to `loom_core.v` and
`loom_lcu.v`: swap `==`/`!=`, `&&`/`||`, `&`/`|`, `+`/`-`, `<`/`<=`, `>`/`>=`; flip `1'b0`/`1'b1`;
drop a `~` or `!`; negate an `if` condition. That gives 478 possible mutants; 250 were drawn at
random (seed 2027) and all compiled. Each was run against model vectors made in advance and
killed by the first run that differed from the model in any pin, any executed instruction,
any word sent to the host or any register.

| Pass | Runs | Killed |
|---|---|---|
| First | 8 random programs and 15 protocol runs | 191 of 250 |
| Second, on the 59 survivors | the rest of the regression, 32 more random programs, and 3 directed scenarios written because of the first pass's survivors (a USB receiver 8 % slower than its sender, so RESYNC has to work; an event-flag handshake; replay of edges 1-3 cycles apart) | 16 more |
| **In all** | | **207 of 250 (82.8 %)** |

The 43 that survive, one by one (`verif/mutants.md` lists them):

| Kind | Count | What it means |
|---|---|---|
| Not in the chip | 3 | Inside `generate if (REG_IN)`, which the core instantiates with `REG_IN(0)`; only the LCU's own formal proof builds it |
| Defaults that are always overwritten | 12 | The first line of an `always @*` block sets a default that every path that matters sets again (`cond`, `done`, `b`, `sym`, overlay levels) |
| Redundant memory enables | 2 | An extra or a missing read enable on a cycle where the value is read again before use |
| Reset values overwritten before use | 5 | Write-back and replay registers that are written before anything reads them |
| Host-port paths | 6 | The host's program-memory and data-memory access and the host-out FIFO pop; the core testbench loads memories directly, so only the cocotb tests reach these, and they were not part of this run |
| Features no test uses | 15 | Receiving with CAN-style (equal-bit) stuffing and its stuff-error flag, TRX with NRZI, a full capture buffer (512 entries), starting a capture while a replay runs, a 32-bit CRC, the receive-overrun flag, cancelling a transfer mid-word, pin numbers above 19 |

The last row is the useful one: it is a list of LCU features that are in the silicon but that
no program and no test uses yet. The first two rows of the second pass came from the same kind
of list: the USB receiver had never been run against a sender with a different clock, so
RESYNC had never had anything to correct.

## 4. The chip on its real pins (cocotb)

`test/test.py` treats the whole Tiny Tapeout design as a black box. A Python SPI host, written
to the same command set the demo board's RP2350 will use, loads assembled programs through the
pins, starts threads, talks to them through the host FIFOs and checks protocol traffic decoded
straight off the output pins. The SRAMs use IHP's behavioural models.

| Test | Checks |
|---|---|
| `test_status` | status command and chip ID byte (`0x4C`) |
| `test_program_memory_and_echo_thread` | program load, thread start, host FIFO round trip |
| `test_data_memory` | data SRAM written and read back over SPI; a thread reads what the host wrote |
| `test_uart_example` | the unchanged `uart.s` example sends host bytes as UART 8N1, decoded from the pin |
| `test_pins_and_events` | host control of pins and event flags |
| `test_board_script_commands` | the demo-board script's own command functions (`host/loom_board.py`) load `ws2812.s`, write LED colours into data memory, and a WS2812B checker decodes the strip from `uo_out[6]` |

```
cd test && make            # RTL: TESTS=6 PASS=6
```

The Tiny Tapeout `gl_test` job runs the same tests on the gate-level netlist after hardening,
with the real standard cells, and passes.

## 5. Physical verification and timing

The design is hardened with Tiny Tapeout's flow (LibreLane, IHP SG13CMOS5L, 8×4 tiles, two
512 × 32 IHP SRAM macros) in GitHub Actions.

| Check | Result |
|---|---|
| Detailed routing | 0 DRC violations |
| LVS (Netgen) | layout and netlist match: 27,500 devices, 27,336 nets |
| Tiny Tapeout precheck | pass |
| Antenna | 0 net, 0 pin violations |
| Static timing, 30 ns | setup slack +1.6 ns at slow (1.08 V, 125 °C), +12.3 ns typical, +18.4 ns fast |
| Hold | met at every corner (worst +0.04 ns, fast corner) |

### Getting it to route

The first hardening runs did not finish, and fixing them taught more than any other step. In
order:

1. **Build 1 ran out of time.** Detailed routing was still repairing violations when GitHub
   stopped the job at 6 hours. The logic was cut by about 15% (two register-file read ports
   instead of three, one shared thread-to-LCU action register, smaller host FIFOs) and the clock
   target relaxed. Every change was re-checked against the model.
2. **Builds 2 and 3 got stuck at about 5,600 violations, all Metal4 shorts, all over the data
   SRAM.** The router was pushing signal wires through the memory. The log showed why: on CMOS5L
   a Tiny Tapeout project routes on Metal2 to Metal4 only, so **Metal3 is the only horizontal
   routing layer**, and each SRAM blocks Metal3 over its whole footprint. Metal3 was 81% used
   with 2,422 overflowing cells, while Metal4 was 23% used. Spreading the cells out did not help.
3. **The fix was in synthesis.** The flow had picked ABC strategy `DELAY 4`, which ended in a
   buffering pass that added 8,290 buffers (about 87,000 µm²). The design had a lot of timing
   slack, so these buffers were not needed. Switching to `AREA 0` brought synthesis down to match
   a local Yosys run, Metal3 use fell from 81% to 57%, global routing overflow fell to zero, and
   the whole build took 53 minutes instead of more than 5 hours.
4. **A false power error.** The IR-drop report flagged shorts between the power stripes and the
   SRAMs. The SRAM's real layout (GDS) shows why it is false: each power column is split into a
   VDD! segment and a VDDARRAY! segment with an empty gap between them, which the abstract view
   (LEF) covers with an obstruction. The stripe crosses that empty gap and joins the two
   segments, which the design ties to VPWR anyway. The report was turned off; LVS and the
   precheck still check the final layout.
5. **Timing at the slow corner.** At 25 ns the slow corner failed by 3.4 ns. The worst paths
   start at the program SRAM, which takes 6.8 ns from clock to data at 1.08 V and 125 °C. At
   30 ns (33.3 MHz) every corner passes. v1.7 fetches instructions two cycles ahead, which takes
   the SRAM off the critical path: at 27.5 ns (36.4 MHz) every corner passes, with +3.8 ns of
   setup slack at the slow corner. At 25 ns setup still passes (+0.94 ns) but four hold paths
   at the fast corner miss by up to 25 ps, so 27.5 ns is the build target.

Two layout fixes also stayed in: a placement blockage between the two SRAMs, so no logic can be
trapped in the gap, and a Metal4 routing blockage over both macros. The full history is in
`synth/area_report.md`.

## 6. Independent decoders (sigrok)

`sw/oracles/` turns a model run's pin recording (a `Recorder`) into a VCD file and runs
`sigrok-cli` on it with sigrok's decoder for the protocol: `python3 -m oracles.check_all`
(also `tests/test_oracles.py`, and the `oracles` workflow in CI, which installs sigrok-cli).
Transmitters are checked by what sigrok decodes; receivers by comparing LOOM's result with what
sigrok reads off the same wire; target modes (I²C, SPI) by sigrok decoding both sides.

| Decoders | Protocols |
|---|---|
| `uart`, `spi`, `i2c` | UART TX and RX, SPI controller modes 0-3, I²C controller, I²C and SPI targets |
| `can`, `lin`, `modbus`, `dmx512` (fixed), `dali`, `midi` | CAN 2.0A, LIN 2.x, Modbus RTU, DMX512, DALI, MIDI |
| `swd`, `jtag` | SWD (reads DPIDR 0x2BA01477 and the AP IDR), JTAG (both IDCODEs of a 3-device chain) |
| `onewire_link` + `onewire_network`, `rgb_led_ws281x`, `ps2` (fixed), `wiegand` | 1-Wire READ ROM, WS2812, PS/2 device, Wiegand 26 |
| `ir_nec`, `ir_rc5` | NEC and RC5 (through a model of an IR receiver module's envelope) |
| `am230x`, `pwm`, `graycode` | DHT22, servo period and duty, quadrature count |
| `uart` with 8E2 / 7E1 inverted | SBUS (bytes, unpacked here, vs LOOM's 16 channels), SDI-12 (both directions on one wire) |
| `dsi`, `i2s`, `sdcard_sd`, `avr_pdi` | the four protocols of the held-out draw |

What it found:

- **I²C target ACK late at 400 kHz** (a LOOM bug). My `I2CController` took SDA a quarter
  period into SCL's high time; sigrok takes it at the rising edge, as UM10204 says. At 400 kHz
  the firmware set its ACK about 50 cycles after SCL fell, later than the 41-cycle low time.
  Fix: clock stretching after every byte (`i2c_target.s`), which UM10204 allows. The
  controller model now takes SDA at the rising edge and flags SDA moving while SCL is high; it
  fails the old firmware (3 errors) and passes the new one at 100 and 400 kHz.
- **LIN diagnostic frames 0x3C/0x3D** (a LOOM bug, shared by my decoder and tests). They keep
  the classic checksum in LIN 2.x. Fixed in `lin.s`, `decoders.lin_checksum` and the tests.
- **CAN identifiers 0x7F0-0x7FF** are not allowed in CAN 2.0A; one of my tests used 0x7FF.
  sigrok flagged it; the test now uses legal identifiers.
- **sigrok's `ps2` decoder** finished an 11-bit frame on the 12th clock (the next frame's
  start bit), so every frame after the first in a burst came out shifted. **sigrok's `dmx512`
  decoder** skipped the start bit of a slot that follows the previous one with no mark, which
  DMX512 allows. Fixed copies: `sw/oracles/decoders/` (ps2fix, dmx512fix), each change
  commented.

Protocols with no sigrok decoder are checked only by this project's own models: SENT, DShot600,
Sony SIRC, HC-SR04, the CRC engine, record and replay, and the USB line coding (sigrok's USB
decoders need D+ and D−; `usb_phy.s` drives one line).

## 7. Protocols drawn at random

See `sw/oracles/held_out.md` for the pool, the seed and the draw. The four programs
(`dsi.s`, `i2s.s`, `sdcard.s`, `avr_pdi.s`) are checked by `tests/test_held_out.py` against
models written from the specifications (an SD card from the SD Physical Layer spec, an XMEGA's
PDI from the XMEGA manual and AVR1612), by sigrok, and on the RTL against the model (`dsi`,
`i2s`, `sdcard`, `avr_pdi` in `run_core_all.sh`). DSI needed a second try: the first version
used DALI's line polarity; the Tridonic specification (V2.0) says DSI idles low, has an uncoded
start bit and sends a 1 as high-then-low.

## 7b. Changes to the RTL after v1.6

Seven changes, each checked by everything above (and the Hardcaml bench for the last) (lockstep runs, the line-coding unit seeds, both
proofs, the planted bugs and cocotb) before it went in:

| Change | Why | Behaviour at the pins |
|---|---|---|
| Instruction fetch two cycles ahead of execute, and the two source registers read with it | takes the program SRAM's clock-to-data time (6.8 ns at the slow corner) and the register-file read out of the execute cycle, which was the slowest path | unchanged: a thread's pc is final one cycle after its slot and its registers two cycles after, both before the next fetch, because no thread runs again for 4 cycles |
| One copy of the registered thread-to-LCU command per LCU (was one copy for all four), each loaded only when its LCU is addressed, with the written setting's index already decoded to one-hot | the shared register driving all four LCUs across the chip was the slowest path in the 25 ns build (synthesis had merged a first attempt, four identical copies, back into one); the decode then began the slowest path inside the LCU (config write to CRC update), 0.04 ns over at 30 ns | unchanged: an LCU reads these registers only in the cycle after it is addressed |
| The executing thread's own state (pc, link, timer, delay counter, run, halt, issued flag) selected one cycle early, for the thread that executes next | the 4-way select driven by the thread counter began the slowest path in the 27.5 ns build (thread counter → per-thread state → execute → data-memory write enable, 30 ns at the slow corner) | unchanged: only the thread's own slot and the host write that state, the thread's own write lands before the early select, and host writes in that cycle are applied to the copy; the thread-isolation proof now also proves the copy equals the array entry in every reachable state |
| `BRD` minimum 2 cycles (was 4) | a 10BASE-T half bit is 50 ns, one cycle at 20 MHz | new bit periods 2 and 3; nothing else |
| `DIFF`: in an unclocked mode, `MODE` bit 2 makes the clock pin carry the complement of the data pin | differential pairs (10BASE-T TD+/TD−); two threads can't make a pair, as each acts one cycle after the other | the clock pin was never driven in unclocked modes before |
| `EOP`: with `DIFF`, `MODE` bit 3 appends a USB end of packet (SE0, SE0, J) after the last queued word | the end of a USB packet moves with the bit stuffing, so software can't time it | the pins stay driven for three more bit times, then are let go as before |
| Registers that reset to 1 (pin synchronisers, `BRD`, CRC width, line levels, the SPI chip-select synchroniser) stored XORed with their reset value, and the host FIFOs' entries one flat register instead of a Verilog memory | the IHP flip-flop only resets to 0, so synthesis stored those registers complemented under generated names, and the netlist equivalence check could not pair them with the RTL | unchanged: the same logic with an inverter moved into the RTL |

The first three and the last change no behaviour, so the model did not change for them and every earlier
result still applies to them directly. For the last three the model changed with the RTL, the
timing proof was widened (every BRD from 2; the second pin of the pair: driven exactly when
the data pin is, at the opposite level, and never without `DIFF`; with `EOP`, exactly two bit
times of SE0 and one of J after the last bit), four planted bugs were added for them, and the random generators now choose bit periods of 1 to 3 cycles and set
bit 2 in unclocked modes. The mutation score in section 3b was measured on v1.6 and has not been
run again.

`eth10_tx.s` uses both new features. It is checked by `tests/test_eth10.py` and
`oracles.check_all`: a 10BASE-T decoder written from IEEE 802.3 clause 14 (it reads only the
voltage across the pair: link pulses of 100 ns every 8–24 ms, Manchester cells, preamble and
start delimiter, TP_IDL of 2.5–4.5 bit times from the last rising edge), the FCS with
`zlib.crc32`, and the frames by Wireshark's dissectors through `tshark`, which report the FCS,
IPv4 and UDP checksums good (and report a frame with one FCS bit flipped as bad). On the RTL
it runs as `eth10` (three seeds, 20 and 40 MHz) and `eth10idle` (link pulses, 700,000 cycles)
in `run_core_all.sh`.

`usb_tx.s` uses `DIFF` and `EOP`. It is checked by `tests/test_usb_tx.py` and
`oracles.check_all`: sigrok's `usb_signalling` and `usb_packet` decoders read back every packet
(SYNC, PID, stuffing, CRC5, CRC16, start and end of packet, no errors) at full speed (36 and
48 MHz) and low speed (33.3, 36 and 48 MHz), including 30 random DATA packets per speed, and the
SE0 of every end of packet is measured against the USB 2.0 limits (full speed 160–175 ns, low
speed 1.25–1.5 µs). On the RTL it runs as `usbtx` (three seeds, random speed and payloads).

## 8. What is not verified yet

- **Formal proofs beyond the two above.** Receive, clocked modes, line codes other than NRZ,
  bit stuffing, capture/replay and the SPI host port are verified in simulation only.
- **Formal equivalence of the netlist and the RTL.** The netlist is simulated by the
  gate-level cocotb run; a proof that it is the same circuit is in progress
  (`formal/equiv/`): 2,568 of 3,496 paired flip-flops and outputs are proven on the chip's
  27.5 ns netlist and none shown different. The rest depended on registers that reset to 1,
  which synthesis stored complemented under generated names; the RTL now stores them so that
  every flip-flop resets to 0, and the check is to be rerun on the next build's netlist.
- **The SPI host port against the model.** `loom_host.v` is checked by the cocotb tests, not by
  cycle-exact comparison, because the model has no SPI port.
- **The demo-board script's pin layer.** `host/loom_board.py`'s command encodings are tested
  against the RTL, but its bit-banging and `ttboard` calls need a real board.
- **USB on a real bus**, and USB receive (with end-of-packet detection) is not done.
- **10BASE-T on a real cable.** `eth10_tx.s` is checked against the standard's signal
  description and by Wireshark on decoded frames, not yet sent to a real network card. It
  transmits only.
- **Real buses for the firmware protocols.** Every protocol added after the freeze is checked
  against specification decoders and device models, not against real transceivers, ESCs,
  receivers, sensors, a Cortex-M or a PC's keyboard port. CAN is transmit only, with one simulated receiver (no
  arbitration against a second transmitter). sigrok's decoders cover most protocols (section
  6); the ones they don't are checked only by models written for this project.
- **Speed limits of the target modes.** The I²C and SPI targets poll their pins in firmware, so
  they are tested to 400 kHz (I²C) and 250 kHz (SPI SCK), not beyond.
- **Slew and load limits after layout.** The build passes, but at the slow corner 36 pins see
  a transition above the cell library's characterised maximum (2.51 ns; the worst is 3.5 ns),
  and 22 outputs drive more than their capacitance limit, 17 of them SRAM data outputs (up to
  0.114 pF against 0.064 pF). Timing at those pins is extrapolated from the library tables.
  (The 2,316 slew warnings in the summary are against the build's own, tighter 1.0 ns target.)
- **Silicon and FPGA.** No hardware run yet.
