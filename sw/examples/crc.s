; Run bytes from the host through the LCU with the CRC unit on, then return the CRC.
; Host: poly_lo, poly_hi, width, init_hi, init_lo, mode, count, bytes...  -> crc_lo, crc_hi
.entry 0 crc
crc:
    pull  r1, HOST
    cfg   POLY_LO, r1
    pull  r1, HOST
    cfg   POLY_HI, r1
    pull  r1, HOST
    cfg   AUX, r1                   ; CRC width
    pull  r1, HOST
    cfg   INIT_HI, r1
    pull  r1, HOST
    cfg   INIT_LO, r1               ; writing INIT_LO loads the CRC register
    pull  r1, HOST
    cfg   MODE, r1
    cfg   BRD, 4
    cfg   PINS, pins(16)            ; bits go out on OUT4
    pull  r2, HOST
next:
    pull  r3, HOST
    tx    r3, 8
    djnz  r2, next
idle:
    gets  r4, STATUS
    bbs   r4, 3, idle               ; wait until the last bit has gone out
    gets  r4, CRC_LO
    push  HOST, r4
    gets  r4, CRC_HI
    push  HOST, r4
    halt
