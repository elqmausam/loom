; Philips RC-6 infrared remote code, mode 0, with the 36 kHz carrier made in firmware.
; The unit T is 16 carrier cycles (444 us). A frame: leader (6T burst, 2T space), start bit
; (1), three mode bits (000), the trailer bit (the toggle, twice as long), 8 address bits and
; 8 command bits, MSB first. Manchester the other way round from RC5: a 1 is a burst then a
; space, a 0 a space then a burst. Frames start 106.7 ms (240T) apart, as from a held key.
;   IR LED = OUT5
; Host protocol (thread 0): per frame two words: address << 8 | command, then the toggle
; (0 or 1). Reply 0x8000 when the frame and the gap after it are done.
.include "pins.inc"
.equ IR OUT5
.equ T  3696                        ; 16 carrier cycles of 231 slots

.entry 0 rc6

rc6:
    pset  IR, 0
cmd:
    pull  r2, HOST                  ; address, command
    pull  r1, HOST                  ; toggle
    li    r5, 96                    ; leader: 6T burst
    call  burst
    tset  2 * T - 2                 ; 2T space
    twait
    li    r5, 16                    ; start bit, a 1: burst, space
    call  burst
    tset  T - 2
    twait
    li    r6, 3                     ; mode 000: space, burst each
mode:
    tset  T - 2
    twait
    li    r5, 16
    call  burst
    djnz  r6, mode
    bbs   r1, 0, tog1               ; trailer bit, 2T halves
    tset  2 * T - 2
    twait
    li    r5, 32
    call  burst
    jmp   data
tog1:
    li    r5, 32
    call  burst
    tset  2 * T - 2
    twait
data:
    li    r6, 16
bit:
    bbs   r2, 15, one
    tset  T - 2                     ; 0: space, burst
    twait
    li    r5, 16
    call  burst
    jmp   next
one:
    li    r5, 16                    ; 1: burst, space
    call  burst
    tset  T - 2
    twait
next:
    shl   r2, r2, 1
    djnz  r6, bit
    li    r6, 47                    ; the rest of the 240T frame period (the frame is 52T)
gap:
    tset  4 * T - 2
    twait
    djnz  r6, gap
    li    r5, 0x8000
    push  HOST, r5
    jmp   cmd

burst:                              ; r5 cycles at 36 kHz: 231 slots each, high 115
b1: pset  IR, 1
    tset  113
    twait
    pset  IR, 0
    tset  113
    twait
    djnz  r5, b1
    ret
