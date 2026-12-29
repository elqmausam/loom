"""The four protocols of the held-out draw (oracles/held_out.md): DSI, I2S, SD card (SD mode)
and AVR PDI. These tests use this project's own device models and checks, so they run
without sigrok; oracles/check_all.py checks the same programs with sigrok's decoders."""
import random
from loom.sim import load, Host
from loom import devices as dv

NS = 30


def run(prog, devices, feeds, cycles, until=None, dmem=None):
    m = load(prog, devices=devices)
    for a, v in (dmem or {}).items():
        m.dmem[a] = v
    h = Host(m)
    for t, w in feeds.items():
        h.send(t, *w)
    h.run(cycles, until=until)
    return m, h


# ------------------------------------------------------------------ DSI
def dsi_decode(rec, tbit):
    """DSI from the Tridonic spec: idle low; start = one transmission bit high; data bits are
    two transmission bits, the second inverted (1 = high, low), MSB first; 4 stop bits low.
    Samples each transmission bit in its middle. tbit = transmission bit in cycles."""
    edges = rec.edges(0)
    out = []
    rises = [c for c, v in edges if v == 1]
    used = -1
    for r in rises:
        if r <= used:
            continue
        t0 = r                                            # start of a start bit
        bits = [level_at(edges, t0 + (k + 0.5) * tbit) for k in range(21)]
        if bits[0] != 1:
            continue
        data, ok = 0, True
        for k in range(8):
            a, b2 = bits[1 + 2 * k], bits[2 + 2 * k]
            if a == b2:
                ok = False
            data = data << 1 | a
        if ok and bits[17:21] == [0, 0, 0, 0]:
            out.append(data)
            used = t0 + 21 * tbit
    return out


def level_at(edges, t):
    v = 0
    for c, x in edges:
        if c > t:
            break
        v = x
    return v


def test_dsi_levels():
    rec = dv.Recorder([2])
    levels = [0x00, 0x80, 0xFF, 0x5A, 0x01, 0x7E]
    run("dsi.s", [rec], {0: [55556] + levels}, len(levels) * 20 * 55556 + 400000,
        until=lambda h: len(h.got[0]) >= len(levels))
    assert dsi_decode(rec, 27778) == levels


# ------------------------------------------------------------------ I2S
def test_i2s_samples_and_ws_timing():
    rnd = random.Random(2)
    frames = [(rnd.randrange(65536), rnd.randrange(65536)) for _ in range(5)]
    dmem = {0x100 + i: l | r << 16 for i, (l, r) in enumerate(frames)}
    rec = dv.Recorder([14, 15, 16])                       # SCK, WS, SD
    run("i2s.s", [rec], {0: [32, len(frames), 3]}, 80000, dmem=dmem, until=lambda h: h.got[0])
    sck, ws, sd = rec.edges(0), rec.edges(1), rec.edges(2)
    rises = [c for c, v in sck if v == 1]
    falls = [c for c, v in sck if v == 0]
    # every WS change once the clock runs happens while SCK is low, well before the next
    # rising edge, so a receiver sees WS settled
    for c, _ in ws:
        if c < rises[0]:
            continue
        last_fall = max(f for f in falls if f <= c)
        nxt_rise = min(r for r in rises if r > c)
        assert last_fall <= c and nxt_rise - c >= 8          # >= 240 ns of set-up
    # an I2S receiver: on each rising edge, (WS, SD); when WS has changed, this bit is still
    # the LSB of the word before, and the next word starts on the following edge
    samp = [(level_at(ws, r), level_at(sd, r)) for r in rises]
    ws0 = 1                                               # WS before the clock starts
    starts = [k + 1 for k, (w, _) in enumerate(samp) if w != (samp[k - 1][0] if k else ws0)]
    samples = []
    for s0 in starts:
        bits = [d for _, d in samp[s0:s0 + 16]]
        if len(bits) == 16:
            samples.append((samp[s0][0], sum(x << (15 - i) for i, x in enumerate(bits))))
    want = []
    for _ in range(3):
        for l, r in frames:
            want += [(0, l), (1, r)]
    assert samples == want


# ------------------------------------------------------------------ SD card
SD_BRINGUP = [0x8000, 0, 0, 0, 8 | 1 << 8, 0, 0x1AA,
              55 | 1 << 8, 0, 0, 41 | 3 << 8, 0x4030, 0, 55 | 1 << 8, 0, 0, 41 | 3 << 8, 0x4030, 0,
              2 | 2 << 8, 0, 0, 3 | 1 << 8, 0, 0]


def test_sd_card_bring_up():
    card = dv.SdCard(14, 0)
    m, h = run("sdcard.s", [card], {0: [84] + SD_BRINGUP}, 200000, until=lambda h: len(h.got[0]) >= 36)
    g = h.got[0]
    assert card.errors == []
    assert card.cmds == [(0, 0), (8, 0x1AA), (55, 0), (41, 0x40300000), (55, 0), (41, 0x40300000),
                         (2, 0), (3, 0)]
    assert g[:2] == [0x8000, 0x8000]                      # power-up, CMD0
    assert g[2:6] == [0x0800, 0x0001, 0xAA13, 0x8000]     # R7 echoes 0x1AA, CRC7 good
    r3a, r3b = g[10:14], g[18:22]
    ocr = lambda w: (w[0] & 0xFF) << 24 | w[1] << 8 | w[2] >> 8
    assert ocr(r3a) == 0x00FF8000                         # first ACMD41: still busy
    assert ocr(r3b) == 0xC0FF8000                         # second: ready, high capacity
    assert g[22] == 0x3F and len(g[22:32]) == 10          # R2: 9 words and a status
    assert g[32:36] == [0x0312, 0x3405, 0x0021, 0x8000]   # R6: RCA 0x1234


def test_sd_card_model_rejects_a_bad_crc():
    card = dv.SdCard(0, 1)
    c = 0
    bits = [0, 1] + [0] * 6 + [0] * 32 + [0] * 7 + [1]    # CMD0 with CRC7 0 (should be 0x4A)

    def clock(v):
        nonlocal c
        card.observe(c, v << 1)
        c += 1
        card.observe(c, 1 | v << 1)
        c += 1
    for x in bits:
        clock(x)
    assert card.errors and "CRC7" in card.errors[0][1] and card.cmds == []


# ------------------------------------------------------------------ AVR PDI
def test_pdi_reads_device_id():
    dev = dv.AvrPdi(14, 0)
    seq = [0, 2, 0xC2, 0x04, 2, 0xC1, 0x59, 9, 0xE0] + dv.AvrPdi.NVM_KEY + [1 | 1 << 8, 0x80]
    for a in (0x90, 0x91, 0x92):
        seq += [5 | 1 << 8, 0x0C, a, 0x00, 0x00, 0x01]
    m, h = run("avr_pdi.s", [dev], {0: [34] + seq}, 300000, until=lambda h: len(h.got[0]) >= 12)
    assert dev.errors == []
    assert h.got[0] == [0x8000, 0x8000, 0x8000, 0x8000, 0x02, 0x8000, 0x1E, 0x8000, 0x97, 0x8000,
                        0x4C, 0x8000]


def test_pdi_without_the_key_reads_nothing():
    dev = dv.AvrPdi(14, 0)
    seq = [0, 1 | 1 << 8, 0x80, 5 | 1 << 8, 0x0C, 0x90, 0x00, 0x00, 0x01]
    m, h = run("avr_pdi.s", [dev], {0: [34] + seq}, 300000, until=lambda h: len(h.got[0]) >= 5)
    assert h.got[0] == [0x8000, 0x00, 0x8000, 0xFF, 0x8000]     # STATUS.NVMEN clear, no ID
