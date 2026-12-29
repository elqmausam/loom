; SENT (SAE J2716) transmitter: how automotive sensors (throttle, pressure, temperature) send
; readings on one wire. Each nibble is the time between two falling edges: 12 + value ticks,
; with a 5-tick low pulse at the start of each. A frame: sync (56 ticks), status nibble,
; 6 data nibbles, CRC nibble, pause pulse. The CRC is the J2716 (2010) 4-bit CRC (x^4 + x^3 +
; x^2 + 1, seed 5, with the extra zero nibble), worked out in firmware for every frame.
; Every edge is exact to the slot: periods are counted in whole ticks from the host.
;   SENT = OUT7
; Host protocol (thread 0): first word = tick length in slots (25 = 3 us), then pairs of
; 12-bit values (two fast-channel signals, sent most significant nibble first). The newest
; pair goes into the next frame; frames repeat with the last values if nothing new comes.
.include "pins.inc"
.equ OUT  OUT7
.equ BUF  0x1D0                     ; 9 period lengths for the frame being sent
.equ CH1  0x1DA                     ; the two values (kept in memory: all 8 registers are busy)
.equ CH2  0x1DB
.equ PAUSE 100                      ; pause pulse length, ticks

.entry 0 sent

sent:
    pset  OUT, 1                    ; idle high (a real sensor's output is open drain)
    pull  r7, HOST                  ; tick, slots
    li    r5, 0                     ; r5 = 5 ticks - 2: TSET n, TWAIT runs the next
    li    r3, 5                     ; instruction n + 2 slots after the PSET before it
m5: add   r5, r5, r7
    djnz  r3, m5
    sub   r5, r5, 2
    li    r6, 0                     ; r6 = pause high time less the 3 slots of code around it
    li    r3, PAUSE - 5
mp: add   r6, r6, r7
    djnz  r3, mp
    sub   r6, r6, 3
    li    r1, 0
    pull  r4, HOST
    stm   r4, r1, CH1, 0
    pull  r4, HOST
    stm   r4, r1, CH2, 0
    jmp   build

period:                             ; one nibble: falling edge, 5 ticks low, then high
    pset  OUT, 0
    tset  r5
    ldm   r4, r1, BUF, 0            ; (7 + nibble) ticks - 3 slots, from build
    add   r1, r1, 1
    twait
    pset  OUT, 1
    tset  r4
    sub   r2, r2, 1
    twait
    bne   r2, 0, period
    pset  OUT, 0                    ; pause pulse; the next frame is built while it is high
    tset  r5
    twait
    pset  OUT, 1
    tset  r6
    bqe   HOST, build               ; new values from the host?
    li    r1, 0
    pull  r4, HOST
    stm   r4, r1, CH1, 0
    pull  r4, HOST
    stm   r4, r1, CH2, 0
build:
    li    r1, 0                     ; BUF index
    li    r4, 56 - 12               ; sync: 56 ticks
    call  put
    li    r4, 0                     ; status nibble
    call  put
    li    r2, 5                     ; CRC seed 0101
    li    r0, 0
    ldm   r4, r0, CH1, 0
    shr   r4, r4, 8
    call  dnib
    li    r0, 0
    ldm   r4, r0, CH1, 0
    shr   r4, r4, 4
    call  dnib
    li    r0, 0
    ldm   r4, r0, CH1, 0
    call  dnib
    li    r0, 0
    ldm   r4, r0, CH2, 0
    shr   r4, r4, 8
    call  dnib
    li    r0, 0
    ldm   r4, r0, CH2, 0
    shr   r4, r4, 4
    call  dnib
    li    r0, 0
    ldm   r4, r0, CH2, 0
    call  dnib
    li    r3, 4                     ; the 2010 CRC runs one more, zero, nibble
z1: shl   r2, r2, 1
    bbc   r2, 4, z2
    xor   r2, r2, 0x1D
z2: djnz  r3, z1
    mov   r4, r2
    call  put                       ; CRC nibble
    li    r1, 0
    li    r2, 9
    twait                           ; end of the pause (at once before the first frame)
    jmp   period

dnib:                               ; data nibble r4: CRC, then into BUF
    and   r4, r4, 15
    li    r3, 4                     ; r2 = table[r2] ^ r4, where table[c] = c x^4 mod
c1: shl   r2, r2, 1                 ; (x^4 + x^3 + x^2 + 1)
    bbc   r2, 4, c2
    xor   r2, r2, 0x1D
c2: djnz  r3, c1
    xor   r2, r2, r4
put:                                ; BUF[r1++] = (7 + r4) ticks - 3 slots
    li    r0, 0
    add   r3, r4, 7
p1: add   r0, r0, r7
    djnz  r3, p1
    sub   r0, r0, 3
    stm   r0, r1, BUF, 0
    add   r1, r1, 1
    ret
