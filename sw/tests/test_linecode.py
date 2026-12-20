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
