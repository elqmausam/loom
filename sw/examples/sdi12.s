; SDI-12 data recorder (v1.4): the bus of soil, weather and water sensors.
; 1200 baud, 7 data bits, even parity, 1 stop bit, inverted logic (marking = low).
; A command: break (spacing, line high, >= 12 ms), marking (>= 8.33 ms), the command
; characters ending in '!', then the recorder lets go of the line and the sensor answers
; within 15 ms, on the same wire, ending with CR LF. Parity is made and checked in firmware.
;   SDI-12 = UIO1 (the bus is pulled down to marking when nobody drives it)
; Host protocol (thread 0): first word = cycles per bit (27778 at 33.3 MHz). Then the
; command's characters, one per word, the last being '!'. Reply: each character of the
; answer (| 0x100 parity error, | 0x200 framing error), then 0x8000 after LF;
; 0x8002 if no answer started in time, 0x8001 if it stopped before LF.
.include "pins.inc"
.equ SDI UIO1

.entry 0 sdi12

sdi12:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   MODE, INV
    pset  SDI, 0
    poe   SDI, 0                    ; released
cmd:
    pull  r2, HOST                  ; first character of a command
    pset  SDI, 1                    ; break: spacing (high) for 12.5 ms
    poe   SDI, 1
    li    r3, 2
brk:
    tset  52083
    twait
    djnz  r3, brk
    pset  SDI, 0                    ; marking (low) for 9 ms
    li    r3, 2
mrk:
    tset  37499
    twait
    djnz  r3, mrk
    cfg   PINS, pins(SDI)
send:
    call  frame                     ; r4 = 10-bit frame of character r2
    tx    r4, 10
    beq   r2, 0x21, sent            ; '!' ends the command
    pull  r2, HOST
    jmp   send
sent:
    gets  r0, STATUS
    bbs   r0, 3, sent
    poe   SDI, 0                    ; let go: the sensor answers on this wire
    tset  58333                     ; it may not start for 8.33 ms; wait 7 ms ...
    twait
    tset  65535                     ; ... then up to 7.9 ms more for its first start bit
    li    r6, 0x8002                ; what a timeout means: no answer
    cfg   PINS, pins(0, SDI)
nextc:                              ; each character: wait for its start edge (a character
    waitp SDI, 1, 1                 ; is 8.3 ms, too long for a timeout around RX), then take
    bpc   SDI, quiet                ; start, 7 data and parity with the LCU
    rx    r1, 9
    tset  3472                      ; half a bit into the stop bit, look at the line:
    twait                           ; low is marking, a good stop bit
    inp   r7, SDI, 1
    shr   r2, r1, 1                 ; 7 data bits and parity: even number of ones
    and   r2, r2, 0xFF
    call  par8
    and   r5, r2, 0x7F
    bbc   r3, 0, pok
    or    r5, r5, 0x100
pok:
    beq   r7, 0, sok
    or    r5, r5, 0x200
sok:
    push  HOST, r5
    and   r5, r5, 0xFF
    beq   r5, 0x0A, done            ; LF ends the answer
    li    r6, 0x8001                ; from now on a timeout means the answer stopped short
    tset  20000                     ; next start bit within 2.4 ms
    jmp   nextc
done:
    li    r6, 0x8000
quiet:
    push  HOST, r6
    jmp   cmd

frame:                              ; r4 = start | char << 1 | parity << 8 | stop << 9
    and   r2, r2, 0x7F
    mov   r4, r2
    shr   r3, r4, 4
    xor   r3, r3, r4
    shr   r0, r3, 2
    xor   r3, r3, r0
    shr   r0, r3, 1
    xor   r3, r3, r0                ; bit 0 = parity of the 7 bits
    and   r3, r3, 1
    shl   r4, r2, 1
    shl   r3, r3, 8
    or    r4, r4, r3
    or    r4, r4, 0x200
    ret

par8:                               ; r3 bit 0 = parity of r2's 8 bits
    shr   r3, r2, 4
    xor   r3, r3, r2
    shr   r0, r3, 2
    xor   r3, r3, r0
    shr   r0, r3, 1
    xor   r3, r3, r0
    ret
