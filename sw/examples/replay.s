; Record a signal, then play it back on another pin, exact to the clock cycle.
; LOOM doesn't need to understand the protocol: whatever arrives on RECPIN (an unknown
; remote control, a UART you have no spec for, a bus you want to replay into a device) is
; stored in data memory as {pin levels, cycles since the last change}, moved to OUTPIN, and
; replayed as many times as asked. Change the two .equ lines to use other pins.
;
; Host protocol (thread 0):
;   0x100        start recording RECPIN into data memory from address 0
;   0x200        stop; replies the number of entries (512 at most: one per level change,
;                plus one per 65,535 cycles without a change)
;   0x300, n, g  replay the recording n times on OUTPIN, g slots (4 cycles) between copies;
;                replies 0x8000 when done
; The host can also read the recording over SPI (data memory, from address 0) to look at it,
; or write a waveform of its own there before 0x300.
.include "pins.inc"
.equ RECPIN IN3                     ; ui_in[3]
.equ OUTPIN UIO2                    ; uio[2]

.entry 0 replay

replay:
    li    r6, 0                     ; 1 once the recording has been moved to OUTPIN
    li    r5, 0                     ; entries recorded
cmd:
    pull  r1, HOST
    shr   r2, r1, 8
    beq   r2, 1, rec
    beq   r2, 2, stop
    beq   r2, 3, play
    jmp   cmd

rec:
    li    r1, 1 << RECPIN
    cap   r1, 0
    li    r6, 0
    jmp   cmd

stop:
    capstop
    gets  r5, CAPPTR
    push  HOST, r5
    jmp   cmd

play:
    pull  r7, HOST                  ; copies
    pull  r4, HOST                  ; gap, in slots
    beq   r5, 0, done
    beq   r7, 0, done
    bne   r6, 0, go
    li    r1, 0                     ; move RECPIN's bit to OUTPIN in every entry
    mov   r2, r5
edit:
    ldm   r0, r1, 0, 1              ; pin levels: the high half of the entry
    shr   r0, r0, RECPIN
    and   r0, r0, 1
    shl   r0, r0, OUTPIN
    stm   r0, r1, 0, 1
    add   r1, r1, 1
    djnz  r2, edit
    li    r6, 1
go:
    li    r1, 0
    ldm   r0, r1, 0, 1              ; idle level = the level when recording started
    shr   r0, r0, OUTPIN
    outp  r0, OUTPIN, 1             ; hold that level between copies
    poe   OUTPIN, 1
copy:
    play  r5, r1, 1 << OUTPIN
busy:
    gets  r0, STATUS
    bbs   r0, 1, busy               ; until the last entry has been applied
    capstop                         ; hand the pin back to its register (the idle level)
    waitr r4
    djnz  r7, copy
done:
    li    r0, 0x8000
    push  HOST, r0
    jmp   cmd
