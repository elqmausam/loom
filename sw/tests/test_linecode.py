"""CRC unit and line codes against independent reference encoders."""
import random
import pytest
from loom.sim import load, Host
from loom.devices import Recorder, Wire, Device
from loom import isa
from loom.asm import PREDEF

CHECK = b"123456789"


def lcu_crc(poly, width, init, mode, data):
    m = load("crc.s")
    h = Host(m)
    h.send(0, poly & 0xFFFF, poly >> 16, width, init >> 16, init & 0xFFFF, mode, len(data), *data)
    h.run(8 * 4 * len(data) * 3 + 2000)
    lo, hi = h.got[0]
    return lo | hi << 16


def rev(v, n):
    return int(f"{v:0{n}b}"[::-1], 2)


MSB, CRC = isa.M_MSB, isa.M_CRC


def test_crc16_xmodem():
    assert lcu_crc(0x1021, 16, 0, MSB | CRC, CHECK) == 0x31C3


def test_crc16_ccitt_false():
    assert lcu_crc(0x1021, 16, 0xFFFF, MSB | CRC, CHECK) == 0x29B1


def test_crc8():
    assert lcu_crc(0x07, 8, 0, MSB | CRC, CHECK) == 0xF4


def test_crc32_ethernet_order():
    """Ethernet sends LSB first; the LCU's shift register then holds the bit-reverse
    of the usual reflected CRC state."""
    r = lcu_crc(0x04C11DB7, 32, 0xFFFFFFFF, CRC, CHECK)
    assert (~rev(r, 32)) & 0xFFFFFFFF == 0xCBF43926


def usb_crc5_ref(bits):
    crc = 0x1F
    for bt in bits:
        if (crc ^ bt) & 1:
            crc = (crc >> 1) ^ 0x14
        else:
            crc >>= 1
    return ~crc & 0x1F


@pytest.mark.parametrize("token", [0x000, 0x7FF, 0x123, 0x5A5])
def test_usb_crc5(token):
    # 11 bits LSB first; send as two TX words of 8 and 3 bits via raw program
    src = """
    cfgi  POLY_LO, 0x05
    cfgi  AUX, 5
    cfgi  INIT_LO, 0x1F
    cfgi  MODE, CRC
    cfgi  BRD, 4
    pull  r1, HOST
    tx    r1, 11
w:  gets  r2, STATUS
    bbs   r2, 3, w
    gets  r2, CRC_LO
    push  HOST, r2
    halt
"""
    m = load(src)
    h = Host(m)
    h.send(0, token)
    h.run(400)
    r = h.got[0][0]
    bits = [(token >> i) & 1 for i in range(11)]
    assert (~rev(r, 5)) & 0x1F == usb_crc5_ref(bits)


# ------------------------------------------------------------------ USB-style NRZI + stuffing
def usb_encode(data):
    """Reference: LSB-first bits, stuff a 0 after six 1s, NRZI (0 = transition)."""
    out, run, lvl = [], 0, 1
    for byte in data:
        for i in range(8):
            bt = byte >> i & 1
            for b2, stuffed in [(bt, False)]:
                lvl = lvl if b2 else lvl ^ 1
                out.append(lvl)
                run = run + 1 if b2 else 0
            if run == 6:
                lvl ^= 1
                out.append(lvl)
                run = 0
    return out


USB_DATA = [0x80, 0xFF, 0xFF, 0x7E, 0x3F, 0x00, 0xFC, 0xFF, 0x01, 0xAA]


def test_usb_tx_matches_reference():
    cpb = 8
    rec = Recorder([16])
    m = load("usb_phy.s", devices=[rec])
    h = Host(m)
    h.send(0, cpb, *USB_DATA)
    h.run(cpb * 120)
    want = usb_encode(USB_DATA)
    # the first SYNC bit is a 1 -> 0 transition (the earlier 0 -> 1 is the pin going idle)
    t0 = [c for c, v in rec.edges() if v == 0][0]
    seq = rec.changes
    def level(c):
        v = seq[0][1][0]
        for cc, vv in seq:
            if cc > c:
                break
            v = vv[0]
        return v
    got = [level(t0 + i * cpb + cpb // 2) for i in range(len(want))]
    assert got == want


@pytest.mark.parametrize("err", [-0.02, 0.0, 0.02])
def test_usb_rx_loopback_with_clock_error(err):
    """The receiver runs at the nominal rate while the transmitter is 2% off; edge
    re-alignment keeps it locked across the whole stream."""
    cpb = 40
    tx_cpb = int(round(cpb * (1 + err)))
    data = USB_DATA + [random.Random(5).randrange(256) for _ in range(20)]
    m = load("usb_phy.s", devices=[Wire(16, 9)])
    h = Host(m)
    h.send(1, cpb)
    h.run(100)
    h.send(0, tx_cpb, *data)
    h.run_until_out(1, len(data), tx_cpb * 12 * len(data))
    assert h.got[1] == data
    assert not m.th[1].lcu.stuff_err


def test_usb_rx_needs_resync():
    """Same stream without RESYNC fails at 2% error: the feature is load-bearing."""
    cpb, tx_cpb = 40, 41
    data = [0x80] + [0xA5, 0x3C] * 12
    src = open(__import__("loom.sim", fromlist=["x"]).EXAMPLES + "/usb_phy.s").read()
    src = src.replace("RXCONT | SEAMLESS | RESYNC", "RXCONT | SEAMLESS").replace('.include "pins.inc"', "")
    src = "\n".join(f".equ {k} {v}" for k, v in [("OUT4", 16), ("IN4", 9)]) + "\n" + src
    m = load(src, devices=[Wire(16, 9)])
    h = Host(m)
    h.send(1, cpb)
    h.run(100)
    h.send(0, tx_cpb, *data)
    h.run(tx_cpb * 12 * len(data))
    assert h.got[1] != data


# ------------------------------------------------------------------ Manchester and CAN stuffing
LOOP = """
.entry 0 tx
.entry 1 rx
tx: pull r1, HOST
    cfg BRD, r1
    cfg PINS, pins(16)
    cfgi MODE, {mode}
    pset 16, {idle}
t:  pull r2, HOST
    tx r2, 8
    jmp t
rx: pull r1, HOST
    cfg BRD, r1
    cfg PINS, pins(0, 9, 0, 1)
    cfgi MODE, {mode}
    cfgi AUX, RXCONT | SEAMLESS {aux}
r:  rx r2, 8
    push HOST, r2
    jmp r
"""


@pytest.mark.parametrize("name,mode,idle,first,aux", [
    ("manchester", "MANCH", 1, None, ""),
    ("can_stuffing", "MSB | STUFF_EQUAL | (5 << KSHIFT)", 1, 0x00, "| RESYNC"),
])
def test_line_code_loopback(name, mode, idle, first, aux):
    cpb = 24
    rnd = random.Random(7)
    data = [0x00, 0xFF, 0x00, 0x0F, 0xF0] + [rnd.randrange(256) for _ in range(16)]
    if name == "manchester":
        data = [0x55] + data          # preamble: bit 0 is a 1 = low then high, so it starts with a fall
    m = load(LOOP.format(mode=mode, idle=idle, aux=aux), devices=[Wire(16, 9)])
    h = Host(m)
    h.send(1, cpb)
    h.run(100)
    h.send(0, cpb, *data)
    h.run_until_out(1, len(data), cpb * 14 * len(data))
    assert h.got[1] == data


# ------------------------------------------------------------------ short bits and differential pairs
FAST = """
    cfgi  BRD, {brd}
    cfgi  PINS, pins(16, 0, 17)
    cfgi  MODE, {mode}
    pset  16, 0
    pset  17, 0
    pull  r1, HOST
    tx    r1, 8
w:  gets  r2, STATUS
    bbs   r2, 3, w
    halt
"""


def fast_run(brd, mode, word):
    rec = Recorder([16, 17])
    m = load(FAST.format(brd=brd, mode=mode), devices=[rec])
    h = Host(m)
    h.send(0, word)
    h.run(400)
    return rec


def level_at(rec, c, i=0):
    v = rec.changes[0][1][i]
    for cc, vv in rec.changes:
        if cc > c:
            break
        v = vv[i]
    return v


@pytest.mark.parametrize("brd", [1, 2, 3])
def test_short_bits_nrz(brd):
    """BRD goes down to 2 (smaller values are raised to 2): 1 bit = BRD cycles exactly."""
    want_brd = max(brd, 2)
    word = 0b10110010
    rec = fast_run(brd, 0, word)
    t0 = rec.edges()[0][0]                       # bit 1 (LSB first: bit 0 is 0, bit 1 is 1)
    t0 -= want_brd
    got = [level_at(rec, t0 + k * want_brd + want_brd // 2) for k in range(8)]
    assert got == [word >> k & 1 for k in range(8)]
    # every edge sits on a multiple of BRD from the start
    assert all((c - t0) % want_brd == 0 for c, _ in rec.edges())


def test_manchester_half_bit_of_one_cycle():
    """10BASE-T at a 20 MHz clock: BRD 2 is a 50 ns half bit, and Manchester changes level
    in the middle of every bit (1 = low then high)."""
    word = 0x5A
    rec = fast_run(2, "MANCH", word)
    t0 = rec.edges()[0][0]          # bit 0 of 0x5A is 0 (high, then low): the pin rises at the start
    assert level_at(rec, t0) == 1
    halves = [level_at(rec, t0 + i) for i in range(16)]
    want = []
    for k in range(8):
        b = word >> k & 1
        want += [b ^ 1, b]
    assert halves == want


@pytest.mark.parametrize("mode", ["DIFF", "DIFF | MANCH", "DIFF | INV", "DIFF | NRZI | STUFF_ONES | (6 << KSHIFT)"])
def test_differential_pair(mode):
    """DIFF in an unclocked mode drives the clock pin with the complement of the data pin for
    exactly as long as the data pin is driven, then lets both go back to the pin registers."""
    rec = fast_run(3, mode, 0xC3)
    driven = [(c, v) for c, v in rec.changes if c > rec.changes[0][0]]
    assert driven, "nothing was sent"
    first, last = driven[0][0], rec.changes[-1][0]
    for c in range(first, last):
        a, b = level_at(rec, c, 0), level_at(rec, c, 1)
        assert a != b, f"cycle {c}: pins {a}{b} are not complementary"
    assert rec.changes[-1][1] == (0, 0)          # released: both back to the registers (0, 0)


def test_no_diff_in_clocked_mode():
    """In a clocked mode the same bit is CPOL and the clock pin carries the clock."""
    rec = fast_run(4, "CLK | CPOL", 0xFF)
    clk = [v for c, v in rec.edges(1)]
    assert len(clk) >= 14                       # 8 clock pulses, not a copy of the data
