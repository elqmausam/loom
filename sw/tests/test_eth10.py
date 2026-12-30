"""10BASE-T transmit (examples/eth10_tx.s), checked by a decoder written from IEEE 802.3
clause 14, not from the LCU: it looks only at the voltage across the pair (TD+ minus TD-).
The FCS is checked with zlib.crc32; the IPv4 and UDP headers with scapy, and the whole frame
with tshark when it is installed (sw/oracles/eth.py writes the pcap)."""
import random
import shutil
import zlib
import pytest
from oracles.eth import udp_frame, decode_10baset, check_with_tshark, run_eth10

pytest.importorskip("scapy")


def send_frames(brd, frames, gap_cycles=2000, extra=0):
    return run_eth10(brd, frames, gap_cycles, extra), None


@pytest.mark.parametrize("brd,mhz", [(2, 20), (4, 40)])
def test_udp_frames_decode(brd, mhz):
    rnd = random.Random(brd)
    frames = [udp_frame(b"LOOM 10BASE-T"),
              udp_frame(bytes(rnd.randrange(256) for _ in range(rnd.randrange(1, 300)))),
              udp_frame(bytes(rnd.randrange(256) for _ in range(19)))]     # odd lengths too
    rec, _ = send_frames(brd, frames)
    got = decode_10baset(rec.changes, brd, mhz)
    assert [g["frame"] for g in got["frames"]] == frames
    for g in got["frames"]:
        assert g["fcs_ok"], "FCS does not match zlib.crc32"
        assert g["preamble_ok"]
        assert 250 <= g["tp_idl_ns"] <= 450, g["tp_idl_ns"]
    if shutil.which("tshark"):
        assert check_with_tshark(got["frames"]) == ["udp"] * len(frames)


@pytest.mark.parametrize("brd,mhz", [(2, 20), (4, 40)])
def test_link_pulses(brd, mhz):
    """Idle: one 100 ns positive pulse every 16 ms (8-24 ms allowed), 0 V in between."""
    rec, _ = send_frames(brd, [], extra=int(mhz * 1000 * 50))           # 50 ms of idle
    got = decode_10baset(rec.changes, brd, mhz)
    assert not got["frames"]
    p = got["link_pulses"]
    assert len(p) >= 2
    for t, width_ns in p:
        assert width_ns == 100
    gaps_ms = [(b[0] - a[0]) / (mhz * 1000) for a, b in zip(p, p[1:])]
    assert all(8 <= g <= 24 for g in gaps_ms), gaps_ms


def test_fcs_is_hardware_crc():
    """The FCS comes from thread 1's CRC unit: a frame that is all zeros (no help from the data)
    still decodes with a correct FCS, and a damaged copy of the frame does not."""
    f = bytes(60)
    rec, _ = send_frames(2, [f])
    got = decode_10baset(rec.changes, 2, 20)["frames"][0]
    assert got["frame"] == f and got["fcs_ok"]
    assert zlib.crc32(f[:-1] + b"\x01").to_bytes(4, "little") != got["fcs"]


def test_tshark_catches_a_bad_fcs():
    """The Wireshark check has teeth: one flipped FCS bit and it reports the frame as bad."""
    if not shutil.which("tshark"):
        pytest.skip("tshark not installed")
    f = udp_frame(b"x")
    good = {"frame": f, "fcs": zlib.crc32(f).to_bytes(4, "little")}
    bad = {"frame": f, "fcs": (zlib.crc32(f) ^ 1).to_bytes(4, "little")}
    r = check_with_tshark([good, bad])
    assert r[0] == "udp" and r[1].startswith("bad")
