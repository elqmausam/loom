; WS2812 / NeoPixel LED strip driver. LOOM has no WS2812 hardware: this is firmware only.
;
; Each WS2812 bit is a high pulse whose length carries the value: about 0.4 us high for a 0
; and 0.8 us high for a 1, 1.25 us per bit. The trick here is to send every data bit as three
; equal "thirds" on the line-coding unit: 1 b 0. A 0 becomes 100 (short pulse), a 1 becomes
; 110 (long pulse). With 14 cycles per third at 33.3 MHz: 0.42 us / 0.84 us high, 1.26 us per
; bit. Firmware only has to spread each nibble over 12 thirds; the LCU keeps the timing exact,
; and back-to-back TX words leave no gap between them.
;
; LED colours live in data memory, one word per LED: 0x00RRGGBB (the host writes them over
; SPI). The strip wants green, red, blue, most significant bit first.
; Host protocol (thread 0): first word = clock cycles per third of a bit (14 at 33.3 MHz),
; then per frame: address of the first LED, number of LEDs. Reply 0x8000 once the frame has
; been sent and latched (line held low for 360 us at 33.3 MHz).
.include "pins.inc"
.equ DOUT OUT6                      ; uo_out[6]: always driven, idles low

.entry 0 ws2812

ws2812:
    pull  r1, HOST
    cfg   BRD, r1
    cfg   PINS, pins(DOUT)
    cfg   MODE, MSB                 ; plain NRZ, MSB first, no clock
    pset  DOUT, 0
frame:
    pull  r2, HOST                  ; address of the first LED
    pull  r3, HOST                  ; number of LEDs
led:
    ldm   r4, r2, 0, 1              ; 0x00RR
    ldm   r5, r2, 0, 0              ; 0xGGBB
    shr   r0, r5, 8                 ; green
    call  byte
    and   r0, r4, 0xFF              ; red
    call  byte
    and   r0, r5, 0xFF              ; blue
    call  byte
    add   r2, r2, 1
    djnz  r3, led
drain:
    gets  r1, STATUS                ; wait until the last bit has left the LCU
    bbs   r1, 3, drain
    tset  3000                      ; latch: line low for 3000 slots (360 us at 33.3 MHz)
    twait
    li    r1, 0x8000
    push  HOST, r1
    jmp   frame

; send byte r0 as 24 thirds, as two 12-bit words (one per nibble)
byte:
    shl   r6, r0, 8                 ; byte in bits 15..8, top nibble first
    li    r7, 2
nibble:
    li    r1, 0x924                 ; 100 100 100 100: every bit starts high, ends low
    bbc   r6, 15, n2
    or    r1, r1, 0x400             ; a 1 also keeps its middle third high
n2: bbc   r6, 14, n3
    or    r1, r1, 0x080
n3: bbc   r6, 13, n4
    or    r1, r1, 0x010
n4: bbc   r6, 12, n5
    or    r1, r1, 0x002
n5: tx    r1, 12                    ; waits only if a word is already queued
    shl   r6, r6, 4
    djnz  r7, nibble
    ret
