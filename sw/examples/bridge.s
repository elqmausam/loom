; Four protocols at once:
;   thread 0: UART receiver (IN3) -> copies every byte to channels 0 and 1
;   thread 1: channel 0 -> SPI write, one byte per CS frame
;   thread 2: heartbeat square wave on OUT5, period exactly 2 x 25 slots
;   thread 3: channel 1 -> I2C write of each byte to register 0x00.. of target 0x50
; Host: thread 0 gets cycles per UART bit; thread 1 SPI cycles per bit;
;       thread 3 I2C cycles per SCL period.
.include "pins.inc"
.equ RXPIN IN3
.equ CS UIO3
.equ SCK OUT2
.equ MOSI OUT3
.equ MISO IN4
.equ HB OUT5
.equ SCL UIO0
.equ SDA UIO1

.entry 0 uart_rx
.entry 1 spi_tx
.entry 2 heartbeat
.entry 3 i2c_tx

uart_rx:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(0, RXPIN, 0, 1)
    cfg   AUX, RXCONT
u1: rx    r2, 10
    bbs   r2, 0, u1
    shr   r2, r2, 1
    and   r2, r2, 0xFF
    push  0, r2
    push  1, r2
    jmp   u1

spi_tx:
    pset  CS, 1
    poe   CS, 1
    pull  r1, HOST
    cfg   BRD, r1
    cfg   MODE, MSB | CLK
    cfg   PINS, pins(MOSI, MISO, SCK)
s1: pull  r2, 0
    pset  CS, 0 [1]
    trx   r3, r2, 8
    pset  CS, 1 [1]
    jmp   s1

heartbeat:
    li    r1, 0
h1: twait
    tset  24                        ; with TWAIT's own slot: 25 slots per half period
    xor   r1, r1, 1
    outp  r1, HB, 1
    jmp   h1

i2c_tx:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(SDA, SDA, SCL)
    cfg   MODE, MSB | CLK | ODD | ODC | STRETCH
    pset  SCL, 0
    pset  SDA, 0
    poe   SCL, 0
    poe   SDA, 0
    shr   r7, r1, 3
    li    r6, 0                     ; register pointer
i1: pull  r2, 1
    poe   SDA, 1                    ; START
    waitr r7
    poe   SCL, 1
    poe   SDA, 0
    li    r3, (0x50 << 2) | 1       ; address + write, ACK bit released
    trx   r4, r3, 9
    shl   r3, r6, 1
    or    r3, r3, 1
    trx   r4, r3, 9                 ; register pointer
    shl   r3, r2, 1
    or    r3, r3, 1
    trx   r4, r3, 9                 ; data
    poe   SDA, 1                    ; STOP
    waitr r7
    poe   SCL, 0
    waitp SCL, 1
    waitr r7
    poe   SDA, 0
    add   r6, r6, 1
    jmp   i1
