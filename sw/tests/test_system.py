"""Several threads at once, and capture/replay."""
import pytest
from loom.sim import load, Host
from loom.devices import UartDriver, UartMonitor, SpiTarget, I2CTarget, Recorder

HB = 17


def bridge(start_mask=None, data=b"LOOM!"):
    cpb = 40
    drv = UartDriver(8, cpb, list(data), start=500, gap=2)
    spi = SpiTarget(3, 14, 15, 9, mode=0)
    i2c = I2CTarget(0, 1, 0x50, stretch=15)
    hb = Recorder([HB])
    m = load("bridge.s", devices=[drv, spi, i2c, hb], start_mask=start_mask)
    h = Host(m)
    h.send(0, cpb)
    h.send(1, 12)
    h.send(3, 48)
    h.run(drv.end + 40000)
    return m, spi, i2c, hb


def test_four_protocols_at_once():
    data = b"LOOM!"
    m, spi, i2c, hb = bridge()
    assert [t[0] for t in spi.transactions] == list(data)
    assert spi.errors == [] and i2c.errors == []
    assert bytes(i2c.regs[:len(data)]) == data
    e = hb.edges()
    assert len(e) > 100
    assert {e[i + 1][0] - e[i][0] for i in range(len(e) - 1)} == {100}


def test_timing_independent_of_other_threads():
    """The heartbeat thread's edges land on exactly the same cycles whether or not the
    other three threads are busy with UART, SPI and I2C traffic."""
    _, _, _, alone = bridge(start_mask=1 << 2)
    _, _, _, busy = bridge(start_mask=0xF)
    assert alone.edges() == busy.edges()


CAPTURE = """
.entry 0 go
go: li    r1, 1 << 8              ; capture pin 8 (IN3) only
    cap   r1, 0
    pull  r2, HOST                ; host: stop now
    capstop
    gets  r3, CAPPTR              ; number of entries
    li    r4, 0
    mov   r5, r3
edit:                             ; move the captured pin-8 bit to pin 2 (UIO2)
    ldm   r6, r4, 0, 1
    shr   r6, r6, 6
    and   r6, r6, 1 << 2
    stm   r6, r4, 0, 1
    add   r4, r4, 1
    djnz  r5, edit
    pset  2, 1
    poe   2, 1
    li    r4, 0
    play  r3, r4, 1 << 2
    push  HOST, r3
    halt
"""


def test_capture_edit_replay():
    cpb = 37
    data = [0x48, 0x69, 0x00, 0xFF]
    drv = UartDriver(8, cpb, data, start=100, gap=1)
    rin = Recorder([8])
    rout = Recorder([2])
    mon = UartMonitor(2, cpb)
    m = load(CAPTURE, devices=[drv, rin, rout, mon])
    h = Host(m)
    h.run(drv.end + 200)
    h.send(0, 1)                    # stop capture
    h.run(drv.end + 20 * cpb)
    assert mon.data == data
    ein = [c for c, _ in rin.edges()]
    eout = [c for c, _ in rout.edges()]
    assert [b - a for a, b in zip(ein, ein[1:])] == [b - a for a, b in zip(eout, eout[1:])]


def test_replay_timing_rule():
    """PLAY in cycle e applies entry 0 in e+1 (on the pin from e+2); entry k follows
    max(dt_k, 1) cycles after entry k-1."""
    src = """
    li    r1, 0
    li    r2, 1 << 2
    stm   r2, r1, 0, 1        ; entry 0: pin 2 high (dt ignored)
    li    r2, 0
    stm   r2, r1, 1, 1        ; entry 1: pin 2 low, dt = 0 -> counts as 1
    stm   r2, r1, 1, 0
    li    r2, 1 << 2
    stm   r2, r1, 2, 1        ; entry 2: pin 2 high, dt = 5
    li    r2, 5
    stm   r2, r1, 2, 0
    poe   2, 1
    li    r3, 3
    gets  r7, CYC_LO
    play  r3, r1, 1 << 2
    halt
"""
    rec = Recorder([2])
    m = load(src, devices=[rec])
    m.run(200)
    e = m.th[0].r[7] + 4                       # PLAY runs one slot after GETS
    edges = [c for c, _ in rec.edges()][1:]   # the first edge is POE pulling the pin low
    assert edges == [e + 2, e + 3, e + 8]
