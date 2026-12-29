"""Re-creates the held-out protocol draw (see held_out.md)."""
import random
import subprocess

DONE = {"uart", "spi", "i2c", "can", "lin", "modbus", "dmx512", "dali", "midi", "ir_nec", "ir_rc5",
        "jtag", "swd", "onewire_link", "onewire_network", "ps2", "wiegand", "rgb_led_ws281x", "am230x",
        "pwm", "graycode", "usb_signalling", "usb_packet", "usb_request", "rgb_led_spi"}
HELPERS = {"counter", "timing", "jitter", "guess_bitrate", "signature", "i2cdemux", "i2cfilter",
           "parallel", "seven_segment", "ook_oregon", "ook_vis", "jtag_ejtag", "jtag_stm32",
           "arm_etmv3", "arm_itm", "mcs48", "z80", "rc_encode", "eeprom24xx", "eeprom93xx",
           "spiflash", "sdcard_spi", "edid", "hdcp", "aud"}
CHIPS = {"ade77xx", "adf435x", "adns5020", "amulet_ascii", "atsha204a", "avr_isp", "cc1101", "ds1307",
         "ds2408", "ds243x", "ds28ea00", "enc28j60", "lm75", "max7219", "mlx90614", "mrf24j40",
         "mxc6225xu", "nrf24l01", "nunchuk", "pan1321", "pca9571", "rfm12", "rtc8564", "st7735",
         "tca6408a", "tlc5620", "x2444m", "xfp", "cfp", "lpc", "ac97"}
TOO_FAST = {"flexray", "lpc", "ieee488", "gpib"}
SEED = 52445541465

out = subprocess.run(["sigrok-cli", "-L"], capture_output=True, text=True).stdout
dec = out.split("Supported protocol decoders:")[1].split("Supported output modules")[0]
names = [l.split()[0] for l in dec.strip().splitlines() if l.strip()]
pool = [n for n in names if n not in DONE | HELPERS | CHIPS | TOO_FAST]
print(len(pool), pool)
print("drawn:", random.Random(SEED).sample(pool, 4))
