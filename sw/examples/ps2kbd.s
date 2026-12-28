; PS/2 keyboard: LOOM pretends to be a keyboard and types scancodes into a PC or a
; microcontroller with a PS/2 port. The device drives the clock (here 12.5 kHz) and both
; lines are open drain. A byte: start 0, 8 data bits LSB first, odd parity, stop 1; the host
; reads each bit on the falling clock edge.
; The line-coding unit's clocked mode makes the clock and the data timing (clock idle high,
; data changes a quarter bit before the falling edge); firmware only adds the parity.
; Before each byte the program waits until the host isn't holding the clock low (inhibit).
; Host protocol (thread 0): first word = clock cycles per PS/2 clock period (2667 at
; 33.3 MHz = 80 us), then scancodes, one per word. Replies 0x8000 after each byte.
.include "pins.inc"
.equ CLKPIN  UIO3
.equ DATAPIN UIO4

.entry 0 ps2

ps2:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(DATAPIN, DATAPIN, CLKPIN)
    cfg   MODE, CLK | CPOL | ODD | ODC          ; LSB first, idle-high clock, open drain
    pset  CLKPIN, 0
    pset  DATAPIN, 0
    poe   CLKPIN, 0
    poe   DATAPIN, 0
key:
    pull  r2, HOST
    and   r2, r2, 0xFF
    ; odd parity: 1 if the byte has an even number of ones
    li    r3, 1
    mov   r4, r2
    li    r5, 8
par:
    xor   r3, r3, r4
    shr   r4, r4, 1
    djnz  r5, par
    and   r3, r3, 1
    ; frame = stop | parity | data | start, sent LSB first
    shl   r0, r2, 1
    shl   r3, r3, 9
    or    r0, r0, r3
    or    r0, r0, 0x400
    waitp CLKPIN, 1                 ; host not inhibiting
    tx    r0, 11
drain:
    gets  r1, STATUS
    bbs   r1, 3, drain
    tset  1666                      ; 200 us idle between bytes
    twait
    li    r1, 0x8000
    push  HOST, r1
    jmp   key
