; HC-SR04 ultrasonic distance sensor: a 10 us trigger pulse, then the sensor raises ECHO for
; as long as the sound took to come back. Firmware counts the echo in steps of one
; millimetre of distance, so the reply is already in mm. A step is a number of slots from the
; host: 48 slots = 5.76 us per mm (the datasheet's 58 us per cm is 48.3 slots).
;   TRIG = OUT2, ECHO = IN6 (through a divider: the sensor runs at 5 V)
; Host protocol (thread 0): first word = slots per mm step. Then any word starts a
; measurement. Reply: distance in mm, or 0xFFFF if no echo started within 7.8 ms, or
; 0xFFFE if the echo lasted longer than 6 m (the sensor's "nothing there").
.include "pins.inc"
.equ TRIG OUT2
.equ ECHO IN6

.entry 0 sr04

sr04:
    pset  TRIG, 0
    pull  r7, HOST
    sub   r7, r7, 3                 ; TSET n + the loop's 2 other slots + 1 = one step
cmd:
    pull  r1, HOST
    pset  TRIG, 1
    tset  100                       ; 12 us
    twait
    pset  TRIG, 0
    tset  65535
    waitp ECHO, 1, 1
    bpc   ECHO, noecho
    li    r2, 0
step:
    tset  r7
    add   r2, r2, 1
    bpc   ECHO, done
    twait
    li    r3, 6000
    blt   r2, r3, step
    li    r2, 0xFFFE
    tset  65535                     ; give the sensor time to give up (38 ms on the HC-SR04)
    waitp ECHO, 0, 1
done:
    push  HOST, r2
    tset  50000                     ; 6 ms before the next trigger: no stray echoes
    twait
    jmp   cmd
noecho:
    li    r2, 0xFFFF
    jmp   done
