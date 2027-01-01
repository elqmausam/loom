; Microwire host for a 93C46 EEPROM in x16 mode (64 words of 16 bits).
; CS = OUT2 (active high), SK = OUT3, DI = OUT4 (to the EEPROM), DO = IN3 (from it).
; The LCU's clocked mode does SK and the bits: DI changes while SK is low and the EEPROM takes
; it on the rising edge; DO changes after a rising edge and LOOM takes it on the next one.
; READ is start bit, 10, the address, then a dummy 0 and 16 data bits. WRITE is preceded by
; EWEN (writes enable) and programs when CS falls; LOOM then raises CS again and waits for DO
; to go high (ready), with a timeout, and sends EWDS (writes disable) afterwards.
; Host protocol (thread 0): BRD (cycles per SK period; 34 at 33.3 MHz is under 1 MHz), then
; commands: the address (0-63) for a READ (reply: the word), or 0x100 | address followed by
; the value for a WRITE (reply 0x8000 when programmed, 0x8001 if the EEPROM stayed busy).
.include "pins.inc"
.equ CS    OUT2
.equ SK    OUT3
.equ DI    OUT4
.equ DO    IN3

.entry 0 uwire

uwire:
    pset  CS, 0
    poe   CS, 1
    pull  r1, HOST
    cfg   BRD, r1
    cfgi  PINS, pins(DI, DO, SK)
    cfgi  MODE, CLK | MSB           ; SK idles low
cmd:
    pull  r1, HOST
    and   r2, r1, 63
    bbs   r1, 8, write
    or    r2, r2, 0x180             ; start 1, READ 10, address
    pset  CS, 1
    tx    r2, 9
    rx    r3, 1                     ; the dummy 0
    rx    r3, 16
    call  idle
    push  HOST, r3
    jmp   cmd
write:
    li    r3, 0x130                 ; EWEN: start 1, 00, 11xxxx
    call  insn
    or    r2, r2, 0x140             ; start 1, WRITE 01, address
    pull  r3, HOST
    pset  CS, 1
    tx    r2, 9
    tx    r3, 16
    call  idle                      ; CS falls: programming starts
    pset  CS, 1                     ; status: DO is 0 while busy, 1 when ready
    li    r4, 0
    tset  0xFFFF                    ; about 7.9 ms at 33.3 MHz (the 93C46 takes up to 6 ms)
    waitp DO, 1, 1
    btz   busy
    li    r4, 0x8000
    jmp   wdone
busy:
    li    r4, 0x8001
wdone:
    pset  CS, 0
    li    r3, 0x100                 ; EWDS: start 1, 00, 00xxxx
    call  insn
    push  HOST, r4
    jmp   cmd

insn:                               ; one 9-bit instruction in r3, CS around it
    pset  CS, 1
    tx    r3, 9
idle:                               ; wait for the LCU, then CS low
    gets  r5, STATUS
    bbs   r5, 3, idle
    pset  CS, 0
    ret
