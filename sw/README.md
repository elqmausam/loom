# LOOM software: golden model, assembler, examples, tests

```
loom/isa.py      encoding tables (single source of truth)
loom/model.py    cycle-exact golden model
loom/asm.py      assembler   (python3 -m loom.asm examples/uart.s -o uart.hex --json uart.json)
loom/devices.py  reference devices: UART monitor/driver, SPI target, I2C target, WS2812 strip,
                 1-Wire target, CAN receiver, recorder, quadrature encoder
loom/decoders.py offline decoders written from each protocol's spec (NEC, Wiegand, DShot, DMX512,
                 LIN, Modbus RTU, PS/2, UART), working on recorded waveforms in microseconds
loom/sim.py      run a program with a scripted host
examples/        uart.s  spi.s  i2c.s  crc.s  usb_phy.s  bridge.s (4 protocols at once)
                 written after the RTL was frozen, firmware only:
                 ws2812.s  onewire.s  replay.s  can.s  lin.s  modbus.s  dmx512.s  dshot.s
                 nec.s  wiegand.s  ps2kbd.s  quadrature.s
tests/           125 tests
```

Run from this folder:

```
python3 -m pip install pytest
python3 -m pytest -q
python3 -m loom.asm examples/i2c.s -l
```

The device models never call into the LCU code: they only watch pin levels cycle by cycle,
like a real peripheral or logic analyser. A wrong LCU can't pass by agreeing with itself.
