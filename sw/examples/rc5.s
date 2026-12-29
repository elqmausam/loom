; Philips RC5 infrared remote code, with the 36 kHz carrier made in firmware.
; 14 bits, MSB first, Manchester: a 1 is a space then a burst, a 0 a burst then a space, each
; half 32 carrier cycles (889 us). Bits: start (1), field (inverted command bit 6, so RC5
; extended commands 64-127 work), toggle, 5 address bits, 6 command bits. A frame repeats
; every 114 ms while a key is held; the toggle bit changes on each new key press.
;   IR LED = OUT5
; Host protocol (thread 0): one word per frame: toggle << 15 | address << 8 | command (0-127).
; Reply 0x8000 when the frame and the gap after it are done.
.include "pins.inc"
.equ IR OUT5
.equ HALF 7392                      ; 32 carrier cycles of 231 slots

.entry 0 rc5

rc5:
    pset  IR, 0
cmd:
    pull  r1, HOST
    and   r2, r1, 0x3F              ; command bits 5..0
    shr   r3, r1, 8
    and   r3, r3, 0x1F
    shl   r3, r3, 6
    or    r2, r2, r3                ; address
    shr   r3, r1, 15
    shl   r3, r3, 11
    or    r2, r2, r3                ; toggle
    bbs   r1, 6, ext
    or    r2, r2, 0x1000            ; field bit = not command bit 6
ext:
    or    r2, r2, 0x2000            ; start bit
    li    r6, 14
bit:
    bbs   r2, 13, one
    call  burst                     ; 0: burst, space
    tset  HALF - 2
    twait
    jmp   next
one:
    tset  HALF - 2                  ; 1: space, burst
    twait
    call  burst
next:
    shl   r2, r2, 1
    djnz  r6, bit
    li    r6, 18                    ; frame repeat time: 114 ms from frame start
gap:
    tset  41666
    twait
    djnz  r6, gap
    li    r5, 0x8000
    push  HOST, r5
    jmp   cmd

burst:                              ; 32 cycles at 36 kHz: 231 slots each, high 115
    li    r5, 32
b1: pset  IR, 1
    tset  113
    twait
    pset  IR, 0
    tset  113
    twait
    djnz  r5, b1
    ret
