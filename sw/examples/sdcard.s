; SD card host, SD (native) mode, command line only: how a card is brought up before any
; data moves. Written after the held-out draw (sw/oracles/held_out.md).
; A command is 48 bits MSB first on CMD: start 0, transmission 1, 6-bit index, 32-bit
; argument, CRC7 (x^7 + x^3 + 1), end 1, taken by the card on rising CLK edges. The card
; answers on the same wire 2-64 clocks later: 48 bits (R1, R3, R6, R7) or 136 (R2).
; The CRC7 of each command, and of each 48-bit answer that has one, is worked out here.
;   CLK = OUT2, CMD = UIO0 (bidirectional, with a pull-up)
; Host protocol (thread 0): first word = cycles per bit (84 at 33.3 MHz: 397 kHz, under the
; 400 kHz allowed before the card is set up). Then:
;   0x8000                  power-up: 80 clocks with CMD high. Reply 0x8000.
;   index | type << 8, argument high, argument low
;       type 0: no answer (CMD0); 1: 48-bit answer with CRC; 3: 48-bit, no CRC (R3); 2: R2
;       Reply: the answer after its start bit, in 16-bit words (3 for 48 bits: 15 + 16 + 16;
;       9 for R2: 7 + 8 x 16), then 0x8000 | 2 if its CRC7 was wrong, or just 0x8001 if no
;       answer started within 64 clocks.
.include "pins.inc"
.equ CLK  OUT2
.equ CMD  UIO0
.equ BUF  0x1E0

.entry 0 sd

sd:
    pset  CMD, 1
    poe   CMD, 0                    ; released between commands (the pull-up holds it high)
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(CMD, CMD, CLK)
    cfg   MODE, CLK | MSB           ; CLK idles low; the card takes CMD on its rising edge
cmd:
    pull  r1, HOST
    bbc   r1, 15, command
    li    r0, 0xFFFF                ; power-up: 80 clocks, CMD high
    li    r6, 5
pu: tx    r0, 16
    djnz  r6, pu
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd
command:
    pull  r2, HOST                  ; argument
    pull  r3, HOST
    li    r5, 0                     ; CRC7 of the first 40 bits
    and   r0, r1, 0x3F
    or    r0, r0, 0x40              ; start 0, transmission 1, index
    li    r6, 8
    call  crc
    mov   r0, r2
    li    r6, 16
    call  crc
    mov   r0, r3
    li    r6, 16
    call  crc
    and   r0, r1, 0x3F
    or    r0, r0, 0x40
    tx    r0, 8
    tx    r2, 16
    tx    r3, 16
    shl   r5, r5, 1
    or    r5, r5, 1                 ; CRC7 and the end bit
    tx    r5, 8
    shr   r7, r1, 8                 ; answer type
    and   r7, r7, 3
    beq   r7, 0, noans
    li    r6, 64                    ; clock until the card's start bit (N_CR <= 64)
wait:
    rx    r0, 1
    beq   r0, 0, start
    djnz  r6, wait
    li    r0, 0x8001
    push  HOST, r0
    jmp   cmd
start:
    li    r4, 0                     ; BUF index
    beq   r7, 2, long
    rx    r0, 15
    call  keep
    rx    r0, 16
    call  keep
    rx    r0, 16
    call  keep
    jmp   tail
long:
    rx    r0, 7
    call  keep
    li    r6, 8
lw: rx    r0, 16
    call  keep
    djnz  r6, lw
tail:
    rx    r0, 8                     ; 8 more clocks (N_CC) before the next command
    li    r4, 0                     ; send the answer to the host
    beq   r7, 2, push9
    li    r6, 3
    jmp   pushn
push9:
    li    r6, 9
pushn:
    ldm   r0, r4, BUF, 0
    push  HOST, r0
    add   r4, r4, 1
    djnz  r6, pushn
    li    r3, 0x8000
    bne   r7, 1, report             ; only R1, R6 and R7 carry a CRC7
    li    r5, 0                     ; CRC7 over start bit (0) and the next 39 bits
    li    r0, 0
    li    r6, 1
    call  crc
    li    r4, 0
    ldm   r0, r4, BUF, 0
    li    r6, 15
    call  crc
    li    r4, 1
    ldm   r0, r4, BUF, 0
    li    r6, 16
    call  crc
    li    r4, 2
    ldm   r0, r4, BUF, 0
    shr   r0, r0, 8
    li    r6, 8
    call  crc
    li    r4, 2                     ; (crc used r4)
    ldm   r0, r4, BUF, 0
    shr   r0, r0, 1
    and   r0, r0, 0x7F
    beq   r0, r5, report
    or    r3, r3, 2
report:
    push  HOST, r3
    jmp   cmd
noans:
    gets  r0, STATUS
    bbs   r0, 3, noans
    rx    r0, 8                     ; N_CC
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd

keep:                               ; BUF[r4++] = r0
    stm   r0, r4, BUF, 0
    add   r4, r4, 1
    ret

crc:                                ; r5 = CRC7 (x^7 + x^3 + 1) continued over the r6 low bits
    sub   r7, r6, 1                 ; of r0, MSB first. Uses r4 and r7.
    shr   r7, r0, r7
    shr   r4, r5, 6
    xor   r7, r7, r4
    shl   r5, r5, 1
    and   r5, r5, 0x7F
    bbc   r7, 0, c0
    xor   r5, r5, 0x09
c0: djnz  r6, crc
    ret
