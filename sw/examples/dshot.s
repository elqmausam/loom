; DShot600 throttle commands to a drone ESC (brushless motor controller).
; A frame is 16 bits MSB first: 11-bit throttle, telemetry request, 4-bit CRC (XOR of the three
; nibbles). Each bit lasts 1.67 us; a 1 is high for 75 % of it, a 0 for 37.5 %.
; As in ws2812.s, the line-coding unit does the pulse widths: every bit is sent as eight equal
; eighths, 11111100 for a 1 and 11100000 for a 0, so two data bits fit one 16-bit TX word.
; With 7 cycles per eighth at 33.3 MHz a bit is 1.68 us.
; Host protocol (thread 0): first word = clock cycles per eighth of a bit (7 at 33.3 MHz),
; then for each frame: throttle | telemetry << 11. Replies 0x8000 after each frame.
.include "pins.inc"
.equ OUTPIN OUT4                    ; uo_out[4], idles low

.entry 0 dshot

dshot:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(OUTPIN)
    cfg   MODE, MSB
    pset  OUTPIN, 0
frame:
    pull  r1, HOST
    and   r2, r1, 0x7FF             ; value = throttle << 1 | telemetry
    shl   r2, r2, 1
    shr   r3, r1, 11
    and   r3, r3, 1
    or    r2, r2, r3
    shr   r3, r2, 4                 ; crc = (v ^ v >> 4 ^ v >> 8) & 15
    xor   r3, r3, r2
    shr   r4, r2, 8
    xor   r3, r3, r4
    and   r3, r3, 15
    shl   r2, r2, 4
    or    r2, r2, r3                ; the 16-bit frame
    li    r5, 8                     ; 8 TX words of two bits each
pair:
    li    r6, 0xE0E0                ; 0 and 0
    bbc   r2, 15, lo
    or    r6, r6, 0x1C00            ; first bit 1: 11100000 -> 11111100
lo: bbc   r2, 14, go
    or    r6, r6, 0x001C            ; second bit 1
go: tx    r6, 16
    shl   r2, r2, 2
    djnz  r5, pair
drain:
    gets  r1, STATUS
    bbs   r1, 3, drain
    tset  160                       ; at least 19 us low between frames
    twait
    li    r1, 0x8000
    push  HOST, r1
    jmp   frame
