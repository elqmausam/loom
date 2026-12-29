"""Lighting, automotive, IR, sensors and servos in firmware: DALI, SENT, RC5, DHT22, HC-SR04
and four servos at once. Each is checked against a model or decoder from its own
specification or datasheet, at 30 ns per cycle (33.3 MHz)."""
import random
import pytest
from loom.sim import load, Host
from loom.devices import DaliGear, Dht22, HcSr04, Recorder, Device, dali_decode


class StuckLow(Device):
    def __init__(self, pin):
        self.pin = pin

    def drive(self):
        return {self.pin: 0}
from loom import decoders as D

NS = 30


def run(prog, devices, words, replies, cycles, thread=0):
    m = load(prog, devices=devices)
    h = Host(m)
    h.send(thread, *words)
    assert h.run(cycles, until=lambda h: len(h.got[thread]) >= replies), "did not finish"
    return h.got[thread], m, h


# ------------------------------------------------------------------ DALI
TE = 13889                                       # half bit, cycles (416.7 us)


def fwd(addr, cmd, data):
    return (addr << 1 | cmd) << 8 | data


def test_dali_level_queries_and_broadcast():
    g = DaliGear(2, TE, addr=5, level=10)
    frames = [fwd(5, 0, 200),            # direct arc power: level 200, no answer
              fwd(5, 1, 0xA0),           # QUERY ACTUAL LEVEL -> 200
              fwd(5, 1, 0x91),           # QUERY CONTROL GEAR PRESENT -> 0xFF
              fwd(6, 1, 0x91),           # another address: nobody answers
              0xFE00 | 77,               # broadcast arc power 77
              0xFF00 | 0xA0]             # broadcast query -> 77
    got, _, _ = run("dali.s", [g], [27778, 3472] + frames, 6, 9_000_000)
    assert got == [0x200, 0x1C8, 0x1FF, 0x200, 0x200, 0x100 | 77]
    assert g.frames == frames and g.errors == []


def test_dali_decoder_rejects_off_grid_edges():
    t0 = 1000
    good = [(t0, 0), (t0 + TE, 1), (t0 + 2 * TE, 0), (t0 + 3 * TE, 1)]       # bits 1, 1
    assert dali_decode(good, t0, TE) == ([1, 1], [])
    bad = [(t0, 0), (t0 + int(1.3 * TE), 1), (t0 + 2 * TE, 0), (t0 + 3 * TE, 1)]
    bits, errs = dali_decode(bad, t0, TE)
    assert errs                                          # 30 % late: off the grid


# ------------------------------------------------------------------ SENT
@pytest.mark.parametrize("tick", [25, 50])               # 3 us and 6 us ticks
def test_sent_frames_and_crc(tick):
    rec = Recorder([19])
    m = load("sent.s", devices=[rec])
    h = Host(m)
    vals = [(0x123, 0xABC), (0xFFF, 0x000), (0x800, 0x7FF)]
    h.send(0, tick, *vals[0])
    for v in vals[1:]:
        h.run(300000 * tick // 25)
        h.send(0, *v)
    h.run(300000 * tick // 25)
    frames, errors = D.sent(D.waveform(rec, 0, NS), tick * 4 * NS / 1000)
    assert errors == []
    assert all(ok for _, _, ok in frames)
    seen = []
    for st, nib, _ in frames:
        v = (nib[0] << 8 | nib[1] << 4 | nib[2], nib[3] << 8 | nib[4] << 4 | nib[5])
        if not seen or seen[-1] != v:
            seen.append(v)
    assert seen == vals


def test_sent_crc_and_decoder_catch_errors():
    assert D.sent_crc([1, 2, 3, 10, 11, 12]) != D.sent_crc([1, 2, 3, 10, 11, 13])
    T = 3.0                                                # build one frame by hand, 1 bad period
    t, w = 10.0, [(0.0, 1)]
    for ticks in [56, 12, 13, 14.5, 15, 12, 12, 12, 12 + 5, 20, 56]:
        w += [(t, 0), (t + 5 * T, 1)]
        t += ticks * T
    frames, errors = D.sent(w, T)
    assert ("period", 14.5) in errors


# ------------------------------------------------------------------ RC5
def test_rc5_frames_toggle_and_extended_commands():
    rec = Recorder([17])
    codes = [(0, 5, 12), (1, 31, 127), (0, 0, 64), (1, 17, 0)]
    words = [t << 15 | a << 8 | c for t, a, c in codes]
    run("rc5.s", [rec], words, 4, 16_000_000)
    frames, errors = D.rc5(D.waveform(rec, 0, NS))
    assert errors == [] and frames == codes


def test_rc5_decoder_rejects_a_broken_frame():
    P = 1000 / 36
    w, t = [(0.0, 0)], 100.0
    for k in range(32 * 3):                                # burst, burst, burst: not Manchester
        w += [(t + k * P, 1), (t + k * P + P / 2, 0)]
    frames, errors = D.rc5(w)
    assert frames == [] and errors


# ------------------------------------------------------------------ DHT22
@pytest.mark.parametrize("kw,expect", [
    (dict(humidity=652, temp=-101), [652, 0x8000 | 101, 0]),
    (dict(humidity=1000, temp=255), [1000, 255, 0]),
    (dict(humidity=1000, temp=255, bad_checksum=True), [1000, 255, 1]),
    (dict(humidity=1, temp=1, stop_after=20), [0, 0, 3]),
])
def test_dht22_readings_and_errors(kw, expect):
    s = Dht22(5, **kw)
    got, _, _ = run("dht22.s", [s], [1], 3, 400000)
    assert got == expect and s.answers == 1


def test_dht22_missing_sensor():
    got, _, _ = run("dht22.s", [], [1], 3, 400000)
    assert got == [0, 0, 2]


# ------------------------------------------------------------------ HC-SR04
@pytest.mark.parametrize("mm", [20, 345, 1000, 4000])
def test_sr04_distance_in_mm(mm):
    s = HcSr04(14, 11, mm)
    got, _, _ = run("sr04.s", [s], [48, 1], 1, 2_000_000)
    assert abs(got[0] - mm) <= 2 + mm * 0.01              # 48 slots/mm vs the datasheet's 48.3
    assert s.triggers == 1 and s.ignored == 0


def test_sr04_nothing_in_range():
    got, _, _ = run("sr04.s", [HcSr04(14, 11, None)], [48, 1], 1, 3_000_000)
    assert got == [0xFFFE]
    got, _, _ = run("sr04.s", [StuckLow(11)], [48, 1], 1, 2_000_000)
    assert got == [0xFFFF]                                # no echo at all


# ------------------------------------------------------------------ servos
def test_four_servos_exact_and_independent():
    rec = Recorder([13, 14, 15, 16])
    m = load("servo.s", devices=[rec])
    h = Host(m)
    widths = [1000, 1500, 2000, 1234]
    for t, us in enumerate(widths):
        h.send(t, us)
    h.run(1_500_000)
    h.send(2, 600)                                        # change one servo mid-run
    h.run(1_500_000)
    for i, us in enumerate(widths):
        e = rec.edges(i)
        highs = [(e[k + 1][0] - e[k][0]) * NS / 1000 for k in range(0, len(e) - 1, 2)]
        periods = [(e[k + 2][0] - e[k][0]) * NS / 1000 for k in range(0, len(e) - 2, 2)]
        if i == 2:                                        # 2000 us, then 600 us
            assert abs(highs[0] - 2000) < 0.07 and abs(highs[-1] - 600) < 0.07
        else:
            assert all(abs(x - us) < 0.07 for x in highs)
            assert all(abs(p - 20000) < 2 for p in periods)


# ------------------------------------------------------------------ Sony SIRC
def test_sirc_frames():
    rec = Recorder([17])
    codes = [(1, 21), (0x1F, 0x7F), (0, 0), (0x0A, 0x55)]
    run("sirc.s", [rec], [a << 8 | c for a, c in codes], 4, 7_000_000)
    frames, errors = D.sirc(D.waveform(rec, 0, NS))
    assert errors == [] and frames == codes


def test_sirc_decoder_rejects_wrong_lengths():
    P = 25.0
    w, t = [(0.0, 0)], 50.0

    def burst(us):
        nonlocal t
        for k in range(int(us / P)):
            w.extend([(t + k * P, 1), (t + k * P + P / 2, 0)])
        t += us
    burst(2400)
    for _ in range(12):
        t += 600
        burst(900)                                   # neither 0.6 nor 1.2 ms
    frames, errors = D.sirc(w)
    assert frames == [] and errors


# ------------------------------------------------------------------ SDI-12
from loom.devices import Sdi12Sensor


def sdi12(sensor, command):
    m = load("sdi12.s", devices=[sensor] if sensor else [])
    m.pullup &= ~(1 << 1)                            # the bus rests at marking (low)
    h = Host(m)
    h.send(0, 27778, *[ord(x) for x in command])
    assert h.run(9_000_000, until=lambda h: h.got[0] and h.got[0][-1] >= 0x8000)
    return h.got[0]


@pytest.mark.parametrize("cmd,answer", [("0!", "0"), ("0I!", "014LOOMDEMOTEMP01100"),
                                        ("0M!", "00001"), ("0D0!", "0+22.5"), ("?!", "0")])
def test_sdi12_commands(cmd, answer):
    s = Sdi12Sensor(1, "0")
    got = sdi12(s, cmd)
    assert got[-1] == 0x8000
    assert "".join(chr(x) for x in got[:-1]) == answer + "\r\n"
    assert s.cmds == [cmd] and s.errors == []


def test_sdi12_other_address_and_no_sensor():
    s = Sdi12Sensor(1, "3")
    assert sdi12(s, "0M!") == [0x8002]               # sensor 3 stays quiet
    assert s.cmds == ["0M!"] and s.errors == []
    assert sdi12(None, "0!") == [0x8002]
