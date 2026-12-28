"""Reference devices for testing LOOM programs.

These are written independently of the model's line-coding unit: they only look at
pin levels cycle by cycle, the way a real peripheral or logic analyser would.
Interface: observe(cycle, levels) is called every cycle with the resolved pin levels;
drive() returns {pin: 0 | 1 | None} for the next cycle (None = not driving).
"""


def b(v, i):
    return (v >> i) & 1


class Device:
    def observe(self, c, lv):
        pass

    def drive(self):
        return {}


class Wire(Device):
    """Connects pin src to pin dst (e.g. UART TX looped back to RX)."""

    def __init__(self, src, dst):
        self.src, self.dst, self.v = src, dst, 1

    def observe(self, c, lv):
        self.v = b(lv, self.src)

    def drive(self):
        return {self.dst: self.v}


class Recorder(Device):
    """Records every change on a set of pins: list of (cycle, levels-of-those-pins)."""

    def __init__(self, pins):
        self.pins = pins
        self.changes = []
        self.last = None

    def observe(self, c, lv):
        v = tuple(b(lv, p) for p in self.pins)
        if v != self.last:
            self.changes.append((c, v))
            self.last = v

    def edges(self, i=0):
        out, last = [], None
        for c, v in self.changes:
            if v[i] != last:
                out.append((c, v[i]))
                last = v[i]
        return out[1:]          # drop the initial value


# ----------------------------------------------------------------------------- UART
class UartMonitor(Device):
    """Decodes 8N1 frames on a pin.  cpb = cycles per bit."""

    def __init__(self, pin, cpb):
        self.pin, self.cpb = pin, cpb
        self.prev = 0             # the line must be seen idle (high) before a start bit counts
        self.t0 = None
        self.frames = []          # (start_cycle, byte, stop_ok)

    def observe(self, c, lv):
        v = b(lv, self.pin)
        if self.t0 is None:
            if self.prev == 1 and v == 0:
                self.t0, self.bits = c, []
        else:
            k = len(self.bits)
            if c == self.t0 + int(self.cpb * (k + 0.5)):
                self.bits.append(v)
                if len(self.bits) == 10:
                    byte = sum(self.bits[1 + i] << i for i in range(8))
                    self.frames.append((self.t0, byte, self.bits[0] == 0 and self.bits[9] == 1))
                    self.t0 = None
        self.prev = v

    @property
    def data(self):
        return [x[1] for x in self.frames]


class UartDriver(Device):
    """Sends bytes as 8N1 frames on a pin, starting at cycle `start`, `gap` idle bits apart."""

    def __init__(self, pin, cpb, data, start=0, gap=1):
        self.pin, self.cpb = pin, cpb
        self.wave = []
        t = start
        for byte in data:
            bits = [0] + [b(byte, i) for i in range(8)] + [1] * (1 + gap)
            for k, bt in enumerate(bits):
                self.wave.append((int(round(t + k * cpb)), bt))
            t += len(bits) * cpb
        self.v, self.i = 1, 0

    def observe(self, c, lv):
        while self.i < len(self.wave) and self.wave[self.i][0] <= c + 1:
            self.v = self.wave[self.i][1]
            self.i += 1

    def drive(self):
        return {self.pin: self.v}

    @property
    def end(self):
        return self.wave[-1][0] if self.wave else 0


# ----------------------------------------------------------------------------- SPI
class SpiTarget(Device):
    """SPI target, MSB first, 8-bit, any of the four modes.

    reply(i, last_rx) gives the byte to send for byte i of a transaction."""

    def __init__(self, cs, sck, mosi, miso, mode=0, reply=None):
        self.cs, self.sck, self.mosi, self.miso = cs, sck, mosi, miso
        self.cpol, self.cpha = mode >> 1 & 1, mode & 1
        self.reply = reply or (lambda i, last: (0xA0 + i) & 0xFF)
        self.prev_cs, self.prev_sck = 1, self.cpol
        self.transactions = []
        self.out = None
        self.errors = []

    def load_byte(self):
        last = self.cur[-1] if self.cur else None
        self.txbyte = self.reply(len(self.cur), last)
        self.txi = 0

    def put_bit(self):
        self.out = b(self.txbyte, 7 - self.txi) if self.txi < 8 else 1

    def observe(self, c, lv):
        cs, sck, mosi = b(lv, self.cs), b(lv, self.sck), b(lv, self.mosi)
        if self.prev_cs == 1 and cs == 0:
            if sck != self.cpol:
                self.errors.append((c, "clock not idle at CS fall"))
            self.cur, self.rx, self.rxn = [], 0, 0
            self.load_byte()
            if self.cpha == 0:
                self.put_bit()
            else:
                self.out = 1
        elif self.prev_cs == 0 and cs == 1:
            if self.rxn:
                self.errors.append((c, f"CS rose after {self.rxn} bits"))
            self.transactions.append(self.cur)
            self.out = None
        elif cs == 0 and sck != self.prev_sck:
            leading = self.prev_sck == self.cpol
            sample_edge = leading if self.cpha == 0 else not leading
            if sample_edge:
                self.rx = (self.rx << 1) | mosi
                self.rxn += 1
                if self.rxn == 8:
                    self.cur.append(self.rx)
                    self.rx, self.rxn = 0, 0
                    if self.cpha == 0:
                        pass
            else:
                # shift edge: present next bit
                if self.cpha == 0:
                    self.txi += 1
                    if self.txi == 8:
                        self.load_byte()
                    self.put_bit()
                else:
                    if self.txi == 8:
                        self.load_byte()
                    self.put_bit()
                    self.txi += 1
        self.prev_cs, self.prev_sck = cs, sck

    def drive(self):
        return {self.miso: self.out}


# ----------------------------------------------------------------------------- I2C
class I2CTarget(Device):
    """I2C target with a 256-byte register file (EEPROM-style pointer), optional clock
    stretching after every ACK, open-drain on both lines."""

    def __init__(self, scl, sda, addr, regs=None, stretch=0):
        self.scl, self.sda, self.addr = scl, sda, addr
        self.regs = list(regs) if regs else [0] * 256
        self.stretch = stretch
        self.prev = (1, 1)
        self.state = "idle"
        self.sda_out = None
        self.scl_hold = 0
        self.log = []             # ('S'|'P'|'A'(addr,rw)|'W'(byte)|'R'(byte)|'N')
        self.errors = []
        self.ptr = 0

    def observe(self, c, lv):
        scl, sda = b(lv, self.scl), b(lv, self.sda)
        pscl, psda = self.prev
        if self.scl_hold:
            self.scl_hold -= 1
        if scl == 1 and pscl == 1 and sda != psda:
            if sda == 0:                         # START or repeated START
                self.log.append(("S",))
                self.state, self.bits, self.n = "addr", 0, 0
                self.first_data = True
            else:
                self.log.append(("P",))
                self.state = "idle"
            self.sda_out = None
        elif scl == 1 and pscl == 0:             # rising edge: sample
            self.rising(sda)
        elif scl == 0 and pscl == 1:             # falling edge: change outputs
            self.falling(c)
        self.prev = (scl, sda)

    def rising(self, sda):
        st = self.state
        if st in ("addr", "wdata"):
            self.bits = (self.bits << 1) | sda
            self.n += 1
        elif st == "rdata":
            self.n += 1
        elif st == "mack":                      # controller ACK/NACK after a read byte
            self.mack = sda

    def falling(self, c):
        st = self.state
        if st == "addr" and self.n == 8:
            a, rw = self.bits >> 1, self.bits & 1
            if a == self.addr:
                self.log.append(("A", a, rw))
                self.rw = rw
                self.sda_out = 0
                self.state = "ack"
            else:
                self.state = "idle"
        elif st == "wdata" and self.n == 8:
            v = self.bits
            if self.first_data:
                self.ptr, self.first_data = v, False
            else:
                self.regs[self.ptr] = v
                self.ptr = (self.ptr + 1) & 0xFF
            self.log.append(("W", v))
            self.sda_out = 0
            self.state = "ack"
        elif st == "ack":
            self.sda_out = None
            if self.stretch:
                self.scl_hold = self.stretch
            if self.rw:
                self.start_read_byte()
            else:
                self.state, self.bits, self.n = "wdata", 0, 0
        elif st == "rdata":
            if self.n == 8:
                self.sda_out = None
                self.state = "mack"
            else:
                self.sda_out = 0 if b(self.rbyte, 7 - self.n) == 0 else None
        elif st == "mack":
            if self.mack == 0:
                self.start_read_byte()
            else:
                self.log.append(("N",))
                self.state = "idle"
                self.sda_out = None

    def start_read_byte(self):
        self.rbyte = self.regs[self.ptr]
        self.log.append(("R", self.rbyte))
        self.ptr = (self.ptr + 1) & 0xFF
        self.state, self.n = "rdata", 0
        self.sda_out = 0 if b(self.rbyte, 7) == 0 else None

    def drive(self):
        d = {}
        d[self.sda] = 0 if self.sda_out == 0 else None
        d[self.scl] = 0 if self.scl_hold else None
        return d


# ----------------------------------------------------------------------------- WS2812
class WS2812Chain(Device):
    """A strip of WS2812B LEDs on one pin, checked against the datasheet in nanoseconds.
    ns = nanoseconds per clock cycle (30 at 33.3 MHz).
    T0H 0.40 us, T1H 0.80 us, T0L 0.85 us, T1L 0.45 us, each +-150 ns; a low of 50 us or more
    latches. frames: one list of (r, g, b) per latch; errors: timing violations."""

    def __init__(self, pin, n_leds, ns=30):
        self.pin, self.n, self.ns = pin, n_leds, ns
        self.prev = 0
        self.rise = self.fall = None
        self.bits, self.frames, self.errors = [], [], []
        self.highs = []

    def t(self, cycles):
        return cycles * self.ns / 1000.0          # microseconds

    def observe(self, c, lv):
        v = b(lv, self.pin)
        if v and not self.prev:                   # rising edge: end of the previous low
            if self.fall is not None and self.bits:
                low = self.t(c - self.fall)
                want = (0.70, 1.00) if self.bits[-1] == 0 else (0.30, 0.60)
                if not want[0] <= low <= want[1]:
                    self.errors.append(("low", c, low, self.bits[-1]))
            self.rise = c
        elif self.prev and not v and self.rise is not None:   # falling edge: a bit
            high = self.t(c - self.rise)
            self.highs.append(c - self.rise)
            if 0.25 <= high <= 0.55:
                self.bits.append(0)
            elif 0.65 <= high <= 0.95:
                self.bits.append(1)
            else:
                self.errors.append(("high", c, high))
            self.fall = c
        elif not v and self.fall is not None and self.bits and self.t(c - self.fall) >= 50:
            self.latch()
        self.prev = v

    def latch(self):
        by = [int("".join(map(str, self.bits[i:i + 8])), 2) for i in range(0, len(self.bits) - 7, 8)]
        if len(self.bits) % 8:
            self.errors.append(("partial byte", len(self.bits)))
        leds = [(by[i + 1], by[i], by[i + 2]) for i in range(0, min(len(by), 3 * self.n) - 2, 3)]
        self.frames.append(leds)
        self.bits, self.fall = [], None


# ----------------------------------------------------------------------------- 1-Wire
def crc8_dallas(data):
    crc = 0
    for byte in data:
        for _ in range(8):
            mix = (crc ^ byte) & 1
            crc >>= 1
            if mix:
                crc ^= 0x8C
            byte >>= 1
    return crc


class OneWireDevice(Device):
    """A 1-Wire target (standard speed) with a 64-bit ROM, checked against the timing in the
    Maxim/Analog 1-Wire datasheets. It answers a reset with a presence pulse, logs every byte
    written (LSB first) and answers READ ROM (0x33) with its ROM code.
    ns = nanoseconds per clock cycle (30 at 33.3 MHz)."""

    def __init__(self, pin, rom, ns=30, hold_us=30):
        self.pin, self.rom, self.ns = pin, list(rom), ns
        self.hold_us = hold_us                    # how long a 0 is held in a read slot (>= 15)
        self.prev = 1
        self.fall = None
        self.last_fall = None
        self.low_until = -1                       # we hold the line low up to this cycle
        self.low_from = 0
        self.mode = "idle"
        self.log, self.errors = [], []
        self.c = 0

    def us(self, x):
        return int(round(x * 1000.0 / self.ns))

    def ours(self, c):
        return self.low_from <= c < self.low_until

    def hold_low(self, start, end):
        self.low_from, self.low_until = start, end

    def observe(self, c, lv):
        self.c = c
        v = b(lv, self.pin)
        if self.prev and not v and not self.ours(c):          # the controller pulls low
            if self.last_fall is not None and self.mode != "idle":
                slot = c - self.last_fall
                if slot < self.us(60):
                    self.errors.append(("slot shorter than 60 us", c, slot * self.ns / 1000))
            self.fall = self.last_fall = c
            if self.mode == "send":
                bit = (self.tx >> self.n) & 1
                if bit == 0:
                    self.hold_low(c + 1, c + self.us(self.hold_us))   # a 0: keep the line low
        elif not self.prev and v and self.fall is not None:   # line released
            low = (c - self.fall) * self.ns / 1000.0
            fall, self.fall = self.fall, None
            if low >= 480:
                self.log.append(("reset",))
                self.hold_low(c + self.us(30), c + self.us(150))   # presence pulse
                self.mode, self.n, self.rx = "recv", 0, 0
                self.last_fall = None
            elif low >= 120:
                self.errors.append(("low too long", c, low))
            elif self.mode == "recv":
                if 1 <= low <= 15:
                    bit = 1
                elif 60 <= low <= 120:
                    bit = 0
                else:
                    self.errors.append(("write slot low time", c, low))
                    bit = 1 if low < 15 else 0
                self.rx |= bit << self.n
                self.n += 1
                if self.n == 8:
                    self.log.append(("W", self.rx))
                    if self.rx == 0x33:                       # READ ROM
                        self.mode, self.n = "send", 0
                        self.tx = sum(x << (8 * i) for i, x in enumerate(self.rom))
                    self.n, self.rx = 0, 0
            elif self.mode == "send":
                if not self.ours(c - 1) and not 1 <= low <= 15:
                    self.errors.append(("read slot low time", c, low))
                self.n += 1
                if self.n == 64:
                    self.mode = "idle"
        self.prev = v

    def drive(self):
        return {self.pin: 0 if self.ours(self.c + 1) else None}


# ----------------------------------------------------------------------------- CAN
def crc15_can(bits):
    crc = 0
    for bit in bits:
        fb = ((crc >> 14) & 1) ^ bit
        crc = (crc << 1) & 0x7FFF
        if fb:
            crc ^= 0x4599
    return crc


class CanNode(Device):
    """A CAN 2.0A receiver on an open-drain bus pin, written from the CAN specification: hard
    sync on the start of frame, sample in the middle of each bit, remove stuff bits (after five
    equal bits the next must be their complement), check the CRC-15, the CRC delimiter, then
    drive the ACK slot dominant (if ack) and check the ACK delimiter and end of frame.
    cpb = clock cycles per bit. frames: (id, data); errors: everything wrong."""

    def __init__(self, pin, cpb, ack=True):
        self.pin, self.cpb, self.ack = pin, cpb, ack
        self.frames, self.errors = [], []
        self.state, self.prev, self.c = "idle", 1, 0
        self.ack_from = self.ack_to = -1

    def observe(self, c, lv):
        self.c = c
        v = b(lv, self.pin)
        if self.state == "idle":
            if self.prev == 1 and v == 0:                 # start of frame
                self.t0, self.n = c, 0
                self.bits, self.run, self.last = [], 0, None
                self.state = "frame"
                self.want = None
        elif c == self.t0 + self.n * self.cpb + self.cpb // 2:
            self.sample(v)
            self.n += 1
        self.prev = v

    def sample(self, v):
        if self.state == "frame":
            if self.run == 5:                             # a stuff bit is due
                if v == self.last:
                    self.errors.append(("stuff", self.n))
                    self.state = "idle"
                    return
                self.run, self.last = 1, v
                if self.want is not None and len(self.bits) == self.want:
                    self.state = "delim"
                return
            self.run = self.run + 1 if v == self.last else 1
            self.last = v
            self.bits.append(v)
            if len(self.bits) == 19:
                dlc = int("".join(map(str, self.bits[15:19])), 2)
                self.want = 19 + 8 * min(dlc, 8) + 15
            if self.want is not None and len(self.bits) == self.want and self.run < 5:
                self.state = "delim"
        elif self.state == "delim":
            if v != 1:
                self.errors.append(("crc delimiter",))
            if self.ack:
                start = self.t0 + self.n * self.cpb + self.cpb
                self.ack_from, self.ack_to = start, start + self.cpb
            self.state, self.k = "ack", 0
        elif self.state == "ack":
            if self.ack and v != 0:
                self.errors.append(("ack slot",))
            self.state = "eof"
        elif self.state == "eof":
            if v != 1:
                self.errors.append(("eof", self.k))
            self.k += 1
            if self.k == 8:                               # ACK delimiter + 7 EOF bits
                bits = self.bits
                if bits[0] != 0:
                    self.errors.append(("sof",))
                ident = int("".join(map(str, bits[1:12])), 2)
                if bits[12] or bits[13] or bits[14]:
                    self.errors.append(("rtr/ide/r0", bits[12:15]))
                dlc = int("".join(map(str, bits[15:19])), 2)
                data = [int("".join(map(str, bits[19 + 8 * i:27 + 8 * i])), 2) for i in range(min(dlc, 8))]
                crc = int("".join(map(str, bits[-15:])), 2)
                if crc15_can(bits[:-15]) != crc:
                    self.errors.append(("crc", ident))
                self.frames.append((ident, data))
                self.state = "idle"

    def drive(self):
        return {self.pin: 0 if self.ack_from <= self.c + 1 < self.ack_to else None}


class Inhibit(Device):
    """A host holding the PS/2 clock low until `until` (the host inhibits the keyboard)."""

    def __init__(self, pin, until):
        self.pin, self.until, self.c = pin, until, 0

    def observe(self, c, lv):
        self.c = c

    def drive(self):
        return {self.pin: 0 if self.c + 1 < self.until else None}


class Quadrature(Device):
    """Drives A, B through a list of steps (+1 / -1), one every `period` cycles."""

    def __init__(self, a, b_, steps, period, start=200):
        self.a, self.b_ = a, b_
        seq = [(0, 0), (1, 0), (1, 1), (0, 1)]           # A leads B going up
        self.wave, k, t = [], 0, start
        for s in steps:
            k = (k + s) % 4
            self.wave.append((t, seq[k]))
            t += period
        self.v, self.end = seq[0], t

    def observe(self, c, lv):
        while self.wave and self.wave[0][0] <= c + 1:
            self.v = self.wave.pop(0)[1]

    def drive(self):
        return {self.a: self.v[0], self.b_: self.v[1]}
