; Wiegand 26 card-reader output (door controllers): two open-drain lines, D0 and D1, idle
; high. Each bit is a 50 us low pulse on D0 (for a 0) or D1 (for a 1), one every 2 ms.
; 26 bits: even parity over the first 12 data bits, 8-bit facility code, 16-bit card number,
; odd parity over the last 12. Times assume a 33.3 MHz clock (1 slot = 120 ns).
; Host protocol (thread 0): facility, card number. Replies 0x8000 when sent.
.include "pins.inc"
.equ D0 UIO5
.equ D1 UIO6

.entry 0 wiegand

wiegand:
    pset  D0, 0                     ; open drain: OE = 1 pulls low, OE = 0 releases
    pset  D1, 0
    poe   D0, 0
    poe   D1, 0
frame:
    pull  r1, HOST                  ; facility (8 bits)
    pull  r2, HOST                  ; card (16 bits)
    and   r1, r1, 0xFF
    ; even parity over facility (8 bits) + card bits 15..12
    shr   r3, r2, 12
    shl   r4, r1, 4
    or    r3, r3, r4                ; 12 bits
    call  parity                    ; r0 = parity of r3
    mov   r6, r0                    ; even parity bit = parity of the 12 bits
    and   r3, r2, 0xFFF             ; odd parity over card bits 11..0
    call  parity
    xor   r7, r0, 1                 ; odd parity bit
    ; send: P_even, facility (8, MSB first), card (16, MSB first), P_odd
    mov   r3, r6
    li    r5, 1
    call  send
    mov   r3, r1
    li    r5, 8
    call  send
    mov   r3, r2
    li    r5, 16
    call  send
    mov   r3, r7
    li    r5, 1
    call  send
    li    r0, 0x8000
    push  HOST, r0
    jmp   frame

; r0 = XOR of the low 12 bits of r3 (r3 destroyed)
parity:
    li    r0, 0
    li    r4, 12
par:
    xor   r0, r0, r3
    shr   r3, r3, 1
    djnz  r4, par
    and   r0, r0, 1
    ret

; send the low r5 bits of r3, MSB first: 50 us pulse, 2 ms from one pulse to the next
send:
    li    r4, 1
    sub   r0, r5, 1
    shl   r4, r4, r0                ; mask of the first bit
sbit:
    and   r0, r3, r4
    bne   r0, 0, one
    poe   D0, 1
    jmp   held
one:
    poe   D1, 1
    nop                             ; same path length for both
held:
    tset  415                       ; 50 us low
    twait
    poe   D0, 0
    poe   D1, 0
    tset  16245                     ; rest of the 2 ms bit interval
    twait
    shr   r4, r4, 1
    djnz  r5, sbit
    ret
