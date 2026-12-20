import pytest
from loom.sim import load, Host
from loom.devices import I2CTarget, Recorder

SCL, SDA = 0, 1
ADDR = 0x50


def hdr(addr, rw, n, rs=False):
    return (addr << 1 | rw) | (n << 8) | (0x8000 if rs else 0)


@pytest.mark.parametrize("stretch", [0, 37, 200])
@pytest.mark.parametrize("period", [40, 64])
def test_write_then_read(stretch, period):
    tgt = I2CTarget(SCL, SDA, ADDR, stretch=stretch)
    m = load("i2c.s", devices=[tgt])
    h = Host(m)
    h.send(0, period)
    h.send(0, hdr(ADDR, 0, 4), 0x10, 0xDE, 0xAD, 0x42)           # ptr=0x10, 3 bytes
    h.send(0, hdr(ADDR, 0, 1, rs=True), 0x10)                    # set pointer, repeated start
    h.send(0, hdr(ADDR, 1, 3))                                   # read 3
    h.run_until_out(0, 3 + 3, 400 * period)
    assert tgt.errors == []
    assert tgt.regs[0x10:0x13] == [0xDE, 0xAD, 0x42]
    assert h.got[0] == [0x8000, 0x8000, 0xDE, 0xAD, 0x42, 0x8000]
    assert tgt.log == [("S",), ("A", ADDR, 0), ("W", 0x10), ("W", 0xDE), ("W", 0xAD), ("W", 0x42), ("P",),
                       ("S",), ("A", ADDR, 0), ("W", 0x10),
                       ("S",), ("A", ADDR, 1), ("R", 0xDE), ("R", 0xAD), ("R", 0x42), ("N",), ("P",)]


def test_address_nack():
    tgt = I2CTarget(SCL, SDA, ADDR)
    m = load("i2c.s", devices=[tgt])
    h = Host(m)
    h.send(0, 40, hdr(0x33, 0, 1), 0x99)
    h.run_until_out(0, 1, 20000)
    assert h.got[0] == [0x8001]
    assert tgt.log == [("S",), ("P",)]


def test_sda_only_changes_while_scl_low():
    """Apart from START and STOP, SDA must never change while SCL is high."""
    tgt = I2CTarget(SCL, SDA, ADDR, stretch=20)
    rec = Recorder([SCL, SDA])
    m = load("i2c.s", devices=[tgt, rec])
    h = Host(m)
    h.send(0, 48, hdr(ADDR, 0, 2), 0x00, 0x77, hdr(ADDR, 1, 2))
    h.run_until_out(0, 4, 60000)
    starts = stops = 0
    prev = rec.changes[0][1]
    for c, (scl, sda) in rec.changes[1:]:
        if scl == 1 and prev[0] == 1 and sda != prev[1]:
            starts += sda == 0
            stops += sda == 1
        prev = (scl, sda)
    assert (starts, stops) == (2, 2)
