"""Checks LOOM's protocol programs with sigrok's decoders (libsigrokdecode), which were
written by other people from the specifications. Each case runs a program on the
cycle-exact model, records its pins, has sigrok decode them, and compares what sigrok saw
with what was meant to happen (and, for receivers, with what LOOM itself reported).

    python3 -m oracles.check_all            # prints a table; exit 1 if any case fails
    python3 -m oracles.check_all --md FILE  # also writes the table as markdown
"""
import random
import sys
from loom.devices import b
from loom.sim import load, Host
from loom import devices as dv
from oracles import sigrok as sr

CASES = []


def case(name, decoder):
    def reg(f):
        CASES.append((name, decoder, f))
        return f
    return reg


def run(prog, devices, feeds, cycles, until=None, dmem=None, pulldown=0):
    m = load(prog, devices=devices)
    m.pullup &= ~pulldown
    for a, v in (dmem or {}).items():
        m.dmem[a] = v
    h = Host(m)
    for t, w in feeds.items():
        h.send(t, *w)
    h.run(cycles, until=until)
    return m, h


def hexs(xs):
    return [f"{x:02X}" for x in xs]


class Envelope(dv.Device):
    """What an IR receiver module (TSOP-style) outputs: low while carrier is present on
    the LED pin, high otherwise. Carrier gaps shorter than `hold` cycles are bridged."""

    def __init__(self, pin, hold):
        self.pin, self.hold, self.last_on, self.rec = pin, hold, -10**9, dv.Recorder([0])
        self.changes = []
        self.v = 1

    def observe(self, c, lv):
        if lv >> self.pin & 1:
            self.last_on = c
        v = 0 if c - self.last_on < self.hold else 1
        if v != self.v or not self.changes:
            self.changes.append((c, (v,)))
            self.v = v


# --------------------------------------------------------------------------- UART
@case("UART transmit, 115200 8N1", "uart")
def _():
    rec = dv.Recorder([2])
    data = list(b"Hello, sigrok!")
    run("uart.s", [rec], {0: [289] + data}, len(data) * 2890 + 20000)
    got = sr.decode(rec, ["tx"], ["uart:tx=tx:baudrate=115200"], "uart=tx-data")
    return hexs(data), got


@case("UART receive, 115200 8N1: LOOM's bytes vs sigrok's", "uart")
def _():
    rnd = random.Random(1)
    data = [rnd.randrange(256) for _ in range(20)]
    s = dv.SerialSender(8, 289.35, [(3000, data)])
    rec = dv.Recorder([8])
    m, h = run("uart.s", [s, rec], {1: [289]}, int(s.end) + 5000)
    got = sr.decode(rec, ["rx"], ["uart:rx=rx:baudrate=115200"], "uart=rx-data")
    return got, hexs(h.got[1])


# --------------------------------------------------------------------------- SPI
for mode in range(4):
    @case(f"SPI controller, mode {mode}", "spi")
    def _(mode=mode):
        tgt = dv.SpiTarget(3, 14, 15, 8, mode=mode, reply=lambda i, last: 0xA0 + i)
        rec = dv.Recorder([3, 14, 15, 8])
        tx = [0x12, 0x34, 0x56, 0x78]
        m, h = run("spi.s", [tgt, rec], {0: [8, mode, len(tx)] + tx}, 4000)
        opts = f"spi:cs=cs:clk=clk:mosi=mosi:miso=miso:cpol={mode >> 1}:cpha={mode & 1}"
        mosi = sr.decode(rec, ["cs", "clk", "mosi", "miso"], [opts], "spi=mosi-data")
        miso = sr.decode(rec, ["cs", "clk", "mosi", "miso"], [opts], "spi=miso-data")
        return hexs(tx) + hexs([0xA0, 0xA1, 0xA2, 0xA3]), mosi + miso


# --------------------------------------------------------------------------- I2C
def hdr(addr, rw, n, rs=False):
    return (addr << 1 | rw) | (n << 8) | (0x8000 if rs else 0)


@case("I2C controller: write, repeated START, read", "i2c")
def _():
    regs = [0] * 256
    regs[0x10:0x13] = [0x11, 0x22, 0x33]
    tgt = dv.I2CTarget(0, 1, 0x50, regs=regs)
    rec = dv.Recorder([0, 1])
    run("i2c.s", [tgt, rec], {0: [40, hdr(0x50, 0, 3), 0x20, 0xDE, 0xAD,
                                    hdr(0x50, 0, 1, rs=True), 0x10, hdr(0x50, 1, 3)]}, 40000)
    got = sr.decode(rec, ["scl", "sda"], ["i2c:scl=scl:sda=sda"],
                    "i2c=address-read:address-write:data-read:data-write:ack:nack")
    got = [x for x in got if x not in ("Write", "Read")]
    want = ["Address write: 50", "ACK", "Data write: 20", "ACK", "Data write: DE", "ACK",
            "Data write: AD", "ACK", "Address write: 50", "ACK", "Data write: 10", "ACK",
            "Address read: 50", "ACK", "Data read: 11", "ACK", "Data read: 22", "ACK",
            "Data read: 33", "NACK"]
    return want, got


@case("I2C target (LOOM is the device), 400 kHz", "i2c")
def _():
    ctl = dv.I2CController(6, 7, 400, [("w", 0x42, [0x10, 0xAB]), ("wr", 0x42, [0x10], 2)])
    rec = dv.Recorder([6, 7])
    run("i2c_target.s", [ctl, rec], {0: [0x42]}, 200000, until=lambda h: ctl.done,
        dmem={0x111: 0x5C})
    got = sr.decode(rec, ["scl", "sda"], ["i2c:scl=scl:sda=sda"],
                    "i2c=address-read:address-write:data-read:data-write:ack:nack")
    got = [x for x in got if x not in ("Write", "Read")]
    want = ["Address write: 42", "ACK", "Data write: 10", "ACK", "Data write: AB", "ACK",
            "Address write: 42", "ACK", "Data write: 10", "ACK",
            "Address read: 42", "ACK", "Data read: AB", "ACK", "Data read: 5C", "NACK"]
    return want, got


@case("SPI target (LOOM is the device), 250 kHz", "spi")
def _():
    ctl = dv.SpiController(8, 9, 10, 13, 250, [[0x05, 0x11, 0x22], [0x85, 0, 0]])
    rec = dv.Recorder([8, 9, 10, 13])
    run("spi_target.s", [ctl, rec], {}, 200000, until=lambda h: ctl.done)
    miso = sr.decode(rec, ["cs", "clk", "mosi", "miso"], ["spi:cs=cs:clk=clk:mosi=mosi:miso=miso"],
                     "spi=miso-data")
    return hexs([0, 0, 0, 0, 0x11, 0x22]), miso


# --------------------------------------------------------------------------- 1-Wire, WS2812
@case("1-Wire: reset, presence, READ ROM", "onewire_link + onewire_network")
def _():
    rom = [0x28, 0xFF, 0x4B, 0x1D, 0x61, 0x16, 0x03, 0x00]
    rom[7] = dv.crc8_dallas(rom[:7])
    dev = dv.OneWireDevice(4, rom)
    rec = dv.Recorder([4])
    run("onewire.s", [dev, rec], {0: [0x100, 0x233] + [0x300] * 8}, 400000)
    got = sr.decode(rec, ["owr"], ["onewire_link:owr=owr", "onewire_network"], "onewire_network",
                    downsample=300)
    v = sum(x << (8 * i) for i, x in enumerate(rom))
    return ["Reset/presence: true", "ROM command: 0x33 'Read ROM'", f"ROM: 0x{v:016x}"], got


@case("WS2812 LEDs, 3 colours", "rgb_led_ws281x")
def _():
    strip = dv.WS2812Chain(18, 3)
    rec = dv.Recorder([18])
    cols = [(0xFF, 0x00, 0x80), (0x12, 0x34, 0x56), (0x00, 0xFF, 0x01)]
    dmem = {40 + i: r << 16 | g << 8 | b for i, (r, g, b) in enumerate(cols)}
    run("ws2812.s", [strip, rec], {0: [14, 40, 3]}, 20000, dmem=dmem)
    got = sr.decode(rec, ["din"], ["rgb_led_ws281x:din=din"], "rgb_led_ws281x=rgb")
    return [f"#{r:02x}{g:02x}{b:02x}" for r, g, b in cols], [x.lower() for x in got]


# --------------------------------------------------------------------------- automotive, industrial
@case("CAN 2.0A, 505 kbit/s, 3 frames", "can")
def _():
    # (0x7F0-0x7FF are not allowed by CAN 2.0A: sigrok rightly flags them)
    frames = [(0x123, [0x11, 0x22, 0x33]), (0x7EF, []), (0x000, [0x00] * 8), (0x555, [0xFF] * 4)]
    node = dv.CanNode(1, 66, ack=True)
    rec = dv.Recorder([1])
    run("can.s", [node, rec], {0: [66] + [x for i, d in frames for x in [i, len(d), *d]]},
        len(frames) * 140 * 66 + 20000)
    got = sr.decode(rec, ["can"], ["can:can_rx=can:nominal_bitrate=505050:sample_point=60"],
                    "can=id:data:warnings")
    want = []
    for i, d in frames:
        want += [f"Identifier: {i} (0x{i:x})"] + [f"Data byte {k}: 0x{x:02x}" for k, x in enumerate(d)]
    return want, got


@case("LIN 2.x, 19.2 kbit/s: break, sync, PID, data, checksum", "uart + lin")
def _():
    frames = [(0x10, [1, 2, 3, 4]), (0x3C, [0xA5] * 8), (0x3D, [0x01]), (0x22, [7, 8])]
    rec = dv.Recorder([14])
    run("lin.s", [rec], {0: [1736] + [x for i, d in frames for x in [i, len(d), *d]]},
        len(frames) * 140 * 1736 + 20000)
    got = sr.decode(rec, ["tx"], ["uart:rx=tx:baudrate=19200", "lin"], "lin")
    want = []
    for i, d in frames:
        pid = i | (b(i, 0) ^ b(i, 1) ^ b(i, 2) ^ b(i, 4)) << 6 | (1 ^ b(i, 1) ^ b(i, 3) ^ b(i, 4) ^ b(i, 5)) << 7
        s = 0 if i in (0x3C, 0x3D) else pid               # diagnostic frames: classic checksum
        for x in d:
            s += x
            s = (s & 0xFF) + (s >> 8)
        want += ["Break condition", "Sync", f"ID: {i:02X} Parity: {pid >> 6} (ok)"] + \
            [f"Data: 0x{x:02X}" for x in d] + [f"Checksum: 0x{~s & 0xFF:02X}"]
    return want, got


@case("Modbus RTU, 9600: two requests", "uart + modbus")
def _():
    reqs = [[0x01, 0x03, 0x00, 0x10, 0x00, 0x02], [0x11, 0x06, 0x00, 0x01, 0x00, 0x03]]
    rec = dv.Recorder([13])
    run("modbus.s", [rec], {0: [3472] + [x for r in reqs for x in [len(r), *r]]},
        len(reqs) * 150 * 3472 + 20000)
    got = sr.decode(rec, ["tx"], ["uart:tx=tx:baudrate=9600", "modbus:cschannel=TX"], "modbus")
    want = ["Slave ID: 1", "Function 3: Read Holding Registers", "Start at address 0x10 / 30017",
            "Read 2 units of data", "CRC correct", "Slave ID: 17", "Function 6: Write Single Register",
            "Address 0x1 / 30001", "Register Value 0x3 / 3", "CRC correct"]
    return want, got


@case("DMX512: break, MAB, start code, 6 slots", "dmx512 (fixed, see decoders/)")
def _():
    vals = [10, 20, 30, 40, 50, 60]
    dmem = {64: vals[0] | vals[1] << 8 | vals[2] << 16 | vals[3] << 24, 65: vals[4] | vals[5] << 8}
    rec = dv.Recorder([15])
    run("dmx512.s", [rec], {0: [133, 64, 6]}, 60000, dmem=dmem)
    got = sr.decode(rec, ["dmx"], ["dmx512fix:dmx=dmx"], "dmx512fix=startcode:channel:data:error")
    want = ["Start code", "0 / 0x0"]
    for k, v in enumerate(vals):
        want += [f"Channel {k + 1}", f"{v} / {hex(v)}"]
    return want, got[:len(want)]


@case("MIDI out, running status", "uart + midi")
def _():
    msgs = [(0x90, 60, 100), (0x90, 62, 101), (0xC3, 5, 0), (0xB0, 7, 127)]
    rec = dv.Recorder([18])
    words = [1067]
    for st, a, b in msgs:
        words += [st << 8 | a, b]
    run("midi.s", [rec], {0: [1067], 1: words}, len(msgs) * 3 * 10 * 1067 + 40000)
    got = sr.decode(rec, ["tx"], ["uart:rx=tx:baudrate=31250", "midi"], "midi")
    want = ["Channel 1: note on (note = 60 'C4', velocity = 100)",
            "Channel 1: note on (note = 62 'D4', velocity = 101)",
            "Channel 4: program change to instrument 6 (assuming Electric Piano 2)",
            "Channel 1: control change 'channel volume MSB (formerly main volume)' (param = 0x7f)"]
    raw = sr.decode(rec, ["tx"], ["uart:rx=tx:baudrate=31250"], "uart=rx-data")
    # running status: the second note on goes out without its status byte
    return want + ["90 3C 64 3E 65 C3 05 B0 07 7F"], got + [" ".join(raw)]


@case("DALI forward frames and a gear's answer", "dali")
def _():
    g = dv.DaliGear(2, 13889, addr=5, level=200)
    rec = dv.Recorder([2])
    run("dali.s", [g, rec], {0: [27778, 3472, (5 << 1) << 8 | 77, (5 << 1 | 1) << 8 | 0xA0]},
        4_000_000, until=lambda h: len(h.got[0]) >= 2)
    got = sr.decode(rec, ["dali"], ["dali:dali=dali:polarity=active-low"], "dali=address:command:reply",
                    downsample=300)
    return ["Short address: 5", "Arc Power Level: 77", "Short address: 5",
            "Command: 160 (Query Level)", "Reply: 77"], got


# --------------------------------------------------------------------------- debug ports
@case("SWD: line reset, DPIDR, SELECT, AP IDR, RDBUFF", "swd")
def _():
    t = dv.SwdTarget(13, 0)
    rec = dv.Recorder([13, 0])
    run("swd.s", [t, rec], {0: [8, 0x100, 0b0010, 0b1000, 0xF0, 0, 0b1111, 0b1110]}, 60000)
    got = sr.decode(rec, ["swclk", "swdio"], ["swd:swclk=swclk:swdio=swdio"], "swd")
    return ["LINERESET", "JTAG->SWD", "LINERESET", "IDCODE", "OK", "0x2ba01477", "W SELECT", "OK",
            "0x000000f0", "R APc", "OK", "0x00000000", "RDBUFF", "OK", "0x24770011"], got


@case("JTAG: TAP reset and IDCODE scan of a 3-device chain", "jtag")
def _():
    taps = [dv.JtagTap(4, 0x4BA00477), dv.JtagTap(5, None), dv.JtagTap(6, 0x0362D093)]
    ch = dv.JtagChain(14, 15, 16, 8, taps)
    rec = dv.Recorder([16, 8, 14, 15])
    run("jtag.s", [ch, rec], {0: [8, 0x100]}, 60000)
    got = sr.decode(rec, ["tdi", "tdo", "tck", "tms"], ["jtag:tdi=tdi:tdo=tdo:tck=tck:tms=tms"],
                    "jtag=bitstring-tdo")
    v = int(got[0].split("(0x")[1].split(")")[0], 16)            # TDO, first bit = LSB
    found = [hex(v & 0xFFFFFFFF), hex(v >> 32 & 1), hex(v >> 33 & 0xFFFFFFFF)]
    return ["0x4ba00477", "0x0", "0x362d093"], found


# --------------------------------------------------------------------------- devices, sensors, IR
@case("PS/2 keyboard (device side)", "ps2 (fixed, see decoders/)")
def _():
    codes = [0x1C, 0xF0, 0x1C, 0x5A]
    rec = dv.Recorder([3, 4])
    run("ps2kbd.s", [rec], {0: [2667] + codes}, len(codes) * 40000 + 20000)
    got = sr.decode(rec, ["clk", "data"], ["ps2fix:clk=clk:data=data"], "ps2fix=word:parity-err",
                    downsample=300)
    return [f"Data: {c:02x}" for c in codes], got


@case("Wiegand 26-bit", "wiegand")
def _():
    rec = dv.Recorder([5, 6])
    run("wiegand.s", [rec], {0: [123, 45678]}, 26 * 70000 + 10000)
    got = sr.decode(rec, ["d0", "d1"], ["wiegand:d0=d0:d1=d1:bitwidth_ms=2"], "wiegand=bits",
                    downsample=300)
    v = 123 << 16 | 45678
    bits = [v >> (23 - i) & 1 for i in range(24)]
    frame = [sum(bits[:12]) & 1] + bits + [1 - (sum(bits[12:]) & 1)]
    return ["".join(map(str, frame))], ["".join(got)]


@case("NEC infrared (receiver-module envelope)", "ir_nec")
def _():
    env = Envelope(17, 1800)
    run("nec.s", [env], {0: [0, 0x04 | 0x08 << 8]}, 3_000_000)
    rec = dv.Recorder([0])
    rec.changes = env.changes
    got = sr.decode(rec, ["ir"], ["ir_nec:ir=ir"], "ir_nec=addr:cmd:warnings", downsample=300)
    return ["Address: 0x04", "Command: 0x08"], got


@case("RC5 infrared (receiver-module envelope)", "ir_rc5")
def _():
    env = Envelope(17, 1800)
    run("rc5.s", [env], {0: [1 << 15 | 5 << 8 | 12]}, 1_200_000)
    rec = dv.Recorder([0])
    rec.changes = env.changes
    return ["Togglebit: 1", "Address: 5 (Video cassette recorder 1)", "Command: 12 (Standby)"], sr.decode(
        rec, ["ir"], ["ir_rc5:ir=ir"], "ir_rc5=address:command:togglebit-0:togglebit-1", downsample=300)


@case("DHT22 / AM2302 reading", "am230x")
def _():
    s = dv.Dht22(5, 652, -101)
    rec = dv.Recorder([5])
    run("dht22.s", [s, rec], {0: [1]}, 400000)
    m = sr.decode(rec, ["sda"], ["am230x:sda=sda"], "am230x=humidity:temperature:checksum",
                  downsample=300)
    return ["Humidity: 65.2 %", "Temperature: -10.1 °C", "Checksum: OK"], m


@case("Servo PWM (one of four threads)", "pwm")
def _():
    rec = dv.Recorder([13])
    run("servo.s", [rec], {0: [1500], 1: [1000], 2: [2000], 3: [1234]}, 2_100_000)
    per = sr.decode(rec, ["data"], ["pwm:data=data"], "pwm=period", downsample=300)
    duty = sr.decode(rec, ["data"], ["pwm:data=data"], "pwm=duty-cycle", downsample=300)
    # 1500 us of a 20.0006 ms frame: 7.4998 %
    return ["20.0 ms"] * 3 + ["7.500%"] * 3, per[:3] + [f"{float(x[:-1]):.3f}%" for x in duty[:3]]


# --------------------------------------------------------------------------- receivers: LOOM vs sigrok
@case("SBUS receive: sigrok's bytes, unpacked, vs LOOM's 16 channels", "uart (8E2, inverted)")
def _():
    rnd = random.Random(7)
    chans = [rnd.randrange(2048) for _ in range(16)]
    frame = dv.sbus_frame(chans, failsafe=1)
    s = dv.SerialSender(11, 333.333, [(20000, frame)], parity="even", stop=2, invert=True)
    rec = dv.Recorder([11])
    m, h = run("sbus.s", [s, rec], {0: [333]}, int(s.end) + 40000,
               until=lambda h: len(h.got[0]) >= 17)
    raw = sr.decode(rec, ["rx"], ["uart:rx=rx:baudrate=100000:parity=even:stop_bits=1.5:invert_rx=yes"],
                    "uart=rx-data")
    bs = [int(x, 16) for x in raw]
    bits = sum(x << (8 * k) for k, x in enumerate(bs[1:23]))
    theirs = [bits >> (11 * i) & 0x7FF for i in range(16)] + [bs[23] & 0xF]
    return theirs, h.got[0][:16] + [h.got[0][16] & 0xF]


@case("SDI-12: LOOM's command and the sensor's answer, as sigrok reads the wire", "uart (7E1, inverted)")
def _():
    sensor = dv.Sdi12Sensor(1, "0")
    rec = dv.Recorder([1])
    m, h = run("sdi12.s", [sensor, rec], {0: [27778] + [ord(c) for c in "0I!"]}, 9_000_000,
               until=lambda h: h.got[0] and h.got[0][-1] >= 0x8000, pulldown=1 << 1)
    raw = sr.decode(rec, ["rx"], ["uart:rx=rx:baudrate=1200:data_bits=7:parity=even:invert_rx=yes:format=ascii"],
                    "uart=rx-data", downsample=300)
    wire = "".join(raw)
    if wire.startswith("[00]"):                    # the 12 ms break reads as a 0x00 with no stop bit
        wire = wire[4:]
    loom = "".join(chr(x) for x in h.got[0][:-1])
    return ["0I!" + "014LOOMDEMOTEMP01100[0D][0A]", "014LOOMDEMOTEMP01100\r\n"], \
        [wire.replace("\r", "[0D]").replace("\n", "[0A]"), loom]


@case("Quadrature: sigrok's Gray-code count vs LOOM's position", "graycode")
def _():
    rnd = random.Random(3)
    steps = [rnd.choice([1, 1, -1]) for _ in range(300)]
    q = dv.Quadrature(9, 10, steps, 60)
    rec = dv.Recorder([9, 10])
    m, h = run("quadrature.s", [q, rec], {}, q.end + 400)
    h.send(0, 0)
    h.run(400, until=lambda h: len(h.got[0]) >= 2)
    cnt = sr.decode(rec, ["a", "b"], ["graycode:d0=a:d1=b"], "graycode=count")
    pos = h.got[0][0] - (1 << 16 if h.got[0][0] & 0x8000 else 0)
    # sigrok labels each interval between edges with its count, so the count after the last
    # step has no label: compare every count up to the last step, and LOOM's final position
    run_ = [0]
    for s in steps:
        run_.append(run_[-1] + s)
    return [str(x) for x in run_[:-1]] + [run_[-1], 0], cnt + [pos, h.got[0][1]]


# --------------------------------------------------------------------------- held-out draw
@case("Held-out: DSI lighting (Tridonic spec V2.0)", "dsi")
def _():
    rec = dv.Recorder([2])
    levels = [0x00, 0x80, 0xFF, 0x5A, 0x01]
    run("dsi.s", [rec], {0: [55556] + levels}, len(levels) * 20 * 55556 + 400000,
        until=lambda h: len(h.got[0]) >= len(levels))
    got = sr.decode(rec, ["dsi"], ["dsi:dsi=dsi"], "dsi", downsample=300)
    return [f"Data: {x:02X}" for x in levels], [x for x in got if x.startswith("Data")]



@case("Held-out: I2S stereo audio, 16-bit, LOOM as master", "i2s")
def _():
    rnd = random.Random(5)
    frames = [(rnd.randrange(65536), rnd.randrange(65536)) for _ in range(8)]
    dmem = {0x100 + i: l | r << 16 for i, (l, r) in enumerate(frames)}
    rec = dv.Recorder([14, 15, 16])
    run("i2s.s", [rec], {0: [32, len(frames), 2]}, 80000, dmem=dmem, until=lambda h: h.got[0])
    got = sr.decode(rec, ["sck", "ws", "sd"], ["i2s:sck=sck:ws=ws:sd=sd"], "i2s=left:right")
    got = got[[i for i, x in enumerate(got) if x.startswith("Left")][0]:]   # after the lead-in bit
    want = []
    for _ in range(2):
        for l, r in frames:
            want += [f"Left channel: {l:08x}", f"Right channel: {r:08x}"]
    return want, got



@case("Held-out: SD card bring-up in SD mode (CMD0, 8, 55, ACMD41, 2, 3)", "sdcard_sd")
def _():
    card = dv.SdCard(14, 0)
    rec = dv.Recorder([0, 14])
    seq = [0x8000, 0, 0, 0, 8 | 1 << 8, 0, 0x1AA,
           55 | 1 << 8, 0, 0, 41 | 3 << 8, 0x4030, 0, 55 | 1 << 8, 0, 0, 41 | 3 << 8, 0x4030, 0,
           2 | 2 << 8, 0, 0, 3 | 1 << 8, 0, 0]
    m, h = run("sdcard.s", [card, rec], {0: [84] + seq}, 200000, until=lambda h: len(h.got[0]) >= 36)
    got = sr.decode(rec, ["cmd", "clk"], ["sdcard_sd:cmd=cmd:clk=clk"], "sdcard_sd=cmd")
    want = ["CMD0 (GO_IDLE_STATE): Reset all SD cards",
            "CMD8 (SEND_IF_COND): Send interface condition to card", "Reply: R7"]
    for _ in range(2):
        want += ["CMD55 (APP_CMD): Next command is an application-specific command", "Reply: R1",
                 "ACMD41 (SD_SEND_OP_COND): Send HCS info and activate the card init process", "Reply: R3"]
    want += ["CMD2 (ALL_SEND_CID): Ask card for CID number", "R2",
             "CMD3 (SEND_RELATIVE_ADDR): Ask card for new relative card address (RCA)", "Reply: R6"]
    # and the card model saw no bad CRC, LOOM found every answer's CRC7 good
    # LOOM's status words: 0x8000 after each command (0x8002: bad CRC7, 0x8001: no answer)
    bad = [x for x in h.got[0] if x in (0x8001, 0x8002)]
    return want + ["card errors: []", "LOOM CRC checks: all good"], got + [
        f"card errors: {card.errors}", "LOOM CRC checks: all good" if not bad else f"LOOM: {bad}"]



@case("Held-out: AVR PDI, enable, key, read an XMEGA's device ID", "avr_pdi")
def _():
    dev = dv.AvrPdi(14, 0)
    rec = dv.Recorder([14, 0])
    seq = [0, 2, 0xC2, 0x04, 2, 0xC1, 0x59, 9, 0xE0] + dv.AvrPdi.NVM_KEY + [1 | 1 << 8, 0x80]
    for a in (0x90, 0x91, 0x92):
        seq += [5 | 1 << 8, 0x0C, a, 0x00, 0x00, 0x01]
    m, h = run("avr_pdi.s", [dev, rec], {0: [34] + seq}, 300000, until=lambda h: len(h.got[0]) >= 12)
    got = sr.decode(rec, ["reset", "data"], ["avr_pdi:reset=reset:data=data"], "avr_pdi=cmd-data")
    want = ["STCS ctrl 0x04", "STCS reset 0x59", "KEY 0x1289ab45cdd888ff", "LDCS status 0x02",
            "LDS 0x01000090 0x1e", "LDS 0x01000091 0x97", "LDS 0x01000092 0x4c"]
    return want + ["device errors: []"], got + [f"device errors: {dev.errors}"]


# --------------------------------------------------------------------------- 33 to 40
@case("NES gamepad: six reads, button combinations", "spi + nes_gamepad")
def _():
    from oracles import proto5 as p3
    pr = [0x00, 0x01, 0x80, 0x5A, 0x13, 0xFE]
    _, _, rec = p3.nes(pr)
    return (["No button is pressed", "A", "East", "B + Start + North + West", "A + B + North",
             "B + Select + Start + North + South + West + East"],
            sr.decode(rec, ["latch", "clk", "data"],
                      ["spi:clk=clk:miso=data:cpol=1:cpha=0:bitorder=msb-first", "nes_gamepad"], "nes_gamepad"))


@case("TDM8 audio, 16-bit slots, two passes of a 2-frame table", "tdm_audio")
def _():
    from oracles import proto5 as p3
    tab = [random.Random(8).randrange(1 << 32) for _ in range(8)]
    _, slots, rec = p3.tdm(8, tab, 2)
    got = sr.decode(rec, ["bclk", "fs", "sd"],
                    ["tdm_audio:clock=bclk:frame=fs:data=sd:bps=16:channels=8:edge=rising"], "tdm_audio")
    return ["%04x" % v for v in slots], [g.split(": ")[1] for g in got]


@case("MDIO (clause 22): reads, a write, a read of an absent PHY", "mdio")
def _():
    from oracles import proto5 as p3
    _, _, rec = p3.mdio({0: 0x1140, 1: 0x796D, 2: 0x0022, 3: 0x1622},
                        [(1 << 5 | 2, None), (1 << 5 | 3, None), (0x400 | 1 << 5 | 0, 0x3100),
                         (1 << 5 | 0, None), (2 << 5 | 1, None)])
    got = [l for l in sr.decode(rec, ["mdc", "mdio"], ["mdio:mdc=mdc:mdio=mdio"], "mdio")
           if l.startswith(("READ", "WRITE"))]
    return (["READ:  0022 PHYAD: 01 REGAD: 02", "READ:  1622 PHYAD: 01 REGAD: 03",
             "WRITE: 3100 PHYAD: 01 REGAD: 00", "READ:  3100 PHYAD: 01 REGAD: 00",
             "READ:  FFFF PHYAD: 02 REGAD: 01 ERROR"], got)


@case("Microwire 93C46: reads, EWEN + WRITE + EWDS, read back", "microwire + eeprom93xx")
def _():
    from oracles import proto5 as p3
    _, _, rec = p3.microwire([0x1000 + i for i in range(64)], [(5, None), (0x100 | 7, 0xBEEF), (7, None)])
    got = [l for l in sr.decode(rec, ["cs", "sk", "si", "so"],
                                ["microwire:cs=cs:sk=sk:si=si:so=so", "eeprom93xx:addresssize=6:wordsize=16"],
                                "eeprom93xx") if l != "Not enough word bits"]
    return (["Read word", "Address: 0x0005", "Data: 0x1005", "Write enable", "Write word",
             "Address: 0x0007", "Data: 0xbeef", "Write disable", "Read word", "Address: 0x0007",
             "Data: 0xbeef"], got)


@case("HDMI-CEC: Image View On, Active Source (TV acks), poll", "cec")
def _():
    from oracles import proto5 as p3
    _, _, rec = p3.cec([[0x40 | 1 << 8, 0x04], [0x40 | 2 << 8, 0x82, 0x10], [0x45]])
    got = [l for l in sr.decode(rec, ["cec"], ["cec:cec=cec"], "cec") if l.startswith("HDR")]
    return (["HDR: Playback_1, TV | OPC: IMAGE_VIEW_ON | R: ACK",
             "HDR: Playback_1, TV | OPC: ACTIVE_SOURCE | OPS: 0x10 | R: ACK"], got)


@case("RC-6 mode 0 infrared (receiver-module envelope)", "ir_rc6")
def _():
    from oracles import proto5 as p3
    _, _, rec = p3.rc6([(0x1F20, 1), (0x9F2E, 0)])
    d = [l for l in sr.decode(rec, ["ir"], ["ir_rc6:ir=ir"], "ir_rc6", downsample=300) if l not in "01"]
    return (["Synchronisation", "Startbit", "Field: 0", "Toggle: 1", "Address: 1F", "Data: 20",
             "Synchronisation", "Startbit", "Field: 0", "Toggle: 0", "Address: 9F", "Data: 2E"], d)


@case("USB Power Delivery: GoodCRC, Source_Capabilities, Request (CRC-32, EOP)", "usb_power_delivery")
def _():
    from oracles import proto5 as p3
    _, _, rec = p3.usb_pd([[0x0041], [0x1161, 0x912C, 0x2601], [0x1082, 0x012C, 0x1304]])
    d = [l for l in sr.decode(rec, ["cc1"], ["usb_power_delivery:cc1=cc1"], "usb_power_delivery")
         if l.startswith(("H:", "CRC", "Bad", "No EOP", "(r"))]
    return (["H:0041", "(r2) SNK[0]: GOOD CRC", "CRC:a8bb6cbb", "H:1161", "(r2) SRC[0]: SOURCE CAP",
             "CRC:f2c9b593", "H:1082", "(r3) SNK[0]: REQUEST", "CRC:89ae7d99"], d)


# --------------------------------------------------------------------------- USB
def _usb(low, brd, mhz):
    from oracles.usb import run_usb_tx
    pk = [(0xC3, bytes([0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00]), True), (0xD2, b"", False),
          (0x4B, bytes(range(0xF0, 0x100)) + b"\xff" * 7, True), (0x69, bytes([0x81, 0x58]), False),
          (0xC3, b"", True)]
    rec = run_usb_tx(brd, low, pk)
    sig = "low-speed" if low else "full-speed"
    got = [l for l in sr.decode(rec, ["dp", "dm"], ["usb_signalling:dp=dp:dm=dm:signalling=" + sig,
                                                     "usb_packet"], "usb_packet", clock_mhz=mhz)
           if l.startswith(("DATA", "ACK", "IN ")) or "ERROR" in l]
    ev = sr.decode(rec, ["dp", "dm"], ["usb_signalling:dp=dp:dm=dm:signalling=" + sig],
                   "usb_signalling=sop:eop:error", clock_mhz=mhz)
    want = ["DATA0 [ 80 06 00 01 00 00 40 00 ]", "ACK",
            "DATA1 [ " + " ".join("%02X" % b for b in pk[2][1]) + " ]", "IN ADDR 1 EP 1", "DATA0 [ ]"]
    return want + ["SOP", "EOP"] * 5, got + ev


@case("USB full speed (36 MHz): SETUP data, ACK, stuffed DATA1, IN token, zero-length DATA0", "usb_signalling, usb_packet")
def _():
    return _usb(0, 3, 36.0)


@case("USB low speed (36 MHz): the same five packets", "usb_signalling, usb_packet")
def _():
    return _usb(1, 24, 36.0)


# --------------------------------------------------------------------------- 10BASE-T
@case("10BASE-T at 20 MHz: three UDP frames; Wireshark checks FCS, IPv4 and UDP checksums", "Wireshark (tshark)")
def _():
    import shutil
    from oracles.eth import udp_frame, decode_10baset, check_with_tshark, run_eth10
    if not shutil.which("tshark"):
        raise RuntimeError("tshark not installed (apt install tshark)")
    frames = [udp_frame(b"LOOM says hello over 10BASE-T"), udp_frame(bytes(range(200))),
              udp_frame(b"odd length" * 3 + b"!")]
    rec = run_eth10(2, frames)
    got = decode_10baset(rec.changes, 2, 20)["frames"]
    same = [g["frame"] for g in got] == frames
    return ["udp"] * 3 + ["bytes as sent"], check_with_tshark(got) + ["bytes as sent" if same else "bytes differ"]


def main(argv):
    if not sr.available():
        print("sigrok-cli not found (apt install sigrok-cli)")
        return 2
    rows, fails = [], 0
    for name, dec, f in CASES:
        try:
            want, got = f()
            ok = want == got
            note = "" if ok else f"expected {want}, sigrok: {got}"
        except Exception as e:                                  # report, keep going
            ok, note = False, repr(e)[:200]
        fails += not ok
        rows.append((name, dec, "pass" if ok else "FAIL", note))
        print(f"{'pass' if ok else 'FAIL'}  {name}  [{dec}]  {note}")
    print(f"{len(rows) - fails} / {len(rows)} agree with the independent decoders")
    if "--md" in argv:
        with open(argv[argv.index("--md") + 1], "w") as f:
            f.write("| Check | Independent decoder | Result |\n|---|---|---|\n")
            for name, dec, res, note in rows:
                f.write(f"| {name} | `{dec}` | {res}{' ' + note if note else ''} |\n")
            f.write(f"\n{len(rows) - fails} of {len(rows)} agree.\n")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
