"""USB packets from examples/usb_tx.s on a real D+/D- pair, at full and low speed.
Decoded by sigrok's usb_signalling and usb_packet decoders (they check SYNC, PID, bit stuffing,
CRC5, CRC16 and the end of packet), and the end of packet measured against the USB 2.0
specification: SE0 for two bit times (full speed 160-175 ns, low speed 1.25-1.5 us), then J."""
import shutil
import pytest
from oracles.usb import run_usb_tx, eop_widths

PACKETS = [(0xC3, bytes([0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00]), True),   # DATA0, setup
           (0xD2, b"", False),                                                     # ACK
           (0x4B, bytes(range(0xF0, 0x100)) + b"\xff" * 7, True),                  # DATA1, stuffing
           (0x69, bytes([0x81, 0x58]), False),                                     # IN, addr 1 ep 1
           (0xC3, b"", True),                                                      # zero-length DATA0
           (0x4B, b"\x5a", True)]                                                  # one byte
WANT = ["DATA0 [ 80 06 00 01 00 00 40 00 ]", "ACK",
        "DATA1 [ " + " ".join("%02X" % b for b in PACKETS[2][1]) + " ]",
        "IN ADDR 1 EP 1", "DATA0 [ ]", "DATA1 [ 5A ]"]
# (low speed, cycles per bit, clock in MHz)
SPEEDS = [(0, 3, 36.0), (0, 4, 48.0), (1, 24, 36.0), (1, 22, 33.333)]


@pytest.mark.parametrize("low,brd,mhz", SPEEDS)
def test_end_of_packet_timing(low, brd, mhz):
    rec = run_usb_tx(brd, low, PACKETS)
    eops = eop_widths(rec.changes)
    assert len(eops) == len(PACKETS)
    for cycles, after in eops:
        ns = cycles * 1000 / mhz
        if low:
            assert 1250 <= ns <= 1500, ns
            assert after == (0, 1)                     # J at low speed: D- high
        else:
            assert 160 <= ns <= 175, ns
            assert after == (1, 0)                     # J at full speed: D+ high


@pytest.mark.skipif(not shutil.which("sigrok-cli"), reason="sigrok-cli not installed")
@pytest.mark.parametrize("low,brd,mhz", SPEEDS)
def test_sigrok_decodes_packets(low, brd, mhz):
    from oracles import sigrok as sr
    rec = run_usb_tx(brd, low, PACKETS)
    sig = "low-speed" if low else "full-speed"
    dec = ["usb_signalling:dp=dp:dm=dm:signalling=" + sig, "usb_packet"]
    got = [l for l in sr.decode(rec, ["dp", "dm"], dec, "usb_packet", clock_mhz=mhz)
           if l.startswith(("DATA", "ACK", "IN", "OUT", "SETUP", "NAK", "STALL")) or "ERROR" in l]
    assert got == WANT
    ev = sr.decode(rec, ["dp", "dm"], dec[:1], "usb_signalling=sop:eop:error", clock_mhz=mhz)
    assert ev.count("SOP") == len(PACKETS) and ev.count("EOP") == len(PACKETS)
    assert not [e for e in ev if e not in ("SOP", "EOP")], ev


@pytest.mark.skipif(not shutil.which("sigrok-cli"), reason="sigrok-cli not installed")
@pytest.mark.parametrize("low,brd,mhz", [(0, 3, 36.0), (1, 24, 36.0)])
def test_sigrok_random_data_packets(low, brd, mhz):
    """30 DATA packets of random length (0-64 bytes) and content, mostly runs of 1s so that bit
    stuffing happens everywhere, including next to the CRC and the end of packet."""
    import random
    from oracles import sigrok as sr
    rnd = random.Random(1 + low)
    pk = []
    for _ in range(30):
        n = rnd.randrange(65)
        data = bytes(rnd.choice([0xFF, 0xFE, 0x7F, rnd.randrange(256)]) for _ in range(n))
        pk.append((rnd.choice([0xC3, 0x4B]), data, True))
    rec = run_usb_tx(brd, low, pk)
    sig = "low-speed" if low else "full-speed"
    got = [l for l in sr.decode(rec, ["dp", "dm"], ["usb_signalling:dp=dp:dm=dm:signalling=" + sig,
                                                     "usb_packet"], "usb_packet", clock_mhz=mhz)
           if l.startswith("DATA") or "ERROR" in l]
    want = [("DATA0 [ " if p == 0xC3 else "DATA1 [ ") + "".join("%02X " % b for b in d) + "]"
            for p, d, _ in pk]
    assert got == want
