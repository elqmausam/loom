"""Protocols written in firmware after the RTL was frozen, each checked by a decoder that knows
only the protocol's own specification (loom/decoders.py), at 30 ns per cycle (33.3 MHz)."""
import random
from loom.sim import load, Host
from loom.devices import Recorder
from loom import decoders as D

NS = 30


def run(prog, words, pins, replies, cycles, dmem=None, devices=()):
    rec = Recorder(pins)
    m = load(prog, devices=[rec, *devices])
    for a, v in (dmem or {}).items():
        m.dmem[a] = v
    h = Host(m)
    h.send(0, *words)
    ok = h.run(cycles, until=lambda h: len(h.got[0]) >= replies)
    assert ok, "program did not finish"
    assert h.got[0][:replies] == [0x8000] * replies
    return [D.waveform(rec, i, NS) for i in range(len(pins))], h


# ------------------------------------------------------------------ NEC infrared
def test_nec_frames_and_repeat():
    w, _ = run("nec.s", [0, 0x04 | 0x08 << 8, 0, 0xA5 | 0x3C << 8, 1], [17], 3, 7_000_000)
    frames, errors = D.nec(w[0])
    assert errors == []
    assert frames == [("frame", 0x04, 0x08), ("frame", 0xA5, 0x3C), ("repeat",)]


# ------------------------------------------------------------------ Wiegand
def test_wiegand_one_card_per_frame():
    for fac, card in [(123, 45678), (255, 1), (0, 0xFFFF)]:
        w, _ = run("wiegand.s", [fac, card], [5, 6], 1, 26 * 70000 + 10000)
        got, errors = D.wiegand(w[0], w[1])
        assert errors == []
        assert got == [(fac, card)]


# ------------------------------------------------------------------ DShot600
def test_dshot600():
    rnd = random.Random(5)
    cmds = [(0, 0), (48, 0), (2047, 1), (1000, 1)] + [(rnd.randrange(2048), rnd.randrange(2)) for _ in range(6)]
    words = [7] + [t | e << 11 for t, e in cmds]
    w, _ = run("dshot.s", words, [16], len(cmds), 200000)
    got, errors = D.dshot(w[0], 600)
    assert errors == []
    assert got == cmds


# ------------------------------------------------------------------ DMX512
def test_dmx512_universe():
    rnd = random.Random(9)
    for n in (1, 5, 24):
        vals = [rnd.randrange(256) for _ in range(n)]
        dmem = {}
        for i, v in enumerate(vals):
            dmem[64 + i // 4] = dmem.get(64 + i // 4, 0) | v << (8 * (i % 4))
        w, _ = run("dmx512.s", [133, 64, n, 64, n], [15], 2, 30000 + 2 * n * 1500, dmem)
        packets, errors = D.dmx512(w[0])
        assert errors == []
        assert packets == [[0] + vals] * 2


def test_dmx512_decoder_rejects_short_break():
    """A 40 us break is not a DMX break: the decoder must not accept it."""
    w = [(0, 1), (10, 0), (50, 1), (70, 0), (74, 1)]
    packets, errors = D.dmx512(w)
    assert packets == []


# ------------------------------------------------------------------ LIN
def test_lin_frames():
    frames = [(0x10, [0x01, 0x02, 0x03, 0x04]), (0x3C, [0xFF] * 8), (0x22, []), (0x01, [0x80, 0x7F])]
    words = [1736] + [x for i, d in frames for x in [i, len(d), *d]]
    w, _ = run("lin.s", words, [14], len(frames), len(frames) * 140 * 1736 + 20000)
    got, errors = D.lin(w[0], 33.333333e6 / 1736)
    assert errors == []
    assert got == frames


def test_lin_reference_values():
    """The decoder's PID and checksum match the LIN 2.x specification's examples."""
    assert D.lin_pid(0x3C) == 0x3C and D.lin_pid(0x10) == 0x50 and D.lin_pid(0x22) == 0xE2
    assert D.lin_checksum(0x50, [0x01, 0x02]) == 0xAC
    # diagnostic frames (0x3C master request, 0x3D slave response) keep the classic checksum
    assert D.lin_checksum(D.lin_pid(0x3C), [0xA5] * 8) == (~(0xA5 * 8 % 255) & 0xFF)
    assert D.lin_checksum(D.lin_pid(0x3D), [0x01]) == 0xFE


# ------------------------------------------------------------------ Modbus RTU
def test_modbus_rtu_requests():
    reqs = [[0x01, 0x03, 0x00, 0x00, 0x00, 0x0A], [0x11, 0x06, 0x00, 0x01, 0x00, 0x03], [0xF7, 0x2B]]
    words = [3472] + [x for r in reqs for x in [len(r), *r]]
    w, _ = run("modbus.s", words, [13, 19], len(reqs), len(reqs) * 150 * 3472 + 20000)
    got, errors = D.modbus_rtu(w[0], w[1], 33.333333e6 / 3472)
    assert errors == []
    assert got == reqs


def test_modbus_crc_reference():
    """CRC-16/MODBUS check value, and a frame from the Modbus spec (read holding registers)."""
    assert D.crc16_modbus(b"123456789") == 0x4B37
    assert D.crc16_modbus([0x01, 0x03, 0x00, 0x00, 0x00, 0x0A]) == 0xCDC5


# ------------------------------------------------------------------ CAN 2.0A
from loom.devices import CanNode


def can_run(frames, ack=True, bpc=66):
    node = CanNode(1, bpc, ack=ack)
    rec = Recorder([1])
    m = load("can.s", devices=[node, rec])
    h = Host(m)
    h.send(0, bpc, *[x for i, d in frames for x in [i, len(d), *d]])
    h.run(len(frames) * 140 * bpc + 20000, until=lambda h: len(h.got[0]) >= len(frames))
    return node, h.got[0], rec


def test_can_frames_acknowledged():
    rnd = random.Random(11)
    frames = [(0x123, [0x11, 0x22, 0x33]), (0x7FF, []), (0x000, [0x00] * 8), (0x555, [0xFF] * 8)]
    frames += [(rnd.randrange(2048), [rnd.randrange(256) for _ in range(rnd.randrange(9))]) for _ in range(6)]
    node, replies, _ = can_run(frames)
    assert node.errors == []
    assert node.frames == frames
    assert replies == [0] * len(frames)                  # every frame acknowledged


def test_can_stuffing_happens():
    """0x000 with zero data has long runs of equal bits: stuff bits must appear on the wire,
    and the receiver checks every one of them."""
    node, replies, rec = can_run([(0x000, [0x00] * 8)])
    assert node.errors == [] and node.frames == [(0x000, [0] * 8)]
    w = D.Wave(D.waveform(rec, 0))
    lows = [l for _, l in w.pulses(0)]
    assert max(lows) <= 5 * 66 * 30 / 1000 + 0.1        # never more than 5 equal bits


def test_can_no_ack_reported():
    node, replies, _ = can_run([(0x321, [1, 2])], ack=False)
    assert node.frames == [(0x321, [1, 2])]
    assert replies == [1]


# ------------------------------------------------------------------ PS/2 keyboard
from loom.devices import Inhibit, Quadrature


def test_ps2_keyboard_types():
    codes = [0x1C, 0x32, 0x21, 0xF0, 0x1C, 0x5A, 0x00, 0xFF]   # 'A' make, B, C, 'A' break...
    w, _ = run("ps2kbd.s", [2667] + codes, [3, 4], len(codes), len(codes) * 40000 + 20000)
    got, errors = D.ps2_host(w[0], w[1])
    assert errors == []
    assert got == codes


def test_ps2_waits_while_host_inhibits():
    """The host holds the clock low for 1.5 ms: the keyboard must not start until it lets go."""
    w, h = run("ps2kbd.s", [2667, 0x1C], [3, 4], 1, 120000, devices=[Inhibit(3, 50000)])
    release = 50000 * NS / 1000
    falls = [t for t, _ in D.Wave(w[0]).edges(0)]
    assert falls[0] < 1                                   # the host's own pull-down
    assert min(falls[1:]) > release                      # the keyboard waited for the release
    after = lambda wv: [(release, D.Wave(wv).at(release))] + [(t, v) for t, v in wv if t > release]
    got, errors = D.ps2_host(after(w[0]), after(w[1]))
    assert errors == [] and got == [0x1C]


# ------------------------------------------------------------------ quadrature encoder


def quad_run(steps, period):
    q = Quadrature(9, 10, steps, period)
    m = load("quadrature.s", devices=[q])
    h = Host(m)
    h.run(q.end + 200)
    h.send(0, 0)
    h.run(200, until=lambda h: len(h.got[0]) >= 2)
    pos = h.got[0][0]
    return (pos - 65536 if pos & 0x8000 else pos), h.got[0][1]


def test_quadrature_counts_both_ways():
    rnd = random.Random(2)
    steps = [rnd.choice([1, 1, 1, -1]) for _ in range(400)] + [-1] * 700
    pos, err = quad_run(steps, 50)                       # an edge every 1.5 us
    assert err == 0
    assert pos == sum(steps)


def test_quadrature_reports_missed_steps():
    """Edges every 0.36 us are faster than the program polls: it must notice, not miscount silently."""
    pos, err = quad_run([1] * 200, 12)
    assert err > 0


# ------------------------------------------------------------------ the checkers have teeth
def pulses_wave(pulses, idle):
    """[(start_us, length_us)] of the non-idle level -> waveform."""
    w = [(0.0, idle)]
    for s, l in pulses:
        w += [(s, 1 - idle), (s + l, idle)]
    return w


def uart_wave(data, baud, start=10.0, idle=1):
    T, w, t = 1e6 / baud, [(0.0, 1)], start
    for byte in data:
        for k, bt in enumerate([0] + [(byte >> i) & 1 for i in range(8)] + [1]):
            w.append((t + k * T, bt))
        t += 10 * T
    out = [w[0]]
    for p in w[1:]:
        if p[1] != out[-1][1]:
            out.append(p)
    return out


def test_checkers_reject_bad_frames():
    # Wiegand with the even parity bit flipped
    bits = [1] + [0] * 24 + [1]
    w0 = pulses_wave([(100 + 2000 * i, 50) for i, x in enumerate(bits) if x == 0], 1)
    w1 = pulses_wave([(100 + 2000 * i, 50) for i, x in enumerate(bits) if x == 1], 1)
    assert ("even parity",) in D.wiegand(w0, w1)[1]
    # DShot frame with a wrong CRC nibble
    v = (1000 << 5) | 0b1111
    hi = lambda x: 1.25 if x else 0.625
    ds = pulses_wave([(5 + 1.667 * i, hi((v >> (15 - i)) & 1)) for i in range(16)], 0)
    assert any(e[0] == "crc" for e in D.dshot(ds)[1])
    # Modbus frame with a corrupted CRC, and DE released one character early
    frame = [0x01, 0x03, 0x00, 0x00, 0x00, 0x0A, 0xC5, 0xCE]
    tx = uart_wave(frame, 9600)
    de = [(0.0, 0), (5.0, 1), (10 + 70 * 104.17, 0)]
    errs = D.modbus_rtu(tx, de, 9600)[1]
    assert any(e[0] == "crc" for e in errs) and any(e[0] == "driver enable" for e in errs)
    # LIN frame with a bad checksum
    T = 1e6 / 19200
    lw = [(0.0, 1), (10.0, 0), (10 + 13 * T, 1)] + uart_wave([0x55, 0x50, 0x01, 0x02, 0x00], 19200, 10 + 14 * T)[1:]
    assert any(e[0] == "checksum" for e in D.lin(lw, 19200)[1])
