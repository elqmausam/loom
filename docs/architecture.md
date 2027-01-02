# LOOM: a barrel-threaded protocol processor (architecture v1)

The instruction set is frozen in [isa.md](isa.md). This page explains the design choices.

LOOM is a small processor built for bit-banging. Several protocol programs run at once, each with
exactly predictable timing. A line-coding unit does the bit-level work that firmware is too slow
for, and a capture-and-replay engine records unknown signals so that firmware can study them,
replay them, or answer them.

Target: Tiny Tapeout, IHP SG13G2 130 nm (CMOS5L), 8×4 tiles (1.225 mm²), 48 MHz build target (20.8 ns, meets timing at the slow corner, 1.08 V / 125 °C).

## 1. Design goals

1. **New protocols after fabrication.** Nothing protocol-specific is fixed in hardware. Bit
   order, clocking, line code, CRC polynomial and timing are all set by the program.
2. **Exact timing that other threads cannot disturb.** Each thread's timing depends only on its
   own program.
3. **Several protocols at once,** including bridges between them on the chip.
4. **Faster than instruction speed where protocols need it:** USB low speed (1.5 Mbit/s, 22 clock
   cycles per bit at 33.3 MHz) runs in the line-coding unit, not in firmware.
5. **A tool for reverse engineering:** capture, analyse, replay and change unknown traffic.

## 2. What LOOM does differently

| | RP2040 PIO | TI PRU | LOOM |
|---|---|---|---|
| Engines | 4 state machines per block, 2 blocks | 2 single-threaded RISC cores | 4 hardware threads in one barrel pipeline |
| Program memory | 32 instructions per block, shared | Kilobytes per core | 512 × 32-bit, shared, in SRAM |
| Registers | X, Y, ISR, OSR | 32 × 32-bit | 8 × 16-bit per thread, plus a shifter |
| Arithmetic | decrement and compare | full ALU | add, subtract, logic, shifts, compare-and-branch |
| Line coding, CRC | none (firmware) | none (firmware) | hardware NRZI, Manchester, bit-stuffing, programmable CRC |
| Capture and replay | none | none | edge-compressed timestamped capture, exact replay |
| Thread-to-thread | via the CPU | shared memory | hardware channels |

The same comparison with real PIO programs, protocol by protocol, including where PIO is
better: [pio_comparison.md](pio_comparison.md).

### Prior art, and what is new

LOOM is not the first chip to do protocols in software with hardware help at the bit level.
The closest are:

| | What it has | What it leaves to software |
|---|---|---|
| **Ubicom IP2022** (2001) | A fast 8-bit CPU with two hardware SERDES units, each set to one of a fixed list of protocol modes: 10BASE-T (Manchester), USB (NRZI, bit stuffing, end of packet), SPI, UART, GPSI; four LFSR units for CRC ([data sheet](https://pic.hallikainen.org/techref/scenix/datasheet/ip2022/IP2K-DDS-IP2022DS-12.pdf)) | the protocol above the bits |
| **XMOS xCORE** | Hardware threads and ports that serialise, strobe and time I/O by themselves; no fixed interfaces, I2C and SPI are built from ports and software ([AN03007](https://www.xmos.com/documentation/XM-015272-AN/html/doc/rst/an03007.html)) | line coding, stuffing and CRC |
| **NXP FlexIO** | Shifters and timers that emulate UART, I2C, SPI, I2S and LIN ([AN12174](https://www.nxp.com/docs/en/application-note/AN12174.pdf)) | line coding, stuffing and CRC |
| **RP2040 PIO**, **TI PRU** | see the table above | line coding, stuffing and CRC |

What LOOM adds:

1. **Line-coding features, not protocol modes.** The IP2022's SERDES picks a mode from a list
   made for the protocols its designers chose. LOOM's line-coding unit has independent
   settings that combine: NRZ, NRZI or Manchester; stuffing after K ones or after K equal
   bits; a CRC of any width from 1 to 32 with any polynomial; open drain, clock stretching, a
   differential pair, a USB end of packet. That is why the same unit carries CAN's stuffing, USB Power
   Delivery's BMC, HDMI-CEC and RC-6, which none of its settings was named for.
2. **Timing that is proven, not only designed.** The barrel gives each thread a fixed slot with
   no stalls, and two formal proofs check it: no thread can change another thread's timing
   (`formal/core_isolation`), and every line-coding unit puts each bit on the pin at exactly
   the cycle the rules say (`formal/lcu_tx_timing`). Twelve planted bugs show the proofs fail
   when they should.
3. **Small and open, and proven equal after layout.** The whole engine is 0.31 mm² of logic
   and two SRAMs in 130 nm, at 48 MHz guaranteed, and the chip's post-route netlist is
   formally proven equal to the RTL (`formal/equiv`). Its area against dedicated controllers,
   including where they are smaller: [synth/area_report.md](../synth/area_report.md).

Why a barrel: four threads take turns in one pipeline, one instruction each per four cycles,
always. With no stalls and no hazard logic, a thread's timing is exactly what its program says
(12 MIPS per thread at the 48 MHz build clock), no matter what the other threads do. That turns concurrency from
a timing risk into a guarantee.

## 3. Pins

The 24 Tiny Tapeout pins:
- **Host interface (SPI target):** `ui_in[0]` CS, `ui_in[1]` SCK, `ui_in[2]` MOSI, `uo_out[0]`
  MISO. The demo board's RP2350 is the host.
- **Protocol pins:** `ui_in[7:3]` (5 inputs), `uo_out[7:1]` (7 outputs), `uio[7:0]` (8
  bidirectional, with per-pin output enable for open-drain buses such as I2C).

Threads see the protocol pins as one 20-bit pin space (p0–p7 = `uio`, p8–p12 = `ui_in[7:3]`,
p13–p19 = `uo_out[7:1]`). Any thread can use any pin. When two sources drive one pin, a fixed
priority decides (lowest-numbered thread's LCU, then replay, then the pin registers), so the
result is still deterministic.

All outputs are 0 at reset and the `uio` pins float, so idle-high lines such as SPI CS and
UART TX go on `uio` pins with board pull-ups.

## 4. Threads and the pipeline

- 4 threads, round-robin, fixed. Pipeline: fetch (SRAM, 1 cycle) → decode/read → execute →
  write back. Each thread has at most one instruction in flight, so no forwarding is needed.
- Per thread: 8 general registers `r0`–`r7` (16-bit), a program counter, a link register, a
  32-bit shifter (`OSR`/`ISR`), a 16-bit timer, and a line-coding unit (section 6).
- An instruction may carry a delay of 0–15 slots (as in PIO), so a pin change and the wait after
  it fit in one instruction.
- A waiting thread keeps its slot. Timing never depends on other threads, at the cost of idle
  slots.

## 5. Instruction set (draft, 32-bit)

`op[31:26]` plus fields that depend on the op. Delay `d[3:0]` sits in the low bits of every
instruction that has room.

| Group | Instructions |
|---|---|
| Data | `LI rd, imm16`, `ADD/SUB/AND/OR/XOR rd, rs/imm`, `SHL/SHR rd, n`, `MOV rd, rs` |
| Control | `JMP t`, `CALL t`, `RET`, `BEQ/BNE/BLT rd, rs, t`, `DJNZ rd, t` (count loops) |
| Pins | `OUT mask, val` (set outputs), `OE mask, val` (drive or release), `IN rd` (read all pins), `WAITP pin, level, timeout` |
| Time | `WAIT n` (n slots), `TSET rd` and `TWAIT` (wait until the thread timer reaches a value; exact periods across loop iterations) |
| Shifter | `PULL` (host or channel → OSR), `PUSH` (ISR → host or channel), `SHOUT n`, `SHIN n` (n bits through the line-coding unit, see below) |
| Line code | `LCFG mode` (bit order, clock pin, polarity and phase, line code, bit stuffing, CRC on/off), `BRD rd` (cycles per bit) |
| CRC | `CRCI` (initial value), `CRCP` (polynomial and width), `CRCR rd` (read the result) |
| Channels | `SEND ch, rs`, `RECV ch, rd` (4 hardware FIFOs between threads, blocking) |
| Capture | `CAP start/stop, mask`, `REPLAY addr, n` |
| Sync | `EVT set/clear/wait n` (8 shared event flags) |

The ISA is not final. Its golden model (Python, cycle-exact) comes first, and the RTL is checked
against it instruction by instruction.

## 6. Line-coding unit (one per thread)

This is what lets firmware describe a protocol and hardware keep up with it.

- **Serializer and deserializer:** `SHOUT n`/`SHIN n` move n bits (1–32) between the shifter and
  a data pin. A hardware bit clock, `BRD` cycles per bit, sets the rate. The thread is free while
  the bits go out.
- **Optional clock pin:** for SPI modes 0–3 and JTAG, with programmable polarity and phase.
- **Line codes:** NRZ, NRZI (USB), Manchester (10BASE-T, also some RF and sensor protocols).
- **Bit stuffing:** insert or remove a bit after k equal bits (USB: a 0 after six 1s; CAN:
  opposite bit after five equal).
- **CRC/LFSR:** up to 32 bits, programmable polynomial, fed by the bits on the wire. One unit
  covers CRC5 and CRC16 (USB), CRC-15 (CAN), CRC32 (Ethernet), and also LFSR scramblers and PRBS
  test patterns.
- **Receive timing:** ESTART begins a receive on the start edge so that samples land exactly on
  bit centres. RXCONT re-arms the receiver by itself and buffers one word, so a thread has a
  whole frame to handle each byte. SEAMLESS keeps the bit clock running across words for USB and
  Ethernet. RESYNC re-aligns on every data edge, which keeps a USB receive locked with the
  transmitter's clock 2% off (USB low speed is 22 cycles per bit at 33.3 MHz).
- **Clock stretching:** in open-drain clocked mode the LCU waits for the clock to actually go
  high, so I2C targets can stretch it.

10BASE-T needs 50 ns half bits. Up to v1.6 the shortest bit was 4 cycles, so a 10 Mbit/s
Manchester bit needed exactly 40 MHz. v1.7 lowers the minimum to 2 cycles and adds `DIFF`
(the clock pin carries the complement of the data pin), so a 20 MHz clock gives a one-cycle
half bit on a proper differential pair: `eth10_tx.s` sends 10BASE-T frames at 20 MHz on any
chip, or at 40 MHz. Receive is not done.

## 7. Capture and replay

- **Capture:** on each change of the selected pins, write `{pins[15:0], Δt[15:0]}` into a 512 ×
  32 capture SRAM (long gaps use an overflow entry). Start, stop and trigger come from the host or
  a thread, for example "start when pin 3 falls".
- **Threads can read the capture memory.** Firmware can measure an unknown baud rate, find frame
  boundaries, or decode a protocol after the fact. The chip becomes a logic analyser that also
  runs its own analysis.
- **Replay:** drive the recorded pins with the recorded timing, exact to one clock. Combined with
  a thread that edits the recording, this replays traffic with changes: fuzzing a target, or
  repeating a captured command.

## 8. Host interface

An SPI target on 4 pins, running on its own SCK (like the streaming megakernel's quad receiver)
with a synchronised handshake into the core:
- write and read program memory; start, stop and single-step each thread;
- read thread state (program counter, registers) for debugging;
- 4 host FIFOs (one per thread) for data in and out;
- read the capture memory.

## 9. Area budget (estimate, to be checked by synthesis in week 1)

| Block | Estimate |
|---|---|
| Program SRAM `RM_IHPSG13_1P_512x32` | 417 × 191 µm = 0.080 mm² |
| Capture SRAM, same macro | 0.080 mm² |
| 4 threads: registers, shifters, timers, line-coding units (~1,600 flip-flops + logic) | ~0.20 mm² |
| Pipeline, ALU, decoder, channels, events, host SPI | ~0.10 mm² |
| **Total (first estimate)** | **~0.46 mm² of ~1.0 mm²** |

Early synthesis with the IHP SG13G2 cell library (`synth/area_report.md`) gives 0.31 mm² of
standard cells plus 0.16 mm² of SRAM, 0.47 mm² in all, for 4 threads. That uses about 51% of the
cell area that fits in an 8x4 tile at 60% density. 8 threads would need 90%, leaving no margin. **LOOM has 4
threads.** After layout the chip meets timing at 48 MHz (20.8 ns) at every corner, with 0.52 ns of setup slack
at the slow corner (1.08 V, 125 °C) and 8.0 ns at the typical corner. Instructions are fetched two
cycles ahead, so the program SRAM (6.8 ns from clock to data at the slow corner) is off the
critical path; the worst path runs from a line-coding unit's settings register to its CRC
register. See `synth/area_report.md`.

## 10. Verification plan

1. **Golden model:** a cycle-exact Python model of the ISA, the line-coding unit and capture.
   Protocol programs (UART, SPI, I2C, USB LS) are written and debugged on the model first,
   against reference decoders (for example, a UART decoder reading the model's pin trace).
2. **RTL against the model:** the model records every input and output, cycle by cycle; the Verilog
   replays the inputs and is compared on every output, every cycle. Results are in
   [verification.md](verification.md).
3. **Random programs:** constrained-random instruction streams, compared with the model.
4. **Formal (SymbiYosys):** a thread's timing never depends on other threads; a bit period is
   always exactly `BRD` cycles; no pin is driven by two threads with the mask set.
5. **FPGA:** a reduced build (1–2 threads) on the T-FPGA, with the ESP32 as host, talking to real
   UART, SPI and I2C devices.
6. **Gate-level simulation** after the Tiny Tapeout flow, running the cocotb suite.

## 11. Software

- An assembler (Python) with labels, macros and a linker for multi-thread programs.
- Example programs: UART TX/RX, SPI controller and target (modes 0–3), I2C controller (100 and
  400 kHz), USB low-speed device, 10BASE-T transmit (stretch), a UART-to-SPI bridge using
  channels, auto-baud using capture.
- A host library for the RP2350 (MicroPython) and the ESP32 (Arduino).

## 12. Plan to 18 January 2027

| Week | Work |
|---|---|
| Dec 20–27 | Final ISA, golden model, assembler, UART/SPI/I2C on the model, early synthesis for area |
| Dec 28–Jan 3 | RTL core, host SPI, cocotb against the model, first Tiny Tapeout hardening |
| Jan 4–10 | Line-coding unit, CRC, capture and replay, USB low speed, FPGA test, formal checks |
| Jan 11–18 | Full flow and precheck, gate-level simulation, write-up, examples, submission |

## 13. Status and open questions

Done: frozen ISA (v1.1), cycle-exact golden model, assembler, protocol programs with 96 passing
tests against independent device models; RTL for the whole chip, cycle-exact with the model
(LCU: 2 million random cycles; core: 222 scenarios); SPI host port and Tiny Tapeout top with
cocotb tests through the pins; two IHP SRAM macros configured for the build.

Open:
- Capture memory is one-port, so capture and replay can't run at once (no "replay a stimulus
  and record the response" yet). A two-port SRAM (`RM_IHPSG13_2P_512x32`, 685 × 220 µm) would
  allow it, at about 0.07 mm² more.
- How much of 10BASE-T receive fits in the time left.
- Host interface command set: draft in isa.md, frozen with the RTL.
