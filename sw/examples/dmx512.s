; DMX512 lighting controller (stage lights, LED fixtures): one universe over an RS-485 driver.
; A packet is a BREAK (line low), a MARK AFTER BREAK (high), then up to 512 slots of
; 250 kbit/s serial, 8 data bits LSB first and 2 stop bits, after a start code of 0.
; Slot values come from data memory, four per word: slot 1 in bits 7..0, slot 2 in 15..8,
; slot 3 in 23..16, slot 4 in 31..24, then the next word.
; Host protocol (thread 0): first word = clock cycles per bit (133 at 33.3 MHz = 4.0 us),
; then per packet: data memory address, number of slots (1..512). Replies 0x8000 per packet.
.include "pins.inc"
.equ TXPIN OUT3                     ; uo_out[3] to the RS-485 driver's DI, idles high (mark)

.entry 0 dmx

dmx:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(TXPIN)
    cfg   MODE, 0                   ; NRZ, LSB first
    pset  TXPIN, 1
packet:
    pull  r2, HOST                  ; address
    pull  r3, HOST                  ; number of slots
    pset  TXPIN, 0                  ; BREAK: 120 us low
    tset  1000
    twait
    pset  TXPIN, 1                  ; MARK AFTER BREAK: 16 us high
    tset  133
    twait
    li    r0, 0                     ; start code 0
    call  slot
    li    r5, 0                     ; slot index
loop:
    shr   r6, r5, 2                 ; word = address + index / 4
    add   r6, r6, r2
    bbs   r5, 1, upper
    ldm   r4, r6, 0, 0              ; slots 0, 1 of the word: low half
    jmp   got
upper:
    ldm   r4, r6, 0, 1              ; slots 2, 3: high half
got:
    bbc   r5, 0, low8
    shr   r4, r4, 8
low8:
    and   r0, r4, 0xFF
    call  slot                      ; waits only while the previous slot is still queued
    add   r5, r5, 1
    bne   r5, r3, loop
done:
    gets  r1, STATUS
    bbs   r1, 3, done
    li    r1, 0x8000
    push  HOST, r1
    jmp   packet

; one slot: start bit, byte r0 LSB first, two stop bits
slot:
    shl   r1, r0, 1
    or    r1, r1, 0x600
    tx    r1, 11
    ret
