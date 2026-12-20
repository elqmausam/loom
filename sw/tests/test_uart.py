import random
import pytest
from loom.sim import load, Host
from loom.devices import UartMonitor, UartDriver, Wire, Recorder

TX, RX = 2, 8


@pytest.mark.parametrize("cpb", [12, 16, 40, 104])
def test_loopback_all_bytes(cpb):
    data = list(range(256)) if cpb <= 16 else random.Random(cpb).sample(range(256), 40)
    mon = UartMonitor(TX, cpb)
    m = load("uart.s", devices=[mon, Wire(TX, RX)])
    h = Host(m)
    h.send(1, cpb)
    h.run(200)                       # receiver armed before the line is driven
    h.send(0, cpb, *data)
    h.run_until_out(1, len(data), cpb * 10 * (len(data) + 4))
    assert mon.data == data and all(f[2] for f in mon.frames)
    assert h.got[1] == data


def test_tx_bit_timing_exact():
    """Back-to-back frames: every edge on a multiple of the bit time, no gap between frames."""
    cpb = 23
    rec = Recorder([TX])
    m = load("uart.s", devices=[rec])
    h = Host(m)
    h.send(0, cpb, 0x55, 0x55, 0x55, 0x00)
    h.run(cpb * 50)
    e = rec.edges()
    t0 = e[0][0]                     # first start bit
    assert all((c - t0) % cpb == 0 for c, _ in e)
    assert e[-1][0] - t0 == 4 * 10 * cpb - cpb   # last edge: stop bit of the final 0x00 frame


@pytest.mark.parametrize("err", [-0.03, 0.0, 0.03])
def test_rx_tolerates_baud_error(err):
    cpb = 50
    data = [0x00, 0xFF, 0xA5, 0x5A, 0x81, 0x7E]
    drv = UartDriver(RX, cpb * (1 + err), data, start=300, gap=0)
    m = load("uart.s", devices=[drv])
    h = Host(m)
    h.send(1, cpb)
    h.run_until_out(1, len(data), drv.end + 2000)
    assert h.got[1] == data


def test_rx_reports_framing_error():
    cpb = 32

    class BadStop(UartDriver):
        pass
    drv = UartDriver(RX, cpb, [0x41], start=200)
    drv.wave = [(c, 0 if (i == 9) else v) for i, (c, v) in enumerate(drv.wave)]   # stop bit low
    drv.wave.append((drv.wave[-1][0] + cpb, 1))
    m = load("uart.s", devices=[drv])
    h = Host(m)
    h.send(1, cpb)
    h.run(3000)
    assert h.got[1][0] == 0x141
