import random
import pytest
from loom.sim import load, Host
from loom.devices import SpiTarget, Recorder

CS, SCK, MOSI, MISO = 3, 14, 15, 8


@pytest.mark.parametrize("mode", [0, 1, 2, 3])
@pytest.mark.parametrize("brd", [8, 13, 24])
def test_spi_modes(mode, brd):
    rnd = random.Random(mode * 100 + brd)
    tgt = SpiTarget(CS, SCK, MOSI, MISO, mode=mode,
                    reply=lambda i, last: (last ^ 0xFF) if last is not None else 0x3C)
    m = load("spi.s", devices=[tgt])
    h = Host(m)
    h.send(0, brd, mode)
    txns = [[rnd.randrange(256) for _ in range(rnd.randrange(1, 6))] for _ in range(4)]
    for t in txns:
        h.send(0, len(t), *t)
    total = sum(map(len, txns))
    h.run_until_out(0, total, 200 * total * brd)
    h.run(100)
    assert tgt.errors == []
    assert tgt.transactions == txns
    want = []
    for t in txns:
        last = None
        for i, v in enumerate(t):
            want.append((last ^ 0xFF) if last is not None else 0x3C)
            last = v
    assert h.got[0] == want


def test_spi_clock_period():
    brd = 10
    rec = Recorder([SCK])
    tgt = SpiTarget(CS, SCK, MOSI, MISO, mode=0)
    m = load("spi.s", devices=[tgt, rec])
    h = Host(m)
    h.send(0, brd, 0, 2, 0x12, 0x34)
    h.run(1000)
    rises = [c for c, v in rec.edges() if v == 1]
    assert len(rises) == 16
    assert {rises[i + 1] - rises[i] for i in range(7)} == {brd}
