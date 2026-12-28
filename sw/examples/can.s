; CAN 2.0A transmitter (cars, robots, industrial networks): standard 11-bit identifier frames.
; The line-coding unit does CAN's bit stuffing in hardware (after five equal bits, insert the
; complement), carried across words; the program builds the frame and computes the CRC-15.
; The bus pin is open drain: 0 = dominant, released = recessive (pull-up, or a CAN
; transceiver's TXD and RXD tied as a single-wire bus). After the CRC the program samples the
; ACK slot and reports whether any receiver acknowledged the frame.
; Host protocol (thread 0): first word = clock cycles per bit (66 at 33.3 MHz = 505 kbit/s;
; 33 = 1 Mbit/s), then per frame: identifier (11 bits), DLC (0..8), the data bytes.
; Replies 0 if the frame was acknowledged, 1 if not. Data memory 0x1C0..0x1C7 is a buffer.
.include "pins.inc"
.equ BUS UIO1
.equ BUF 0x1C0

.entry 0 can

can:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(BUS, BUS)
    cfg   MODE, MSB | STUFF_EQUAL | (5 << KSHIFT) | ODD
    pset  BUS, 0
    poe   BUS, 0                    ; recessive while idle
    shr   r6, r1, 2                 ; r6 = slots per bit
frame:
    pull  r4, HOST                  ; identifier
    pull  r5, HOST                  ; DLC
    and   r4, r4, 0x7FF
    and   r5, r5, 15
    li    r7, 0                     ; CRC-15 over SOF ... data
    shl   r0, r4, 4
    li    r1, 12                    ; SOF (0) + identifier
    call  crc
    shl   r0, r5, 9
    li    r1, 7                     ; RTR, IDE, r0 (all 0) + DLC
    call  crc
    li    r3, BUF
    mov   r2, r5
    beq   r2, 0, sendh
store:
    pull  r0, HOST
    and   r0, r0, 0xFF
    stm   r0, r3, 0, 0
    add   r3, r3, 1
    shl   r0, r0, 8
    li    r1, 8
    call  crc
    djnz  r2, store
sendh:
    cfg   MODE, MSB | STUFF_EQUAL | (5 << KSHIFT) | ODD   ; restart the stuffing count: each
                                    ; frame's stuffing starts fresh at its SOF
    tx    r4, 12                    ; stuffing runs across words from here to the CRC
    tx    r5, 7
    li    r3, BUF
    mov   r2, r5
    beq   r2, 0, sendc
sendd:
    ldm   r0, r3, 0, 0
    tx    r0, 8
    add   r3, r3, 1
    djnz  r2, sendd
sendc:
    tx    r7, 15                    ; CRC sequence (stuffed too)
drain:
    gets  r0, STATUS
    bbs   r0, 3, drain
    ; CRC delimiter (1 bit, recessive), then sample the middle of the ACK slot
    shr   r0, r6, 1
    add   r0, r0, r6
    sub   r0, r0, 3
    tset  r0
    twait
    inp   r2, BUS, 1                ; 0 = acknowledged
    ; ACK delimiter + end of frame + intermission: 11 recessive bit times; wait 13 (the slot
    ; count per bit is rounded down)
    shl   r0, r6, 3
    shl   r1, r6, 2
    add   r0, r0, r1
    add   r0, r0, r6
    tset  r0
    twait
    push  HOST, r2
    jmp   frame

; CRC-15 (polynomial 0x4599) over the top r1 bits of r0, MSB first (r0 left-aligned);
; r7 = CRC. Uses only r0 and r1, so the caller's registers survive.
crc:
    shl   r7, r7, 1                 ; bit 15 = the old top bit (CRC[14])
    bbs   r0, 15, one
    bbc   r7, 15, nofb              ; data 0: feedback = CRC[14]
    jmp   fb
one:
    bbs   r7, 15, nofb              ; data 1: feedback = !CRC[14]
fb: xor   r7, r7, 0x4599
nofb:
    and   r7, r7, 0x7FFF
    shl   r0, r0, 1
    djnz  r1, crc
    ret
