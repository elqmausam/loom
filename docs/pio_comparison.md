# LOOM and the RP2040 PIO, measured

The RP2040's PIO is the closest thing to LOOM that people actually use: small state machines
that run exact-timing programs next to a CPU. This page compares them protocol by protocol,
using real PIO programs rather than guesses, and says where PIO is better.

Every PIO figure is counted from published code:

- [raspberrypi/pico-examples](https://github.com/raspberrypi/pico-examples) (the official
  examples), commit `0d62f75`
- [can2040](https://github.com/KevinOConnor/can2040), the CAN bus implementation for RP2040
  used by Klipper, commit `2988d4f`
- [Pico-PIO-USB](https://github.com/sekigon-gonnoc/Pico-PIO-USB), the USB host/device on PIO,
  commit `619cbf2`
- [debugprobe](https://github.com/raspberrypi/debugprobe), Raspberry Pi's own SWD debug probe
  firmware, commit `262f962`

`docs/pio_compare/run.sh` fetches those commits, counts every PIO program with
`count_pio.py` (cross-checked against Adafruit's `adafruit_pioasm` assembler where it accepts
the file), and assembles the LOOM examples. Running it reproduces every number in the table.

## The budgets

| | RP2040 PIO | LOOM |
|---|---|---|
| Program memory | 32 instructions per PIO block, shared by its 4 state machines; 2 blocks (RP2350: 3) | 512 words, shared by 4 threads |
| Engines | 8 state machines | 4 threads |
| Instruction rate | 1 per cycle per state machine, at the system clock (125 MHz default) | 1 per 4 cycles per thread: 8.3 M/s each at 33.3 MHz |
| Arithmetic | no add or XOR: decrement X/Y, compare X≠Y, invert, bit-reverse, shift in/out | add, subtract, logic, shifts, compare-and-branch |
| Bit-level hardware | shift registers, side-set | per-thread line-coding unit: NRZI, Manchester, bit stuffing, CRC up to 32 bits, open drain, clocked modes |
| Who does the rest | the RP2040's ARM cores | LOOM itself; the host only sends payload |

## Protocol by protocol

"Words" is program size: PIO instructions loaded into a PIO block, or LOOM's 32-bit words.
LOOM's count includes its whole program: talking to the host, framing, checksums and status
replies. PIO's count is only the PIO side; the CPU work is in the last column.

| Protocol | PIO words (state machines) | CPU still does, with PIO | LOOM words (threads) | Host does, with LOOM |
|---|---|---|---|---|
| UART TX + RX | 4 + 9 = 13 (2) | supply and collect bytes | 26 (2) | supply and collect bytes |
| SPI controller with CS | 9 (1) | supply bytes; clock phase is fixed per program | 21 (1) | supply bytes; mode chosen at run time |
| I²C controller | 18 (1) | builds start, stop and repeated start by feeding raw PIO instructions through the FIFO, checks NACK | 60 (1) | sends address, length, data; gets a status word |
| WS2812 | 4 (1) | supply 24-bit colours, time the reset gap | 39 (1) | write colours to data memory once |
| 1-Wire | 19 (1) | reset/presence, byte commands, ROM search | 53 (1) | command words |
| NEC IR transmit | 5 + 11 = 16 (2) | build the 32-bit frame | 55 (1) | address and command |
| Quadrature input | 24 (1), must sit at address 0 | read the count | 28 (1) | read the count |
| CAN 2.0 | **32 (4): a whole PIO block** | CRC-15, bit stuffing and unstuffing, frame parsing; up to ~25 % of one 125 MHz core on a saturated 1 Mbit/s bus, and it needs low interrupt latency with its code in RAM (can2040's own documentation) | 66 (1), **transmit only** | identifier, length, data; gets ACK / no ACK |
| SWD host (ARM debug) | 11 (1) | builds the request and its parity, checks ACK, turnarounds, data parity (`sw_dp_pio.c`) | 76 (1) | request, data; gets ACK and data, parity checked |
| USB line coding | **5 + 10 + 17 = 32 (3): a whole PIO block** | bit stuffing on transmit, CRC-5 / CRC-16, packets | 16 (2) | bytes |

## What the numbers say

**Where PIO is better.**

- **Simple protocols are tiny on PIO.** A UART transmitter is 4 instructions and WS2812 is 4.
  When the job is a shift register with exact timing, PIO does it with almost nothing, and the
  ARM core next to it is free for the rest.
- **PIO is much faster.** A state machine runs an instruction every cycle at the system clock;
  a LOOM thread runs one every 4 cycles at 33.3 MHz, about 15 times slower. Pico-PIO-USB does
  USB full speed (12 Mbit/s); LOOM's shortest bit is 2 cycles (60 ns at 33.3 MHz), but a
  12 Mbit/s bit is 83.3 ns, which at 33.3 MHz is not a whole number of cycles, so LOOM does
  USB low speed (1.5 Mbit/s) and leaves full speed to a 48 MHz clock that the slow corner may
  not reach. The PIO quadrature decoder also follows far faster edges than
  LOOM's polling loop, which is tested to edges 1.5 µs apart.
- **The PIO versions do more in places.** can2040 receives, arbitrates and acknowledges;
  LOOM's CAN example only transmits and checks for an ACK. Pico-PIO-USB is a full USB stack;
  LOOM's `usb_phy.s` is only the line coding.

**Where LOOM is better.**

- **The protocols with real framing fill a PIO block and still need the CPU.** CAN and USB
  each take all 32 instruction slots of a PIO block, and both leave bit stuffing and the CRC
  to the ARM core. For CAN that is up to a quarter of a core, with interrupt-latency rules the
  rest of the firmware has to respect. On LOOM, stuffing is done by the line-coding unit and
  the CRC by the thread, so the host sends only the payload. CAN plus USB line coding is 82 of
  LOOM's 512 words and two of its four threads; on an RP2040 the two take both PIO blocks.
- **Arithmetic stays next to the pins.** LIN's checksum, Modbus's CRC-16, CAN's CRC-15,
  Wiegand's parity bits: on PIO all of this goes back to the CPU, because PIO has no
  add or XOR. On LOOM each is a few instructions in the same thread that drives the
  pin, with the same exact timing.
- **Errors are reported, not ignored.** The official PIO quadrature decoder treats a jump of
  two states (a missed edge) as "no change". LOOM's decoder counts those and reports them.
- **The program memory is 16 times a PIO block's (8 times both blocks together).** 512 words is room for several of the protocols
  above at once. With 32 slots per block, PIO users often have to choose.

## What this comparison is not

- It counts program size and where the work happens. It does not measure power, area or cost;
  an RP2040 is a whole microcontroller and LOOM is a corner of a Tiny Tapeout chip.
- LOOM's word counts include host handling and framing that the PIO programs leave to C code,
  so on small protocols the comparison flatters PIO, and on CAN and USB it flatters LOOM a
  little (LOOM's examples do less).
- The PIO programs were not run here; their behaviour is as their authors document it. The
  LOOM programs are the ones tested in `sw/tests/` and on the RTL.
