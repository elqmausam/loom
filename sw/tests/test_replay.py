"""Record and replay (examples/replay.s): an unknown signal is recorded on IN3 and played back on
UIO2. The replay must reproduce every interval between edges exactly, to the clock cycle."""
import random
from loom.sim import load, Host
from loom.devices import Device, Recorder, UartDriver, UartMonitor, b

IN, OUT = 8, 2


class PulseDriver(Device):
    """Drives a pin through a list of (cycle, level) changes: any waveform at all."""

    def __init__(self, pin, wave, idle=1):
        self.pin, self.wave, self.v, self.c = pin, list(wave), idle, 0

    def observe(self, c, lv):
        self.c = c
        while self.wave and self.wave[0][0] <= c + 1:
            self.v = self.wave.pop(0)[1]

    def drive(self):
        return {self.pin: self.v}


def intervals(rec):
    e = [c for c, _ in rec.edges()]
    return [y - x for x, y in zip(e, e[1:])]


def record_and_replay(driver, end, copies=1, gap=100, extra=()):
    rin, rout = Recorder([IN]), Recorder([OUT])
    m = load("replay.s", devices=[driver, rin, rout, *extra])
    h = Host(m)
    h.send(0, 0x100)
    h.run(end + 500)
    h.send(0, 0x200)
    h.run(2000, until=lambda h: h.got[0])
    n = h.got[0][0]
    h.send(0, 0x300, copies, gap)
    h.run(copies * (end + 4 * gap) + 20000, until=lambda h: len(h.got[0]) > 1)
    assert h.got[0][1] == 0x8000
    return n, rin, rout, m


def test_unknown_waveform_replayed_exactly():
    """Random pulse widths from 1 cycle to 150,000 cycles (longer than one entry can hold, so
    the recording has overflow entries). Every interval comes back identical."""
    rnd = random.Random(3)
    c, lvl, wave = 300, 1, []
    for _ in range(60):
        c += rnd.choice([1, 2, 3, rnd.randrange(4, 400), rnd.randrange(400, 150000)])
        lvl ^= 1
        wave.append((c, lvl))
    if lvl == 0:
        c += 50
        wave.append((c, 1))
    n, rin, rout, m = record_and_replay(PulseDriver(IN, wave), c)
    assert n > 61                            # overflow entries were written
    assert intervals(rout) == intervals(rin)
    assert len(intervals(rin)) == len(wave) - 1


def test_uart_cloned_three_times():
    """A UART frame LOOM was never told about, replayed three times: a UART receiver decodes
    the same bytes from every copy, and the line idles high between copies."""
    cpb = 29
    data = [0x4C, 0x4F, 0x4F, 0x4D]
    drv = UartDriver(IN, cpb, data, start=200, gap=3)
    mon = UartMonitor(OUT, cpb)
    n, rin, rout, m = record_and_replay(drv, drv.end, copies=3, gap=50, extra=[mon])
    assert mon.data == data * 3
    assert all(f[2] for f in mon.frames)            # every stop bit good
