"""Runs of the seven protocols added to reach 40 (NES pad, TDM, MDIO, Microwire, HDMI-CEC,
RC-6, USB Power Delivery), shared by tests/test_protocols3.py and oracles/check_all.py.
Each returns (what LOOM reported, what the reference device saw, the pin Recorder)."""
from loom.sim import load, Host
from loom import devices as dv


def nes(presses):
    pad, rec = dv.NesPad(14, 15, 8, presses), dv.Recorder([14, 15, 8])
    m = load("nes.s", devices=[pad, rec])
    h = Host(m)
    h.send(0, 400)
    for _ in presses:
        h.send(0, 1)
        h.run(12000)
    return h.got[0], pad.reads, rec


def tdm(brd, table, times):
    rec = dv.Recorder([14, 15, 16])
    m = load("tdm.s", devices=[rec])
    for i, v in enumerate(table):
        m.dmem[0x100 + i] = v
    h = Host(m)
    for w in (brd, len(table) // 4, times):
        h.send(0, w)
    h.run(brd * 128 * (len(table) // 4 * times + 2) + 4000, until=lambda hh: len(hh.got[0]) > 0)
    slots = [(table[f * 4 + k // 2] >> (16 * (k % 2))) & 0xFFFF
             for _ in range(times) for f in range(len(table) // 4) for k in range(8)]
    return h.got[0], slots, rec


def mdio(regs, cmds):
    phy, rec = dv.MdioPhy(14, 0, 1, regs), dv.Recorder([14, 0])
    m = load("mdio.s", devices=[phy, rec])
    h = Host(m)
    h.send(0, 16)
    for c, d in cmds:
        h.send(0, c)
        if d is not None:
            h.send(0, d)
        n = len(h.got[0])
        h.run(4000, until=lambda hh: len(hh.got[0]) > n)
    return h.got[0], (phy.writes, phy.errors, phy.regs), rec


def microwire(words, cmds):
    ee, rec = dv.Eeprom93C46(14, 15, 16, 8, words), dv.Recorder([14, 15, 16, 8])
    m = load("microwire.s", devices=[ee, rec])
    h = Host(m)
    h.send(0, 34)
    for c, d in cmds:
        h.send(0, c)
        if d is not None:
            h.send(0, d)
        n = len(h.got[0])
        h.run(400000, until=lambda hh: len(hh.got[0]) > n)
        h.run(500)
    return h.got[0], (ee.writes, ee.errors, ee.mem), rec


def cec(messages, follower_addr=0):
    tv, rec = dv.CecFollower(0, follower_addr), dv.Recorder([0])
    m = load("cec.s", devices=[tv, rec])
    h = Host(m)
    for words in messages:
        for w in words:
            h.send(0, w)
        n = len(h.got[0])
        h.run(4_000_000, until=lambda hh: len(hh.got[0]) > n)
    return h.got[0], tv.messages, rec


def rc6(frames):
    from oracles.check_all import Envelope
    env = Envelope(17, 1800)
    m = load("rc6.s", devices=[env])
    h = Host(m)
    h.run(50000)
    for w, t in frames:
        h.send(0, w)
        h.send(0, t)
        n = len(h.got[0])
        h.run(4_000_000, until=lambda hh: len(hh.got[0]) > n)
    h.run(200000)
    rec = dv.Recorder([0])
    rec.changes = env.changes
    return h.got[0], None, rec


def usb_pd(messages, brd=56):
    rec = dv.Recorder([16])
    m = load("usb_pd.s", devices=[rec])
    h = Host(m)
    h.send(0, brd)
    for words in messages:
        for w in words:
            h.send(0, w)
        n = len(h.got[0])
        h.run(200000, until=lambda hh: len(hh.got[0]) > n)
        h.run(2000)
    return h.got[0], None, rec
