; 10BASE-T transmitter (IEEE 802.3 clause 14): link pulses, Manchester frames, CRC-32 FCS.
; TD+ = OUT4, TD- = OUT5 (a differential pair: the LCU drives TD- with the complement of TD+).
; Board: each pin through a resistor and a 1:1 Ethernet transformer (or a magjack) to the pair.
;
; Clock: one bit is 100 ns, so the chip clock must be a multiple of 10 MHz with BRD = clock / 10 MHz:
; 20 MHz (BRD 2, a 50 ns half bit is one cycle) or 40 MHz (BRD 4). The two threads:
;   thread 0  sends a link pulse every 16 ms while idle, and frames when the host asks
;   thread 1  runs the same frame through its own LCU's CRC unit, faster than the wire, so the
;             FCS is ready before thread 0 needs it (its LCU drives no pins)
; Host protocol (thread 0): first word = BRD. Then per frame: its length in bytes (destination
; MAC through the end of the payload, 60-1514, without the FCS). The frame is in data memory
; from 0x100, 4 bytes per word, first byte in bits 7..0. Reply 0x8000 when the frame is out.
.include "pins.inc"
.equ TDP   OUT4
.equ TDN   OUT5
.equ FRAME 0x100
.equ PRE   0x5555                   ; preamble: 1010... (LSB first)
.equ SFDW  0xD555                   ; last preamble byte 0x55, then the start delimiter 0xD5
.equ LINK  DIFF                     ; NRZ: a link pulse is one 1 bit, TD+ high and TD- low
.equ DATA  DIFF | MANCH             ; 1 = low then high on TD+ (802.3 Manchester)

.entry 0 eth
.entry 1 fcs

eth:
    pset  TDP, 0                    ; idle: both low, no voltage across the pair
    pset  TDN, 0
    poe   TDP, 1
    poe   TDN, 1
    pull  r1, HOST                  ; BRD (cycles per bit)
    cfg   BRD, r1
    cfgi  PINS, pins(TDP, 0, TDN)
    cfgi  MODE, LINK
    li    r5, 0                     ; r5 = 10000 * BRD slots = 4 ms; four of them between pulses
    li    r7, -3                    ; r7 = 9 * BRD - 3: slots from the last TX to the end of TP_IDL
    mov   r4, r1
m10k:
    add   r5, r5, 10000
    add   r7, r7, 9
    djnz  r4, m10k

idle:
    li    r4, 4
nwait:
    tset  r5
npoll:
    bqe   HOST, ntime
    jmp   frame
ntime:
    btz   nnext
    jmp   npoll
nnext:
    djnz  r4, nwait
    li    r2, 1
    tx    r2, 1                     ; link test pulse: one bit time (100 ns) positive
    jmp   idle

frame:
    pull  r2, HOST                  ; frame length in bytes
    push  1, r2                     ; start the FCS thread on the same frame
fw: gets  r3, STATUS                ; a link pulse may still be going
    bbs   r3, 3, fw
    cfgi  MODE, DATA
    li    r3, PRE
    tx    r3, 16
    tx    r3, 16
    tx    r3, 16
    li    r3, SFDW
    tx    r3, 16
    shr   r4, r2, 2                 ; whole words
    and   r6, r2, 3                 ; bytes left over
    li    r5, 0
    beq   r4, 0, frem
fword:
    ldm   r3, r5, FRAME, 0
    tx    r3, 16
    ldm   r3, r5, FRAME, 1
    tx    r3, 16
    add   r5, r5, 1
    djnz  r4, fword
frem:
    beq   r6, 0, ffcs
    ldm   r3, r5, FRAME, 0
    beq   r6, 1, fone
    tx    r3, 16
    beq   r6, 2, ffcs
    ldm   r3, r5, FRAME, 1
fone:
    tx    r3, 8
ffcs:
    pull  r3, 0                     ; FCS, low half first (thread 1 is well ahead)
    tx    r3, 16
    pull  r3, 0
    tx    r3, 16                    ; waits until the low half starts: from here the timing is exact
    tset  r7
    pset  TDP, 1                    ; TP_IDL: TD+ high once the LCU lets go of the pins...
    twait
    pset  TDP, 0                    ; ...then idle. TP_IDL is 3.5-4 bit times at 20 MHz, 2.75-3.25
                                    ; at 40 MHz (2.5-4.5 allowed), counted from the last rising edge
    cfgi  MODE, LINK
    li    r3, 0x8000
    push  HOST, r3
    jmp   idle

; ---- thread 1: CRC-32 of the frame (802.3: reflected, init all ones, complemented)
fcs:
    cfgi  BRD, 2
    cfgi  PINS, pins(31)            ; no pin: this LCU only computes
    cfgi  POLY_LO, 0x1DB7
    cfgi  POLY_HI, 0x04C1
    cfgi  AUX, 32
    cfgi  MODE, CRC
fnext:
    pull  r2, 1
    cfgi  INIT_HI, 0xFFFF
    cfgi  INIT_LO, 0xFFFF           ; loads the CRC register
    shr   r4, r2, 2
    and   r6, r2, 3
    li    r5, 0
    beq   r4, 0, crem
cword:
    ldm   r3, r5, FRAME, 0
    tx    r3, 16
    ldm   r3, r5, FRAME, 1
    tx    r3, 16
    add   r5, r5, 1
    djnz  r4, cword
crem:
    beq   r6, 0, cdone
    ldm   r3, r5, FRAME, 0
    beq   r6, 1, cone
    tx    r3, 16
    beq   r6, 2, cdone
    ldm   r3, r5, FRAME, 1
cone:
    tx    r3, 8
cdone:
    gets  r3, STATUS
    bbs   r3, 3, cdone
    gets  r3, CRC_HI                ; FCS = ~reverse32(CRC register)
    rev   r3, r3, 16
    xor   r3, r3, 0xFFFF
    push  0, r3
    gets  r3, CRC_LO
    rev   r3, r3, 16
    xor   r3, r3, 0xFFFF
    push  0, r3
    jmp   fnext
