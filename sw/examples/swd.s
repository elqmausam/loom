; ARM Serial Wire Debug (SWD) host: the two-wire debug port of Cortex-M chips.
; Line reset and the JTAG-to-SWD switch, 8-bit requests with parity, turnaround cycles, ACK,
; 32-bit data with parity. SWDIO changes direction inside every transfer.
;   SWCLK = OUT1, SWDIO = UIO0 (bidirectional; a pull-up keeps it high while released)
; The LCU's clocked mode does the clock: the bit goes out while SWCLK is low, the target
; samples it on the rising edge, and a received bit is sampled just before the rising edge.
;
; Host protocol (thread 0): first word = cycles per bit (8 or more), then commands:
;   0x100              line reset, JTAG-to-SWD sequence, line reset, idle. Reply 0x8000.
;   0x0r               transfer, r = APnDP | RnW << 1 | A[3:2] << 2  (bit 4: send a bad parity,
;                      to test error handling). A write is followed by the data: low, high.
;                      Reply: ACK (1 OK, 2 WAIT, 4 FAULT, 7 no answer) | parity error << 3,
;                      then for a read with ACK OK: data low, data high.
.include "pins.inc"
.equ SWCLK OUT1
.equ SWDIO UIO0

.entry 0 swd

swd:
    pset  SWDIO, 1
    poe   SWDIO, 0                  ; released, except while the LCU is sending
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(SWDIO, SWDIO, SWCLK)
    cfg   MODE, CLK                 ; LSB first, clock idles low
cmd:
    pull  r1, HOST
    bbs   r1, 8, linereset
    ; request: start, APnDP, RnW, A2, A3, parity, stop, park (LSB first)
    shr   r2, r1, 2
    xor   r2, r2, r1
    shr   r3, r2, 1
    xor   r2, r2, r3
    bbc   r1, 4, goodpar
    xor   r2, r2, 1
goodpar:
    and   r2, r2, 1
    shl   r2, r2, 5
    and   r3, r1, 15
    shl   r3, r3, 1
    or    r3, r3, r2
    or    r3, r3, 0x81
    tx    r3, 8
    rx    r4, 1                     ; turnaround: the target takes the line
    rx    r4, 3                     ; ACK
    beq   r4, 1, ackok
    rx    r5, 1                     ; turnaround back to the host
    push  HOST, r4
    jmp   idle
ackok:
    bbs   r1, 1, read
    rx    r5, 1                     ; turnaround
    pull  r5, HOST
    pull  r6, HOST
    call  par32                     ; r2 bit 0 = parity of r6:r5
    tx    r5, 16
    tx    r6, 16
    tx    r2, 1
    push  HOST, r4
    jmp   idle
read:
    rx    r5, 16
    rx    r6, 16
    rx    r7, 1                     ; parity
    rx    r3, 1                     ; turnaround
    call  par32
    xor   r2, r2, r7
    and   r2, r2, 1
    shl   r2, r2, 3
    or    r2, r2, r4
    push  HOST, r2
    push  HOST, r5
    push  HOST, r6
idle:
    li    r2, 0
    tx    r2, 8                     ; 8 idle cycles, SWDIO low
    jmp   cmd

par32:                              ; r2 = r5 ^ r6 folded down to bit 0
    xor   r2, r5, r6
    shr   r3, r2, 8
    xor   r2, r2, r3
    shr   r3, r2, 4
    xor   r2, r2, r3
    shr   r3, r2, 2
    xor   r2, r2, r3
    shr   r3, r2, 1
    xor   r2, r2, r3
    ret

linereset:
    li    r2, 0xFFFF
    li    r3, 4
lr1:
    tx    r2, 16                    ; 64 ones
    djnz  r3, lr1
    li    r5, 0xE79E                ; JTAG-to-SWD
    tx    r5, 16
    li    r3, 4
lr2:
    tx    r2, 16
    djnz  r3, lr2
    li    r5, 0
    tx    r5, 8                     ; idle
    li    r5, 0x8000
    push  HOST, r5
    jmp   cmd
