"""Reference decoders for the protocol examples.

Each one is written from the protocol's own specification, in microseconds, and looks only at
recorded pin levels. They know nothing about LOOM or its programs, so an example can only pass
by producing a waveform the real protocol would accept. Every decoder returns what it decoded
plus a list of `errors` (timing or format violations).
"""
import bisect


def waveform(rec, i=0, ns=30):
    """Recorder -> list of (time_us, level) with the initial level at t = 0."""
    out, last = [], None
    for c, v in rec.changes:
        if v[i] != last:
            out.append((c * ns / 1000.0, v[i]))
            last = v[i]
    return out


class Wave:
    def __init__(self, w):
        self.w = w
        self.t = [t for t, _ in w]

    def at(self, t):
        k = bisect.bisect_right(self.t, t) - 1
        return self.w[max(k, 0)][1]

    def edges(self, level=None, after=-1.0):
        return [(t, v) for t, v in self.w[1:] if t > after and (level is None or v == level)]

    def next_edge(self, after, level):
        for t, v in self.w[1:]:
            if t > after and v == level:
                return t
        return None

    def pulses(self, level):
        """(start, length) of every pulse at `level` that ends."""
        out = []
        for (t0, v0), (t1, _) in zip(self.w, self.w[1:]):
            if v0 == level and t0 > 0:
                out.append((t0, t1 - t0))
        return out


def within(x, lo, hi):
    return lo <= x <= hi


# ---------------------------------------------------------------------------- UART
def uart(w, baud, bits=8, stop=1, after=0.0, until=None, idle_gap=None):
    """Asynchronous serial, LSB first. Returns [(start_us, byte, stop_ok)], errors.
    Samples each bit at its centre, like a UART receiver."""
    W = w if isinstance(w, Wave) else Wave(w)
    T = 1e6 / baud
    out, errors, t = [], [], after
    while True:
        s = W.next_edge(t, 0)
        if s is None or (until is not None and s >= until):
            break
        if W.at(s + T / 2) != 0:                       # glitch, not a start bit
            t = s + 1e-3
            continue
        v = sum(W.at(s + (k + 1.5) * T) << k for k in range(bits))
        ok = all(W.at(s + (bits + 1.5 + j) * T) == 1 for j in range(stop))
        if not ok:
            errors.append(("framing", round(s, 2)))
        out.append((s, v, ok))
        t = s + (bits + 1 + stop - 0.5) * T
    return out, errors


# ---------------------------------------------------------------------------- NEC IR
def nec(w):
    """NEC infrared remote code, as an IR LED sends it: 38 kHz carrier bursts.
    Leader 9 ms burst + 4.5 ms space (frame) or 2.25 ms (repeat); bits = 562.5 us burst +
    562.5 us (0) or 1687.5 us (1) space, LSB first: address, ~address, command, ~command.
    Tolerances: +-10 % on every time, carrier 36-40 kHz."""
    W = Wave(w)
    rises = [t for t, v in W.edges(1)]
    errors = []
    # the carrier: rising edge to rising edge inside a burst
    periods = [b - a for a, b in zip(rises, rises[1:]) if b - a < 40]
    khz = sorted(1000.0 / p for p in periods)
    if khz and not (36 <= khz[0] and khz[-1] <= 40):
        errors.append(("carrier", round(khz[0], 2), round(khz[-1], 2)))
    # bursts = groups of carrier pulses, gaps longer than 100 us separate them
    bursts, start, last = [], None, None
    for t in rises:
        if start is None:
            start = t
        elif t - last > 100:
            bursts.append((start, last + 13.2 - start))
            start = t
        last = t
    if start is not None:
        bursts.append((start, last + 13.2 - start))
    spaces = [(b0 + l0, b1 - (b0 + l0)) for (b0, l0), (b1, _) in zip(bursts, bursts[1:])]

    def near(x, want):
        return abs(x - want) <= 0.1 * want

    frames, i = [], 0
    while i < len(bursts):
        b0, l0 = bursts[i]
        if not near(l0, 9000):
            errors.append(("leader", round(l0)))
            i += 1
            continue
        sp = spaces[i][1] if i < len(spaces) else None
        if sp is not None and near(sp, 2250):
            if i + 1 < len(bursts) and near(bursts[i + 1][1], 562.5):
                frames.append(("repeat",))
            else:
                errors.append(("repeat burst",))
            i += 2
            continue
        if sp is None or not near(sp, 4500):
            errors.append(("leader space", sp))
            i += 1
            continue
        v = 0
        for k in range(32):
            j = i + 1 + k
            if j >= len(spaces) or not near(bursts[j][1], 562.5):
                errors.append(("bit burst", k))
                break
            s = spaces[j][1]
            if near(s, 562.5):
                bit = 0
            elif near(s, 1687.5):
                bit = 1
            else:
                errors.append(("bit space", k, round(s)))
                bit = 0
            v |= bit << k
        else:
            if not near(bursts[i + 33][1], 562.5):
                errors.append(("stop burst",))
            a, na, c, nc = v & 255, (v >> 8) & 255, (v >> 16) & 255, (v >> 24) & 255
            if a ^ na != 255 or c ^ nc != 255:
                errors.append(("inverse check", hex(v)))
            frames.append(("frame", a, c))
        i += 34
    return frames, errors


# ---------------------------------------------------------------------------- Wiegand
def wiegand(w0, w1):
    """Wiegand 26 from a card reader: D0 pulses low for a 0, D1 for a 1. Pulses 20-100 us
    wide, 200 us - 20 ms apart; a frame ends after 25 ms of silence. Checks both parity bits.
    Returns [(facility, card)], errors."""
    p = sorted([(t, l, 0) for t, l in Wave(w0).pulses(0)] + [(t, l, 1) for t, l in Wave(w1).pulses(0)])
    errors, frames, cur, last = [], [], [], None
    for t, l, bit in p:
        if not within(l, 20, 100):
            errors.append(("pulse width", round(l, 1)))
        if last is not None and t - last > 25000:
            frames.append(cur)
            cur = []
        elif last is not None and t - last < 200:
            errors.append(("pulse interval", round(t - last, 1)))
        cur.append(bit)
        last = t
    if cur:
        frames.append(cur)
    out = []
    for f in frames:
        if len(f) != 26:
            errors.append(("length", len(f)))
            continue
        if sum(f[0:13]) % 2 != 0:
            errors.append(("even parity",))
        if sum(f[13:26]) % 2 != 1:
            errors.append(("odd parity",))
        v = int("".join(map(str, f[1:25])), 2)
        out.append((v >> 16, v & 0xFFFF))
    return out, errors


# ---------------------------------------------------------------------------- DShot
def dshot(w, rate_kbit=600):
    """DShot frames to a drone ESC: 16 bits MSB first (11-bit throttle, telemetry request,
    4-bit CRC = XOR of the three nibbles). Bit period 1/rate; a 1 is high for 75 % of it, a 0
    for 37.5 %, each within +-10 % of the bit period. Returns [(throttle, telemetry)], errors."""
    T = 1000.0 / rate_kbit
    W = Wave(w)
    highs = W.pulses(1)
    errors, frames, cur, last = [], [], [], None
    for t, l in highs:
        if last is not None and t - last > 3 * T:
            frames.append(cur)
            cur = []
        elif last is not None and abs((t - last) - T) > 0.1 * T:
            errors.append(("bit period", round(t - last, 3)))
        if abs(l - 0.75 * T) <= 0.1 * T:
            cur.append(1)
        elif abs(l - 0.375 * T) <= 0.1 * T:
            cur.append(0)
        else:
            errors.append(("high time", round(l, 3)))
            cur.append(0)
        last = t
    if cur:
        frames.append(cur)
    out = []
    for f in frames:
        if len(f) != 16:
            errors.append(("length", len(f)))
            continue
        v = int("".join(map(str, f)), 2)
        x = v >> 4
        if (x ^ (x >> 4) ^ (x >> 8)) & 15 != v & 15:
            errors.append(("crc", hex(v)))
        out.append((v >> 5, (v >> 4) & 1))
    return out, errors


# ---------------------------------------------------------------------------- DMX512
def dmx512(w):
    """DMX512-A packets: BREAK (low >= 92 us), MARK AFTER BREAK (>= 12 us), then slots of
    250 kbit/s 8N2 (start code first). Returns [[start code, slot1, slot2, ...]], errors."""
    W = Wave(w)
    errors, packets = [], []
    lows = W.pulses(0)
    breaks = [(t, l) for t, l in lows if l >= 60]
    for k, (t, l) in enumerate(breaks):
        if l < 92:
            errors.append(("break", round(l, 1)))
        mab_end = W.next_edge(t + l, 0)
        if mab_end is None:
            continue
        if mab_end - (t + l) < 12:
            errors.append(("mark after break", round(mab_end - (t + l), 2)))
        end = breaks[k + 1][0] if k + 1 < len(breaks) else None
        slots, e = uart(W, 250000, 8, 2, after=t + l, until=end)
        errors += e
        packets.append([v for _, v, _ in slots])
    return packets, errors


# ---------------------------------------------------------------------------- LIN
def lin_pid(i):
    p0 = (i ^ (i >> 1) ^ (i >> 2) ^ (i >> 4)) & 1
    p1 = ~((i >> 1) ^ (i >> 3) ^ (i >> 4) ^ (i >> 5)) & 1
    return i | (p0 << 6) | (p1 << 7)


def lin_checksum(pid, data):
    """LIN 2.x checksum: enhanced (over the protected ID and the data), except for the
    diagnostic frames 0x3C and 0x3D, which use the classic checksum over the data only."""
    s = 0 if (pid & 0x3F) in (0x3C, 0x3D) else pid
    for d in data:
        s += d
        if s > 255:
            s -= 255
    return (~s) & 255


def lin(w, baud):
    """LIN 2.x frames: break (>= 13 bits low), delimiter, sync 0x55, protected ID, data,
    checksum (enhanced; classic for the diagnostic IDs 0x3C and 0x3D). A frame ends at the next break (or the end of the recording); its last
    byte is the checksum. Returns [(id, data)], errors."""
    W = Wave(w)
    T = 1e6 / baud
    errors, frames = [], []
    breaks = [(t, l) for t, l in W.pulses(0) if l >= 10 * T]
    for k, (t, l) in enumerate(breaks):
        if l < 13 * T * 0.95:
            errors.append(("break", round(l / T, 2)))
        end = breaks[k + 1][0] if k + 1 < len(breaks) else None
        by, e = uart(W, baud, 8, 1, after=t + l, until=end)
        errors += e
        b = [v for _, v, _ in by]
        if len(b) < 3 or b[0] != 0x55:
            errors.append(("sync", b[:1]))
            continue
        pid = b[1]
        if lin_pid(pid & 63) != pid:
            errors.append(("pid parity", hex(pid)))
        data, cs = b[2:-1], b[-1]
        if lin_checksum(pid, data) != cs:
            errors.append(("checksum", hex(cs)))
        frames.append((pid & 63, data))
    return frames, errors


# ---------------------------------------------------------------------------- Modbus RTU
def crc16_modbus(data):
    crc = 0xFFFF
    for d in data:
        crc ^= d
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def modbus_rtu(w_tx, w_de, baud):
    """Modbus RTU frames on RS-485: 8N1 bytes (as the example sends them; 8E1 / 8N2 are the
    other standard framings), frames separated by >= 3.5 character times of silence, no gap
    over 1.5 characters inside a frame, CRC-16/MODBUS last (low byte first). The driver-enable
    line must be high from before each start bit until after the last stop bit.
    Returns [bytes of each frame without CRC], errors."""
    T = 1e6 / baud
    ch = 10 * T
    by, errors = uart(w_tx, baud)
    DE = Wave(w_de)
    frames, cur, last_end = [], [], None
    for s, v, ok in by:
        if DE.at(s - 0.25 * T) != 1 or DE.at(s + 9.75 * T) != 1:
            errors.append(("driver enable", round(s, 1)))
        if last_end is not None and s - last_end > 1.5 * ch - T:
            if s - last_end < 3.5 * ch - T:
                errors.append(("frame gap", round((s - last_end) / ch, 2)))
            frames.append(cur)
            cur = []
        cur.append(v)
        last_end = s + 10 * T
    if cur:
        frames.append(cur)
    out = []
    for f in frames:
        if len(f) < 4:
            errors.append(("short frame", f))
            continue
        if crc16_modbus(f[:-2]) != f[-2] | (f[-1] << 8):
            errors.append(("crc", f))
        out.append(f[:-2])
    return out, errors


# ---------------------------------------------------------------------------- PS/2
def ps2_host(w_clk, w_data):
    """What a PC's PS/2 port sees from a keyboard: the device drives the clock at 10-16.7 kHz;
    the host reads data on each falling clock edge: start 0, 8 data LSB first, odd parity,
    stop 1. Data must be stable for >= 5 us before the falling edge.
    Returns [scancodes], errors."""
    C, D = Wave(w_clk), Wave(w_data)
    falls = [t for t, _ in C.edges(0)]
    errors, codes, bits, last = [], [], [], None
    for t in falls:
        if last is not None and t - last > 150:            # idle between frames
            if bits:
                errors.append(("partial frame", len(bits)))
            bits = []
        elif last is not None and not within(t - last, 60, 100):
            errors.append(("clock period", round(t - last, 1)))
        last = t
        if D.at(t - 5) != D.at(t):
            errors.append(("data setup", round(t, 1)))
        bits.append(D.at(t))
        if len(bits) == 11:
            st, data, par, sp = bits[0], bits[1:9], bits[9], bits[10]
            v = sum(x << i for i, x in enumerate(data))
            if st != 0 or sp != 1:
                errors.append(("framing", v))
            if (sum(data) + par) % 2 != 1:
                errors.append(("parity", v))
            codes.append(v)
            bits = []
    return codes, errors


# ---------------------------------------------------------------------------- RC5
def rc5(w, carrier_khz=36.0):
    """Philips RC5 from an IR LED waveform. Bursts of carrier are found first (edges closer
    than 2 carrier periods belong to one burst; the carrier period is checked to +-5 %).
    Then Manchester at 889 us per half bit: a 1 is space then burst. 14 bits, MSB first.
    Returns [(toggle, address, command 0-127)], errors."""
    W = w if isinstance(w, Wave) else Wave(w)
    P = 1000.0 / carrier_khz
    rises = [t for t, v in W.edges(1)]
    errors, bursts = [], []
    for i, t in enumerate(rises):
        if bursts and t - bursts[-1][1] < 2 * P:
            per = t - bursts[-1][2]
            if abs(per - P) > 0.05 * P:
                errors.append(("carrier period", round(per, 2)))
            bursts[-1][1], bursts[-1][2] = t + P, t
        else:
            bursts.append([t, t + P, t])
    H = 64 * P / 2                                  # half bit = 32 carrier periods

    def lit(t):
        return any(s - P / 2 <= t <= e for s, e, _ in bursts)
    frames, i = [], 0
    while i < len(bursts):
        t0 = bursts[i][0] - H                       # first bit is a 1: its burst is the 2nd half
        bits = []
        for k in range(14):
            a, b2 = lit(t0 + (2 * k + 0.5) * H), lit(t0 + (2 * k + 1.5) * H)
            if a == b2:
                errors.append(("not Manchester", k))
                break
            bits.append(1 if b2 else 0)
        if len(bits) == 14:
            v = sum(x << (13 - j) for j, x in enumerate(bits))
            cmd = v & 0x3F | (0 if v >> 12 & 1 else 0x40)
            frames.append((v >> 11 & 1, v >> 6 & 0x1F, cmd))
        end = t0 + 28 * H
        while i < len(bursts) and bursts[i][0] < end:
            i += 1
    return frames, errors


# ---------------------------------------------------------------------------- SENT
SENT_CRC = [0, 13, 7, 10, 14, 3, 9, 4, 1, 12, 6, 11, 15, 2, 8, 5]


def sent_crc(nibbles):
    """SAE J2716 (2010) CRC-4 over the data nibbles: seed 5, table for x^4+x^3+x^2+1, then
    one extra zero nibble."""
    c = 5
    for n in nibbles:
        c = n ^ SENT_CRC[c]
    return SENT_CRC[c]


def sent(w, tick_us):
    """SENT frames from falling edges. The sync pulse (56 ticks, nominal tick +-25 %) sets the
    tick for its frame, as a SENT receiver does; each following period must be a whole number
    of ticks (within 0.1 tick), 12-27 ticks, with a low pulse of at least 4 ticks.
    Returns [(status, [6 data nibbles], crc_ok)], errors."""
    W = w if isinstance(w, Wave) else Wave(w)
    falls = [t for t, v in W.edges(0)]
    rises = [t for t, v in W.edges(1)]
    frames, errors, i = [], [], 0
    while i + 9 < len(falls):
        p = falls[i + 1] - falls[i]
        if not 0.75 * 56 * tick_us <= p <= 1.25 * 56 * tick_us:
            i += 1
            continue
        tick = p / 56
        nib = []
        for k in range(1, 9):
            p = (falls[i + k + 1] - falls[i + k]) / tick
            n = round(p)
            if abs(p - n) > 0.1 or not 12 <= n <= 27:
                errors.append(("period", round(p, 2)))
            nib.append(n - 12)
            low = min((r for r in rises if r > falls[i + k]), default=None)
            if low is None or (low - falls[i + k]) / tick < 4 - 0.1:
                errors.append(("low pulse", k))
        frames.append((nib[0], nib[1:7], sent_crc(nib[1:7]) == nib[7]))
        i += 9
    return frames, errors


# ---------------------------------------------------------------------------- Sony SIRC
def ir_bursts(w, carrier_khz):
    """Carrier bursts in an IR LED waveform: [(start_us, end_us)], carrier period errors."""
    W = w if isinstance(w, Wave) else Wave(w)
    P = 1000.0 / carrier_khz
    out, errors, last = [], [], None
    for t, v in W.edges(1):
        if out and t - last < 2 * P:
            if abs(t - last - P) > 0.05 * P:
                errors.append(("carrier period", round(t - last, 2)))
            out[-1][1] = t + P / 2
        else:
            out.append([t, t + P / 2])
        last = t
    return [tuple(x) for x in out], errors


def sirc(w):
    """Sony SIRC, 12-bit: 40 kHz bursts; start 2.4 ms, then 12 bits LSB first (7 command,
    5 address), each 0.6 ms space + 0.6 ms (0) or 1.2 ms (1) burst. Burst and space lengths
    are checked to +-15 %. Returns [(address, command)], errors."""
    bursts, errors = ir_bursts(w, 40.0)
    near = lambda x, want: abs(x - want) <= 0.15 * want
    frames, i = [], 0
    while i < len(bursts):
        s, e = bursts[i]
        if not near(e - s, 2400):
            i += 1
            continue
        v, ok = 0, True
        for k in range(12):
            if i + 1 + k >= len(bursts):
                ok = False
                break
            s2, e2 = bursts[i + 1 + k]
            if not near(s2 - bursts[i + k][1], 600):
                errors.append(("space", k))
                ok = False
                break
            d = e2 - s2
            if near(d, 1200):
                v |= 1 << k
            elif not near(d, 600):
                errors.append(("burst", k, round(d)))
                ok = False
                break
        if ok:
            frames.append((v >> 7, v & 0x7F))
            i += 13
        else:
            i += 1
    return frames, errors
