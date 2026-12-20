; USB low-speed style line coding demo: NRZI + bit stuffing (a 0 after six 1s).
; Thread 0 transmits host bytes (LSB first) on OUT4; thread 1 receives on IN4,
; starting at the first edge, keeping the bit clock across bytes and re-aligning on edges.
; Host: thread 0 and thread 1 each get cycles-per-bit first.
.include "pins.inc"
.equ USB_MODE NRZI | STUFF_ONES | (6 << KSHIFT)
.entry 0 usb_tx
.entry 1 usb_rx
usb_tx:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(OUT4)
    cfg   MODE, USB_MODE
    pset  OUT4, 1                   ; idle (J)
tx_next:
    pull  r2, HOST
    tx    r2, 8
    jmp   tx_next
usb_rx:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(0, IN4, 0, 1)  ; ESTART: SYNC begins with a transition
    cfg   MODE, USB_MODE
    cfg   AUX, RXCONT | SEAMLESS | RESYNC
rx_next:
    rx    r2, 8
    push  HOST, r2
    jmp   rx_next
