# Held-out protocol draw

To test the claim that LOOM can be programmed for protocols it was not designed for, four
protocols were drawn at random, after the RTL was frozen and after the 27 earlier programs,
and before any work on them started. Each was then written in firmware and checked with
sigrok's decoder for it.

**Pool.** Every decoder in libsigrokdecode 0.5.3 (`sigrok-cli -L`), in its own order, less:
protocols LOOM already had; measurement and helper decoders (counter, timing, jitter,
guess_bitrate, signature, filters, demuxes, stacked command decoders such as spiflash or
eeprom24xx); chip-specific decoders that are commands over I2C, SPI, 1-Wire or UART, which
LOOM already speaks; buses beyond LOOM's 8.3 Mbit/s or 24 pins (FlexRay, LPC, IEEE-488).
That left 27:

arm_tpiu, avr_pdi, cec, dcf77, dsi, em4100, em4305, i2s, iec, ir_rc6, maple_bus, mdio,
microwire, miller, morse, nes_gamepad, ook, qi, sda2506, sdcard_sd, spdif, ssi32,
stepper_motor, swim, t55xx, tdm_audio, usb_power_delivery

**Seed.** 52445541465, the GitHub Actions run ID of the passing v1.5 build: public, and fixed
before the draw. `random.Random(52445541465).sample(pool, 4)` (Python 3.12).

**Drawn:** `sdcard_sd`, `dsi`, `i2s`, `avr_pdi`.

The script that makes the pool and the draw is `draw_held_out.py`; the results are in the
oracle table.
