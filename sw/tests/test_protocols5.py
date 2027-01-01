"""The seven protocols that took LOOM from 33 to 40: NES gamepad, TDM audio, MDIO, Microwire
(93C46), HDMI-CEC, RC-6 and USB Power Delivery. Each runs against a reference device written
from the part's data sheet or the standard, and is read back by a sigrok decoder (skipped if
sigrok-cli is not installed)."""
import random
import shutil
import pytest
from oracles import proto5 as p3

sigrok = pytest.mark.skipif(not shutil.which("sigrok-cli"), reason="sigrok-cli not installed")


def dec(rec, names, decoders, ann, **kw):
    from oracles import sigrok as sr
    return sr.decode(rec, names, decoders, ann, **kw)


# ---------------------------------------------------------------- NES gamepad
PRESSES = [0x00, 0x01, 0x80, 0x5A, 0x13, 0xFE]


def test_nes_reads_buttons():
    got, reads, _ = p3.nes(PRESSES)
    assert got == PRESSES and reads == len(PRESSES)


@sigrok
def test_nes_sigrok():
    _, _, rec = p3.nes(PRESSES)
    want = ["No button is pressed", "A", "East", "B + Start + North + West", "A + B + North",
            "B + Select + Start + North + South + West + East"]
    assert dec(rec, ["latch", "clk", "data"],
               ["spi:clk=clk:miso=data:cpol=1:cpha=0:bitorder=msb-first", "nes_gamepad"],
               "nes_gamepad") == want


# ---------------------------------------------------------------- TDM
@pytest.mark.parametrize("brd", [8, 12, 32])
def test_tdm_frame_sync_one_edge(brd):
    """FSYNC is high on exactly one rising BCLK edge per frame (plus one after the last)."""
    tab = [random.Random(brd).randrange(1 << 32) for _ in range(8)]
    got, _, rec = p3.tdm(brd, tab, 2)
    assert got == [0x8000]
    import bisect
    cyc = [c for c, _ in rec.changes]
    lv = lambda c, i: rec.changes[bisect.bisect_right(cyc, c) - 1][1][i]
    rises = [c for c, v in rec.edges(0) if v == 1]
    assert sum(lv(c, 1) for c in rises) == 2 * 2 + 1


@sigrok
@pytest.mark.parametrize("brd", [8, 12, 32])
def test_tdm_sigrok(brd):
    tab = [random.Random(brd).randrange(1 << 32) for _ in range(8)]
    _, slots, rec = p3.tdm(brd, tab, 2)
    got = dec(rec, ["bclk", "fs", "sd"],
              ["tdm_audio:clock=bclk:frame=fs:data=sd:bps=16:channels=8:edge=rising"], "tdm_audio")
    assert [int(g.split(": ")[1], 16) for g in got] == slots


# ---------------------------------------------------------------- MDIO
MDIO_REGS = {0: 0x1140, 1: 0x796D, 2: 0x0022, 3: 0x1622}
MDIO_CMDS = [(1 << 5 | 2, None), (1 << 5 | 3, None), (0x400 | 1 << 5 | 0, 0x3100),
             (1 << 5 | 0, None), (1 << 5 | 1, None), (2 << 5 | 1, None)]


def test_mdio_reads_and_writes():
    got, (writes, errors, regs), _ = p3.mdio(MDIO_REGS, MDIO_CMDS)
    assert got == [0x0022, 0x1622, 0x8000, 0x3100, 0x796D, 0xFFFF]   # no PHY at 2: pull-up
    assert writes == [(1, 0, 0x3100)] and not errors


@sigrok
def test_mdio_sigrok():
    _, _, rec = p3.mdio(MDIO_REGS, MDIO_CMDS)
    got = [l for l in dec(rec, ["mdc", "mdio"], ["mdio:mdc=mdc:mdio=mdio"], "mdio")
           if l.startswith(("READ", "WRITE"))]
    assert got == ["READ:  0022 PHYAD: 01 REGAD: 02", "READ:  1622 PHYAD: 01 REGAD: 03",
                   "WRITE: 3100 PHYAD: 01 REGAD: 00", "READ:  3100 PHYAD: 01 REGAD: 00",
                   "READ:  796D PHYAD: 01 REGAD: 01",
                   "READ:  FFFF PHYAD: 02 REGAD: 01 ERROR"]        # nobody drove the turnaround


# ---------------------------------------------------------------- Microwire
UW_WORDS = [0x1000 + i for i in range(64)]
UW_CMDS = [(5, None), (63, None), (0x100 | 7, 0xBEEF), (7, None), (0x100 | 0, 0x1234), (0, None)]


def test_microwire_eeprom():
    got, (writes, errors, mem), _ = p3.microwire(UW_WORDS, UW_CMDS)
    assert got == [0x1005, 0x103F, 0x8000, 0xBEEF, 0x8000, 0x1234]
    assert writes == [(7, 0xBEEF), (0, 0x1234)] and not errors


@sigrok
def test_microwire_sigrok():
    """eeprom93xx expects a host that samples DO on falling edges, which needs 16 clocks after
    the address; LOOM samples on rising edges, so it gives a 17th (the data sheet's dummy bit
    comes first) and the decoder notes 'Not enough word bits' for it. The words agree."""
    _, _, rec = p3.microwire(UW_WORDS, UW_CMDS)
    got = [l for l in dec(rec, ["cs", "sk", "si", "so"],
                          ["microwire:cs=cs:sk=sk:si=si:so=so", "eeprom93xx:addresssize=6:wordsize=16"],
                          "eeprom93xx") if l != "Not enough word bits"]
    assert got == ["Read word", "Address: 0x0005", "Data: 0x1005",
                   "Read word", "Address: 0x003f", "Data: 0x103f",
                   "Write enable", "Write word", "Address: 0x0007", "Data: 0xbeef", "Write disable",
                   "Read word", "Address: 0x0007", "Data: 0xbeef",
                   "Write enable", "Write word", "Address: 0x0000", "Data: 0x1234", "Write disable",
                   "Read word", "Address: 0x0000", "Data: 0x1234"]


# ---------------------------------------------------------------- HDMI-CEC
CEC_MSGS = [[0x40 | 1 << 8, 0x04], [0x40 | 2 << 8, 0x82, 0x10], [0x45]]


def test_cec_messages_and_acks():
    got, msgs, _ = p3.cec(CEC_MSGS)
    assert got == [0x8003, 0x8007, 0x8000]          # TV (0) acks; nothing at address 5
    assert msgs == [(4, 0, [0x04]), (4, 0, [0x82, 0x10]), (4, 5, [])]


@sigrok
def test_cec_sigrok():
    """The cec decoder sums up a message when the next start bit comes, so the poll that
    ends the run (to address 5, unanswered) closes the second message."""
    _, _, rec = p3.cec(CEC_MSGS)
    got = [l for l in dec(rec, ["cec"], ["cec:cec=cec"], "cec") if l.startswith("HDR")]
    assert got == ["HDR: Playback_1, TV | OPC: IMAGE_VIEW_ON | R: ACK",
                   "HDR: Playback_1, TV | OPC: ACTIVE_SOURCE | OPS: 0x10 | R: ACK"]


# ---------------------------------------------------------------- RC-6
@sigrok
def test_rc6_sigrok():
    """ir_rc6 can't finish a frame whose last bit is a 1 (no edge closes it), so the commands
    end in 0."""
    got, _, rec = p3.rc6([(0x1F20, 1), (0x9F2E, 0)])
    assert got == [0x8000, 0x8000]
    d = [l for l in dec(rec, ["ir"], ["ir_rc6:ir=ir"], "ir_rc6", downsample=300) if l not in "01"]
    assert d == ["Synchronisation", "Startbit", "Field: 0", "Toggle: 1", "Address: 1F", "Data: 20",
                 "Synchronisation", "Startbit", "Field: 0", "Toggle: 0", "Address: 9F", "Data: 2E"]


# ---------------------------------------------------------------- USB Power Delivery
PD_MSGS = [[0x0041], [0x1161, 0x912C, 0x2601], [0x1082, 0x012C, 0x1304]]


@sigrok
def test_usb_pd_sigrok():
    """GoodCRC, Source_Capabilities (one fixed 5 V 3 A PDO), Request; the decoder checks
    the CRC-32 and the EOP and says 'Bad CRC' or 'No EOP' if either is wrong."""
    got, _, rec = p3.usb_pd(PD_MSGS)
    assert got == [0x8000] * 3
    d = [l for l in dec(rec, ["cc1"], ["usb_power_delivery:cc1=cc1"], "usb_power_delivery")
         if len(l) > 3 and not l.startswith(("SYNC", "Pre"))]
    assert d == ["H:0041", "(r2) SNK[0]: GOOD CRC", "CRC:a8bb6cbb",
                 "H:1161", "(r2) SRC[0]: SOURCE CAP", "[0]2601912c",
                 "[1] [Fixed] 5V 3A (15W) [dual_role_power] [comm_cap] [dual_role_data]", "CRC:f2c9b593",
                 "H:1082", "(r3) SNK[0]: REQUEST", "[0]1304012c",
                 "[1] (PDO #1: Fixed 5V) 2.56A (operating) / 3A (max) [comm_cap] [no_suspend]",
                 "CRC:89ae7d99"]


def test_usb_pd_crc_is_zlib():
    """The CRC-32 the decoder shows is zlib.crc32 of the header and data object bytes."""
    import zlib, struct
    assert zlib.crc32(struct.pack("<HI", 0x1161, 0x2601912C)) == 0xF2C9B593
