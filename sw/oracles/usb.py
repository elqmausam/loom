"""USB packets from examples/usb_tx.s, for sigrok's usb_signalling and usb_packet decoders and
for a check of the end of packet written from the USB 2.0 specification (section 7.1.13.2)."""

DP, DM = 0, 1                       # uio[0], uio[1]


def run_usb_tx(brd, low, packets, gap_bits=20):
    """packets: (pid, payload bytes, append CRC16). Returns the Recorder for D+ and D-.
    The bus idles at J through its resistors: full speed pulls D+ up and D- down, low speed
    the other way round."""
    from loom.sim import load, Host
    from loom.devices import Recorder
    rec = Recorder([DP, DM])
    m = load("usb_tx.s", devices=[rec])
    m.pullup = (m.pullup & ~3) | (1 << DM if low else 1 << DP)
    h = Host(m)
    h.send(0, brd)
    h.send(0, 1 if low else 0)
    h.run(300)
    for pid, payload, crc in packets:
        for i in range(0, len(payload), 4):
            m.dmem[0x100 + i // 4] = int.from_bytes((payload[i:i + 4] + bytes(4))[:4], "little")
        n0 = len(h.got[0])
        h.send(0, pid | len(payload) << 8 | (0x8000 if crc else 0))
        if not h.run(brd * 20 * (len(payload) + 8) + 2000, until=lambda hh: len(hh.got[0]) > n0):
            raise RuntimeError("usb_tx.s did not finish the packet")
        h.run(brd * gap_bits)
    return rec


def eop_widths(changes):
    """Every SE0 (both lines low) on the pair after the start: (its length in cycles, the
    line state that follows it)."""
    out = []
    for i, (c, v) in enumerate(changes):
        if i and v == (0, 0):
            end = changes[i + 1][0] if i + 1 < len(changes) else None
            nxt = changes[i + 1][1] if i + 1 < len(changes) else None
            out.append((end - c if end else None, nxt))
    return out
