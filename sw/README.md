# LOOM software: golden model, assembler, examples, tests

```
loom/isa.py      encoding tables (single source of truth)
loom/model.py    cycle-exact golden model
loom/asm.py      assembler   (python3 -m loom.asm examples/uart.s -o uart.hex --json uart.json)
loom/devices.py  reference devices: UART monitor/driver, SPI target, I2C target, WS2812 strip,
                 1-Wire target, CAN receiver, recorder, quadrature encoder, SWD target,
                 JTAG chain (IEEE 1149.1 TAPs), I2C and SPI controllers, SBUS and MIDI
                 senders, DALI gear, SDI-12 sensor, DHT22, HC-SR04, SD card (SD mode),
                 AVR XMEGA PDI
loom/decoders.py offline decoders written from each protocol's spec (NEC, RC5, Sony SIRC,
                 Wiegand, DShot, DMX512, LIN, Modbus RTU, PS/2, SENT, UART), working on recorded waveforms in microseconds
loom/sim.py      run a program with a scripted host
examples/        uart.s  spi.s  i2c.s  crc.s  usb_phy.s  bridge.s (4 protocols at once)
                 written after the RTL was frozen, firmware only:
                 ws2812.s  onewire.s  replay.s  can.s  lin.s  modbus.s  dmx512.s  dshot.s
                 nec.s  wiegand.s  ps2kbd.s  quadrature.s  swd.s  jtag.s  i2c_target.s
                 spi_target.s  sbus.s  midi.s  dali.s  sent.s  sdi12.s  rc5.s  sirc.s
                 dht22.s  sr04.s  servo.s
                 from the held-out draw: dsi.s  i2s.s  sdcard.s  avr_pdi.s
                 needed small chip changes (v1.7): eth10_tx.s (10BASE-T transmit),
                 usb_tx.s (USB full and low speed transmit)
                 seven more in v1.7: nes.s  tdm.s  mdio.s  microwire.s  cec.s  rc6.s
                 usb_pd.s (USB Power Delivery on CC)
oracles/         independent checkers: check_all.py (python3 -m oracles.check_all), sigrok.py
                 (VCD bridge to sigrok's decoders), decoders/ (two fixed sigrok decoders),
                 eth.py (10BASE-T decoder from IEEE 802.3 clause 14, Wireshark via tshark),
                 usb.py (USB packets for sigrok's usb_signalling and usb_packet),
                 proto5.py (runs of the seven v1.7 protocols, shared with check_all),
                 held_out.md and draw_held_out.py (the random draw)
tests/           261 tests (test_oracles.py is skipped without sigrok-cli, test_eth10.py
                 without scapy)
```

Run from this folder:

```
python3 -m pip install pytest
python3 -m pytest -q
python3 -m loom.asm examples/i2c.s -l
```

The device models never call into the LCU code: they only watch pin levels cycle by cycle,
like a real peripheral or logic analyser. A wrong LCU can't pass by agreeing with itself.
