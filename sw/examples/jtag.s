; JTAG (IEEE 1149.1) host: walks the TAP state machine, scans a chain for IDCODEs, and shifts
; any instruction or data register. Chain length and IR lengths are found or given at run time.
;   TCK = OUT2, TMS = OUT3, TDI = OUT4, TDO = IN3
; The LCU's clocked mode shifts TDI out and samples TDO on the rising edge of TCK; TMS is a
; plain pin, set between clocks (the clock idles low, so it never changes near an edge).
;
; Host protocol (thread 0): first word = cycles per bit, then commands:
;   0x100          reset the TAPs and scan the chain. For each device, nearest TDO first:
;                  0 (in BYPASS: no IDCODE), or 1, IDCODE low, IDCODE high.
;                  Then 0x8000 (or 0x8001: more than 32 devices, TDO stuck low).
;   0x2nn, d       shift n bits (1-16) of d through the instruction registers; reply: n bits out
;   0x3nn, lo, hi  shift n bits (1-32) through the data registers; reply: bits out, low, high
; Every command ends in Run-Test/Idle.
.include "pins.inc"
.equ TCK OUT2
.equ TMS OUT3
.equ TDI OUT4
.equ TDO IN3

.entry 0 jtag

jtag:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(TDI, TDO, TCK)
    cfg   MODE, CLK                 ; LSB first, TCK idles low, TDO sampled at the rising edge
cmd:
    pull  r1, HOST
    shr   r2, r1, 8
    beq   r2, 1, scan
    beq   r2, 2, irshift
    beq   r2, 3, drshift
    jmp   cmd

scan:
    li    r6, 0xFFFF                ; TDI = 1: after the chain, TDO reads all ones
    pset  TMS, 1
    trx   r2, r6, 5                 ; Test-Logic-Reset, from any state
    pset  TMS, 0
    trx   r2, r6, 1                 ; Run-Test/Idle
    pset  TMS, 1
    trx   r2, r6, 1                 ; Select-DR-Scan
    pset  TMS, 0
    trx   r2, r6, 2                 ; Capture-DR, Shift-DR: every IDCODE (or BYPASS) is loaded
    li    r5, 33
sdev:
    djnz  r5, snext
    li    r2, 0x8001                ; 32 devices and still going: TDO stuck low
    jmp   sexit
snext:
    trx   r1, r6, 1                 ; an IDCODE starts with 1, BYPASS is a single 0
    bbs   r1, 0, sid
    push  HOST, r1
    jmp   sdev
sid:
    trx   r2, r6, 15
    trx   r3, r6, 16
    li    r4, 0x7FFF                ; 32 ones: past the end of the chain
    bne   r2, r4, sfound
    li    r4, 0xFFFF
    bne   r3, r4, sfound
    li    r2, 0x8000
    jmp   sexit
sfound:
    shl   r2, r2, 1
    or    r2, r2, 1
    li    r4, 1
    push  HOST, r4
    push  HOST, r2
    push  HOST, r3
    jmp   sdev
sexit:
    pset  TMS, 1
    trx   r1, r6, 2                 ; Exit1-DR, Update-DR
    pset  TMS, 0
    trx   r1, r6, 1                 ; Run-Test/Idle
    push  HOST, r2
    jmp   cmd

irshift:
    and   r5, r1, 0xFF
    pull  r1, HOST
    pset  TMS, 1
    trx   r2, r2, 2                 ; Select-DR-Scan, Select-IR-Scan
    pset  TMS, 0
    trx   r2, r2, 2                 ; Capture-IR, Shift-IR
    li    r0, 1
    call  chunk
    push  HOST, r3
    jmp   finish

drshift:
    and   r6, r1, 0xFF
    pull  r1, HOST
    pull  r7, HOST
    pset  TMS, 1
    trx   r2, r2, 1                 ; Select-DR-Scan
    pset  TMS, 0
    trx   r2, r2, 2                 ; Capture-DR, Shift-DR
    li    r4, 17
    blt   r6, r4, drshort
    sub   r6, r6, 16
    li    r5, 16
    li    r0, 0
    call  chunk
    push  HOST, r3
    mov   r1, r7
    mov   r5, r6
    li    r0, 1
    call  chunk
    push  HOST, r3
    jmp   finish
drshort:
    mov   r5, r6
    li    r0, 1
    call  chunk
    push  HOST, r3
    li    r3, 0
    push  HOST, r3
finish:                             ; in Exit1-IR or Exit1-DR
    pset  TMS, 1
    trx   r2, r2, 1                 ; Update
    pset  TMS, 0
    trx   r2, r2, 1                 ; Run-Test/Idle
    jmp   cmd

; shift r5 bits of r1 (LSB first); TMS goes high on the last bit if r0 = 1 (leaving Shift-xR).
; r3 = the bits that came out of TDO.
chunk:
    li    r3, 0
    li    r4, 1
cbit:
    bne   r5, 1, cnext
    beq   r0, 0, cnext
    pset  TMS, 1
cnext:
    trx   r2, r1, 1
    bbc   r2, 0, czero
    or    r3, r3, r4
czero:
    shl   r4, r4, 1
    shr   r1, r1, 1
    djnz  r5, cbit
    ret
