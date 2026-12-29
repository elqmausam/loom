; Sony SIRC infrared remote code (12-bit version), 40 kHz carrier made in firmware.
; Pulse-width coded: a 2.4 ms start burst, then 12 bits LSB first, 7 command bits then 5
; address bits; each bit is a 0.6 ms space and a burst of 0.6 ms (0) or 1.2 ms (1).
; Frames start every 45 ms.
;   IR LED = OUT5
; Host protocol (thread 0): one word per frame: address << 8 | command. Reply 0x8000.
.include "pins.inc"
.equ IR OUT5

.entry 0 sirc

sirc:
    pset  IR, 0
cmd:
    pull  r1, HOST
    and   r2, r1, 0x7F              ; command, 7 bits
    shr   r3, r1, 8
    and   r3, r3, 0x1F
    shl   r3, r3, 7
    or    r2, r2, r3                ; address above it: 12 bits, sent LSB first
    li    r5, 96                    ; start: 2.4 ms of carrier
    call  burst
    li    r6, 12
bit:
    tset  4998                      ; 0.6 ms space
    twait
    li    r5, 24                    ; 0: 0.6 ms
    bbc   r2, 0, b0
    li    r5, 48                    ; 1: 1.2 ms
b0: call  burst
    shr   r2, r2, 1
    djnz  r6, bit
    li    r6, 5                     ; then 25 ms: the next frame starts 45 ms after this one at most
gap:
    tset  41666
    twait
    djnz  r6, gap
    li    r5, 0x8000
    push  HOST, r5
    jmp   cmd

burst:                              ; r5 cycles of 40 kHz: 208 slots, high 104
    pset  IR, 1
    tset  102
    twait
    pset  IR, 0
    tset  101
    twait
    djnz  r5, burst
    ret
