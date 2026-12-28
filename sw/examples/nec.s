; NEC infrared remote-control transmitter, with the 38 kHz carrier made in firmware.
; Connect an IR LED (through a transistor) to OUTPIN. Times assume a 33.3 MHz clock (one slot
; = 120 ns); at another clock they scale, and NEC receivers accept about +-10 %.
;
; A frame: 9 ms burst, 4.5 ms space, 32 bits LSB first (address, ~address, command, ~command),
; final 562 us burst. A bit is a 562 us burst then 562 us (0) or 1687 us (1) of space.
; A repeat code (key held down): 9 ms burst, 2.25 ms space, 562 us burst.
; Host protocol (thread 0): 0 then (address | command << 8) sends a frame; 1 sends a repeat
; code. Each replies 0x8000 when done. Remotes repeat every 108 ms; the host sets that pace,
; and the program leaves at least 20 ms of silence after every code.
.include "pins.inc"
.equ OUTPIN OUT5                    ; uo_out[5]

.entry 0 nec

nec:
    pset  OUTPIN, 0
cmd:
    pull  r1, HOST
    li    r3, 340                   ; 9 ms leader burst (340 carrier cycles)
    call  burst
    beq   r1, 1, repeat
    pull  r2, HOST
    tset  37490                     ; 4.5 ms space
    twait
    and   r4, r2, 0xFF              ; address | ~address << 8
    xor   r5, r4, 0xFF
    shl   r5, r5, 8
    or    r4, r4, r5
    shr   r6, r2, 8                 ; command | ~command << 8
    xor   r5, r6, 0xFF
    shl   r5, r5, 8
    or    r6, r6, r5
    call  bits16                    ; r4 then r6
    mov   r4, r6
    call  bits16
    jmp   tail
repeat:
    tset  18740                     ; 2.25 ms space
    twait
tail:
    li    r3, 21                    ; final 562 us burst
    call  burst
    li    r3, 4                     ; then at least 20 ms of silence before the next code
gap:
    tset  41666
    twait
    djnz  r3, gap
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd

; r3 cycles of 38 kHz carrier: 111 slots high, 111 slots low (26.6 us period)
burst:
    pset  OUTPIN, 1
    tset  109
    twait
    pset  OUTPIN, 0
    tset  108
    twait
    djnz  r3, burst
    ret

; 16 bits of r4, LSB first: a 562 us burst, then a 562 us or 1687 us space
bits16:
    li    r7, 16
bit:
    li    r3, 21
b1: pset  OUTPIN, 1                 ; the burst, as in `burst` (one call level only)
    tset  109
    twait
    pset  OUTPIN, 0
    tset  108
    twait
    djnz  r3, b1
    tset  4675                      ; 0: 562 us
    bbc   r4, 0, sp
    tset  14050                     ; 1: 1687 us
sp: twait
    shr   r4, r4, 1
    djnz  r7, bit
    ret
