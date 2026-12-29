; DALI (IEC 62386) application controller: the lighting bus in offices and theatres.
; 1200 bit/s, Manchester coded (a 1 is low then high), on an open-drain bus that idles high.
; Forward frame: start bit (1), 16 bits MSB first (address byte, then command or level), then
; at least 2 bit times of idle. Control gear may answer with a backward frame (start bit and
; 8 bits) 7 to 22 half-bits (Te) later; this program listens for one after every frame.
; The LCU does the Manchester coding both ways; firmware does the frame timing.
;   DALI = UIO2 (open drain; in a real interface, through the usual bus transistor and opto)
; Host protocol (thread 0): first word = cycles per bit (27778 at 33.3 MHz), second word =
; Te in slots (3472). Then one word per forward frame (address << 8 | data). Reply per frame:
; 0x100 | answer byte, or 0x200 if no gear answered.
.include "pins.inc"
.equ DALI UIO2

.entry 0 dali

dali:
    pset  DALI, 0
    poe   DALI, 0                   ; released: the bus pull-up makes it idle high
    pull  r1, HOST
    cfg   BRD, r1
    pull  r7, HOST                  ; Te in slots
    cfg   PINS, pins(DALI, DALI)
    cfg   MODE, MANCH | MSB | ODD
cmd:
    pull  r2, HOST
    li    r3, 1
    tx    r3, 1                     ; start bit
    tx    r2, 16                    ; address and data, straight after it
txwait:
    gets  r0, STATUS
    bbs   r0, 3, txwait             ; LCU busy until the last bit is out
    shl   r4, r7, 2                 ; stop bits (4 Te): no answer can start before 7 Te
    tset  r4
    twait
    tset  65535                     ; then up to 18.9 Te more for the start of an answer
    waitp DALI, 0, 1
    bps   DALI, none                ; timed out with the bus still idle
    rx    r5, 9                     ; start bit and 8 bits, sampled in each bit's second half
    bbc   r5, 8, none               ; not a start bit
    and   r5, r5, 0xFF
    or    r5, r5, 0x100
    push  HOST, r5
    jmp   settle
none:
    li    r5, 0x200
    push  HOST, r5
settle:                             ; at least 22 Te before the next forward frame
    li    r3, 22
st: tset  r7
    twait
    djnz  r3, st
    jmp   cmd
