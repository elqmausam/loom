; DHT22 / AM2302 humidity and temperature sensor, on its own one-wire protocol (not 1-Wire).
; The host pulls the line low for 2 ms; the sensor answers 80 us low, 80 us high, then sends
; 40 bits: each a 50 us low, then high for 26-28 us (0) or 70 us (1). Firmware times every
; high pulse with the thread timer, checks the checksum (sum of the first 4 bytes), and
; reports what went wrong if anything did.
;   DATA = UIO5 (open drain, with a pull-up)
; Host protocol (thread 0): any word starts a reading. Reply: humidity (0.1 %RH),
; temperature (0.1 C, bit 15 = negative), status (0 OK, 1 checksum, 2 no answer, 3 cut short)
.include "pins.inc"
.equ DATA UIO5

.entry 0 dht

dht:
    pset  DATA, 0
    poe   DATA, 0
cmd:
    pull  r1, HOST
    poe   DATA, 1                   ; start signal: 2 ms low
    tset  16666
    twait
    poe   DATA, 0
    tset  1250                      ; the answer's low must start within 150 us
    waitp DATA, 0, 1
    bps   DATA, noanswer
    tset  1250
    waitp DATA, 1, 1                ; 80 us low
    bpc   DATA, cut
    tset  1250
    waitp DATA, 0, 1                ; 80 us high
    bps   DATA, cut
    li    r2, 0                     ; humidity
    li    r3, 0                     ; temperature
    li    r4, 0                     ; checksum byte
    li    r6, 40
bit:
    tset  1250
    waitp DATA, 1, 1                ; end of the 50 us low
    bpc   DATA, cut
    tset  1250
    waitp DATA, 0, 1                ; the high pulse
    bps   DATA, cut
    gets  r5, TIMER                 ; high time = 1250 - timer slots
    shl   r2, r2, 1                 ; 40-bit shift r2:r3:r4 (r4 holds 8 bits)
    shr   r7, r3, 15
    or    r2, r2, r7
    shl   r3, r3, 1
    shr   r7, r4, 7
    or    r3, r3, r7
    shl   r4, r4, 1
    and   r4, r4, 0xFF
    li    r0, 1250 - 417
    bge   r5, r0, nextbit           ; high for less than 50 us: a 0
    or    r4, r4, 1
nextbit:
    djnz  r6, bit
    ; r2 = humidity, r3 = temperature, r4 = checksum (first byte sent is r2's top byte)
    shr   r7, r2, 8                 ; checksum = (h_hi + h_lo + t_hi + t_lo) & 0xFF
    and   r5, r2, 0xFF
    add   r7, r7, r5
    shr   r5, r3, 8
    add   r7, r7, r5
    and   r5, r3, 0xFF
    add   r7, r7, r5
    and   r7, r7, 0xFF
    li    r5, 0
    beq   r7, r4, done
    li    r5, 1
done:
    push  HOST, r2
    push  HOST, r3
    push  HOST, r5
    jmp   cmd
noanswer:
    li    r5, 2
    jmp   fail
cut:
    li    r5, 3
fail:
    li    r2, 0
    push  HOST, r2
    push  HOST, r2
    push  HOST, r5
    tset  65535                     ; let the sensor finish before trying again
    twait
    jmp   cmd
