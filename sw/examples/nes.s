; NES / Famicom controller reader (the console side). LATCH = OUT2, CLOCK = OUT3, DATA = IN3.
; A 12 us latch pulse makes the pad load its 8 buttons and show A; then 8 clock pulses of
; 12 us each (low 6 us, high 6 us) read A, B, Select, Start, Up, Down, Left, Right. The pad
; shifts on the rising edge, so the LCU samples on the falling one: SPI mode 2 (CPOL 1,
; CPHA 0), MSB first. Buttons are active low on the wire.
; Host protocol (thread 0): BRD (one clock period in cycles; 400 at 33.3 MHz = 12 us), then any
; word reads the pad once. Reply: the button byte, bit 0 = A ... bit 7 = Right, 1 = pressed.
.include "pins.inc"
.equ LATCH OUT2
.equ PCLK  OUT3
.equ DATA  IN3

.entry 0 nes

nes:
    pset  LATCH, 0
    pset  PCLK, 1
    poe   LATCH, 1
    poe   PCLK, 1
    pull  r1, HOST                  ; BRD
    cfg   BRD, r1
    cfgi  PINS, pins(31, DATA, PCLK)    ; no data out
    cfgi  MODE, CLK | CPOL | MSB
    shr   r7, r1, 2                 ; one clock period in slots: the latch pulse length
    sub   r7, r7, 1
read:
    pull  r2, HOST
    pset  LATCH, 1
    tset  r7
    twait
    pset  LATCH, 0
    tset  r7                        ; wait half a period before the first clock, as a console does
    twait
    rx    r3, 8                     ; MSB first: A is bit 7
    rev   r3, r3, 8                 ; A in bit 0
    xor   r3, r3, 0xFF              ; pressed = 1
    push  HOST, r3
    jmp   read
