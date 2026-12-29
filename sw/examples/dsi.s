; DSI (Tridonic Digital Serial Interface, spec V2.0): DALI's one-way predecessor, still used
; in lighting. Written after the held-out draw (sw/oracles/held_out.md).
; Transmission bits of 833.3 us; the line idles low (logic 0). A frame: one uncoded start bit
; (logic 1, one transmission bit high), 8 data bits MSB first, each as two transmission bits
; of which the second is the inverse of the first (a 1 is high then low), then 4 uncoded stop
; bits (logic 0): 21 transmission bits, then at least 5 ms before the next frame.
; The LCU's Manchester mode makes the data bits (inverted, so that a 1 is high then low); the
; start bit is the pin itself, set high one transmission bit before the LCU starts.
;   DSI = UIO2 (push-pull, to the bus driver)
; Host protocol (thread 0): first word = cycles per data bit (55556 at 33.3 MHz: 1666.7 us);
; then one level (0-255) per word. Reply 0x8000 per frame.
.include "pins.inc"
.equ DSI UIO2

.entry 0 dsi

dsi:
    pset  DSI, 0
    poe   DSI, 1                    ; idle low
    pull  r1, HOST
    cfg   BRD, r1
    shr   r7, r1, 3                 ; half a data bit (one transmission bit), in slots
    sub   r6, r7, 2                 ; for TSET: the TX below starts its bit 2 slots later
    cfg   PINS, pins(DSI)
    cfg   MODE, MANCH | MSB | INV
    li    r3, 6                     ; the line must have been idle before the first frame too
first:
    tset  r7
    twait
    djnz  r3, first
cmd:
    pull  r2, HOST
    pset  DSI, 1                    ; start bit: one transmission bit high
    tset  r6
    twait
    tx    r2, 8                     ; the 8 data bits follow straight on
    pset  DSI, 0                    ; under the LCU: low again when it is done
txwait:
    gets  r0, STATUS
    bbs   r0, 3, txwait
    li    r3, 4                     ; 4 stop bits ...
st: tset  r7
    twait
    djnz  r3, st
    li    r3, 6                     ; ... and more than 5 ms before the next frame
gap:
    tset  r7
    twait
    djnz  r3, gap
    li    r5, 0x8000
    push  HOST, r5
    jmp   cmd
