"""More protocols in firmware: debug ports (SWD, JTAG), LOOM as a target (I2C, SPI), and SBUS
and MIDI. Each runs against a device model written from the protocol's specification; the
models check the bus as well as answering on it."""
import random
import pytest
from loom.sim import load, Host
from loom.devices import (SwdTarget, JtagChain, JtagTap, Device, I2CController, SpiController,
                          SerialSender, sbus_frame, midi_parse, MIDI_LEN, Recorder)
from loom import decoders as D


def host(prog, devices, *words, thread=0):
    m = load(prog, devices=devices)
    h = Host(m)
    if words:
        h.send(thread, *words)
    return m, h


# ------------------------------------------------------------------ SWD
SWDCLK, SWDIO = 13, 0
DP, AP, RD = 0, 1, 2
CTRL, SELECT, RDBUFF = 4, 8, 0xC


def req(apndp, rnw, a):
    return apndp | rnw | (a >> 2) << 2


def swd_session(tgt, cmds, replies, cycles=200000):
    m, h = host("swd.s", [tgt], 8, *cmds)
    assert h.run(cycles, until=lambda h: len(h.got[0]) >= replies)
    return h.got[0]


def test_swd_connect_read_idr_and_power_up():
    t = SwdTarget(SWDCLK, SWDIO)
    got = swd_session(t, [0x100, req(DP, RD, 0),                 # line reset, DPIDR
                          req(DP, 0, SELECT), 0xF0, 0,          # select AP bank 0xF
                          req(AP, RD, 0xC), req(DP, RD, RDBUFF),  # AP IDR (posted), RDBUFF
                          req(DP, 0, CTRL), 0, 0x5000,          # power-up requests
                          req(DP, RD, CTRL)], 15)
    assert got[:4] == [0x8000, 1, 0x1477, 0x2BA0]                # ACK OK, DPIDR 0x2BA01477
    assert got[4] == 1                                            # write ACK
    assert got[5] == 1 and got[8] == 1 and got[9:11] == [0x0011, 0x2477]   # AP IDR via RDBUFF
    assert got[11] == 1 and got[12:] == [1, 0, 0xF000]           # power-up ACKs set
    assert t.errors == []


def test_swd_bad_parity_gets_no_answer_until_line_reset():
    t = SwdTarget(SWDCLK, SWDIO)
    got = swd_session(t, [0x100, req(DP, RD, 0), req(DP, RD, 0) | 0x10, req(DP, RD, 0),
                          0x100, req(DP, RD, 0)], 10)
    assert got[1] == 1
    assert got[4] == 7                                            # no answer: pull-up reads 111
    assert got[5] == 7                                            # still locked out
    assert got[6:] == [0x8000, 1, 0x1477, 0x2BA0]                 # line reset recovers
    assert t.errors == [] and [e for e in t.log if e[0] == "protocol error"]


def test_swd_wait_ack_is_reported():
    t = SwdTarget(SWDCLK, SWDIO, wait_first=1)
    got = swd_session(t, [0x100, req(DP, RD, 0), req(AP, RD, 0xC), req(AP, RD, 0xC)], 8)
    assert got[4] == 2                                            # WAIT
    assert got[5] == 1                                            # retry: OK
    assert t.errors == []


def test_swd_target_model_catches_host_errors():
    """Drive the target by hand: a host that keeps driving SWDIO low through the turnaround."""
    t = SwdTarget(0, 1)
    c = 0

    def clock(bit_):
        nonlocal c
        t.observe(c, bit_ << 1)
        c += 1
        t.observe(c, 1 | bit_ << 1)
        c += 1
    for x in [1] * 60 + [(0xE79E >> i) & 1 for i in range(16)] + [1] * 60 + [0, 0]:
        clock(x)
    r = 1 | 1 << 2 | 1 << 5 | 1 << 7                              # DPIDR read, parity 1
    for i in range(8):
        clock(r >> i & 1)
    clock(0)                                                      # turnaround, driven low
    assert any("turnaround" in e[1] for e in t.errors)


# ------------------------------------------------------------------ JTAG
TCK, TMS, TDI, TDO = 14, 15, 16, 8


def jtag(chain_taps, *cmds, replies, cycles=300000):
    ch = JtagChain(TCK, TMS, TDI, TDO, chain_taps)
    m, h = host("jtag.s", [ch], 8, *cmds)
    assert h.run(cycles, until=lambda h: len(h.got[0]) >= replies)
    assert ch.errors == []
    return h.got[0], ch


def scan_expect(taps):
    out = []
    for t in taps:
        out += [1, t.idcode & 0xFFFF, t.idcode >> 16] if t.idcode is not None else [0]
    return out + [0x8000]


@pytest.mark.parametrize("seed", range(4))
def test_jtag_scan_finds_every_device(seed):
    rnd = random.Random(seed)
    taps = [JtagTap(rnd.randrange(2, 9), rnd.choice([None, rnd.randrange(1 << 31) << 1 | 1]))
            for _ in range(rnd.randrange(1, 6))]
    exp = scan_expect(taps)
    got, ch = jtag(taps, 0x100, replies=len(exp))
    assert got == exp
    assert ch.states[:4] == ["RTI", "SelDR", "CapDR", "ShDR"]


def test_jtag_ir_and_dr_through_a_chain():
    taps = [JtagTap(4, 0x4BA00477), JtagTap(5, None), JtagTap(6, 0x0362D093)]
    ir = 2 | 0x1F << 4 | 2 << 9                                   # USER, BYPASS, USER
    dr = 0xA5 | 1 << 8 | 0x3C << 9
    got, ch = jtag(taps, 0x100, 0x200 | 15, ir, 0x300 | 17, dr & 0xFFFF, dr >> 16, 0x100,
                   replies=19)
    assert got[:8] == scan_expect(taps)
    assert got[8] == 1 | 1 << 4 | 1 << 9                         # every IR captures ...01
    assert got[9:11] == [(0x5A | 0x5A << 9) & 0xFFFF, (0x5A | 0x5A << 9) >> 16]
    assert [t.user for t in taps] == [0xA5, 0x5A, 0x3C]           # Update-DR loaded them
    assert ("IR", [2, 31, 2]) in ch.updates
    assert got[11:] == scan_expect(taps)                         # TAP reset restores IDCODE


class StuckLow(Device):
    def __init__(self, pin):
        self.pin = pin

    def drive(self):
        return {self.pin: 0}


def test_jtag_empty_and_stuck_chains():
    m, h = host("jtag.s", [], 8, 0x100)                           # nothing connected: pull-up
    assert h.run(100000, until=lambda h: h.got[0]) and h.got[0] == [0x8000]
    m, h = host("jtag.s", [StuckLow(TDO)], 8, 0x100)
    assert h.run(300000, until=lambda h: h.got[0] and h.got[0][-1] >= 0x8000)
    assert h.got[0] == [0] * 32 + [0x8001]


# ------------------------------------------------------------------ I2C target
SCL, SDA = 6, 7


@pytest.mark.parametrize("khz", [100, 400])
def test_i2c_target_registers(khz):
    script = [("w", 0x42, [0x10, 0xAB, 0xCD]),      # pointer 0x10, two bytes
              ("w", 0x55, [1]),                     # someone else's address
              ("wr", 0x42, [0x10], 3),              # pointer, repeated START, read 3
              ("r", 0x42, 2)]                       # read on from the pointer
    ctl = I2CController(SCL, SDA, khz, script)
    m, h = host("i2c_target.s", [ctl], 0x42)
    for i in range(0x100, 0x200):
        m.dmem[i] = 0
    m.dmem[0x112], m.dmem[0x113] = 0x77, 0x88
    assert h.run(500000, until=lambda h: ctl.done)
    assert ctl.errors == []
    assert ctl.results == [(True, [True, True, True]), (False, [False]),
                           (True, [True], True, [0xAB, 0xCD, 0x77]), (True, [0x88, 0])]
    assert h.got[0] == [0x10AB, 0x11CD]


# ------------------------------------------------------------------ SPI target
@pytest.mark.parametrize("khz", [100, 250])
def test_spi_target_registers(khz):
    script = [[0x05, 0x11, 0x22, 0x33],    # write 3 registers from 5
              [0x85, 0, 0, 0, 0],          # read 4 from 5
              [0x7F, 0x99, 0x44],          # write at 0x7F, wraps to 0
              [0xFF, 0, 0]]                # read from 0x7F, wraps
    ctl = SpiController(8, 9, 10, 13, khz, script)
    m, h = host("spi_target.s", [ctl])
    for i in range(0x100, 0x200):
        m.dmem[i] = 0
    m.dmem[0x108] = 0x5E
    assert h.run(500000, until=lambda h: ctl.done)
    assert ctl.results == [[0, 0, 0, 0], [0, 0x11, 0x22, 0x33, 0x5E], [0, 0, 0], [0, 0x99, 0x44]]
    assert h.got[0] == [0x511, 0x622, 0x733, 0x7F99, 0x044]


# ------------------------------------------------------------------ SBUS
def test_sbus_frames_flags_and_errors():
    rnd = random.Random(3)
    chans = [[rnd.randrange(2048) for _ in range(16)] for _ in range(4)]
    chans[0] = [0] * 16
    chans[1] = [2047] * 16
    cpb = 1e6 / 100000 / 0.03
    frames = [(20000 + i * 14 * 33333, sbus_frame(f, ch17=i & 1, ch18=i == 1, failsafe=i == 3))
              for i, f in enumerate(chans)]
    s = SerialSender(11, cpb, frames, parity="even", stop=2, invert=True,
                     corrupt={(2, 5): "parity", (3, 20): "stop"})
    m, h = host("sbus.s", [s], 333)
    assert h.run(int(s.end) + 60000, until=lambda h: len(h.got[0]) >= 68)
    g = h.got[0]
    for i in range(4):
        assert g[17 * i:17 * i + 16] == chans[i]
    assert [hex(x) for x in g[16::17]] == [hex(x) for x in [0x0, 0x3, 0x100 | 0x0, 0x200 | 0x9]]


def test_sbus_noise_before_a_frame_is_not_a_frame():
    cpb = 1e6 / 100000 / 0.03
    f = [100 * i for i in range(16)]
    s = SerialSender(11, cpb, [(5000, [0x55, 0x12]), (5000 + 33333 * 3, sbus_frame(f))],
                     parity="even", stop=2, invert=True)
    m, h = host("sbus.s", [s], 333)
    assert h.run(int(s.end) + 60000, until=lambda h: len(h.got[0]) >= 17)
    assert h.got[0][:16] == f and h.got[0][16] == 0


# ------------------------------------------------------------------ MIDI
def midi_stream(rnd, n):
    out = []
    for _ in range(n):
        k = rnd.random()
        if k < 0.6:
            st = rnd.choice([0x80, 0x90, 0xA0, 0xB0, 0xC0, 0xD0, 0xE0]) | rnd.randrange(16)
            msg = [st] + [rnd.randrange(128) for _ in range(MIDI_LEN[st >> 4])]
            if out and rnd.random() < 0.4 and out[-1 - MIDI_LEN[st >> 4]] == st:
                msg = msg[1:]                                  # running status
        elif k < 0.75:
            msg = [rnd.choice([0xF8, 0xFA, 0xFB, 0xFC, 0xFE])]
        elif k < 0.85:
            msg = [0xF0] + [rnd.randrange(128) for _ in range(rnd.randrange(5))] + [0xF7]
        else:
            st = rnd.choice([0xF1, 0xF2, 0xF3, 0xF6])
            msg = [st] + [rnd.randrange(128) for _ in range({0xF1: 1, 0xF2: 2, 0xF3: 1, 0xF6: 0}[st])]
        if len(msg) > 2 and rnd.random() < 0.3:                # real-time inside a message
            msg.insert(2, 0xF8)
        out += msg
    return out


@pytest.mark.parametrize("seed", range(3))
def test_midi_in_matches_reference_parser(seed):
    rnd = random.Random(seed)
    stream = [0x90, 60, 100, 62, 101, 0xF8, 64, 0xFE, 102] + midi_stream(rnd, 30)
    exp = midi_parse(stream)
    s = SerialSender(12, 1e6 / 31250 / 0.03, [(5000, stream)])
    m, h = host("midi.s", [s], 1067)
    h.send(1, 1067)
    assert h.run(int(s.end) + 100000, until=lambda h: len(h.got[0]) >= 2 * len(exp))
    g = h.got[0]
    assert [(g[i] >> 8, g[i] & 0xFF, g[i + 1]) for i in range(0, len(g), 2)] == exp


def test_midi_out_uses_running_status():
    msgs = [(0x90, 60, 100), (0x90, 62, 101), (0xF8, 0, 0), (0x90, 64, 1), (0xC3, 5, 0),
            (0xC3, 7, 0), (0xF2, 0x10, 0x20), (0xC3, 9, 0)]
    rec = Recorder([18])
    m, h = host("midi.s", [rec], 1067)
    h.send(1, 1067)
    for st, a, b2 in msgs:
        h.send(1, st << 8 | a, b2)
    h.run(len(msgs) * 3 * 10 * 1067 + 50000)
    sent, errors = D.uart(D.waveform(rec, 0, 30), 31250)
    sent = [v for _, v, _ in sent]
    assert errors == []
    assert sent == [0x90, 60, 100, 62, 101, 0xF8, 64, 1, 0xC3, 5, 7, 0xF2, 0x10, 0x20, 0xC3, 9]
    assert midi_parse(sent) == msgs
