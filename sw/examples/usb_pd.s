; USB Power Delivery transmitter (USB PD 2.0/3.0 baseband): sends a PD message on CC.
; CC = OUT4 (in a real circuit, through the usual PD transmitter divider to 1.1 V).
; The line code is BMC at 300 kbit/s: every bit starts with a transition, and a 1 has another
; in the middle. The LCU makes it from NRZI at the half-bit rate (a 0 is a transition): each
; bit b becomes the two half-bit symbols 0, not b, which the thread builds from the 4b5b code.
; A message: 64 bits of preamble (0101...), SOP (Sync-1, Sync-1, Sync-1, Sync-2), the 16-bit
; header and the data objects as 4b5b symbols (low nibble first), the CRC-32 (from thread 1's
; CRC unit), EOP, and a last transition; then the line goes back low.
; BRD = 56 is a 1.68 us half bit at 33.3 MHz (297.6 kbit/s; PD allows 270-330).
; Host protocol (thread 0): BRD, then per message: the header (the number of data objects is
; in bits 14..12), then each data object as two words, low half first. Reply 0x8000 when done.
.include "pins.inc"
.equ CC    OUT4
.equ CODES 0x80                     ; the 4b5b table, built at start
.equ BUF   0x100                    ; header and data objects of the message being sent
.equ IDX   0x7F                     ; the index into BUF while sending

.entry 0 pd
.entry 1 crc

pd:
    pset  CC, 0
    poe   CC, 1
    li    r1, 0x1E                  ; 4b5b: data nibble -> 5-bit code, sent LSB first
    li    r2, 0
    stm   r1, r2, CODES, 0
    li    r1, 0x09
    stm   r1, r2, CODES + 1, 0
    li    r1, 0x14
    stm   r1, r2, CODES + 2, 0
    li    r1, 0x15
    stm   r1, r2, CODES + 3, 0
    li    r1, 0x0A
    stm   r1, r2, CODES + 4, 0
    li    r1, 0x0B
    stm   r1, r2, CODES + 5, 0
    li    r1, 0x0E
    stm   r1, r2, CODES + 6, 0
    li    r1, 0x0F
    stm   r1, r2, CODES + 7, 0
    li    r1, 0x12
    stm   r1, r2, CODES + 8, 0
    li    r1, 0x13
    stm   r1, r2, CODES + 9, 0
    li    r1, 0x16
    stm   r1, r2, CODES + 10, 0
    li    r1, 0x17
    stm   r1, r2, CODES + 11, 0
    li    r1, 0x1A
    stm   r1, r2, CODES + 12, 0
    li    r1, 0x1B
    stm   r1, r2, CODES + 13, 0
    li    r1, 0x1C
    stm   r1, r2, CODES + 14, 0
    li    r1, 0x1D
    stm   r1, r2, CODES + 15, 0
    pull  r1, HOST
    cfg   BRD, r1
    cfgi  PINS, pins(CC)
msg:
    pull  r1, HOST                  ; header
    li    r2, 0
    stm   r1, r2, BUF, 0
    shr   r6, r1, 12
    and   r6, r6, 7                 ; data objects
    li    r2, 1
    beq   r6, 0, got
    mov   r5, r6
take:
    pull  r1, HOST
    stm   r1, r2, BUF, 0
    add   r2, r2, 1
    pull  r1, HOST
    stm   r1, r2, BUF, 0
    add   r2, r2, 1
    djnz  r5, take
got:
    push  1, r2                     ; halfwords in the buffer: thread 1 computes the CRC-32
    cfgi  MODE, NRZI | INV          ; resets the line level: idle low, a 0 symbol goes high
    li    r7, 0                     ; r7: line level after what was queued (1 = high)
    li    r5, 8                     ; preamble: 64 bits 0101... (bytes 0xAA, LSB first)
pre:
    li    r3, 0xAA
    li    r4, 8
    call  bmc
    tx    r0, 16
    djnz  r5, pre
    li    r5, 4                     ; SOP: Sync-1, Sync-1, Sync-1, Sync-2
sop:
    li    r3, 0x18
    bne   r5, 1, sop1
    li    r3, 0x11
sop1:
    li    r4, 5
    call  bmc
    shr   r0, r0, 6
    tx    r0, 10
    djnz  r5, sop
    li    r0, 0                     ; header and data objects, then the CRC: nibble by nibble
    stm   r0, r0, IDX, 0
body:
    li    r0, 0
    ldm   r6, r0, IDX, 0
    bge   r6, r2, crcw              ; past the buffer: the two CRC halves
    ldm   r1, r6, BUF, 0
    add   r6, r6, 1
    stm   r6, r0, IDX, 0
    jmp   nib
crcw:
    add   r6, r6, 1
    stm   r6, r0, IDX, 0
    pull  r1, 0                     ; CRC-32 from thread 1, low half first
nib:
    li    r5, 4
n1: and   r3, r1, 15
    ldm   r3, r3, CODES, 0
    li    r4, 5
    call  bmc
    shr   r0, r0, 6
    tx    r0, 10
    shr   r1, r1, 4
    djnz  r5, n1
    li    r0, 0
    ldm   r6, r0, IDX, 0
    sub   r6, r6, r2
    bne   r6, 2, body               ; the CRC is two halfwords after the buffer
    li    r3, 0x0D                  ; EOP (01101)
    li    r4, 5
    call  bmc
    shr   r0, r0, 6
    tx    r0, 10
    li    r3, 0                     ; one more transition closes the last bit
    tx    r3, 1
    xor   r7, r7, 1
    outp  r7, CC, 1                 ; the line keeps this level when the LCU lets go
fin:
    gets  r3, STATUS
    bbs   r3, 3, fin
    tset  80                        ; if it ended high: hold it 10 us, then low
    twait
    pset  CC, 0
    li    r3, 0x8000
    push  HOST, r3
    jmp   msg

bmc:                                ; r3: r4 bits, LSB first -> r0: 2 x r4 half-bit NRZI
    li    r0, 0                     ; symbols ending at bit 15 (bit k's pair at 16-2r4+2k)
b1: and   r6, r3, 1
    xor   r6, r6, 1                 ; second half: a transition (0) for a 1
    xor   r7, r7, r6                ; a 1 is two transitions, a 0 one: the level flips by !b
    shr   r0, r0, 2
    shl   r6, r6, 15                ; first half (bit 14): always a transition (0)
    or    r0, r0, r6
    shr   r3, r3, 1
    djnz  r4, b1
    ret

; ---- thread 1: CRC-32 of header and data objects (as zlib.crc32 of their bytes, LE)
crc:
    cfgi  BRD, 2
    cfgi  PINS, pins(31)            ; no pin: this LCU only computes
    cfgi  POLY_LO, 0x1DB7
    cfgi  POLY_HI, 0x04C1
    cfgi  AUX, 32
    cfgi  MODE, CRC
cnext:
    pull  r2, 1                     ; halfwords
    cfgi  INIT_HI, 0xFFFF
    cfgi  INIT_LO, 0xFFFF
    li    r5, 0
c1: ldm   r3, r5, BUF, 0
    tx    r3, 16
    add   r5, r5, 1
    bne   r5, r2, c1
cw: gets  r3, STATUS
    bbs   r3, 3, cw
    gets  r3, CRC_HI                ; CRC-32 = ~reverse32(register)
    rev   r3, r3, 16
    xor   r3, r3, 0xFFFF
    push  0, r3
    gets  r3, CRC_LO
    rev   r3, r3, 16
    xor   r3, r3, 0xFFFF
    push  0, r3
    jmp   cnext
