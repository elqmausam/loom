<!---
This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

LOOM is a small processor built for bit-banging protocols. Four hardware threads take turns in
one pipeline, one instruction each every 4 clock cycles, so a thread's timing is exact and never
depends on what the other threads do. Each thread has a line-coding unit that shifts bits in and
out at a programmable rate, with an optional clock pin (SPI, I2C, JTAG), NRZI and Manchester line
codes, USB- and CAN-style bit stuffing, and a CRC of any polynomial up to 32 bits. A
capture/replay engine records pin changes with cycle timestamps into a 512-word memory and can
play them back exactly.

Programs (512 x 32-bit words) are loaded over an SPI host port. Threads talk to the host and to
each other through small FIFOs. See `docs/architecture.md` and `docs/isa.md` in the repository
for the architecture and the full instruction set; `sw/` holds the assembler, the cycle-exact
Python model and 40 example protocols (UART, SPI, I2C, USB full and low speed, 10BASE-T Ethernet,
CAN, MDIO, HDMI-CEC, USB Power Delivery and more, plus four protocols at once).

## How to test

Clock the design at up to 36.4 MHz (the build target; the examples use 33.3 MHz) and drive the host SPI port (mode 0, SCK up
to clk/10) from the demo board's RP2350:

1. `01 00 00 <words>`: write the program, assembled with `python3 -m loom.asm prog.s --json p.json`.
2. `11 <thread> <pc hi> <pc lo>`: set each thread's start address.
3. `10 <mask>`: start the threads.
4. `20 <thread> <words>` / `21 <thread> 00 ...`: send words to a thread and read its replies.
5. `30` returns status; its 7th reply byte is `0x4C` ('L').

For example, `sw/examples/uart.s` sends the bytes it is given as UART 8N1 on `uio[2]` and
receives on `ui[3]`; `sw/examples/i2c.s` is an I2C controller on `uio[0]` (SCL) and `uio[1]`
(SDA); `sw/examples/ws2812.s` drives a NeoPixel strip on `uo_out[6]`; `sw/examples/onewire.s`
is a 1-Wire controller on `uio[4]`. More programs, each with its pins and host words in its
header comment: CAN 2.0A transmit (`can.s`, `uio[1]`), LIN (`lin.s`, `uo_out[2]`), Modbus RTU
(`modbus.s`, TX `uo_out[1]`, driver enable `uo_out[7]`), DMX512 (`dmx512.s`, `uo_out[3]`),
DShot600 (`dshot.s`, `uo_out[4]`), NEC infrared (`nec.s`, `uo_out[5]`), Wiegand (`wiegand.s`,
`uio[5]`, `uio[6]`), PS/2 keyboard (`ps2kbd.s`, `uio[3]`, `uio[4]`) and a quadrature encoder
input (`quadrature.s`, `ui[4]`, `ui[5]`). Debug and target modes: SWD host (`swd.s`, SWCLK `uo_out[1]`, SWDIO
`uio[0]`), JTAG host (`jtag.s`, TCK/TMS/TDI `uo_out[2..4]`, TDO `ui[3]`), I²C target
(`i2c_target.s`, SCL `uio[6]`, SDA `uio[7]`), SPI target (`spi_target.s`, CS/SCK/MOSI
`ui[3..5]`, MISO `uo_out[1]`). Buses: SBUS in (`sbus.s`, `ui[6]`), MIDI in/out (`midi.s`,
`ui[7]`, `uo_out[6]`), DALI (`dali.s`, `uio[2]`), SENT (`sent.s`, `uo_out[7]`), SDI-12
(`sdi12.s`, `uio[1]`, bus pulled to marking). Sensors and outputs: DHT22 (`dht22.s`, `uio[5]`),
HC-SR04 (`sr04.s`, TRIG `uo_out[2]`, ECHO `ui[6]`), RC5 and Sony SIRC infrared (`rc5.s`,
`sirc.s`, `uo_out[5]`), four servos (`servo.s`, `uo_out[1..4]`). From the held-out draw: DSI (`dsi.s`, `uio[2]`), I²S
(`i2s.s`, SCK/WS/SD `uo_out[2..4]`), SD card in SD mode (`sdcard.s`, CLK `uo_out[2]`, CMD
`uio[0]`), AVR PDI (`avr_pdi.s`, PDI_CLK `uo_out[2]`, PDI_DATA `uio[0]`). 10BASE-T transmit
(`eth10_tx.s`, TD+ `uo_out[4]`, TD− `uo_out[5]`, clock 20 or 40 MHz). USB transmit (`usb_tx.s`,
D+ `uio[0]`, D− `uio[1]`; full speed at 36 or 48 MHz, low speed at any clock). `test/test.py` shows the whole host sequence, and
`host/loom_board.py` does the same from the demo board's RP2350 in MicroPython.

## External hardware

Pull-up resistors on the `uio` pins used for I2C (open drain), and on any `uio` pin used as an
idle-high output (SPI CS, UART TX), so it stays high while the chip resets.

Optional: a WS2812 / NeoPixel strip on `uo_out[6]`, a 1-Wire device (e.g. DS18B20) on `uio[4]`
with a 4.7 kΩ pull-up. CAN, LIN, Modbus (RS-485), DMX512, DALI and SDI-12 need their usual transceiver or interface.
