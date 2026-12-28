; Modbus RTU master (industrial sensors, PLCs, energy meters) over an RS-485 driver.
; The program buffers a request, appends the CRC-16/MODBUS (low byte first), switches the
; driver on, sends every byte back to back (8N1) and switches the driver off after the last
; stop bit, then keeps the line silent for 3.5 character times so the next frame is seen as
; a new one, as the Modbus spec requires.
; Host protocol (thread 0): first word = clock cycles per bit (3472 at 33.3 MHz = 9600 bit/s),
; then per request: number of bytes (address, function, data; 1..250), the bytes.
; Replies 0x8000 when sent. Buffer: data memory from address 0x180, one byte per word.
.include "pins.inc"
.equ TXPIN OUT1                     ; uo_out[1] to the driver's DI, idles high
.equ DE    OUT7                     ; uo_out[7] to the driver's DE (high = transmit)
.equ BUF   0x180

.entry 0 modbus

modbus:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(TXPIN)
    cfg   MODE, 0
    pset  TXPIN, 1
    pset  DE, 0
    shr   r7, r1, 2                 ; r7 = slots per bit
request:
    pull  r2, HOST                  ; byte count
    li    r5, 0xFFFF                ; CRC
    li    r3, BUF
    mov   r4, r2
fill:
    pull  r0, HOST
    and   r0, r0, 0xFF
    stm   r0, r3, 0, 0
    add   r3, r3, 1
    xor   r5, r5, r0                ; CRC-16/MODBUS, reflected polynomial 0xA001
    li    r6, 8
crcbit:
    bbc   r5, 0, crc0
    shr   r5, r5, 1
    xor   r5, r5, 0xA001
    jmp   crcn
crc0:
    shr   r5, r5, 1
crcn:
    djnz  r6, crcbit
    djnz  r4, fill
    and   r0, r5, 0xFF              ; CRC low byte, then high byte
    stm   r0, r3, 0, 0
    shr   r0, r5, 8
    stm   r0, r3, 1, 0
    add   r2, r2, 2
    pset  DE, 1                     ; driver on one bit before the first start bit
    tset  r7
    twait
    li    r3, BUF
send:
    ldm   r0, r3, 0, 0
    shl   r0, r0, 1
    or    r0, r0, 0x200
    tx    r0, 10
    add   r3, r3, 1
    djnz  r2, send
drain:
    gets  r0, STATUS
    bbs   r0, 3, drain
    pset  DE, 0                     ; driver off after the last stop bit
    ; 3.5 characters = 35 bit times of silence
    shl   r0, r7, 5
    shl   r1, r7, 1
    add   r0, r0, r1
    add   r0, r0, r7
    tset  r0
    twait
    li    r0, 0x8000
    push  HOST, r0
    jmp   request
