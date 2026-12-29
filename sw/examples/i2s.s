; I2S (Philips I2S bus specification) transmitter: stereo 16-bit audio, LOOM as the master.
; Written after the held-out draw (sw/oracles/held_out.md).
; SCK is the bit clock, WS says which channel (0 left, 1 right), SD carries the sample MSB
; first. SD changes after a falling edge of SCK and is taken on the rising edge; WS changes
; one bit before the MSB of each word, so it is already valid for the word's first bit.
; The LCU shifts the samples back to back on SD and SCK; the thread's timer puts each WS
; change at an exact cycle: during the last bit of the word before (TSET n, TWAIT is exact
; to the slot, and a word is exactly 16 bit times).
;   SCK = OUT2, WS = OUT3, SD = OUT4
; Host protocol (thread 0): first word = cycles per bit, a multiple of 4 (32 at 33.3 MHz:
; 1.04 MHz SCK, 32.6 kHz stereo). Then per play: number of frames in the table (1-256) and
; how many times to play it. The table is in data memory from 0x100, one frame per word:
; left sample in bits 15..0, right in 31..16. Reply 0x8000 when the last sample is out.
.include "pins.inc"
.equ SCK   OUT2
.equ WS    OUT3
.equ SD    OUT4
.equ TABLE 0x100

.entry 0 i2s

i2s:
    pset  WS, 0
    pull  r1, HOST
    cfg   BRD, r1
    shr   r1, r1, 2                 ; slots per bit
    li    r7, 0                     ; r7 = 16 bits in slots, less the 3 slots around TWAIT
    li    r3, 16
s16:
    add   r7, r7, r1
    djnz  r3, s16
    sub   r7, r7, 3
    add   r1, r7, 1                 ; r1: from the lead-in to the first sample's last bit
    cfg   PINS, pins(SD, 0, SCK)
    cfg   MODE, CLK | MSB           ; SCK idles low, SD changes while it is low
cmd:
    pull  r2, HOST                  ; frames in the table
    pull  r3, HOST                  ; times to play it
    li    r5, 0                     ; r5 = words to send = 2 x frames x times
pl: add   r5, r5, r2
    add   r5, r5, r2
    djnz  r3, pl
    li    r4, 0                     ; frame
    li    r6, 1
    outp  r6, WS, 1                 ; a lead-in bit with WS high, so that the first sample
    ldm   r0, r4, TABLE, 0          ; has a WS change in front of it like every other one
    li    r6, 0
    tx    r6, 1                     ; the lead-in bit starts now ...
    outp  r6, WS, 1                 ; ... WS goes low during it: left comes next
    tx    r0, 16                    ; the first sample follows with no gap
    tset  r1                        ; its last bit starts 16 bit times after the lead-in
    li    r6, 1                     ; the next word is a right sample
    sub   r5, r5, 1
next:
    bbs   r6, 0, right
    ldm   r0, r4, TABLE, 0
    jmp   ready
right:
    ldm   r0, r4, TABLE, 1
ready:
    twait                           ; the last bit of the word before has just started
    outp  r6, WS, 1                 ; WS for the word queued below
    tx    r0, 16                    ; it follows the word before with no gap
    tset  r7                        ; the next WS change: exactly 16 bits later
    bbc   r6, 0, flip
    add   r4, r4, 1                 ; after a right sample: next frame, round the table
    bne   r4, r2, flip
    li    r4, 0
flip:
    xor   r6, r6, 1
    sub   r5, r5, 1
    bne   r5, 0, next
    twait                           ; WS changes once more, as it would for a next word, so
    outp  r6, WS, 1                 ; a receiver knows the last word is complete
done:
    gets  r0, STATUS
    bbs   r0, 3, done
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd
