# LOOM instruction set (v1.1, 21 Dec 2026)

Changes since v1.0: `RX`/`TRX` timeout flag; writing `MODE` cancels a transfer; thread
actions reach the LCU one cycle after the instruction; stuffing mode 3 is reserved (off);
replay timing matches the one-port SRAM (entry 0 one cycle later, `dt` = 0 counts as 1);
host FIFOs are 2 words deep (the SPI link needs at least 240 cycles per word).

The golden model (`sw/loom/model.py`) is the executable form of this document. Where the two
disagree, it's a bug to fix in one of them; the test suite (`sw/tests`) pins the behaviour.

## 1. Programmer's model

| Resource | Count | Notes |
|---|---|---|
| Hardware threads | 4 | round-robin barrel, 1 instruction per thread every 4 cycles |
| Registers per thread | `r0`–`r7`, 16 bit | all general purpose |
| Link register per thread | 1 × 9 bit | `CALL`/`RET`, no nesting |
| Timer per thread | 16 bit | counts slots down to 0 |
| Line-coding unit (LCU) per thread | 1 | serialiser, clock, line code, bit stuffing, CRC |
| Program memory | 512 × 32 bit | shared by all threads (SRAM) |
| Data memory | 512 × 32 bit | shared; also the capture/replay buffer (SRAM) |
| Channels | 4 FIFOs × 4 × 16 bit | any thread can push or pull |
| Host FIFOs | per thread: 2 × 16 in, 2 × 16 out | queue number 4 (`HOST`) |
| Event flags | 8 | shared by threads and host |
| Protocol pins | 20 | see section 2 |

A **slot** is one turn of a thread: 4 clock cycles (110 ns at the 36.4 MHz build target, 120 ns at the 33.3 MHz reference clock). Thread `t` runs in the
cycles where `cycle mod 4 == t`.

## 2. Pins

| LOOM pin | Tiny Tapeout pin | Direction |
|---|---|---|
| p0–p7 | `uio[0..7]` | bidirectional; per-pin output enable; open drain possible |
| p8–p12 | `ui_in[3..7]` | input only |
| p13–p19 | `uo_out[1..7]` | output only, always driven |

`ui_in[0..2]` and `uo_out[0]` are the host SPI port.

**Reset state.** Pin registers reset to out = 0, OE = 0. So the `uo_out` pins sit at 0 from
reset until a program changes them, and the `uio` pins float. Put active-low selects and
idle-high lines (SPI CS, UART TX) on `uio` pins with a pull-up on the board. The examples do.

**What drives a pin.** Highest priority first: the LCU overlay of the lowest-numbered thread
that is driving it, then the replay overlay (p0–p15), then the pin registers written by `PSET`,
`POE`, `OUTP` and `OEP`. An overlay exists only while its LCU is mid-transfer or while a replay
is running, so a pin goes back to its register value afterwards.

**Inputs** pass through a 2-flop synchroniser. Every instruction and LCU in cycle `c` sees the
pin levels of cycle `c − 2`.

## 3. Timing rules

1. An instruction runs in one slot. Its pin writes are visible on the pins in the next cycle.
2. After it completes, an instruction's delay field `d` (0–15, written `[d]` in assembly)
   leaves the thread idle for `d` more slots.
3. A **blocking** instruction whose condition is false stays where it is and tries again in
   the thread's next slot. When it completes, its delay applies as usual. Blocking
   instructions: `WAITP`, `TWAIT`, `EVWAIT`, `PUSH` (queue full), `PULL` (queue empty),
   `TX` (LCU holding register full), `RX`/`TRX` (until the word is in), `LDM`/`STM` (while
   capture or replay is running).
4. The timer decrements by 1 at the start of each of the thread's slots, down to 0. `TSET n`
   then `TWAIT`: the instruction after `TWAIT` runs exactly `n + 1` slots after `TSET`, unless
   the code in between takes longer. `WAIT n` takes `n + 1` slots plus its delay field.
5. `CFG`/`CFGI`, `TX`, `RX` and `TRX` reach the thread's LCU one cycle after the instruction
   runs (a pipeline register between decode and the LCU). Taking a received word is immediate.
   Threads act only every 4 cycles, so this costs nothing but one cycle of latency.
6. Nothing another thread does can change when a thread's instructions run. The only shared
   resources (queues, events, memory, pins) are touched by one thread per cycle, by
   construction. `tests/test_system.py::test_timing_independent_of_other_threads` checks this,
   and `formal/core_isolation.sby` proves it for the RTL.

## 4. Encoding

```
 31      26 25   22 21  19 18  16 15                             0
+----------+-------+------+------+--------------------------------+
|    op    |   d   |  a   |  b   |              imm               |
+----------+-------+------+------+--------------------------------+
```
`a` is usually the destination register `rd` and `b` the source `rs`. Branch targets are
`imm[8:0]`.

| Format | Fields |
|---|---|
| RI | `a`=rd, `imm`=value |
| RRI | `a`=rd, `b`=rs, `imm`=value |
| RRR | `a`=rd, `b`=rs, `imm[2:0]`=rt |
| T | `imm[8:0]`=target |
| RT / RRT | `a`=rd, (`b`=rs), `imm[8:0]`=target |
| RIT | `a`=rd, `imm[15:9]`=7-bit value, `imm[8:0]`=target |
| RBT | `a`=rd, `imm[12:9]`=bit, `imm[8:0]`=target |
| PT | `imm[13:9]`=pin, `imm[8:0]`=target |
| QT | `imm[11:9]`=queue, `imm[8:0]`=target |
| PV | `imm[4:0]`=pin, `imm[5]`=value |
| RPW | `a`=reg, `imm[4:0]`=first pin, `imm[8:5]`=width − 1 |
| WP | `imm[4:0]`=pin, `imm[5]`=level, `imm[6]`=use timer as timeout |
| TXF / RXF / TRXF | `a`=rd, `b`=rs, `imm[3:0]`=bits − 1, `imm[4]`=timeout (RX, TRX) |
| MEM | `a`=data reg, `b`=address reg, `imm[9:1]`=offset, `imm[0]`=half (0 = bits 15:0) |
| CAP | `b`=pin-mask reg, `imm[8:0]`=start address |
| PLAY | `a`=count reg, `b`=address reg, `imm`=pin mask (p0–p15) |

## 5. Instructions

| Op | Mnemonic | Format | Operation |
|---|---|---|---|
| 00 | `NOP` | – | |
| 01 | `HALT` | – | thread stops; host can restart it |
| 02 | `LI rd, imm` | RI | rd = imm |
| 03/04 | `EVSET n` / `EVCLR n` | | set / clear event flag n |
| 05 | `EVWAIT n [, level]` | | block until flag n == level (default 1) |
| 06/07 | `LDM rd, rs, off, half` / `STM rd, rs, off, half` | MEM | 16-bit load/store to data memory word `rs + off` |
| 08–0F | `ADDI SUBI ANDI ORI XORI SHLI SHRI REVI rd, rs, imm` | RRI | rd = rs op imm |
| 10–17 | `ADD SUB AND OR XOR SHL SHR REV rd, rs, rt` | RRR | rd = rs op rt |
| 18 | `JMP t` | T | |
| 19 | `CALL t` | T | link = pc + 1 |
| 1A | `RET` | – | pc = link |
| 1B | `DJNZ rd, t` | RT | rd −= 1; branch if rd ≠ 0 |
| 1C–1F | `BEQ BNE BLT BGE rd, rs, t` | RRT | compare rd with rs (unsigned) |
| 20/21 | `BEQI BNEI rd, k, t` | RIT | compare rd with k (0–127) |
| 22/23 | `BBS BBC rd, bit, t` | RBT | branch if bit set / clear |
| 24/25 | `BPS BPC pin, t` | PT | branch if pin high / low |
| 26 | `BTZ t` | T | branch if timer == 0 |
| 27 | `BQE q, t` | QT | branch if queue q is empty (would block `PULL`) |
| 28 | `PSET pin, v` | PV | pin output register = v |
| 29 | `POE pin, v` | PV | pin output enable = v (open drain: out 0, OE selects low / released) |
| 2A | `OUTP rs, base, width` | RPW | write `width` output registers from rs |
| 2B | `INP rd, base, width` | RPW | read `width` pins |
| 2C | `WAITP pin, level [, timeout]` | WP | block until pin == level (or timer == 0 if timeout = 1) |
| 2D | `OEP rs, base, width` | RPW | write `width` output enables |
| 30/31 | `WAIT imm` / `WAITR rs` | | take imm (rs) extra slots |
| 32/33 | `TSET imm` / `TSETR rs` | | timer = imm (rs) |
| 34 | `TWAIT` | – | block until timer == 0 |
| 35 | `GETS rd, idx` | | read a status value (section 8) |
| 36 | `CAP rs, base` | CAP | start capturing pins in mask rs at address base |
| 37 | `CAPSTOP` | – | stop capture and replay |
| 38/39 | `CFGI idx, imm` / `CFG idx, rs` | | write LCU configuration register idx (section 6) |
| 3A | `TX rs, n` | TXF | queue n bits of rs for transmit; blocks only if a word is already waiting |
| 3B | `RX rd, n [, t]` | RXF | receive n bits into rd; t = 1: give up when the timer reaches 0 |
| 3C | `TRX rd, rs, n [, t]` | TRXF | send n bits of rs and receive n bits at once (SPI, I2C, CAN readback); t as for `RX` |
| 3D | `PUSH q, rs` | | q = 0–3 channel, 4 = this thread's host-out FIFO |
| 3E | `PULL rd, q` | | q = 0–3 channel, 4 = this thread's host-in FIFO |
| 3F | `PLAY ra, rb, mask` | PLAY | replay ra entries from address rb on the pins in mask |

ALU notes: arithmetic wraps at 16 bits. `SHL`/`SHR` by 16 or more give 0. `REV rd, rs, n`
returns the low n bits of rs in reverse order (for converting between LSB-first wire order
and MSB-first CRCs).

Assembler conveniences: `add r1, r2, r3` and `add r1, r2, 5` pick the register or immediate
form; `mov rd, rs`; `beq rd, 5, t` becomes `BEQI`; `cfg MODE, 0x1234` becomes `CFGI`;
`wait r3` becomes `WAITR`; `tset r3` becomes `TSETR`.

## 6. Line-coding unit

### Configuration registers (`CFG idx, …`)

| idx | Name | Contents |
|---|---|---|
| 0 | `PINS` | `[4:0]` data out pin, `[9:5]` data in pin, `[14:10]` clock pin, `[15]` ESTART |
| 1 | `BRD` | clock cycles per bit (minimum 2; smaller values become 2) |
| 2 | `MODE` | see below; writing MODE resets NRZI levels and stuffing counters and cancels any transfer |
| 3/4 | `POLY_LO` / `POLY_HI` | CRC polynomial (bit k = coefficient of x^k; leading term implied) |
| 5/6 | `INIT_LO` / `INIT_HI` | CRC initial value; writing `INIT_LO` loads it into the CRC register |
| 7 | `AUX` | `[5:0]` CRC width (1–32), `[8]` RXCONT, `[9]` SEAMLESS, `[10]` RESYNC |

`MODE` bits:

| Bit(s) | Name | Meaning |
|---|---|---|
| 0 | `MSB` | MSB first (else LSB first) |
| 1 | `CLK` | drive a clock on the clock pin |
| 2, 3 | `CPOL`, `CPHA` | SPI clock polarity and phase. In an unclocked mode bit 2 is `DIFF`: the clock pin carries the complement of the data pin while the data pin is driven (a differential pair: USB D+/D−, 10BASE-T TD+/TD−), open drain if `ODC`. With `DIFF`, bit 3 is `EOP`: when a TX ends and no next word is queued, the pair goes on with a USB end of packet (two bit times with both pins low, SE0, then one bit time of J: the data pin at its idle level, the other pin opposite), then lets go |
| 5:4 | code | 0 NRZ, 1 `NRZI` (0 = transition), 2 `MANCH` (1 = low→high) |
| 7:6 | stuff | 0 off (3 reserved, also off), 1 `STUFF_ONES` (insert 0 after K ones: USB), 2 `STUFF_EQUAL` (insert complement after K equal bits: CAN) |
| 10:8 | K | stuffing run length |
| 11 | `CRC` | feed every data bit (not stuffed bits) through the CRC |
| 12, 13 | `ODD`, `ODC` | data pin / clock pin open drain |
| 14 | `STRETCH` | clocked mode: wait at each clock release until the clock pin reads high (I2C) |
| 15 | `INV` | invert data on the wire, both directions |

### Bit timing

A `TX`/`RX`/`TRX` executed in cycle `e` reaches the LCU in cycle `e + 1`. If the LCU is idle the
transfer starts then, and its first bit is on the pins from cycle `e + 2`. Each bit lasts `BRD`
cycles. With `h = BRD/2` and `q = BRD/4` (rounded down):

- **Unclocked** (UART, USB, CAN, Ethernet): data changes at the start of each bit (Manchester:
  first half `!b`, second half `b`). Receive samples at offset `h` (Manchester: `h + q`).
- **Clocked** (SPI, I2C, JTAG): the clock is idle for offsets `[0, h)` and active for
  `[h, BRD)` (CPHA = 0), or the other way round (CPHA = 1). Data changes at offset `q`, a
  quarter bit after the clock edge, which gives hold time. Data is sampled at offset `h`.
- **Short bits**: unclocked modes work down to `BRD` = 2, where a Manchester half bit is one
  cycle (10BASE-T at a 20 MHz clock). Clocked modes need `BRD` ≥ 4: below that `q` is 0 and
  the data changes on the same cycle as the clock edge.
- **EOP**: the end of packet is part of the transfer, so the LCU stays busy until the J bit
  ends, and the NRZI level and stuffing count start again from J for the next packet.
- **DIFF**: see `MODE` bit 2. Both pins of the pair are released together at the end of the
  transfer, and the pin registers take over (for example both low: no voltage across the pair).
- **STRETCH**: at offset `h` the LCU releases the clock and waits until the clock pin reads
  high. Because of the output register and the synchroniser, each bit is at least 3 cycles
  longer than `BRD`.
- **Back-to-back `TX`**: the LCU holds one word while it shifts another, so consecutive words
  follow with no gap. Bit stuffing carries across words, and a stuff bit due after a word's
  last bit is sent before the word ends.
- **ESTART** (`PINS[15]`): a receive waits for a falling edge on the data-in pin and counts it
  as offset 0. The edge is seen 2 cycles late and samples are read 2 cycles late, so samples
  land exactly on bit centres. An ESTART receive ends at its last sample, half a bit early, so
  the next start edge isn't missed.
- **RXCONT**: after each received word the LCU re-arms by itself and keeps one finished word in
  a buffer; `RX` takes it. A second word arriving before `RX` takes the first sets the
  overrun flag. Without SEAMLESS each word waits for its own ESTART edge (UART). With SEAMLESS
  the bit clock keeps running from word to word (USB, Ethernet).
- **RESYNC**: during an unclocked NRZ/NRZI receive, every data edge restarts the bit phase.
  An edge in the first half of a bit restarts the current bit; an edge in the second half ends
  it. The receiver then follows a transmitter whose clock is a few percent off.
  `test_usb_rx_needs_resync` shows the same 2% error failing without it.
- **TRX**: the timeline follows the transmitted bits. A sample is taken for every data bit and
  none for stuff bits.

### Timeouts and cancelling

A device that never answers must not hang a thread. With the timeout flag (`rx r1, 8, 1`),
`RX`/`TRX` stop waiting when the thread's timer reaches 0: the transfer is cancelled, `rd` keeps
its old value, and the program tests `BTZ`. The usual pattern is `tset N` before the `RX`.
Writing `MODE` also cancels whatever the LCU is doing.

### CRC

The CRC register shifts left: `fb = crc[w−1] ^ bit; crc = (crc << 1) & mask; if fb: crc ^= poly`,
fed in wire order. This is the standard MSB-first CRC when bits go out MSB first
(CRC-16/XMODEM, CRC-16/CCITT-FALSE, CRC-8, SD-card CRC-7). For LSB-first protocols (USB,
Ethernet) the register holds the bit-reverse of the usual reflected CRC. Reverse it with `REV`
and complement as the protocol requires. Tests check USB CRC5 and Ethernet CRC-32
(`0xCBF43926` for "123456789").

## 7. Capture and replay

- `CAP rs, base`: start capturing the pins in mask `rs` (p0–p15) into data memory from `base`.
  The first entry is `{pins, 0}`. After that, every change, or 65,535 cycles without one,
  writes `{pins[15:0], cycles since the previous entry}`. Capture stops at the end of memory
  and sets `CAPFULL`.
- `PLAY ra, rb, mask`: drive the pins in `mask` from `ra` entries starting at `rb`. `PLAY` in
  cycle `e` reads entry 0 from the SRAM and applies it in `e + 1` (on the pins from `e + 2`).
  Entry k is applied `dt_k` cycles after entry k − 1 (a `dt` of 0 counts as 1), so recorded
  timing comes back exact to the cycle. The last value stays on the pins until `CAPSTOP`, `CAP`
  or another `PLAY`. `PLAY` with a count of 0 drives nothing.
- Capture and replay share the single-port memory, so starting one stops the other.
  `LDM`/`STM` block while either is running.
- A thread can edit a recording between capture and replay (`test_capture_edit_replay` moves a
  captured signal to another pin), or write a waveform from scratch.

## 8. Status values (`GETS rd, idx`)

| idx | Name | Value |
|---|---|---|
| 0 | `TID` | thread number |
| 1 | `TIMER` | this thread's timer |
| 2/3 | `CRC_LO` / `CRC_HI` | this thread's CRC register |
| 4 | `CAPPTR` | next capture address (= entries written, when started at 0) |
| 5 | `STATUS` | bit 0 capturing, 1 replaying, 2 capture full, 3 own LCU busy, 4 stuffing error, 5 RX overrun |
| 6/7 | `PINS_LO` / `PINS_HI` | synchronised pins 15:0 / 19:16 |
| 8/9 | `CYC_LO` / `CYC_HI` | free-running cycle counter |
| 10 | `EVENTS` | event flags |

## 9. Host interface (draft; frozen with the RTL in week 2)

SPI target, mode 0, MSB first, on `ui_in[0]` CS, `ui_in[1]` SCK, `ui_in[2]` MOSI, `uo_out[0]`
MISO. Every transaction starts with a command byte.

| Cmd | Arguments → reply | Action |
|---|---|---|
| 01 / 02 | addr16, words… | write / read program memory (auto-increment; threads stopped) |
| 03 / 04 | addr16, words… | write / read data memory |
| 10 | mask8 | run mask: threads in the mask run, the others pause |
| 11 | thread, addr16 | set a thread's PC |
| 12 | mask8 | single-step: each thread in the mask runs one instruction |
| 20 | thread, words16… | push to the thread's host-in FIFO (reply: free space) |
| 21 | thread → {valid, word16}… | pop from the thread's host-out FIFO |
| 30 | → run, halted, events, FIFO levels | status |
| 31 | thread → pc, r0–r7, timer, state | debug read |
| 40 | out20, oe20 | write pin registers before the threads start (safe defaults) |
| 50 | set8, clear8 | change event flags |
