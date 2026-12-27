; 1-Wire controller (standard speed), e.g. for DS18B20 temperature sensors or iButtons.
; LOOM has no 1-Wire hardware: this is plain firmware. One open-drain pin, with the timing
; made by the thread's timer (TSET / TWAIT), which is exact to the slot.
;
; Host protocol (thread 0), one command word at a time:
;   0x100        reset; replies 0 if a device answered with a presence pulse, 1 if not
;   0x2nn        write byte nn (LSB first, as 1-Wire sends it); no reply
;   0x300        read a byte; replies the byte
; Times are in slots: 4 clock cycles, 120 ns at 33.3 MHz. At a slower clock every time
; stretches by the same factor; 1-Wire's wide limits allow down to about 25 MHz.
.include "pins.inc"
.equ DQ UIO4                        ; needs a pull-up (4.7 kOhm) like any 1-Wire bus

.entry 0 onewire

onewire:
    pset  DQ, 0                     ; open drain: out = 0, OE = 1 pulls low, OE = 0 releases
    poe   DQ, 0
cmd:
    pull  r1, HOST
    shr   r2, r1, 8
    beq   r2, 1, reset
    beq   r2, 2, write
    beq   r2, 3, read
    jmp   cmd

reset:                              ; 480 us low, then listen for the presence pulse
    poe   DQ, 1
    tset  4000                      ; 480 us
    twait
    poe   DQ, 0
    tset  583                       ; sample 70 us after the release
    twait
    inp   r3, DQ, 1                 ; 0 = a device is pulling low
    tset  3417                      ; rest of the 480 us recovery
    twait
    push  HOST, r3
    jmp   cmd

write:                              ; 8 slots of 70 us, LSB first
    li    r4, 8
wbit:
    poe   DQ, 1                     ; every slot starts with a low
    bbc   r1, 0, w0
    tset  50                        ; a 1: low for 6 us ...
    twait
    poe   DQ, 0
    tset  533                       ; ... then released for the rest of the slot
    twait
    jmp   wnext
w0: tset  500                       ; a 0: low for 60 us ...
    twait
    poe   DQ, 0
    tset  83                        ; ... then 10 us of recovery
    twait
wnext:
    shr   r1, r1, 1
    djnz  r4, wbit
    jmp   cmd

read:                               ; 8 read slots, LSB first
    li    r4, 8
    li    r5, 0
rbit:
    poe   DQ, 1                     ; 6 us low starts the slot
    tset  50
    twait
    poe   DQ, 0                     ; release; a device sending 0 keeps the line low
    tset  60                        ; sample 13.7 us after the slot started (before 15 us)
    twait
    inp   r3, DQ, 1
    shr   r5, r5, 1
    shl   r3, r3, 7
    or    r5, r5, r3
    tset  465                       ; rest of the 70 us slot
    twait
    djnz  r4, rbit
    push  HOST, r5
    jmp   cmd
