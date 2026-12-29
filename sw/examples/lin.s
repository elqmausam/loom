; LIN bus commander (cars: windows, mirrors, seats). LIN is a single-wire 19.2 kbit/s bus
; driven through a LIN transceiver. A frame: BREAK (13 bits low), break delimiter, SYNC 0x55,
; protected ID (6-bit ID + two parity bits), 0-8 data bytes, checksum (inverted sum with
; carry). LIN 2.x uses the enhanced checksum, over the protected ID and the data, except for
; the diagnostic frames 0x3C and 0x3D, which keep the classic one, over the data only.
; Bytes are 8N1, LSB first.
; Host protocol (thread 0): first word = clock cycles per bit (1736 at 33.3 MHz = 19.2 kbit/s),
; then per frame: ID (0..63), number of data bytes (0..8), the data bytes.
; Replies 0x8000 when the frame has been sent.
.include "pins.inc"
.equ TXPIN OUT2                     ; uo_out[2] to the transceiver's TXD, idles high

.entry 0 lin

lin:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(TXPIN)
    cfg   MODE, 0                   ; NRZ, LSB first
    pset  TXPIN, 1
    shr   r7, r1, 2                 ; r7 = slots per bit
frame:
    pull  r1, HOST                  ; ID
    pull  r2, HOST                  ; number of data bytes
    ; BREAK: 13 bit times low, then a one-bit delimiter
    shl   r3, r7, 3                 ; 8 + 4 + 1 = 13 bits
    shl   r4, r7, 2
    add   r3, r3, r4
    add   r3, r3, r7
    pset  TXPIN, 0
    tset  r3
    twait
    pset  TXPIN, 1
    tset  r7
    twait
    li    r0, 0x55                  ; SYNC
    call  byte
    ; protected ID: P0 = ID0^ID1^ID2^ID4, P1 = !(ID1^ID3^ID4^ID5)
    shr   r4, r1, 1
    xor   r5, r1, r4
    shr   r4, r1, 2
    xor   r5, r5, r4
    shr   r4, r1, 4
    xor   r5, r5, r4
    and   r5, r5, 1                 ; P0
    shr   r6, r1, 3
    xor   r4, r4, r6                ; ID4 ^ ID3 (r4 still holds ID >> 4)
    shr   r6, r1, 1
    xor   r4, r4, r6
    shr   r6, r1, 5
    xor   r4, r4, r6
    and   r4, r4, 1
    xor   r4, r4, 1                 ; P1
    and   r0, r1, 0x3F
    shl   r5, r5, 6
    or    r0, r0, r5
    shl   r4, r4, 7
    or    r0, r0, r4
    mov   r6, r0                    ; enhanced checksum starts with the protected ID ...
    shr   r4, r1, 1
    bne   r4, 0x1E, enh             ; ... but 0x3C and 0x3D (ID >> 1 = 0x1E) are diagnostic
    li    r6, 0                     ; frames: classic checksum, data only
enh:
    call  byte
    beq   r2, 0, cs
data:
    pull  r0, HOST
    and   r0, r0, 0xFF
    add   r6, r6, r0                ; sum with carry: subtract 255 on overflow
    li    r4, 255
    bge   r4, r6, nocarry
    sub   r6, r6, 255
nocarry:
    call  byte
    djnz  r2, data
cs:
    xor   r0, r6, 0xFF              ; inverted
    call  byte
drain:
    gets  r0, STATUS
    bbs   r0, 3, drain
    li    r0, 0x8000
    push  HOST, r0
    jmp   frame

; one byte r0: start bit, 8 data bits LSB first, stop bit
byte:
    shl   r3, r0, 1
    or    r3, r3, 0x200
    tx    r3, 10
    ret
