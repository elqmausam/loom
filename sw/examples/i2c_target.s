; I2C target (peripheral): LOOM answers at a 7-bit address like a sensor or EEPROM would.
; 256 byte-wide registers in data memory (0x100 + n, low half), with a register pointer:
;   write: START, addr+W, pointer, data, data, ...       (pointer auto-increments)
;   read:  START, addr+R, data, data, ...  (from the pointer; the controller NACKs the last)
;   a write of just the pointer, then a repeated START and a read, works as usual.
; Every byte written is also reported to the host. Addresses that aren't ours are ignored.
; Firmware only: SCL and SDA are polled together in one INP so START, STOP and data are told
; apart from a single sample. After each byte LOOM holds SCL low (clock stretching, part of
; the I2C standard) while it decides to ACK or gets the next byte ready, so every bit is on
; SDA before SCL rises. Tested at 100 and 400 kHz, and checked with sigrok's I2C decoder.
;   SCL = UIO6, SDA = UIO7 (open drain, with pull-ups)
; Host protocol (thread 0): first word = own 7-bit address. Replies: pointer << 8 | data for
; every byte written.
.include "pins.inc"
.equ SCL  UIO6
.equ SDA  UIO7
.equ REGS 0x100

.entry 0 i2ct

i2ct:
    pset  SCL, 0
    pset  SDA, 0
    poe   SCL, 0
    poe   SDA, 0
    pull  r7, HOST                  ; our address
    li    r6, 0                     ; register pointer
idle:                               ; wait for START: SDA falls while SCL stays high
    inp   r0, SCL, 2                ; bit 0 = SCL, bit 1 = SDA
    bne   r0, 3, idle
idle_hi:
    inp   r0, SCL, 2
    beq   r0, 3, idle_hi
    bne   r0, 1, idle
start:
    waitp SCL, 0
    call  rbyte                     ; address byte
    bne   r0, 0, cond
    shr   r2, r1, 1
    bne   r2, r7, notus
    call  ack
    bbs   r1, 0, rd
    call  rbyte                     ; register pointer
    bne   r0, 0, cond
    mov   r6, r1
    call  ack
wr:
    call  rbyte
    bne   r0, 0, cond
    call  ack                       ; ACK first: at 400 kHz SCL is low for only 1.3 us
    and   r6, r6, 0xFF
    stm   r1, r6, REGS, 0
    shl   r2, r6, 8
    or    r2, r2, r1
    push  HOST, r2
    add   r6, r6, 1
    jmp   wr
cond:                               ; START or STOP in the middle of a byte
    beq   r0, 1, start
    jmp   idle
notus:                              ; not our address: let go of SCL, wait for the next START
    poe   SCL, 0
    jmp   idle

rd:                                 ; send bytes until the controller NACKs. SCL is held low
    and   r6, r6, 0xFF              ; by us here, so the first bit can be got ready
    ldm   r1, r6, REGS, 0
    add   r6, r6, 1
    li    r3, 8
    shr   r4, r1, 7
    and   r4, r4, 1
    xor   r4, r4, 1
    oep   r4, SDA, 1                ; a 0 pulls SDA low, a 1 releases it
    poe   SCL, 0                    ; let the clock go
rbit:
    shl   r1, r1, 1                 ; the next bit, ready before this one's clock ends
    shr   r4, r1, 7
    and   r4, r4, 1
    xor   r4, r4, 1
    waitp SCL, 1
    waitp SCL, 0
    djnz  r3, rnext
    poe   SDA, 0                    ; release for the controller's ACK
    waitp SCL, 1
    inp   r4, SDA, 1
    waitp SCL, 0
    bne   r4, 0, idle               ; NACK: the controller sends STOP or a repeated START next
    poe   SCL, 1                    ; ACK: hold the clock while the next byte is fetched
    jmp   rd
rnext:
    oep   r4, SDA, 1                ; straight after SCL falls
    jmp   rbit

ack:                                ; SCL is held low by us: pull SDA low, let SCL go for the
    poe   SDA, 1                    ; 9th clock, then hold SCL low again after it
    poe   SCL, 0
    waitp SCL, 1
    waitp SCL, 0
    poe   SCL, 1
    poe   SDA, 0
    ret

; receive a byte, MSB first. SCL is low on entry. r1 = byte, r0 = 0 if complete,
; 1 if a (repeated) START came instead, 2 if a STOP came.
rbyte:
    li    r1, 0
    li    r3, 8
    poe   SCL, 0                    ; release the clock if we were holding it
rb_bit:
    waitp SCL, 1
    inp   r4, SDA, 1
    shl   r1, r1, 1
    or    r1, r1, r4
rb_high:                            ; while SCL is high, SDA must not move
    inp   r5, SCL, 2
    bbc   r5, 0, rb_low
    shr   r5, r5, 1
    beq   r5, r4, rb_high
    li    r0, 1                     ; SDA fell: START
    beq   r5, 0, rb_out
    li    r0, 2                     ; SDA rose: STOP
rb_out:
    ret
rb_low:
    djnz  r3, rb_bit
    poe   SCL, 1                    ; a whole byte: hold SCL low until we are ready
    li    r0, 0
    ret
