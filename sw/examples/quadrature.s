; Quadrature encoder reader (motor shafts, knobs): counts the steps of the A and B signals,
; up for A leading B and down for B leading A, and counts any skipped step (both signals
; changing at once) as an error. The thread polls the pins every 7 slots (0.84 us at 33.3 MHz)
; and takes 10 slots to count a step, so edges must be at least 1.3 us apart.
; Host protocol (thread 0): any word with bit 15 clear asks for the count: the reply is the
; position (16 bits, two's complement), then the error count. A word with bit 15 set also
; clears both.
.include "pins.inc"
.equ PIN_A IN4                      ; ui_in[4]
.equ PIN_B IN5                      ; ui_in[5] (must be the pin after PIN_A)

.entry 0 quad

quad:
    li    r5, 0                     ; position
    li    r6, 0                     ; errors
    inp   r1, PIN_A, 2              ; bit 0 = A, bit 1 = B
    shr   r2, r1, 1                 ; Gray code -> 0, 1, 2, 3 around the cycle
    xor   r3, r1, r2
loop:
    inp   r1, PIN_A, 2
    shr   r2, r1, 1
    xor   r1, r1, r2
    sub   r2, r1, r3
    and   r2, r2, 3
    beq   r2, 0, host
    mov   r3, r1
    beq   r2, 1, up
    beq   r2, 3, down
    add   r6, r6, 1                 ; 2: a step was missed
    jmp   loop
up: add   r5, r5, 1
    jmp   loop
down:
    sub   r5, r5, 1
    jmp   loop
host:
    bqe   HOST, loop                ; nothing asked: keep polling
    pull  r0, HOST
    push  HOST, r5
    push  HOST, r6
    bbc   r0, 15, loop
    li    r5, 0
    li    r6, 0
    jmp   loop
