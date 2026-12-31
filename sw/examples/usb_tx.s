; USB packet transmitter, full speed (12 Mbit/s) or low speed (1.5 Mbit/s), on a real D+/D- pair.
; D+ = uio[0], D- = uio[1], each through the usual 27 ohm series resistor. The lines are never
; driven between packets, so the bus idles at J through its pull-up and pull-down resistors.
;
; The line-coding unit does the electrical layer: NRZI, a stuffed 0 after six 1s, the
; differential pair (DIFF) and the end of packet (EOP: two bit times of SE0, then one of J,
; then the pins are let go). Thread 1 runs the payload through its own LCU's CRC unit, with no
; pins, at 2 cycles a bit, and hands thread 0 the CRC16 of a DATA packet before it starts.
;
; Clock: full speed needs 3 or 4 cycles per bit, so a 36 MHz or 48 MHz clock; low speed
; works at any clock (BRD = clock / 1.5 MHz: 24 at 36 MHz, 22 at 33.3 MHz, within 1.5 %).
; Host protocol (thread 0): BRD, then 0 for full speed or 1 for low speed. Per packet: a header
; word PID | payload bytes << 8 | 0x8000 to append the CRC16 (DATA packets). A token's address,
; endpoint and CRC5 go in the payload as the host computed them. The payload is in data memory
; from 0x100, 4 bytes per word, first byte in bits 7..0. Reply 0x8000 when the packet is out.
.include "pins.inc"
.equ DP    UIO0
.equ DM    UIO1
.equ BUF   0x100
.equ USBM  DIFF | EOP | NRZI | STUFF_ONES | (6 << KSHIFT)

.entry 0 usb
.entry 1 crc

usb:
    poe   DP, 0                     ; never drive the pins from the registers
    poe   DM, 0
    pull  r1, HOST                  ; BRD
    cfg   BRD, r1
    pull  r2, HOST                  ; 0 = full speed (J: D+ high), 1 = low speed (J: D- high)
    beq   r2, 0, fs
    cfgi  PINS, pins(DM, 0, DP)     ; the data pin is the one that is high in J
    jmp   go
fs: cfgi  PINS, pins(DP, 0, DM)
go: cfgi  MODE, USBM

pkt:
    pull  r3, HOST                  ; PID | bytes << 8 | crc flag
    li    r1, 0                     ; the CRC16 of no data is 0000
    bbc   r3, 15, psend
    and   r2, r3, 0x7F00
    beq   r2, 0, psend
    push  1, r3                     ; thread 1 computes the CRC16 first (2 cycles a bit, so
    pull  r1, 0                     ; about 0.5 us a byte at 36 MHz); then the packet goes out
psend:                              ; without a gap
    and   r2, r3, 0xFF
    shl   r2, r2, 8
    or    r2, r2, 0x80              ; SYNC (KJKJKJKK = 0x80, LSB first), then the PID
    tx    r2, 16
    shr   r2, r3, 8
    and   r2, r2, 0x7F              ; payload bytes
    shr   r4, r2, 2                 ; whole words
    and   r6, r2, 3                 ; bytes left over
    li    r5, 0
    beq   r4, 0, prem
pword:
    ldm   r7, r5, BUF, 0
    tx    r7, 16
    ldm   r7, r5, BUF, 1
    tx    r7, 16
    add   r5, r5, 1
    djnz  r4, pword
prem:
    beq   r6, 0, pcrc
    ldm   r7, r5, BUF, 0
    beq   r6, 1, pone
    tx    r7, 16
    beq   r6, 2, pcrc
    ldm   r7, r5, BUF, 1
pone:
    tx    r7, 8
pcrc:
    bbc   r3, 15, pend
    tx    r1, 16
pend:                               ; the LCU adds the end of packet by itself
    gets  r7, STATUS
    bbs   r7, 3, pend
    li    r7, 0x8000
    push  HOST, r7
    jmp   pkt

; ---- thread 1: CRC16 of the payload (USB: x^16+x^15+x^2+1, reflected, init and xorout all ones)
crc:
    cfgi  BRD, 2
    cfgi  PINS, pins(31)            ; no pin: this LCU only computes
    cfgi  POLY_LO, 0x8005
    cfgi  POLY_HI, 0
    cfgi  AUX, 16
    cfgi  MODE, CRC
cnext:
    pull  r3, 1                     ; only DATA packets with a payload come here
    cfgi  INIT_LO, 0xFFFF           ; loads the CRC register
    shr   r2, r3, 8
    and   r2, r2, 0x7F
    shr   r4, r2, 2
    and   r6, r2, 3
    li    r5, 0
    beq   r4, 0, crem
cword:
    ldm   r7, r5, BUF, 0
    tx    r7, 16
    ldm   r7, r5, BUF, 1
    tx    r7, 16
    add   r5, r5, 1
    djnz  r4, cword
crem:
    beq   r6, 0, cdone
    ldm   r7, r5, BUF, 0
    beq   r6, 1, cone
    tx    r7, 16
    beq   r6, 2, cdone
    ldm   r7, r5, BUF, 1
cone:
    tx    r7, 8
cdone:
    gets  r7, STATUS
    bbs   r7, 3, cdone
    gets  r7, CRC_LO                ; CRC16 = ~reverse16(CRC register), sent LSB first
    rev   r7, r7, 16
    xor   r7, r7, 0xFFFF
    push  0, r7
    jmp   cnext
