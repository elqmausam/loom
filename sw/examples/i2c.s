; I2C controller (100/400 kHz class), open drain, clock stretching supported.
; Host protocol (thread 0): first word = cycles per SCL period, then per transaction:
;   header = addr7<<1 | rw  |  len<<8  |  0x8000 for "repeated start, no STOP"
;   write: len data bytes follow.
; Replies: each byte read, then a status word 0x8000 | code
;   code 0 = OK, 1 = address NACK, 2 = data NACK
.include "pins.inc"
.equ SCL UIO0
.equ SDA UIO1

.entry 0 i2c

i2c:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(SDA, SDA, SCL)
    cfg   MODE, MSB | CLK | ODD | ODC | STRETCH
    pset  SCL, 0                    ; open drain: out = 0, OE chooses low or released
    pset  SDA, 0
    poe   SCL, 0
    poe   SDA, 0
    shr   r7, r1, 3                 ; half an SCL period, in slots (4 cycles each)
txn:
    pull  r2, HOST
    poe   SDA, 1                    ; START: SDA falls while SCL is high
    waitr r7
    poe   SCL, 1
    poe   SDA, 0                    ; release SDA while SCL is low
    and   r3, r2, 0xFF
    shl   r3, r3, 1
    or    r3, r3, 1                 ; release SDA for the ACK bit
    trx   r4, r3, 9
    bbs   r4, 0, nack_addr
    shr   r5, r2, 8
    and   r5, r5, 0x7F              ; length
    bbs   r2, 0, rd_loop
wr_loop:
    beq   r5, 0, ok
    pull  r3, HOST
    shl   r3, r3, 1
    or    r3, r3, 1
    trx   r4, r3, 9
    bbs   r4, 0, nack_data
    sub   r5, r5, 1
    jmp   wr_loop
rd_loop:
    beq   r5, 0, ok
    sub   r5, r5, 1
    li    r3, 0x1FE                 ; release 8 data bits, ACK (drive 0) in the 9th
    bne   r5, 0, rd_ack
    li    r3, 0x1FF                 ; last byte: NACK
rd_ack:
    trx   r4, r3, 9
    shr   r4, r4, 1
    push  HOST, r4
    jmp   rd_loop
ok:
    li    r6, 0x8000
    jmp   finish
nack_addr:
    li    r6, 0x8001
    jmp   finish
nack_data:
    li    r6, 0x8002
finish:
    bbs   r2, 15, rstart
    poe   SDA, 1                    ; STOP: SDA low, release SCL, then release SDA
    waitr r7
    poe   SCL, 0
    waitp SCL, 1                    ; a target may still hold SCL low
    waitr r7
    poe   SDA, 0
    waitr r7
    push  HOST, r6
    jmp   txn
rstart:
    waitr r7                        ; SDA already released; release SCL for a repeated START
    poe   SCL, 0
    waitp SCL, 1
    waitr r7
    push  HOST, r6
    jmp   txn
