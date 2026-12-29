; SBUS receiver (Futaba S.BUS, used by RC receivers and flight controllers).
; 100 kbaud, 8 data bits, even parity, 2 stop bits, inverted (the line idles low).
; A frame is 25 bytes: 0x0F, 16 channels x 11 bits packed LSB first into 22 bytes, a flags
; byte, 0x00. Frames are found by the silence between them. Every byte's parity and stop bits
; are checked, and the 16 channels are unpacked in firmware: bit fields that cross byte
; boundaries, done with shifts. A PIO state machine could only receive the bytes.
;   SBUS = IN6 (inverted: no inverter chip needed)
; Host protocol (thread 0): first word = cycles per bit (333 at 33.3 MHz). Then, per frame:
;   16 channel values (0-2047), then flags | errors << 8:
;   flags: bit 0 ch17, 1 ch18, 2 frame lost, 3 failsafe
;   errors: bit 0 parity error, bit 1 framing (stop bits), bit 2 bad header or footer
.include "pins.inc"
.equ SBUS IN6
.equ BUF  0x180                     ; 25 bytes, one per word (low half)

.entry 0 sbus

sbus:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(0, SBUS, 0, 1) ; ESTART: each byte is timed from its start edge
    cfg   MODE, INV
    cfg   AUX, RXCONT               ; the LCU takes the next byte while this one is checked
sync:                               ; wait for 300 us of silence: the gap between frames
    tset  2500
    rx    r1, 12, 1
    btz   frame
    jmp   sync
frame:
    li    r5, 0                     ; byte index
    li    r6, 0                     ; errors
    rx    r1, 12                    ; after a silence the next byte starts a frame: no timeout,
    jmp   check                     ; so a timer running out can't cut off its start edge
fbyte:
    tset  2500
    rx    r1, 12, 1                 ; start, 8 data, parity, 2 stops
    btz   frame                     ; frame cut short: the silence starts a new one
check:
    shr   r2, r1, 1                 ; 8 data + parity: even number of ones
    and   r2, r2, 0x1FF
    shr   r3, r2, 8
    xor   r3, r3, r2
    shr   r4, r3, 4
    xor   r3, r3, r4
    shr   r4, r3, 2
    xor   r3, r3, r4
    shr   r4, r3, 1
    xor   r3, r3, r4
    bbc   r3, 0, par_ok
    or    r6, r6, 1
par_ok:
    shr   r3, r1, 10                ; both stop bits must be 1
    beq   r3, 3, stop_ok
    or    r6, r6, 2
stop_ok:
    and   r2, r2, 0xFF
    stm   r2, r5, BUF, 0
    add   r5, r5, 1
    bne   r5, 25, fbyte
    li    r5, 0                     ; header 0x0F, footer 0x00
    ldm   r2, r5, BUF, 0
    bne   r2, 0x0F, bad_frame
    li    r5, 24
    ldm   r2, r5, BUF, 0
    beq   r2, 0, unpack
bad_frame:
    or    r6, r6, 4
unpack:                             ; channel i = 11 bits at bit 11*i of bytes 1..22
    li    r5, 0                     ; channel
    li    r7, 0                     ; bit position
uch:
    shr   r2, r7, 3                 ; byte k
    and   r3, r7, 7                 ; bit offset o
    ldm   r0, r2, BUF + 1, 0
    shr   r0, r0, r3                ; byte k >> o
    ldm   r1, r2, BUF + 2, 0
    li    r4, 8
    sub   r4, r4, r3
    shl   r1, r1, r4                ; | byte k+1 << (8 - o)
    or    r0, r0, r1
    ldm   r1, r2, BUF + 3, 0
    li    r4, 16
    sub   r4, r4, r3
    shl   r1, r1, r4                ; | byte k+2 << (16 - o)   (shifted out when o < 6)
    or    r0, r0, r1
    and   r0, r0, 0x7FF
    push  HOST, r0
    add   r7, r7, 11
    add   r5, r5, 1
    bne   r5, 16, uch
    li    r5, 23
    ldm   r0, r5, BUF, 0
    and   r0, r0, 0x0F
    shl   r6, r6, 8
    or    r0, r0, r6
    push  HOST, r0
    jmp   sync
