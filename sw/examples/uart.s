; UART 8N1: transmitter on thread 0, receiver on thread 1.
; Host protocol (both threads): first word = cycles per bit, then
;   thread 0: each word is a byte to send
;   thread 1: returns each received byte; bit 8 set = framing error (no stop bit)
.include "pins.inc"
.equ TXPIN UIO2                    ; bidirectional: floats at reset, a pull-up keeps it idle
.equ RXPIN IN3

.entry 0 uart_tx
.entry 1 uart_rx

uart_tx:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(TXPIN)
    cfg   MODE, NRZ                 ; LSB first, no clock
    pset  TXPIN, 1                  ; line idles high
    poe   TXPIN, 1
tx_loop:
    pull  r2, HOST
    shl   r2, r2, 1                 ; start bit (0) goes out first
    or    r2, r2, 0x200             ; stop bit
    tx    r2, 10                    ; returns at once; the LCU double-buffers
    jmp   tx_loop

uart_rx:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(0, RXPIN, 0, 1) ; ESTART: timing starts at the start-bit edge
    cfg   MODE, NRZ
    cfg   AUX, 16 | RXCONT          ; keep receiving while this thread handles a byte
rx_loop:
    rx    r2, 10                    ; start + 8 data + stop, sampled at bit centres
    bbs   r2, 0, rx_loop            ; start bit read as 1: a glitch, ignore
    shr   r3, r2, 1
    and   r3, r3, 0xFF
    bbc   r2, 9, rx_bad
    push  HOST, r3
    jmp   rx_loop
rx_bad:
    or    r3, r3, 0x100             ; framing error: report it, keep going
    push  HOST, r3
    jmp   rx_loop
