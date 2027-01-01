; TDM audio transmitter (TDM8, "DSP" style): 8 slots of 16 bits per frame, LOOM as master.
; BCLK = OUT2, FSYNC = OUT3, DATA = OUT4. DATA changes after a falling BCLK edge and is taken
; on the rising one, MSB first. FSYNC is high for one bit, the bit before slot 0's MSB, so a
; receiver sees it on exactly one rising edge, just before the frame starts.
; The LCU shifts the slots back to back on DATA and BCLK; the thread's timer puts the FSYNC
; pulse at an exact cycle (a TX that waits for room returns when the word before starts,
; and every word is exactly 16 bit times).
; Host protocol (thread 0): BRD (a multiple of 4, at least 8: 8 at 33.3 MHz is a 4.17 MHz
; BCLK, 32.6 kHz frames), then per play: frames in the table (1-64) and times to play it.
; The table is in data memory from 0x100, four words per frame; word k holds slot 2k in
; bits 15..0 and slot 2k+1 in bits 31..16. Reply 0x8000 when the last slot is out.
.include "pins.inc"
.equ BCLK  OUT2
.equ FS    OUT3
.equ SD    OUT4
.equ TABLE 0x100

.entry 0 tdm

tdm:
    pset  FS, 0
    poe   FS, 1
    pull  r1, HOST
    cfg   BRD, r1
    shr   r1, r1, 2                 ; slots per bit
    li    r7, -3                    ; r7 = 31 bits - 3 slots: from slot 7's TX to its last bit
    li    r3, 31
t31:
    add   r7, r7, r1
    djnz  r3, t31
    sub   r6, r1, 3                 ; r6 = 1 bit - 3 slots: FSYNC high time
    cfg   PINS, pins(SD, 0, BCLK)
    cfg   MODE, CLK | MSB           ; BCLK idles low, DATA changes while it is low
cmd:
    pull  r2, HOST                  ; frames in the table
    pull  r3, HOST                  ; times to play it
    shl   r2, r2, 2                 ; table length in words
    li    r5, 0                     ; r5 = frames to send
pl: add   r5, r5, r2
    djnz  r3, pl
    shr   r5, r5, 2
    li    r4, 0                     ; word index into the table
    ldm   r3, r4, TABLE, 0
    li    r0, 5
    pset  FS, 1                     ; a lead-in bit with FSYNC high
    tx    r4, 1                     ; the lead-in bit (a 0) starts now
    tx    r3, 16                    ; slot 0 follows it with no gap
    blt   r1, r0, lead2             ; under 5 slots a bit: FSYNC falls 13 cycles from here
    sub   r0, r6, 2
    tset  r0                        ; otherwise one cycle before slot 0 starts
    twait
lead2:
    pset  FS, 0                     ; low again after the lead-in's rising edge, before slot 0's
frame:
    ldm   r0, r4, TABLE, 1
    tx    r0, 16                    ; slot 1
    add   r4, r4, 1
    ldm   r0, r4, TABLE, 0
    tx    r0, 16                    ; slot 2
    ldm   r0, r4, TABLE, 1
    tx    r0, 16                    ; slot 3
    add   r4, r4, 1
    ldm   r0, r4, TABLE, 0
    tx    r0, 16                    ; slot 4
    ldm   r0, r4, TABLE, 1
    tx    r0, 16                    ; slot 5
    add   r4, r4, 1
    ldm   r0, r4, TABLE, 0
    tx    r0, 16                    ; slot 6
    ldm   r0, r4, TABLE, 1
    tx    r0, 16                    ; slot 7: returns as slot 6 starts
    tset  r7
    add   r4, r4, 1                 ; next frame, round the table
    bne   r4, r2, nowrap
    li    r4, 0
nowrap:
    sub   r5, r5, 1
    beq   r5, 0, last
    ldm   r0, r4, TABLE, 0
    beq   r1, 2, fast
    twait                           ; slot 7's last bit has just started
    pset  FS, 1
    tx    r0, 16                    ; slot 0 of the next frame (there is room: no wait)
    tset  r6
    twait
    pset  FS, 0                     ; FSYNC was high for exactly one bit
    jmp   frame
fast:
    twait
    pset  FS, 1
    tx    r0, 16
    pset  FS, 0
    jmp   frame
last:
    beq   r1, 2, lastf
    twait                           ; one more FSYNC, as for a next frame, so a receiver
    pset  FS, 1                     ; knows the last frame is complete
    nop
    tset  r6
    twait
    pset  FS, 0
    jmp   done
lastf:
    twait
    pset  FS, 1
    nop
    pset  FS, 0
done:
    gets  r0, STATUS
    bbs   r0, 3, done
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd
