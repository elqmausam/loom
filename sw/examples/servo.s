; Four RC servos, one per thread, all running the same code. Each thread finds its own pin
; from its thread number and makes its pulse with its LCU: two bits of a 1-1 pattern, each
; half the pulse long, so the pulse is exact to two clock cycles (60 ns). The four outputs
; can't disturb each other's timing: that is the barrel's guarantee.
;   servo t = OUT1 + t (t = 0..3)
; Host protocol, each thread: pulse widths in microseconds (500-2500). A new width is used
; from the next 20 ms frame; until the first one arrives the output stays low.
.include "pins.inc"

.entry 0 servo
.entry 1 servo
.entry 2 servo
.entry 3 servo

servo:
    gets  r1, TID
    add   r1, r1, OUT1
    cfg   PINS, r1                  ; this thread's servo pin
    cfg   MODE, NRZ
    pull  r1, HOST                  ; first width
new:
    ; BRD = half the pulse in clock cycles = us * 16.667 = us * 16 + (2 us) / 3
    shl   r2, r1, 4
    shl   r3, r1, 1
    li    r4, 0                     ; (2 us) / 3 by subtraction: at most 1667 rounds
div:
    li    r5, 3
    blt   r3, r5, divd
    sub   r3, r3, 3
    add   r4, r4, 1
    jmp   div
divd:
    add   r2, r2, r4
    cfg   BRD, r2
frame:
    li    r6, 3
    tx    r6, 2                     ; the pulse: high for two bit times
    li    r6, 4                     ; 20 ms frame: 4 x 5 ms
f5: tset  41665
    twait
    djnz  r6, f5
    bqe   HOST, frame
    pull  r1, HOST
    jmp   new
