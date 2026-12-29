; SPI target (peripheral), mode 0, MSB first: LOOM answers like an SPI sensor or memory.
; 128 byte-wide registers in data memory (0x100 + n, low half). Each CS-low transaction:
;   first byte = command: bit 7 = 1 read / 0 write, bits 6..0 = first register
;   write: the following bytes are stored, auto-incrementing; each is also reported to the host
;   read:  the following bytes on MISO are the registers, auto-incrementing
; MISO sends 0x00 during the command byte. CS going high ends a transaction at any point.
; Firmware only: CS, SCK and MOSI are three adjacent pins read by one INP, so every sample sees
; all three at the same instant. Tested up to 250 kHz SCK.
;   CS = IN3, SCK = IN4, MOSI = IN5, MISO = OUT1
; Host protocol (thread 0): no setup. Replies: register << 8 | data for every byte written.
.include "pins.inc"
.equ CS   IN3
.equ SCK  IN4
.equ MOSI IN5
.equ MISO OUT1
.equ REGS 0x100

.entry 0 spit

spit:
    pset  MISO, 0
wait_cs:
    waitp CS, 1
    waitp CS, 0                     ; a transaction starts
    li    r1, 0                     ; first MISO byte
    li    r5, 0                     ; byte index
byte:
    li    r2, 0
    li    r3, 8
bit:
    shr   r4, r1, 7                 ; MISO = next bit, while SCK is low
    outp  r4, MISO, 1
    shl   r1, r1, 1
    and   r1, r1, 0xFF
rise:
    inp   r0, CS, 3                 ; bit 0 CS, bit 1 SCK, bit 2 MOSI
    bbs   r0, 0, wait_cs
    bbc   r0, 1, rise
    shr   r4, r0, 2                 ; MOSI at the rising edge
    shl   r2, r2, 1
    or    r2, r2, r4
fall:
    inp   r0, CS, 3
    bbs   r0, 0, wait_cs
    bbs   r0, 1, fall
    djnz  r3, bit
    ; a byte is in; the next MISO bit must be out before the next rising edge
    bne   r5, 0, data
    and   r6, r2, 0x7F              ; command byte: pointer and direction
    shr   r7, r2, 7
    li    r5, 1
    beq   r7, 0, byte
next_out:
    ldm   r1, r6, REGS, 0
    shr   r4, r1, 7                 ; first bit out at once
    outp  r4, MISO, 1
    and   r1, r1, 0xFF
    add   r6, r6, 1
    and   r6, r6, 0x7F
    jmp   byte
data:
    beq   r7, 1, next_out
    stm   r2, r6, REGS, 0
    shl   r4, r6, 8
    or    r4, r4, r2
    push  HOST, r4
    add   r6, r6, 1
    and   r6, r6, 0x7F
    li    r1, 0
    jmp   byte
