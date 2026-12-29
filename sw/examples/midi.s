; MIDI 1.0 (DIN, 31.25 kbaud 8N1): a receiver that parses messages and a transmitter that
; uses running status. Firmware does the MIDI rules on top of the LCU's UART timing:
;  - message length from the status byte (channel voice, system common)
;  - running status: data bytes without a new status byte reuse the last one
;  - real-time bytes (0xF8-0xFF) can arrive anywhere, even between a message's data bytes,
;    and don't disturb it; system common messages cancel running status
;  - System Exclusive (0xF0 ... 0xF7) is skipped
;   MIDI IN = IN7 (from the opto-isolator), MIDI OUT = OUT6
; Host protocol, both threads: first word = cycles per bit (1067 at 33.3 MHz). Then
;   thread 0 replies 2 words per message: status << 8 | data1, data2 (0 if not used)
;   thread 1 takes 2 words per message, the same format, and sends it, leaving out the
;   status byte when running status allows it
.include "pins.inc"
.equ MIN  IN7
.equ MOUT OUT6

.entry 0 midi_in
.entry 1 midi_out

midi_in:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(0, MIN, 0, 1)
    cfg   MODE, NRZ
    cfg   AUX, RXCONT
    li    r6, 0                     ; running status (0: none)
    li    r4, 0                     ; data bytes still needed (9: in SysEx)
in_byte:
    rx    r1, 10
    shr   r1, r1, 1
    and   r1, r1, 0xFF
    li    r2, 0xF8
    bge   r1, r2, realtime
    bbs   r1, 7, status
    bne   r4, 0, data               ; a data byte
    beq   r6, 0, in_byte            ; no status to use: ignore
    mov   r3, r6                    ; running status: start the same message again
    call  length
    mov   r4, r0
data:
    beq   r4, 9, in_byte            ; inside SysEx: skip
    bne   r4, 2, last
    mov   r5, r1                    ; first of two data bytes
    li    r4, 1
    jmp   in_byte
last:
    beq   r0, 2, two                ; r0 = length of the current message
    mov   r5, r1
    li    r1, 0
two:
    shl   r2, r6, 8
    or    r2, r2, r5
    push  HOST, r2
    push  HOST, r1
    li    r4, 0
    li    r2, 0xF0
    blt   r6, r2, in_byte
    li    r6, 0                     ; system common: no running status afterwards
    jmp   in_byte
status:
    li    r4, 0
    sub   r2, r1, 0xF0
    beq   r2, 7, in_byte            ; 0xF7: end of SysEx
    li    r6, 0
    bne   r2, 0, not_sysex
    li    r4, 9                     ; 0xF0: SysEx until 0xF7
    jmp   in_byte
not_sysex:
    mov   r6, r1
    mov   r3, r1
    call  length
    mov   r4, r0
    bne   r0, 0, in_byte
    shl   r2, r1, 8                 ; a message with no data bytes (0xF6)
    push  HOST, r2
    push  HOST, r4
    li    r6, 0
    jmp   in_byte
realtime:
    shl   r2, r1, 8
    li    r3, 0
    push  HOST, r2
    push  HOST, r3
    jmp   in_byte

; r0 = number of data bytes after status byte r3
length:
    shr   r0, r3, 4
    beq   r0, 0xC, one
    beq   r0, 0xD, one
    bne   r0, 0xF, two_b
    and   r0, r3, 0xF               ; system common, by the low nibble
    beq   r0, 2, two_b              ; 0xF2 song position
    beq   r0, 1, one                ; 0xF1 time code
    beq   r0, 3, one                ; 0xF3 song select
    li    r0, 0
    ret
one:
    li    r0, 1
    ret
two_b:
    li    r0, 2
    ret

midi_out:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(MOUT)
    cfg   MODE, NRZ
    pset  MOUT, 1
    li    r6, 0                     ; status last sent (running status)
out_msg:
    pull  r1, HOST
    pull  r2, HOST
    shr   r3, r1, 8                 ; status
    li    r4, 0xF8
    bge   r3, r4, out_rt
    beq   r3, r6, out_data          ; same status as last time: leave it out
    mov   r5, r3
    call  send
    li    r6, 0
    li    r4, 0xF0
    bge   r3, r4, out_data          ; system common: no running status
    mov   r6, r3                    ; channel message: can be reused
out_data:
    call  length
    beq   r0, 0, out_msg
    and   r5, r1, 0x7F
    call  send
    beq   r0, 1, out_msg
    and   r5, r2, 0x7F
    call  send
    jmp   out_msg
out_rt:                             ; real-time: sent as is, running status kept
    mov   r5, r3
    call  send
    jmp   out_msg

send:                               ; one 8N1 frame of r5
    shl   r7, r5, 1
    or    r7, r7, 0x200
    tx    r7, 10
    ret
