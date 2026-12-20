; SPI controller, any mode, MSB first.
; Host protocol (thread 0): cycles per bit, SPI mode (0..3), then commands:
;   n, byte1 .. byte_n   -> one transaction with CS low; returns n received bytes
.include "pins.inc"
.equ CS   UIO3                      ; bidirectional: floats at reset, so a pull-up keeps CS high
.equ SCK  OUT2
.equ MOSI OUT3
.equ MISO IN3

.entry 0 spi

spi:
    pset  CS, 1
    poe   CS, 1
    pull  r1, HOST
    cfg   BRD, r1
    pull  r1, HOST                  ; mode: bit 0 = CPHA, bit 1 = CPOL
    li    r2, MSB | CLK
    bbc   r1, 0, no_cpha
    or    r2, r2, CPHA
no_cpha:
    bbc   r1, 1, no_cpol
    or    r2, r2, CPOL
    pset  SCK, 1                    ; clock idles high in modes 2 and 3
no_cpol:
    cfg   MODE, r2
    cfg   PINS, pins(MOSI, MISO, SCK)
cmd:
    pull  r3, HOST                  ; byte count
    pset  CS, 0 [3]                 ; CS setup time: 4 slots
byte:
    pull  r4, HOST
    trx   r5, r4, 8
    push  HOST, r5
    djnz  r3, byte
    pset  CS, 1 [3]
    jmp   cmd
