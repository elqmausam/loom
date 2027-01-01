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


# ----------------------------------------------------------------------------- SWD
def parity(v):
    return bin(v).count("1") & 1


class SwdTarget(Device):
    """ARM Serial Wire Debug target (ADIv5 SW-DP with one MEM-AP), from the ADIv5 spec.

    The target samples SWDIO on each rising edge of SWCLK and changes SWDIO just after a rising
    edge; the host samples before the next rising edge (the way OpenOCD's bit-banging driver
    does). It starts in JTAG mode and only answers after: >= 50 ones, the JTAG-to-SWD sequence
    0xE79E (LSB first), >= 50 ones, and >= 2 idle (0) cycles. After every line reset the first
    transfer must read DPIDR. A request with a bad start, stop, park or parity bit is a protocol
    error: no reply (the host reads ACK = 0b111 from the pull-up) until the next line reset.
    It also checks the bus: SWDIO must be released (pulled high) in turnaround cycles, and
    must read back what the target is driving.
    """
    DPIDR = 0x2BA01477                    # Cortex-M4 SW-DP
    AP_IDR = 0x24770011                   # AHB-AP

    def __init__(self, clk, dio, wait_first=0):
        self.clk, self.dio = clk, dio
        self.prev_clk = 0
        self.mode, self.armed, self.ones, self.zeros = "jtag", False, 0, 0
        self.seq, self.seqn = 0, 0
        self.state = "reset"              # reset | idle | req | resp | error
        self.out = None
        self.errors, self.log = [], []
        self.ctrl, self.select, self.rdbuff = 0, 0, 0
        self.need_dpidr = True
        self.wait_first = wait_first      # answer WAIT to this many AP accesses
        self.mem = {}

    def line_reset(self):
        self.state, self.zeros, self.need_dpidr, self.out = "reset", 0, True, None

    def rise(self, c, bitv):
        self.ones = self.ones + 1 if bitv else 0
        if self.mode == "jtag":
            if self.ones >= 50:
                self.armed, self.seqn = True, 0
            elif self.armed:
                self.seq |= bitv << self.seqn
                self.seqn += 1
                if self.seqn == 16:
                    if self.seq & 0xFFFF == 0xE79E:
                        self.mode = "swd"
                        self.line_reset()
                        self.ones = 0
                    self.armed, self.seq = False, 0
            return
        if self.ones >= 50 and self.state != "resp":
            self.line_reset()
            return
        if self.state == "reset":
            if self.ones >= 50:
                return
            self.zeros = self.zeros + 1 if bitv == 0 else 0
            if self.zeros >= 2:                 # a start bit is only seen after 2 idle cycles
                self.state = "idle"
        elif self.state == "idle":
            if bitv:
                self.state, self.req, self.reqn = "req", 1, 1
        elif self.state == "req":
            self.req |= bitv << self.reqn
            self.reqn += 1
            if self.reqn == 8:
                self.request(c)
        elif self.state == "resp":
            self.respond(c, bitv)
        # error: wait for a line reset

    def request(self, c):
        r = self.req
        apndp, rnw, a = b(r, 1), b(r, 2), (r >> 3 & 3) << 2
        if b(r, 6) != 0 or b(r, 7) != 1 or parity(r >> 1 & 15) != b(r, 5):
            self.log.append(("protocol error", r))
            self.state = "error"
            return
        if self.need_dpidr and not (apndp == 0 and rnw == 1 and a == 0):
            self.errors.append((c, "first transfer after line reset was not a DPIDR read"))
            self.state = "error"
            return
        ack = 1
        if apndp and self.wait_first:
            self.wait_first -= 1
            ack = 2
        self.apndp, self.rnw, self.a, self.ack = apndp, rnw, a, ack
        if ack == 1 and rnw:
            self.data = self.read_reg()
        self.state, self.k = "resp", 8          # k = rising edge number within the transfer
        self.wdata = 0

    def read_reg(self):
        if not self.apndp:
            if self.a == 0:
                self.need_dpidr = False
                return self.DPIDR
            if self.a == 4:
                return self.ctrl | (self.ctrl & 1 << 28) << 1 | (self.ctrl & 1 << 30) << 1
            if self.a == 0xC:
                return self.rdbuff
            self.errors.append((None, f"read of write-only DP register {self.a:#x}"))
            return 0
        reg = (self.select >> 4 & 0xF) << 4 | self.a
        new = self.AP_IDR if reg == 0xFC else self.mem.get(reg, 0)
        old, self.rdbuff = self.rdbuff, new                     # AP reads are posted
        return old

    def write_reg(self, v):
        self.log.append(("write", self.apndp, self.a, v))
        if not self.apndp:
            if self.a == 4:
                self.ctrl = v & 0x50000F00
            elif self.a == 8:
                self.select = v
        else:
            self.mem[(self.select >> 4 & 0xF) << 4 | self.a] = v

    def respond(self, c, bitv):
        k, ok = self.k, self.ack == 1
        if k == 8 and bitv == 0:
            self.errors.append((c, "host still driving SWDIO in the turnaround"))
        if self.out is not None and bitv != self.out:
            self.errors.append((c, "SWDIO does not read back what the target drives"))
        if 8 <= k <= 10:
            self.out = b(self.ack, k - 8)
        if ok and self.rnw:
            if 11 <= k <= 42:
                self.out = b(self.data, k - 11)
            elif k == 43:
                self.out = parity(self.data)
            elif k == 44:
                self.out = None
            elif k == 45:                       # the host's turnaround: line must be released
                if bitv == 0:
                    self.errors.append((c, "SWDIO driven in the turnaround after a read"))
                self.log.append(("read", self.apndp, self.a, self.data))
                self.state = "idle"
        elif ok:
            if k == 11:
                self.out = None
            elif k == 12 and bitv == 0:
                self.errors.append((c, "SWDIO driven in the turnaround before write data"))
            elif 13 <= k <= 44:
                self.wdata |= bitv << (k - 13)
            elif k == 45:
                if bitv != parity(self.wdata):
                    self.errors.append((c, "write data parity error"))
                else:
                    self.write_reg(self.wdata)
                self.state = "idle"
        else:                                   # WAIT or FAULT: turnaround, then idle
            if k == 11:
                self.out = None
            elif k == 12:
                self.state = "idle"
        self.k += 1

    def observe(self, c, lv):
        ck = b(lv, self.clk)
        if ck and not self.prev_clk:
            self.rise(c, b(lv, self.dio))
        self.prev_clk = ck

    def drive(self):
        return {self.dio: self.out}


# ----------------------------------------------------------------------------- JTAG
TAP_NEXT = {  # state: (next with TMS=0, next with TMS=1)   IEEE 1149.1 figure 6-1
    "TLR": ("RTI", "TLR"), "RTI": ("RTI", "SelDR"),
    "SelDR": ("CapDR", "SelIR"), "CapDR": ("ShDR", "Ex1DR"), "ShDR": ("ShDR", "Ex1DR"),
    "Ex1DR": ("PauseDR", "UpdDR"), "PauseDR": ("PauseDR", "Ex2DR"), "Ex2DR": ("ShDR", "UpdDR"),
    "UpdDR": ("RTI", "SelDR"),
    "SelIR": ("CapIR", "TLR"), "CapIR": ("ShIR", "Ex1IR"), "ShIR": ("ShIR", "Ex1IR"),
    "Ex1IR": ("PauseIR", "UpdIR"), "PauseIR": ("PauseIR", "Ex2IR"), "Ex2IR": ("ShIR", "UpdIR"),
    "UpdIR": ("RTI", "SelDR"),
}


class JtagTap:
    """One device in a chain: IR of irlen bits, IDCODE register (or none: BYPASS after reset),
    and an 8-bit USER register selected by instruction `user`."""

    def __init__(self, irlen, idcode=None, idcode_instr=1, user_instr=2):
        self.irlen, self.idcode = irlen, idcode
        self.idcode_instr, self.user_instr = idcode_instr, user_instr
        self.user = 0x5A
        self.reset()

    def reset(self):
        self.ir = self.idcode_instr if self.idcode is not None else (1 << self.irlen) - 1

    def dr(self):
        """(length, capture value) of the selected data register."""
        if self.ir == self.idcode_instr and self.idcode is not None:
            return 32, self.idcode
        if self.ir == self.user_instr:
            return 8, self.user
        return 1, 0                                          # BYPASS captures 0


class JtagChain(Device):
    """A JTAG chain of TAPs, taps[0] nearest TDO (TDI -> taps[-1] -> ... -> taps[0] -> TDO), so
    taps[0]'s register comes out first. Per IEEE 1149.1:
    TMS and TDI are sampled on the rising edge of TCK, TDO changes on the falling edge.
    `states` logs every TAP state change; errors are protocol violations the chain can see."""

    def __init__(self, tck, tms, tdi, tdo, taps):
        self.tck, self.tms, self.tdi, self.tdo = tck, tms, tdi, tdo
        self.taps = taps
        self.state, self.prev = "TLR", 0
        self.out = 1
        self.shift = None                          # list of per-tap bit lists while shifting
        self.states, self.updates, self.errors = [], [], []

    def regs(self):
        if self.state in ("CapIR", "ShIR", "Ex1IR", "PauseIR", "Ex2IR"):
            return [(t.irlen, 1) for t in self.taps]         # IR captures ...01
        return [t.dr() for t in self.taps]

    def observe(self, c, lv):
        ck = b(lv, self.tck)
        if ck and not self.prev:
            self.rising(b(lv, self.tms), b(lv, self.tdi))
        elif self.prev and not ck:
            self.falling()
        self.prev = ck

    def rising(self, tms, tdi):
        s = self.state
        if s in ("CapDR", "CapIR"):
            self.shift = [[b(v, i) for i in range(n)] for n, v in self.regs()]
        elif s in ("ShDR", "ShIR"):
            carry = tdi
            for reg in reversed(self.shift):                 # TDI enters the last tap in the list
                reg.append(carry)
                carry = reg.pop(0)
        elif s == "UpdIR":
            pass
        nxt = TAP_NEXT[s][tms]
        if nxt == "TLR" and s != "TLR":
            for t in self.taps:
                t.reset()
        if s == "Ex1IR" or s == "Ex2IR":
            pass
        if nxt == "UpdIR":
            for t, reg in zip(self.taps, self.shift):
                t.ir = sum(v << i for i, v in enumerate(reg))
            self.updates.append(("IR", [t.ir for t in self.taps]))
        if nxt == "UpdDR":
            vals = [sum(v << i for i, v in enumerate(reg)) for reg in self.shift]
            for t, v in zip(self.taps, vals):
                if t.ir == t.user_instr:
                    t.user = v
            self.updates.append(("DR", vals))
        self.state = nxt
        if nxt != s:
            self.states.append(nxt)

    def falling(self):
        if self.state in ("ShDR", "ShIR") and self.shift:
            self.out = self.shift[0][0]                     # tap 0's LSB drives TDO
        else:
            self.out = 1

    def drive(self):
        return {self.tdo: self.out}


# ----------------------------------------------------------------------------- controllers
class Scripted(Device):
    """Base for devices that run a script: a generator yielding a cycle count to wait, or a
    function of the pin levels to wait for. self.lv is the current pin levels."""

    def __init__(self):
        self.gen, self.wait_n, self.wait_f, self.done = None, 0, None, False
        self.lv, self.c, self.outs = 0, 0, {}

    def observe(self, c, lv):
        self.lv, self.c = lv, c
        if self.done or self.gen is None:
            return
        if self.wait_n > 0:
            self.wait_n -= 1
            return
        if self.wait_f is not None:
            if not self.wait_f(lv):
                return
            self.wait_f = None
        try:
            w = next(self.gen)
        except StopIteration:
            self.done = True
            return
        if callable(w):
            self.wait_f = w
        else:
            self.wait_n = max(0, w - 1)

    def drive(self):
        return dict(self.outs)


class I2CController(Scripted):
    """I2C controller from the I2C specification (UM10204): START, 7-bit address, ACK/NACK,
    repeated START, STOP; honours clock stretching (waits for SCL to read high). SDA is taken
    at the rising edge of SCL and must then stay put until SCL falls (an error otherwise).
    script: list of ("w", addr, [bytes]) / ("r", addr, n) / ("wr", addr, [bytes], n).
    results: per transaction (address ACK, [data ACKs] or [bytes read])."""

    def __init__(self, scl, sda, khz, script, ns=30):
        super().__init__()
        self.scl, self.sda = scl, sda
        self.T = round(1e6 / khz / ns)
        self.results, self.errors = [], []
        self.outs = {scl: None, sda: None}
        self.gen = self.run(script)

    def pins(self, scl, sda):
        self.outs = {self.scl: None if scl else 0, self.sda: None if sda else 0}

    def scl_high(self):
        return lambda lv: b(lv, self.scl) == 1

    def bit(self, v):
        """SCL is low on entry and on exit. Returns SDA sampled while SCL is high."""
        T = self.T
        yield T // 8
        self.pins(0, v)
        yield T // 2 - T // 8
        self.pins(1, v)
        yield self.scl_high()                     # clock stretching
        s = b(self.lv, self.sda)                  # data is taken at the rising edge
        if v == 0 and s:
            self.errors.append((self.c, "SDA high while we drive it low"))
        for _ in range(T // 2):                   # and must not move while SCL is high
            yield 1
            if b(self.lv, self.sda) != s:
                self.errors.append((self.c, "SDA changed while SCL was high"))
                break
        self.pins(0, v)
        self.last = s

    def byte_out(self, v):
        for i in range(7, -1, -1):
            yield from self.bit(v >> i & 1)
        yield from self.bit(1)
        return self.last == 0                     # ACK

    def byte_in(self, ack):
        v = 0
        for _ in range(8):
            yield from self.bit(1)
            v = v << 1 | self.last
        yield from self.bit(0 if ack else 1)
        return v

    def run(self, script):
        T = self.T
        yield T * 4
        for tr in script:
            # START (or repeated START from SCL low)
            self.pins(1, 1)
            yield self.scl_high()
            yield T // 2
            self.pins(1, 0)
            yield T // 2
            self.pins(0, 0)
            kind, addr = tr[0], tr[1]
            res = []
            if kind in ("w", "wr"):
                aok = yield from self.byte_out(addr << 1)
                res.append(aok)
                acks = []
                for v in tr[2]:
                    acks.append((yield from self.byte_out(v)))
                res.append(acks)
                if kind == "wr":                   # repeated START
                    yield T // 8
                    self.pins(0, 1)
                    yield T // 2
                    self.pins(1, 1)
                    yield self.scl_high()
                    yield T // 2
                    self.pins(1, 0)
                    yield T // 2
                    self.pins(0, 0)
            if kind in ("r", "wr"):
                n = tr[2] if kind == "r" else tr[3]
                aok = yield from self.byte_out(addr << 1 | 1)
                res.append(aok)
                data = []
                if aok:
                    for i in range(n):
                        data.append((yield from self.byte_in(i < n - 1)))
                res.append(data)
            # STOP
            yield T // 8
            self.pins(0, 0)
            yield T // 2
            self.pins(1, 0)
            yield self.scl_high()
            yield T // 2
            self.pins(1, 1)
            yield T * 2
            self.results.append(tuple(res))


class SpiController(Scripted):
    """SPI controller, mode 0, MSB first, from the usual SPI timing: MOSI changes while SCK is
    low, both sides sample on the rising edge. script: list of byte lists, one per CS-low
    transaction. results: the MISO bytes of each transaction."""

    def __init__(self, cs, sck, mosi, miso, khz, script, ns=30, gap_us=20):
        super().__init__()
        self.cs, self.sck, self.mosi, self.miso = cs, sck, mosi, miso
        self.half = round(1e6 / khz / ns / 2)
        self.gap = round(gap_us * 1000 / ns)
        self.results = []
        self.outs = {cs: 1, sck: 0, mosi: 0}
        self.gen = self.run(script)

    def run(self, script):
        h = self.half
        yield self.gap
        for tr in script:
            self.outs[self.cs] = 0
            yield h
            got = []
            for v in tr:
                r = 0
                for i in range(7, -1, -1):
                    self.outs[self.mosi] = v >> i & 1
                    yield h
                    self.outs[self.sck] = 1
                    r = r << 1 | b(self.lv, self.miso)
                    yield h
                    self.outs[self.sck] = 0
                got.append(r)
            yield h
            self.outs[self.cs] = 1
            self.results.append(got)
            yield self.gap


# ----------------------------------------------------------------------------- serial senders
class SerialSender(Device):
    """Drives a pin with asynchronous serial frames from the given bytes (LSB first).
    parity: None, "even" or "odd"; invert: idle low (as SBUS sends it).
    frames: list of (start_cycle, [bytes]); bytes within a frame follow with no gap.
    corrupt: {(frame, byte): "parity" | "stop"} to send a broken byte on purpose."""

    def __init__(self, pin, cpb, frames, parity=None, stop=1, invert=False, corrupt=None):
        self.pin, self.inv = pin, 1 if invert else 0
        self.wave = []
        corrupt = corrupt or {}
        for fi, (t, data) in enumerate(frames):
            for bi, byte in enumerate(data):
                bits = [0] + [b(byte, i) for i in range(8)]
                if parity:
                    p = bin(byte).count("1") & 1
                    p = p if parity == "even" else p ^ 1
                    if corrupt.get((fi, bi)) == "parity":
                        p ^= 1
                    bits.append(p)
                stops = [1] * stop
                if corrupt.get((fi, bi)) == "stop":
                    stops[0] = 0
                bits += stops
                for k, bt in enumerate(bits):
                    self.wave.append((int(round(t + k * cpb)), bt))
                t += len(bits) * cpb
        self.wave.sort()
        self.v, self.i = 1, 0

    def observe(self, c, lv):
        while self.i < len(self.wave) and self.wave[self.i][0] <= c + 1:
            self.v = self.wave[self.i][1]
            self.i += 1

    def drive(self):
        return {self.pin: self.v ^ self.inv}

    @property
    def end(self):
        return self.wave[-1][0] if self.wave else 0


def sbus_frame(channels, ch17=0, ch18=0, lost=0, failsafe=0):
    """The 25 bytes of an SBUS frame (Futaba S.BUS): 0x0F, 16 channels x 11 bits packed LSB
    first into 22 bytes, flags, 0x00."""
    bits = 0
    for i, v in enumerate(channels):
        bits |= (v & 0x7FF) << (11 * i)
    data = [(bits >> (8 * k)) & 0xFF for k in range(22)]
    flags = ch17 | ch18 << 1 | lost << 2 | failsafe << 3
    return [0x0F] + data + [flags, 0x00]


# ----------------------------------------------------------------------------- MIDI
MIDI_LEN = {0x8: 2, 0x9: 2, 0xA: 2, 0xB: 2, 0xC: 1, 0xD: 1, 0xE: 2}
MIDI_SYS_LEN = {0xF1: 1, 0xF2: 2, 0xF3: 1, 0xF6: 0}


def midi_parse(stream):
    """Reference MIDI 1.0 parser (running status, real-time bytes anywhere, SysEx skipped).
    Returns [(status, d1, d2)] with 0 for missing data bytes."""
    out, running, data, sysex = [], 0, [], False
    for x in stream:
        if x >= 0xF8:
            out.append((x, 0, 0))
        elif x == 0xF0:
            sysex, running, data = True, 0, []
        elif x == 0xF7:
            sysex = False
        elif x >= 0x80:
            sysex, running, data = False, x, []
            n = MIDI_LEN.get(x >> 4, MIDI_SYS_LEN.get(x, 0))
            if n == 0:
                out.append((x, 0, 0))
                running = 0
        elif sysex or not running:
            continue
        else:
            data.append(x)
            n = MIDI_LEN.get(running >> 4, MIDI_SYS_LEN.get(running, 0))
            if len(data) == n:
                out.append((running, data[0], data[1] if n == 2 else 0))
                data = []
                if running >= 0xF0:
                    running = 0
    return out


# ----------------------------------------------------------------------------- DALI
def dali_decode(edges, t0, te, tol=0.1):
    """Manchester frame from bus edges [(cycle, level)] starting with the falling edge at t0
    (in cycles; te = half-bit in cycles). DALI: a 1 is low then high. Every bit must have its
    mid-bit edge within tol*te of where it belongs, and no edge may fall anywhere else but on
    a bit boundary. Returns (bits, errors)."""
    errs, bits = [], []
    ed = [(c - t0, v) for c, v in edges if c >= t0]
    k = 0
    while True:
        mid = (2 * k + 1) * te
        e = [(t, v) for t, v in ed if abs(t - mid) <= tol * te]
        if not e:
            break
        bits.append(e[0][1])                   # level after the mid-bit edge is the bit
        k += 1
    for t, v in ed:
        x = t / te
        if abs(x - round(x)) > tol:
            errs.append(("edge off the bit grid", round(x, 2)))
    return bits, errs


class DaliGear(Device):
    """DALI control gear (IEC 62386-102), the parts this test uses: short address A, direct
    arc power (YAAAAAA0, level), QUERY CONTROL GEAR PRESENT (0x91, answers 0xFF) and QUERY
    ACTUAL LEVEL (0xA0, answers the level); broadcast (0xFE/0xFF) too. Decodes forward frames
    from the bus with the edge timing checks of dali_decode, and answers 10 Te after the end
    of the frame. Pulls the bus low to send; a 1 is low then high."""

    def __init__(self, pin, te, addr, level=0):
        self.pin, self.te, self.addr, self.level = pin, te, addr, level
        self.prev, self.edges, self.t0, self.last = 1, [], None, 0
        self.frames, self.errors = [], []
        self.tx = []                               # [(cycle, drive)]
        self.out, self.busy_until = None, -1

    def observe(self, c, lv):
        v = b(lv, self.pin)
        if v != self.prev:
            if self.t0 is None and v == 0 and c > self.busy_until:
                self.t0, self.edges = c, []
            if self.t0 is not None:
                self.edges.append((c, v))
            self.last = c
        self.prev = v
        if self.t0 is not None and v == 1 and c - self.last > 3 * self.te:
            self.frame_end(c)
        while self.tx and self.tx[0][0] <= c + 1:
            self.out = self.tx.pop(0)[1]

    def frame_end(self, c):
        bits, errs = dali_decode(self.edges, self.t0, self.te)
        t_end = self.t0 + 2 * len(bits) * self.te
        self.t0 = None
        if len(bits) != 17 or bits[0] != 1:
            return                                 # our own backward frame, or noise
        self.errors += errs
        v = sum(x << (15 - i) for i, x in enumerate(bits[1:]))
        self.frames.append(v)
        a, d = v >> 8, v & 0xFF
        ours = (a >> 1) == self.addr and not a & 0x80 or a in (0xFE, 0xFF)
        if not ours:
            return
        if not a & 1:
            self.level = d
            return
        ans = {0x91: 0xFF, 0xA0: self.level}.get(d)
        if ans is None:
            return
        t = t_end + 10 * self.te
        bk = [1] + [ans >> (7 - i) & 1 for i in range(8)]
        for i, x in enumerate(bk):
            first, second = (0, None) if x else (None, 0)    # pull low = 0, release = None
            self.tx.append((t + 2 * i * self.te, first))
            self.tx.append((t + (2 * i + 1) * self.te, second))
        self.tx.append((t + 18 * self.te, None))
        self.busy_until = t + 20 * self.te

    def drive(self):
        return {self.pin: self.out}


# ----------------------------------------------------------------------------- DHT22
class Dht22(Device):
    """DHT22 / AM2302 from its datasheet: the host's start pulse must be low >= 1 ms; 30 us
    after it is released the sensor pulls low 80 us, releases 80 us, then sends 40 bits:
    50 us low, then high 26 us (0) or 70 us (1); then 50 us low and release.
    humidity in 0.1 %RH, temp in 0.1 C (negative: bit 15 set). bad_checksum sends a wrong one."""

    def __init__(self, pin, humidity, temp, ns=30, bad_checksum=False, stop_after=None):
        self.pin, self.ns = pin, ns
        t = (abs(temp) | (0x8000 if temp < 0 else 0)) & 0xFFFF
        data = [humidity >> 8, humidity & 0xFF, t >> 8, t & 0xFF]
        data.append((sum(data) + (1 if bad_checksum else 0)) & 0xFF)
        self.bits = [d >> (7 - i) & 1 for d in data for i in range(8)]
        if stop_after is not None:
            self.bits = self.bits[:stop_after]
        self.prev, self.low_since, self.tx, self.out = 1, None, [], None
        self.answers = 0

    def us(self, x):
        return round(x * 1000 / self.ns)

    def observe(self, c, lv):
        v = b(lv, self.pin)
        if self.out is None:
            if v == 0 and self.prev == 1:
                self.low_since = c
            elif v == 1 and self.prev == 0 and self.low_since is not None and not self.tx:
                if c - self.low_since >= self.us(1000):
                    self.answer(c)
                self.low_since = None
        self.prev = v
        while self.tx and self.tx[0][0] <= c + 1:
            self.out = self.tx.pop(0)[1]

    def answer(self, c):
        self.answers += 1
        t = c + self.us(30)
        seq = [(0, 80), (None, 80)]
        for x in self.bits:
            seq += [(0, 50), (None, 70 if x else 27)]
        seq += [(0, 50), (None, 0)]
        for drv, dur in seq:
            self.tx.append((t, drv))
            t += self.us(dur)

    def drive(self):
        return {self.pin: self.out}


# ----------------------------------------------------------------------------- HC-SR04
class HcSr04(Device):
    """HC-SR04 from its datasheet: a trigger pulse of >= 10 us starts a measurement; the
    sensor sends its burst (about 200 us here), then holds ECHO high for 58 us per cm of
    distance (5.8 us per mm). Shorter trigger pulses are ignored. distance None: no object,
    ECHO stays high 38 ms."""

    def __init__(self, trig, echo, distance_mm, ns=30):
        self.trig, self.echo, self.ns = trig, echo, ns
        self.d = distance_mm
        self.prev, self.rise, self.tx, self.out = 0, None, [], 0
        self.triggers, self.ignored = 0, 0

    def observe(self, c, lv):
        v = b(lv, self.trig)
        if v and not self.prev:
            self.rise = c
        if self.prev and not v and self.rise is not None:
            if (c - self.rise) * self.ns >= 10000 and not self.tx:
                self.triggers += 1
                start = c + round(200000 / self.ns)
                width = 38e6 if self.d is None else self.d * 5800
                self.tx = [(start, 1), (start + round(width / self.ns), 0)]
            else:
                self.ignored += 1
        self.prev = v
        while self.tx and self.tx[0][0] <= c + 1:
            self.out = self.tx.pop(0)[1]

    def drive(self):
        return {self.echo: self.out}


# ----------------------------------------------------------------------------- SDI-12
class Sdi12Sensor(Device):
    """SDI-12 sensor (v1.4), the parts this test uses. 1200 baud 7E1, inverted (marking =
    low). It needs a break (line high >= 12 ms) and >= 8.33 ms of marking before a command,
    reads characters (parity and stop bit checked) up to '!', and answers commands for its
    address 9 ms after the command's stop bit, then lets go of the line. Answers:
    a! -> a, aI! -> identification, aM! -> a0001 (1 value, ready now), aD0! -> a+22.5,
    ?! -> a. Every answer ends in CR LF. It checks the line reads back what it drives."""
    IDENT = "14LOOMDEMOTEMP01100"

    def __init__(self, pin, addr="0", cpb=27778):
        self.pin, self.addr, self.T = pin, addr, cpb
        self.prev, self.high_since, self.low_since = 0, None, 0
        self.state, self.buf, self.cmds, self.errors = "wait_break", "", [], []
        self.start = None
        self.tx, self.out, self.drv_val = [], None, None
        self.marking_ok = False

    def answer(self, cmd):
        a = self.addr
        table = {a + "!": a, a + "I!": a + self.IDENT, a + "M!": a + "0001",
                 a + "D0!": a + "+22.5", "?!": a}
        return table.get(cmd)

    def observe(self, c, lv):
        v = b(lv, self.pin)
        if self.drv_val is not None and v != self.drv_val:
            self.errors.append((c, "line does not read back what the sensor drives"))
        if v and not self.prev:
            self.high_since = c
            if self.state in ("ready", "cmd") and self.start is None:
                if self.state == "ready" and c - self.low_since < round(8.33e6 / 30):
                    self.errors.append((c, "marking after break shorter than 8.33 ms"))
                self.start, self.bits = c, []
                self.state = "cmd"
        if not v and self.prev:
            self.low_since = c
            if self.high_since is not None and c - self.high_since >= round(12e6 / 30):
                self.state, self.buf, self.start = "ready", "", None
        self.prev = v
        if self.start is not None and self.state == "cmd":
            k = len(self.bits)
            if c == self.start + int((k + 0.5) * self.T):
                self.bits.append(1 - v)                   # inverted: high = 0
                if len(self.bits) == 10:
                    self.char(c)
        while self.tx and self.tx[0][0] <= c + 1:
            _, self.out = self.tx.pop(0)
            self.drv_val = self.out

    def char(self, c):
        bt, self.start = self.bits, None
        if bt[0] != 0 or bt[9] != 1:
            self.errors.append((c, "framing"))
            return
        ch = sum(x << i for i, x in enumerate(bt[1:8]))
        if (sum(bt[1:9]) & 1) != 0:
            self.errors.append((c, "parity"))
        self.buf += chr(ch)
        if ch == ord("!"):
            self.cmds.append(self.buf)
            ans = self.answer(self.buf)
            self.buf, self.state = "", "wait_break"
            if ans is not None:
                t = c + self.T // 2 + round(9e6 / 30)     # 9 ms after the stop bit ends
                for chx in ans + "\r\n":
                    x = ord(chx)
                    par = bin(x).count("1") & 1
                    frame = [0] + [x >> i & 1 for i in range(7)] + [par, 1]
                    for k, bit_ in enumerate(frame):
                        self.tx.append((t + k * self.T, 1 - bit_))
                    t += 10 * self.T
                self.tx.append((t, None))

    def drive(self):
        return {self.pin: self.out}


# ----------------------------------------------------------------------------- SD card
def crc7(bits):
    """SD CRC7 (x^7 + x^3 + 1) of a list of bits, MSB first."""
    c = 0
    for x in bits:
        fb = (c >> 6 & 1) ^ x
        c = c << 1 & 0x7F
        if fb:
            c ^= 0x09
    return c


class SdCard(Device):
    """An SD card in SD (native) mode, the parts of the SD Physical Layer spec used to bring a
    card up: CMD0, CMD8 (R7), CMD55 + ACMD41 (R3, ready on the second try), CMD2 (R2, CID),
    CMD3 (R6, RCA). The card takes CMD on rising CLK edges, checks start, transmission and
    end bits and the CRC7, and answers two clocks later, changing CMD after falling edges.
    errors: everything wrong it saw. cmds: (index, argument) of each good command."""
    CID = 0x0353445347303847801234567800C9  # 120 bits: MID..MDT; CRC7 and end bit added
    RCA = 0x1234

    def __init__(self, clk, cmd):
        self.clk, self.cmd = clk, cmd
        self.prev, self.bits, self.out, self.tx = 0, [], None, []
        self.acmd, self.acmd41 = False, 0
        self.errors, self.cmds = [], []

    def respond(self, bits):
        self.tx = [None, None] + bits + [None]      # N_CR = 2 clocks, then release

    def r48(self, index, field, crc=True):
        b = [0, 0] + [index >> (5 - i) & 1 for i in range(6)] + [field >> (31 - i) & 1 for i in range(32)]
        c = crc7(b) if crc else 0x7F
        return b + [c >> (6 - i) & 1 for i in range(7)] + [1]

    def command(self, index, arg):
        self.cmds.append((index, arg))
        acmd, self.acmd = self.acmd, False
        if index == 0:
            self.acmd41 = 0
        elif index == 8:
            self.respond(self.r48(8, arg & 0xFFF))
        elif index == 55:
            self.acmd = True
            self.respond(self.r48(55, 0x120))
        elif index == 41 and acmd:
            self.acmd41 += 1
            ocr = 0x00FF8000 | (0xC0000000 if self.acmd41 >= 2 else 0)
            b = self.r48(63, ocr, crc=False)
            self.respond(b)
        elif index == 2:
            cid = [self.CID >> (119 - i) & 1 for i in range(120)]
            c = crc7(cid)
            body = cid + [c >> (6 - i) & 1 for i in range(7)] + [1]
            self.respond([0, 0] + [1] * 6 + body)
        elif index == 3:
            self.respond(self.r48(3, self.RCA << 16 | 0x0500))
        else:
            self.respond(self.r48(index, 0x900))

    def observe(self, c, lv):
        ck = b(lv, self.clk)
        if ck and not self.prev:                    # rising edge: take CMD
            v = b(lv, self.cmd)
            if self.out is not None and v != self.out:
                self.errors.append((c, "CMD does not read back what the card drives"))
            if not self.tx:
                if self.bits or v == 0:
                    self.bits.append(v)
                if len(self.bits) == 48:
                    bt, self.bits = self.bits, []
                    if bt[1] != 1 or bt[47] != 1:
                        self.errors.append((c, "transmission or end bit"))
                    elif crc7(bt[:40]) != sum(x << (6 - i) for i, x in enumerate(bt[40:47])):
                        self.errors.append((c, "command CRC7"))
                    else:
                        idx = sum(x << (5 - i) for i, x in enumerate(bt[2:8]))
                        arg = sum(x << (31 - i) for i, x in enumerate(bt[8:40]))
                        self.command(idx, arg)
        if self.prev and not ck and self.tx:        # falling edge: next response bit
            self.out = self.tx.pop(0)
        self.prev = ck

    def drive(self):
        return {self.cmd: self.out}


# ----------------------------------------------------------------------------- AVR PDI
class AvrPdi(Device):
    """The PDI (Program and Debug Interface) of an AVR XMEGA, from the XMEGA manual and Atmel
    AVR1612: PDI_CLK on RESET, PDI_DATA bidirectional; the device takes DATA on rising clock
    edges and changes it after falling edges. Frames: start 0, 8 data LSB first, even parity,
    2 stop bits. PDI is enabled after 16 clocks with DATA high. Supported: STCS / LDCS
    (STATUS, RESET, CTRL with its guard time), KEY (the NVM key sets STATUS.NVMEN), LDS (any
    address and data size) from a small memory holding the device ID at 0x01000090.
    After an instruction that reads, the device waits the guard time in idle bits, then sends
    its bytes. errors: everything wrong it saw; insns: what it executed."""
    NVM_KEY = [0xFF, 0x88, 0xD8, 0xCD, 0x45, 0xAB, 0x89, 0x12]
    MEM = {0x01000090: 0x1E, 0x01000091: 0x97, 0x01000092: 0x4C}     # ATxmega128A1

    def __init__(self, clk, data):
        self.clk, self.data = clk, data
        self.prev, self.enabled, self.high_run = 0, False, 0
        self.frame, self.out, self.tx = [], None, []
        self.cs = {0: 0, 1: 0, 2: 0}
        self.pending = []                          # bytes of the instruction being received
        self.need = None
        self.errors, self.insns = [], []

    def guard(self):
        return {0: 128, 1: 64, 2: 32, 3: 16, 4: 8, 5: 4, 6: 2, 7: 2}[self.cs[2] & 7]

    def send(self, data):
        bits = [1] * self.guard()
        for x in data:
            bits += [0] + [x >> i & 1 for i in range(8)] + [bin(x).count("1") & 1, 1, 1]
        self.tx = bits + [None]

    def byte(self, x):
        self.pending.append(x)
        op = self.pending[0]
        hi = op >> 5
        if hi == 4:                                  # LDCS
            self.insns.append(("LDCS", op & 15))
            self.pending = []
            self.send([self.cs.get(op & 15, 0)])
        elif hi == 6:                                # STCS
            if len(self.pending) == 2:
                self.insns.append(("STCS", op & 15, x))
                self.cs[op & 15] = x if (op & 15) != 0 else self.cs[0]
                self.pending = []
        elif hi == 7:                                # KEY
            if len(self.pending) == 9:
                key = self.pending[1:]
                self.insns.append(("KEY", key == self.NVM_KEY))
                if key == self.NVM_KEY:
                    self.cs[0] |= 0x02
                self.pending = []
        elif hi == 0:                                # LDS
            na, nd = (op >> 2 & 3) + 1, (op & 3) + 1
            if len(self.pending) == 1 + na:
                a = sum(v << (8 * i) for i, v in enumerate(self.pending[1:]))
                self.insns.append(("LDS", hex(a), nd))
                self.pending = []
                self.send([self.MEM.get(a + i, 0xFF) if self.cs[0] & 2 else 0xFF for i in range(nd)])
        else:
            self.errors.append((None, f"instruction {op:#x} not modelled"))
            self.pending = []

    def observe(self, c, lv):
        ck = b(lv, self.clk)
        if ck and not self.prev:                     # rising edge: take DATA
            v = b(lv, self.data)
            if self.out is not None and v != self.out:
                self.errors.append((c, "DATA does not read back what the device drives"))
            if not self.enabled:
                self.high_run = self.high_run + 1 if v else 0
                if self.high_run >= 16:
                    self.enabled = True
            elif not self.tx:
                if self.frame or v == 0:
                    self.frame.append(v)
                if len(self.frame) == 12:
                    f, self.frame = self.frame, []
                    x = sum(f[1 + i] << i for i in range(8))
                    if (bin(x).count("1") + f[9]) & 1:
                        self.errors.append((c, "parity"))
                    elif f[10] != 1 or f[11] != 1:
                        self.errors.append((c, "stop bits"))
                    else:
                        self.byte(x)
        if self.prev and not ck and self.tx:         # falling edge: next bit out
            self.out = self.tx.pop(0)
        self.prev = ck

    def drive(self):
        return {self.data: self.out}


# ----------------------------------------------------------------------------- NES gamepad
class NesPad(Device):
    """An NES controller: a CD4021 shift register. LATCH high loads the 8 buttons (A, B, Select,
    Start, Up, Down, Left, Right; pressed = 0 on the wire) and puts A on DATA; each rising edge
    of CLK shifts the next button out. After the 8th, DATA reads 0 (the 4021's serial input is
    grounded on the pad). presses: list of button bytes (bit 0 = A, 1 = pressed), one per read."""

    def __init__(self, latch, clk, data, presses):
        self.latch, self.clk, self.data = latch, clk, data
        self.presses, self.n = list(presses), 0
        self.sr, self.pl, self.pc = 0xFF, 0, 1
        self.reads = 0

    def observe(self, c, lv):
        la, ck = b(lv, self.latch), b(lv, self.clk)
        if la:
            p = self.presses[self.reads] if self.reads < len(self.presses) else 0
            self.sr = (~p) & 0xFF                         # pressed = 0
            self.n = 0
        if self.pl and not la:
            self.reads += 1
        if ck and not self.pc and not la:
            self.sr >>= 1                                 # 0 shifts in
            self.n += 1
        self.pl, self.pc = la, ck

    def drive(self):
        return {self.data: self.sr & 1}


# ----------------------------------------------------------------------------- MDIO
class MdioPhy(Device):
    """An Ethernet PHY's management port (IEEE 802.3 clause 22): MDC from the station, MDIO
    bidirectional with a pull-up. The PHY samples MDIO on rising MDC edges: preamble (32 ones),
    ST 01, OP (10 read, 01 write), PHYAD, REGAD, turnaround, 16 data bits MSB first. On a read
    it drives 0 in the second turnaround bit and then the data, changing after rising edges
    (the first change comes after the rising edge of the first turnaround bit).
    regs: {reg: value}; writes: (phyad, reg, value) it accepted; errors: what it saw wrong."""

    def __init__(self, mdc, mdio, phyad, regs):
        self.mdc, self.mdio, self.addr = mdc, mdio, phyad
        self.regs = dict(regs)
        self.prev, self.ones, self.bits, self.out = 1, 0, [], None
        self.tx, self.writes, self.errors = [], [], []

    def observe(self, c, lv):
        ck, d = b(lv, self.mdc), b(lv, self.mdio)
        if ck and not self.prev:                       # rising edge
            if self.tx:
                self.out = self.tx.pop(0)              # changes just after the edge
            else:
                self.out = None
                self.sample(c, d)
        self.prev = ck

    def sample(self, c, d):
        if not self.bits:
            if d == 1:
                self.ones += 1
                return
            if self.ones < 32:
                self.ones = 0
                return
        self.bits.append(d)
        v = self.bits
        if len(v) == 14:
            st, op = v[0:2], v[2:4]
            pa = int("".join(map(str, v[4:9])), 2)
            ra = int("".join(map(str, v[9:14])), 2)
            if st != [0, 1]:
                self.errors.append((c, "bad ST"))
            if op == [1, 0] and pa == self.addr:      # read: Z, 0, data
                val = self.regs.get(ra, 0xFFFF)
                self.tx = [0] + [val >> (15 - i) & 1 for i in range(16)]   # after TA1
                self.out = None
                self.bits, self.ones = [], 0
            elif op != [0, 1]:
                self.bits, self.ones = [], 0
        elif len(v) == 32:                            # write: TA 10, then data
            pa = int("".join(map(str, v[4:9])), 2)
            ra = int("".join(map(str, v[9:14])), 2)
            if v[14:16] != [1, 0]:
                self.errors.append((c, "bad write turnaround"))
            val = int("".join(map(str, v[16:32])), 2)
            if pa == self.addr:
                self.regs[ra] = val
                self.writes.append((pa, ra, val))
            self.bits, self.ones = [], 0

    def drive(self):
        return {self.mdio: self.out}


# ----------------------------------------------------------------------------- Microwire
class Eeprom93C46(Device):
    """A 93C46 Microwire EEPROM in x16 mode (64 words), from the Microchip 93AA46/93C46 data
    sheet. CS active high; DI taken on rising SK edges: start bit 1, opcode (2 bits), address
    (6 bits). READ (10): DO gives a dummy 0, then 16 data bits MSB first, each changing after a
    rising SK edge; it goes on to the next words while CS stays high. EWEN (00 11xxxx) allows
    writes, EWDS (00 00xxxx) stops them. WRITE (01): 16 data bits, programmed when CS falls;
    while it programs, DO reads 0 when CS is high (busy) and 1 when done (ready).
    words: 64 values; writes: (addr, value) programmed; errors: what it saw wrong."""

    def __init__(self, cs, sk, di, do, words=None, busy_cycles=30000):
        self.cs, self.sk, self.di, self.do = cs, sk, di, do
        self.mem = list(words) if words else [0xFFFF] * 64
        self.busy_cycles, self.busy_until = busy_cycles, 0
        self.pcs, self.psk, self.bits, self.out = 0, 0, [], None
        self.rd, self.rdaddr, self.ewen, self.pending = [], 0, False, None
        self.writes, self.errors, self.now = [], [], 0

    def observe(self, c, lv):
        self.now = c
        cs, sk, di = b(lv, self.cs), b(lv, self.sk), b(lv, self.di)
        if not cs:
            if self.pcs and self.pending is not None:
                a, v = self.pending
                self.mem[a] = v
                self.writes.append((a, v))
                self.busy_until = c + self.busy_cycles
            self.bits, self.rd, self.out, self.pending = [], [], None, None
        elif sk and not self.psk:                    # rising SK, CS high
            if self.rd:
                self.out = self.rd.pop(0)
                if not self.rd:                      # sequential read: the next word
                    self.rdaddr = (self.rdaddr + 1) & 63
                    v = self.mem[self.rdaddr]
                    self.rd = [v >> (15 - i) & 1 for i in range(16)]
            else:
                self.take(di)
        elif cs and not self.bits and not self.rd:
            self.out = 0 if c < self.busy_until else 1   # status while CS is high
        self.pcs, self.psk = cs, sk

    def take(self, di):
        if not self.bits and di == 0:
            return                                   # waiting for the start bit
        self.bits.append(di)
        v = self.bits
        if len(v) == 9:
            op = v[1] << 1 | v[2]
            a = int("".join(map(str, v[3:9])), 2)
            if op == 2:                              # READ
                self.rdaddr = a
                w = self.mem[a]
                self.out = 0                         # dummy bit
                self.rd = [w >> (15 - i) & 1 for i in range(16)]
            elif op == 0:
                if a >> 4 == 3:
                    self.ewen = True
                elif a >> 4 == 0:
                    self.ewen = False
        elif len(v) == 25 and (v[1] << 1 | v[2]) == 1:   # WRITE
            a = int("".join(map(str, v[3:9])), 2)
            val = int("".join(map(str, v[9:25])), 2)
            if self.ewen:
                self.pending = (a, val)
            else:
                self.errors.append((self.now, "WRITE while writes are disabled"))

    def drive(self):
        return {self.do: self.out}


# ----------------------------------------------------------------------------- HDMI-CEC
class CecFollower(Device):
    """An HDMI-CEC device on the open-drain CEC line, from the HDMI 1.4 CEC timing: a start bit
    is low for 3.7 ms of 4.5 ms, a data bit is 2.4 ms with the line low for 0.6 ms (1) or
    1.5 ms (0), sampled at 1.05 ms. Blocks are 8 bits MSB first, EOM, ACK; the first block is
    initiator << 4 | destination. For a message to its own logical address it acknowledges each
    block by holding the line low for 1.5 ms in the ACK bit. ns: nanoseconds per cycle.
    messages: (initiator, destination, data bytes) it received."""

    def __init__(self, pin, addr, ns=30):
        self.pin, self.addr, self.ns = pin, addr, ns
        self.prev, self.fall, self.hold_until = 1, None, -1
        self.bits, self.blocks, self.dest, self.messages = [], [], None, []

    def ms(self, x):
        return int(x * 1e6 / self.ns)

    def observe(self, c, lv):
        self._c = c
        v = b(lv, self.pin)
        if self.prev and not v:                       # falling edge: a bit starts
            self.fall = c
            if len(self.bits) == 9 and self.blocks_acked():
                self.hold_until = c + self.ms(1.5)    # ACK: a 0
        if not self.prev and v and self.fall is not None:
            low = (c - self.fall) * self.ns / 1e6
            if low > 3.0:                             # start bit
                self.bits, self.blocks, self.dest = [], [], None
            else:
                self.bits.append(1 if low < 1.05 else 0)
                if len(self.bits) == 10:
                    byte = int("".join(map(str, self.bits[:8])), 2)
                    self.blocks.append(byte)
                    if len(self.blocks) == 1:
                        self.dest = byte & 15
                    if self.bits[8]:                  # EOM
                        h = self.blocks[0]
                        self.messages.append((h >> 4, h & 15, self.blocks[1:]))
                    self.bits = []
        self.prev = v

    def blocks_acked(self):
        if not self.blocks:                           # the header: is it for us?
            return (int("".join(map(str, self.bits[:8])), 2) & 15) == self.addr
        return self.dest == self.addr

    _c = 0

    def drive(self):
        return {self.pin: 0 if self._c < self.hold_until else None}
