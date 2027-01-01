"""10BASE-T checks that share nothing with LOOM's line-coding unit.

decode_10baset() reads the voltage across the pair (TD+ minus TD-) from a pin recording and
decodes it the way IEEE 802.3 clause 14 describes the signal: idle is 0 V with a positive link
test pulse every 16 ms, a frame is Manchester coded (each bit cell is the complement of the bit,
then the bit), and a frame ends with TP_IDL, a positive pulse of 2.5-4.5 bit times that starts at
the last rising transition. The FCS is checked with zlib.crc32, the headers with scapy, and
check_with_tshark() hands the frames to Wireshark's dissectors."""
import bisect
import os
import subprocess
import tempfile
import zlib

TDP, TDN = 16, 17                    # OUT4, OUT5 in examples/eth10_tx.s


def run_eth10(brd, frames, gap_cycles=2000, extra=0):
    """Run eth10_tx.s on the model and send the frames (bytes, without FCS) one by one.
    Returns the pin Recorder for TD+ and TD-."""
    from loom.sim import load, Host
    from loom.devices import Recorder
    rec = Recorder([TDP, TDN])
    m = load("eth10_tx.s", devices=[rec])
    h = Host(m)
    h.send(0, brd)
    h.run(400)
    for f in frames:
        for i in range(0, len(f), 4):
            m.dmem[0x100 + i // 4] = int.from_bytes((f[i:i + 4] + bytes(4))[:4], "little")
        n0 = len(h.got[0])
        h.send(0, len(f))
        if not h.run(brd * 8 * (len(f) + 40) + 4000, until=lambda hh: len(hh.got[0]) > n0):
            raise RuntimeError("eth10_tx.s did not finish the frame")
        if h.got[0][-1] != 0x8000:
            raise RuntimeError(f"eth10_tx.s replied {h.got[0][-1]:#x}")
        h.run(gap_cycles)
    if extra:
        h.run(extra)
    return rec


def udp_frame(payload, dst="ff:ff:ff:ff:ff:ff", src="02:4c:4f:4f:4d:01",
              ip_src="192.168.1.50", ip_dst="255.255.255.255", port=4321):
    """An Ethernet II / IPv4 / UDP frame without FCS, padded to the 60-byte minimum."""
    from scapy.all import Ether, IP, UDP, Raw
    f = bytes(Ether(dst=dst, src=src) / IP(src=ip_src, dst=ip_dst) / UDP(sport=port, dport=port)
              / Raw(payload))
    return f + bytes(max(0, 60 - len(f)))


def decode_10baset(changes, brd, mhz):
    """changes: Recorder([TD+, TD-]).changes. brd: cycles per bit; mhz: chip clock."""
    ns = 1000.0 / mhz
    cyc = [c for c, _ in changes]
    lv = [v[0] - v[1] for _, v in changes]

    def d(c):
        i = bisect.bisect_right(cyc, c) - 1
        return lv[i] if i >= 0 else 0

    # episodes: maximal runs where the pair is not at 0 V
    eps, start = [], None
    for i, (c, v) in enumerate(zip(cyc, lv)):
        if v != 0 and start is None:
            start = c
        elif v == 0 and start is not None:
            eps.append((start, c))
            start = None
    out = {"frames": [], "link_pulses": []}
    for s, e in eps:
        levels = {d(c) for c in range(s, e)}
        if levels == {1}:
            out["link_pulses"].append((s, round((e - s) * ns)))
            continue
        bits, k = [], 0
        while True:
            t = s + k * brd
            a, b = d(t + brd // 4), d(t + (3 * brd) // 4)
            if a == 0 or a != -b:
                break
            bits.append(1 if b > 0 else 0)
            k += 1
        end_bits = s + k * brd
        # TP_IDL: from the last rising transition to +1 until the pair returns to 0 V
        rise = max(c for c, v, pv in zip(cyc[1:], lv[1:], lv[:-1]) if c <= end_bits and v == 1 and pv != 1)
        tp_idl = round((e - rise) * ns)
        no_neg_after = all(d(c) != -1 for c in range(end_bits, e))
        sfd = None
        for i in range(len(bits) - 1):
            if bits[i] == 1 and bits[i + 1] == 1:
                sfd = i + 2
                break
        data = bits[sfd:] if sfd is not None else []
        by = bytes(sum(data[i * 8 + j] << j for j in range(8)) for i in range(len(data) // 8))
        frame, fcs = by[:-4], by[-4:]
        out["frames"].append({
            "frame": frame, "fcs": fcs,
            "fcs_ok": len(by) >= 5 and zlib.crc32(frame).to_bytes(4, "little") == fcs,
            "preamble_ok": bits[:64] == [1, 0] * 31 + [1, 1] and len(data) % 8 == 0,
            "tp_idl_ns": tp_idl if no_neg_after else -1,
        })
    return out


def check_with_tshark(frames):
    """Write the frames (with their FCS) to a pcap and let tshark dissect and verify them.
    Returns 'udp' for each frame that tshark dissects as UDP and whose FCS, IPv4 and UDP
    checksums it finds good, or 'bad: ...' with tshark's fields for one that it does not."""
    from scapy.all import wrpcap, Ether
    with tempfile.TemporaryDirectory() as tmp:
        p = os.path.join(tmp, "loom.pcap")
        wrpcap(p, [Ether(f["frame"] + f["fcs"]) for f in frames])
        r = subprocess.run(
            ["tshark", "-r", p, "-o", "eth.fcs:Always", "-o", "eth.check_fcs:TRUE",
             "-o", "ip.check_checksum:TRUE", "-o", "udp.check_checksum:TRUE",
             "-T", "fields", "-E", "separator=;", "-e", "frame.protocols", "-e", "eth.fcs.status",
             "-e", "ip.checksum.status", "-e", "udp.checksum.status"],
            capture_output=True, text=True, timeout=60)
    res = []
    for line in r.stdout.strip().splitlines():
        protos, fcs, ip, udp = (line.split(";") + ["", "", ""])[:4]
        good = fcs == "1" and ip == "1" and udp in ("1", "")   # "" = UDP checksum 0 (unused)
        res.append("udp" if good and "udp" in protos.split(":") else f"bad: {line}")
    return res
