; MDIO / SMI station management (IEEE 802.3 clause 22): reads and writes the registers of an
; Ethernet PHY. MDC = OUT2, MDIO = uio[0] (bidirectional, with the usual 1.5 kohm pull-up).
; The LCU's clocked mode does MDC and the bits: MDIO changes while MDC is low and is taken on
; the rising edge, MSB first. Frame: 32 ones of preamble, ST 01, OP, PHYAD, REGAD, then
; for a write the turnaround 10 and 16 data bits; for a read the line is released, the PHY
; drives 0 in the second turnaround bit, and LOOM reads its 16 data bits.
; Host protocol (thread 0): BRD (cycles per MDC period; 16 or more keeps MDC under 2.5 MHz at
; 33.3 MHz), then commands: PHYAD << 5 | REGAD for a read (reply: the value), or
; 0x400 | PHYAD << 5 | REGAD followed by the value for a write (reply 0x8000).
.include "pins.inc"
.equ MDC   OUT2
.equ MDIO  UIO0

.entry 0 mdio

mdio:
    pset  MDIO, 1
    poe   MDIO, 0                   ; released, except while the LCU is sending
    pull  r1, HOST
    cfg   BRD, r1
    cfgi  PINS, pins(MDIO, MDIO, MDC)
    cfgi  MODE, CLK | MSB           ; MDC idles low
cmd:
    pull  r1, HOST
    li    r2, 0xFFFF
    tx    r2, 16                    ; preamble: 32 ones
    tx    r2, 16
    and   r3, r1, 0x3FF             ; PHYAD, REGAD
    bbs   r1, 10, write
    or    r3, r3, 0x1800            ; ST 01, OP 10 (read)
    tx    r3, 14
    rx    r4, 2                     ; turnaround: released, then the PHY's 0
    rx    r4, 16
    push  HOST, r4
    jmp   cmd
write:
    or    r3, r3, 0x1400            ; ST 01, OP 01 (write)
    shl   r3, r3, 2
    or    r3, r3, 2                 ; turnaround 10
    tx    r3, 16
    pull  r4, HOST
    tx    r4, 16
wdone:
    gets  r5, STATUS
    bbs   r5, 3, wdone
    li    r5, 0x8000
    push  HOST, r5
    jmp   cmd
