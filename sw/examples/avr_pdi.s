; AVR PDI programmer (Atmel Program and Debug Interface, used by XMEGA chips).
; Written after the held-out draw (sw/oracles/held_out.md).
; PDI_CLK goes to the AVR's RESET pin; PDI_DATA is one bidirectional line. Frames are 12 bits:
; start 0, 8 data bits LSB first, even parity, 2 stop bits. DATA changes while the clock is
; low and is taken on the rising edge, both ways. After an instruction that reads, the AVR
; waits its guard time in idle bits, then answers on the same line, so the programmer keeps
; the clock running and looks for each start bit. Parity is made and checked here.
;   PDI_CLK = OUT2, PDI_DATA = UIO0 (a pull-up keeps it idle high while released)
; Host protocol (thread 0): first word = cycles per bit (34 at 33.3 MHz: 1 MHz). Then:
;   0                 enable PDI: DATA high with 32 clocks. Reply 0x8000.
;   n | m << 8, then n bytes: send n bytes, then receive m bytes. Reply: each byte received
;                     (| 0x100 parity error, | 0x200 stop bit error), then 0x8000, or 0x8001
;                     if an answer did not start within 300 clocks.
.include "pins.inc"
.equ PCLK  OUT2
.equ PDATA UIO0

.entry 0 pdi

pdi:
    pset  PDATA, 1
    poe   PDATA, 0
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(PDATA, PDATA, PCLK)
    cfg   MODE, CLK                 ; LSB first, clock idles low
cmd:
    pull  r1, HOST
    bne   r1, 0, xfer
    li    r0, 0xFFFF                ; enable: DATA high, 32 clocks
    tx    r0, 16
    tx    r0, 16
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd
xfer:
    and   r2, r1, 0xFF              ; bytes to send
    shr   r3, r1, 8                 ; bytes to receive
send:
    beq   r2, 0, recv
    pull  r0, HOST
    and   r0, r0, 0xFF
    mov   r4, r0                    ; even parity: fold the byte down to one bit
    shr   r5, r4, 4
    xor   r4, r4, r5
    shr   r5, r4, 2
    xor   r4, r4, r5
    shr   r5, r4, 1
    xor   r4, r4, r5
    and   r4, r4, 1
    shl   r4, r4, 9
    shl   r0, r0, 1                 ; start bit 0
    or    r0, r0, r4
    or    r0, r0, 0xC00             ; 2 stop bits
    tx    r0, 12
    sub   r2, r2, 1
    jmp   send
recv:
    beq   r3, 0, done
    li    r6, 300                   ; guard time (up to 128 idle bits) and then a start bit
hunt:
    rx    r0, 1
    beq   r0, 0, frame
    djnz  r6, hunt
    li    r0, 0x8001
    push  HOST, r0
    jmp   cmd
frame:
    rx    r0, 11                    ; 8 data, parity, 2 stops
    and   r4, r0, 0x1FF             ; data and parity: an even number of ones
    shr   r5, r4, 8
    xor   r5, r5, r4
    shr   r7, r5, 4
    xor   r5, r5, r7
    shr   r7, r5, 2
    xor   r5, r5, r7
    shr   r7, r5, 1
    xor   r5, r5, r7
    and   r4, r0, 0xFF
    bbc   r5, 0, pok
    or    r4, r4, 0x100
pok:
    shr   r5, r0, 9
    beq   r5, 3, sok
    or    r4, r4, 0x200
sok:
    push  HOST, r4
    sub   r3, r3, 1
    jmp   recv
done:
    gets  r0, STATUS
    bbs   r0, 3, done
    li    r0, 3                     ; 2 idle bits between instructions
    tx    r0, 2
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd
