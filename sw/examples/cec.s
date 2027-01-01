; HDMI-CEC initiator: sends a CEC message on the open-drain CEC line and reads the ACKs.
; CEC = uio[0] (the line has its 27 kohm pull-up on the HDMI side; LOOM only pulls it low).
; Timing from the HDMI 1.4 CEC specification: start bit low 3.7 ms of 4.5 ms; a data bit is
; 2.4 ms, low 0.6 ms for a 1 or 1.5 ms for a 0. Blocks are 8 bits MSB first, EOM (1 on the
; last block), ACK. For the ACK the initiator sends a 1 and samples the line at 1.05 ms: a
; follower that took the block holds it low, so a 0 there means acknowledged.
; The constants are for a 33.3 MHz clock (a slot is 120 ns).
; Host protocol (thread 0): per message, initiator << 4 | destination | bytes << 8 (0-14
; data bytes, the first is the opcode), then the bytes. Reply 0x8000 | one bit per block,
; bit k = 1 if block k (0 = the header) was acknowledged.
.include "pins.inc"
.equ CEC   UIO0
.equ LOW1  5000                     ; 0.6 ms
.equ LOW0  12500                    ; 1.5 ms
.equ BIT   20000                    ; 2.4 ms
.equ SLOW  30833                    ; 3.7 ms
.equ SBIT  37500                    ; 4.5 ms
.equ SAMP  8750                     ; 1.05 ms
.equ FREE  7                        ; signal-free time before a new message, in bit periods

.entry 0 cec

cec:
    pset  CEC, 0
    poe   CEC, 0                    ; released: the pull-up holds the line high
msg:
    pull  r1, HOST
    li    r6, FREE                  ; signal-free time (this initiator sends after an idle bus)
free:
    tset  BIT - 2
    twait
    djnz  r6, free
    poe   CEC, 1                    ; start bit
    tset  SLOW - 2
    twait
    poe   CEC, 0
    tset  SBIT - SLOW - 2
    twait
    shr   r4, r1, 8                 ; data bytes to come
    and   r4, r4, 15
    and   r2, r1, 0xFF              ; header block
    li    r7, 0                     ; ACK bits
    li    r5, 1                     ; this block's bit in r7
block:
    li    r6, 8
dbit:
    bbs   r2, 7, d1
    li    r3, LOW0 - 2
    call  sendbit
    jmp   dnext
d1: li    r3, LOW1 - 2
    call  sendbit
dnext:
    shl   r2, r2, 1
    djnz  r6, dbit
    li    r3, LOW1 - 2              ; EOM: 1 if no bytes follow
    bne   r4, 0, eom0
    call  sendbit
    jmp   ack
eom0:
    li    r3, LOW0 - 2
    call  sendbit
ack:
    poe   CEC, 1                    ; ACK slot: send a 1 and look at 1.05 ms
    tset  LOW1 - 2
    twait
    poe   CEC, 0
    tset  SAMP - LOW1 - 3
    twait
    bps   CEC, nack                 ; still high: nobody took it
    or    r7, r7, r5
nack:
    tset  BIT - SAMP - 3
    twait
    shl   r5, r5, 1
    beq   r4, 0, done
    sub   r4, r4, 1
    pull  r2, HOST                  ; next data block
    jmp   block
done:
    or    r7, r7, 0x8000
    push  HOST, r7
    jmp   msg

sendbit:                            ; low for r3 + 2 slots, then high for the rest of 2.4 ms
    poe   CEC, 1
    tset  r3
    twait
    poe   CEC, 0
    li    r0, BIT - 7
    sub   r0, r0, r3
    tset  r0
    twait
    ret
