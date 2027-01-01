"""Run the golden model (whole chip minus the host SPI port) and write vectors for tb_core.v.

    python3 gen_core_vectors.py SCENARIO SEED CYCLES OUTDIR

SCENARIO is an example program with its reference devices (uart, spi, i2c, bridge, usb, crc, ws2812, onewire, replay,
nec, wiegand, dshot, dmx512, lin, modbus, can, ps2kbd, quadrature, swd, jtag, i2c_target,
spi_target, sbus, midi, dali, sent, rc5, sirc, sdi12, dht22, sr04, servo, dsi, i2s, eth10, eth10idle, usbtx, nes, tdm, mdio, microwire, cec, rc6, usbpd, sdcard,
avr_pdi, usbdrift, events, replay1, capture) or 'random' (random programs, random pin activity, random host traffic).

Files written to OUTDIR:
  prog.hex   program memory (512 words)
  setup.txt  entry PCs, start cycle, start mask
  cyc.txt    one line per cycle: pin_in host_push(t,d or -) | expected pin_out pin_oe ex_v ex_t ex_pc ex_done
  hout.txt   words the model's threads pushed to the host, per thread
  regs.txt   final register values (32 words)
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sw"))
from loom import isa                                     # noqa: E402
from loom.asm import assemble                            # noqa: E402
from loom.model import Loom                              # noqa: E402
from loom import devices as dv                           # noqa: E402

EX = os.path.join(HERE, "..", "sw", "examples")
PRELUDE = 8


class Noise(dv.Device):
    """Random activity on the input-capable pins."""
    def __init__(self, rnd, pins=range(20), rate=40):
        self.rnd, self.pins, self.rate = rnd, list(pins), rate
        self.v = {p: 1 for p in self.pins}
        self.next = 0

    def observe(self, c, lv):
        if c >= self.next:
            p = self.rnd.choice(self.pins)
            self.v[p] ^= 1
            self.next = c + self.rnd.randrange(1, self.rate)

    def drive(self):
        return dict(self.v)


def random_program(rnd):
    """Four threads of constrained-random code, each in its own 128-word region.  Blocking
    instructions are biased to make progress (host queues, timeouts, small timer values), so
    that most cycles execute something."""
    lines = []
    w = {o: 4 for o in isa.OPS}
    for o in ("HALT", "CAPSTOP", "WAITR", "TSETR", "TWAIT"):
        w[o] = 1
    for o in ("CAP", "PLAY", "LDM", "STM", "PULL", "PUSH", "WAITP"):
        w[o] = 3
    for o in ("CFGI", "TX", "RX", "TRX", "LI", "ADDI", "ADD"):
        w[o] = 7
    pool = [o for o in isa.OPS for _ in range(w[o])]
    for t in range(4):
        base = 128 * t
        lines.append(f".org {base}")
        lines.append(f"t{t}:")
        n = rnd.randrange(40, 120)
        used = 0
        for i in range(n):
            if used >= 125:                         # stay inside the 128-word region
                break
            op = rnd.choice(pool)
            code, fmt = isa.OPS[op]
            a, b = rnd.randrange(8), rnd.randrange(8)
            imm = rnd.randrange(65536)
            tgt = base + rnd.randrange(n + 1) if rnd.random() < 0.95 else rnd.randrange(512)
            d = rnd.choice([0, 0, 0, 0, 1, 2, 3, rnd.randrange(16)])
            if fmt in ("T", "RT", "RRT", "RIT", "RBT", "PT", "QT"):
                imm = (imm & ~0x1FF) | tgt
            if fmt == "RIT":
                imm = (imm & 0x1FF) | (rnd.randrange(16) << 9)
            if op == "LI":
                imm = rnd.randrange(64) if rnd.random() < 0.7 else imm
            if op in ("ADDI", "SUBI"):
                imm = rnd.randrange(16) if rnd.random() < 0.7 else imm
            if op == "WAIT":
                imm = rnd.randrange(20)
            if op in ("EVWAIT", "EVSET", "EVCLR"):
                imm = rnd.randrange(4) | (rnd.randrange(2) << 3)   # 4 events shared by all threads
            if op == "TSET":
                imm = rnd.randrange(64)
            if op == "WAITP" and rnd.random() < 0.85:
                imm |= 1 << 6                       # with timeout
            if op in ("RX", "TRX") and rnd.random() < 0.85:
                imm |= 1 << 4                       # with timeout
            if op == "CFGI":
                a = rnd.randrange(8)
                if a == 1:
                    imm = rnd.choice([4, 5, 6, 8, 11, 16, 24, rnd.randrange(4, 60)])
                elif a == 0:
                    dpin, ipin, cpin = rnd.randrange(20), rnd.randrange(20), rnd.randrange(20)
                    imm = dpin | ipin << 5 | cpin << 10 | (rnd.random() < 0.4) << 15
                elif a == 7:
                    imm = rnd.randrange(64) | rnd.randrange(8) << 8
            if op in ("PUSH", "PULL", "BQE"):
                q = 4 if rnd.random() < 0.75 else rnd.randrange(8)
                imm = ((imm & ~(7 << 9)) | q << 9) if op == "BQE" else ((imm & ~7) | q)
            if op in ("LDM", "STM"):
                imm = (imm & ~(0x1FF << 1)) | (rnd.randrange(512) << 1)
            if op == "CAP":
                imm = rnd.randrange(512)
            if op in ("BTZ", "TWAIT", "WAITP", "RX", "TRX", "GETS") and rnd.random() < 0.5:
                # timer edge cases: a small TSET just before a timer-sensitive instruction
                k = rnd.randrange(4)
                lines.append(f".word 0x{isa.encode('TSET', rnd.choice([0, 0, 1]), 0, 0, k):08x}")
                used += 1
            lines.append(f".word 0x{isa.encode(op, d, a, b, imm):08x}")
            used += 1
        lines.append(f".word 0x{isa.encode('JMP', 0, 0, 0, base):08x}")
    return "\n".join(lines) + "\n" + "".join(f".entry {t} t{t}\n" for t in range(4))


DMEM_INIT = {}                     # address -> word, loaded into data memory before cycle 0
FEED_AT = {}                       # cycle -> (thread, [words]): host words sent from that cycle on
PULL_DOWN = 0                      # pins whose bus rests low (SDI-12)


def scenario(name, rnd):
    """Returns (program, devices, host feeds {t: [words]}); may fill DMEM_INIT."""
    if name == "random":
        prog = assemble(text=random_program(rnd))
        devs = [Noise(rnd, range(0, 13), rate=rnd.choice([5, 20, 60]))]
        feeds = {t: [rnd.randrange(65536) if rnd.random() < 0.5 else rnd.randrange(64)
                     for _ in range(rnd.randrange(20, 200))] for t in range(4)}
        return prog, devs, feeds
    if name == "uart":
        cpb = rnd.choice([12, 16, 23])
        data = [rnd.randrange(256) for _ in range(12)]
        prog = assemble(os.path.join(EX, "uart.s"))
        devs = [dv.Wire(2, 8), dv.UartMonitor(2, cpb)]
        return prog, devs, {0: [cpb] + data, 1: [cpb]}
    if name == "spi":
        mode = rnd.randrange(4)
        prog = assemble(os.path.join(EX, "spi.s"))
        devs = [dv.SpiTarget(3, 14, 15, 8, mode=mode)]
        txn = [rnd.randrange(256) for _ in range(5)]
        return prog, devs, {0: [rnd.choice([8, 10, 13]), mode, len(txn)] + txn}
    if name == "i2c":
        prog = assemble(os.path.join(EX, "i2c.s"))
        devs = [dv.I2CTarget(0, 1, 0x50, stretch=rnd.choice([0, 20]))]
        return prog, devs, {0: [40, (0x50 << 1) | (3 << 8), 0x10, 0xAB, 0xCD,
                                (0x50 << 1) | (1 << 8) | 0x8000, 0x10, (0x50 << 1) | 1 | (2 << 8)]}
    if name == "bridge":
        prog = assemble(os.path.join(EX, "bridge.s"))
        devs = [dv.UartDriver(8, 40, [0x4C, 0x4F, 0x4F], start=500, gap=2),
                dv.SpiTarget(3, 14, 15, 9, mode=0), dv.I2CTarget(0, 1, 0x50, stretch=15)]
        return prog, devs, {0: [40], 1: [12], 3: [48]}
    if name == "usb":
        prog = assemble(os.path.join(EX, "usb_phy.s"))
        devs = [dv.Wire(16, 9)]
        data = [0x80] + [rnd.randrange(256) for _ in range(8)]
        return prog, devs, {1: [24], 0: [24] + data}
    if name == "crc":
        prog = assemble(os.path.join(EX, "crc.s"))
        return prog, [], {0: [0x1021, 0, 16, 0, 0xFFFF, 1 | (1 << 11), 9] + list(b"123456789")}
    if name == "ws2812":
        prog = assemble(os.path.join(EX, "ws2812.s"))
        n = rnd.randrange(2, 6)
        for i in range(n):
            DMEM_INIT[16 + i] = rnd.randrange(1 << 24)
        return prog, [dv.WS2812Chain(18, n)], {0: [14, 16, n, 16, 1]}
    if name == "onewire":
        prog = assemble(os.path.join(EX, "onewire.s"))
        rom = [rnd.randrange(256) for _ in range(7)]
        rom.append(dv.crc8_dallas(rom))
        dev = dv.OneWireDevice(4, rom, hold_us=rnd.choice([15, 30]))
        return prog, [dev], {0: [0x100, 0x233] + [0x300] * 8 + [0x100, 0x2CC, 0x244]}
    if name == "replay":
        prog = assemble(os.path.join(EX, "replay.s"))
        cpb = rnd.choice([12, 23, 40])
        drv = dv.UartDriver(8, cpb, [rnd.randrange(256) for _ in range(3)], start=300, gap=2)
        FEED_AT[drv.end + 400] = (0, [0x200, 0x300, 2, rnd.randrange(0, 40)])
        return prog, [drv, dv.UartMonitor(2, cpb)], {0: [0x100]}
    # protocols added in firmware after the RTL was frozen (sw/tests/test_protocols2.py); bit
    # rates that come from the host are lowered here so a frame fits in an RTL run
    if name == "nec":
        prog = assemble(os.path.join(EX, "nec.s"))
        return prog, [], {0: [0, rnd.randrange(65536)]}         # one whole frame
    if name == "wiegand":
        prog = assemble(os.path.join(EX, "wiegand.s"))
        return prog, [], {0: [rnd.randrange(256), rnd.randrange(65536)]}
    if name == "dshot":
        prog = assemble(os.path.join(EX, "dshot.s"))
        return prog, [], {0: [7] + [rnd.randrange(4096) for _ in range(4)]}
    if name == "dmx512":
        prog = assemble(os.path.join(EX, "dmx512.s"))
        n = rnd.randrange(1, 9)
        for i in range(n // 4 + 1):
            DMEM_INIT[64 + i] = rnd.randrange(1 << 32)
        return prog, [], {0: [133, 64, n]}
    if name == "lin":
        prog = assemble(os.path.join(EX, "lin.s"))
        frames = [(rnd.randrange(64), [rnd.randrange(256) for _ in range(rnd.choice([0, 2, 8]))]) for _ in range(2)]
        return prog, [], {0: [40] + [x for i, d in frames for x in [i, len(d), *d]]}
    if name == "modbus":
        prog = assemble(os.path.join(EX, "modbus.s"))
        reqs = [[rnd.randrange(256) for _ in range(rnd.randrange(2, 7))] for _ in range(2)]
        return prog, [], {0: [40] + [x for r in reqs for x in [len(r), *r]]}
    if name == "can":
        prog = assemble(os.path.join(EX, "can.s"))
        frames = [(rnd.randrange(2048), [rnd.randrange(256) for _ in range(rnd.randrange(9))]) for _ in range(2)]
        frames.append((0, [0] * 8))                       # long runs: stuff bits
        return prog, [dv.CanNode(1, 40, ack=rnd.random() < 0.7)], \
            {0: [40] + [x for i, d in frames for x in [i, len(d), *d]]}
    if name == "ps2kbd":
        prog = assemble(os.path.join(EX, "ps2kbd.s"))
        return prog, [dv.Inhibit(3, rnd.randrange(100, 3000))], {0: [100] + [rnd.randrange(256) for _ in range(3)]}
    if name == "quadrature":
        prog = assemble(os.path.join(EX, "quadrature.s"))
        q = dv.Quadrature(9, 10, [rnd.choice([1, 1, -1]) for _ in range(150)], rnd.choice([12, 30, 50]))
        FEED_AT[q.end // 2] = (0, [0])
        FEED_AT[q.end + 100] = (0, [0x8000, 0])
        return prog, [q], {0: []}
    # the third batch: debug ports, LOOM as a target, SBUS/MIDI, lighting, sensors, IR, servos
    if name == "swd":
        prog = assemble(os.path.join(EX, "swd.s"))
        return prog, [dv.SwdTarget(13, 0, wait_first=rnd.randrange(2))], \
            {0: [8, 0x100, 0b0010, 0b1000, 0xF0, 0, 0b1111, 0b1110, 0b0100, 0, 0x5000, 0b0110]}
    if name == "jtag":
        prog = assemble(os.path.join(EX, "jtag.s"))
        taps = [dv.JtagTap(rnd.randrange(2, 7), rnd.choice([None, rnd.randrange(1 << 31) << 1 | 1]))
                for _ in range(rnd.randrange(1, 4))]
        n = sum(t_.irlen for t_ in taps)
        return prog, [dv.JtagChain(14, 15, 16, 8, taps)], \
            {0: [8, 0x100, 0x200 | min(n, 16), rnd.randrange(65536), 0x300 | 20, rnd.randrange(65536), 15]}
    if name == "i2c_target":
        prog = assemble(os.path.join(EX, "i2c_target.s"))
        for i in range(0x100, 0x120):
            DMEM_INIT[i] = rnd.randrange(256)
        ctl = dv.I2CController(6, 7, 400, [("w", 0x42, [3, rnd.randrange(256), rnd.randrange(256)]),
                                           ("w", 0x11, [1]), ("wr", 0x42, [2], 3)])
        return prog, [ctl], {0: [0x42]}
    if name == "spi_target":
        prog = assemble(os.path.join(EX, "spi_target.s"))
        for i in range(0x100, 0x180):
            DMEM_INIT[i] = rnd.randrange(256)
        ctl = dv.SpiController(8, 9, 10, 13, 250, [[0x05, rnd.randrange(256), rnd.randrange(256)],
                                                    [0x84, 0, 0, 0], [0xFF, 0, 0]], gap_us=5)
        return prog, [ctl], {0: []}
    if name == "sbus":
        prog = assemble(os.path.join(EX, "sbus.s"))
        frames = [(12000 + i * 50000, dv.sbus_frame([rnd.randrange(2048) for _ in range(16)],
                                                    failsafe=i)) for i in range(2)]
        s = dv.SerialSender(11, 120, frames, parity="even", stop=2, invert=True,
                            corrupt={(1, rnd.randrange(25)): "parity"})
        return prog, [s], {0: [120]}            # 120 cycles per bit leaves time between bytes
    if name == "midi":
        prog = assemble(os.path.join(EX, "midi.s"))
        stream = [0x90, 60, 100, 62, 0xF8, 101, 0xC3, 5, 7, 0xF0, 1, 0xF7, 0xB0, 7, 127, 0xF6]
        msgs = [rnd.choice([0x90, 0x80]) << 8 | rnd.randrange(128) for _ in range(4)]
        return prog, [dv.SerialSender(12, 40, [(2000, stream)])], \
            {0: [40], 1: [40] + [x for v in msgs for x in (v, rnd.randrange(128))]}
    if name == "dali":
        prog = assemble(os.path.join(EX, "dali.s"))
        g = dv.DaliGear(2, 200, addr=5, level=rnd.randrange(256))
        return prog, [g], {0: [400, 50, (5 << 1 | 1) << 8 | 0xA0, (5 << 1 | 1) << 8 | 0x91]}
    if name == "sent":
        prog = assemble(os.path.join(EX, "sent.s"))
        return prog, [], {0: [10, rnd.randrange(4096), rnd.randrange(4096)]}
    if name == "rc5":
        prog = assemble(os.path.join(EX, "rc5.s"))
        return prog, [], {0: [rnd.randrange(2) << 15 | rnd.randrange(32) << 8 | rnd.randrange(128)]}
    if name == "sirc":
        prog = assemble(os.path.join(EX, "sirc.s"))
        return prog, [], {0: [rnd.randrange(32) << 8 | rnd.randrange(128)]}
    if name == "sdi12":
        global PULL_DOWN
        prog = assemble(os.path.join(EX, "sdi12.s"))
        PULL_DOWN = 1 << 1
        return prog, [dv.Sdi12Sensor(1, "0")], {0: [27778, ord("?"), ord("!")]}
    if name == "dht22":
        prog = assemble(os.path.join(EX, "dht22.s"))
        return prog, [dv.Dht22(5, rnd.randrange(1000), rnd.randrange(-400, 800),
                               bad_checksum=rnd.random() < 0.3)], {0: [1]}
    if name == "sr04":
        prog = assemble(os.path.join(EX, "sr04.s"))
        return prog, [dv.HcSr04(14, 11, rnd.randrange(20, 300))], {0: [48, 1]}
    if name == "servo":
        prog = assemble(os.path.join(EX, "servo.s"))
        return prog, [], {t_: [rnd.randrange(500, 2500)] for t_ in range(4)}
    # the held-out draw (sw/oracles/held_out.md): DSI, I2S, SD card, AVR PDI
    if name == "dsi":
        prog = assemble(os.path.join(EX, "dsi.s"))
        return prog, [], {0: [400] + [rnd.randrange(256) for _ in range(3)]}
    if name == "i2s":
        prog = assemble(os.path.join(EX, "i2s.s"))
        for i in range(6):
            DMEM_INIT[0x100 + i] = rnd.randrange(1 << 32)
        return prog, [], {0: [rnd.choice([16, 32]), 6, 2]}
    if name == "nes":
        from loom.devices import NesPad
        pr = [rnd.randrange(256) for _ in range(4)]
        return assemble(os.path.join(EX, "nes.s")), [NesPad(14, 15, 8, pr)], {0: [400, 1, 1, 1, 1]}
    if name == "tdm":
        for i in range(8):
            DMEM_INIT[0x100 + i] = rnd.randrange(1 << 32)
        return assemble(os.path.join(EX, "tdm.s")), [], {0: [rnd.choice([8, 12, 16]), 2, 2]}
    if name == "mdio":
        from loom.devices import MdioPhy
        regs = {i: rnd.randrange(1 << 16) for i in range(8)}
        cmds = [1 << 5 | 2, 1 << 5 | 3, 0x400 | 1 << 5 | 4, rnd.randrange(1 << 16), 1 << 5 | 4, 3 << 5 | 1]
        return assemble(os.path.join(EX, "mdio.s")), [MdioPhy(14, 0, 1, regs)], {0: [16] + cmds}
    if name == "microwire":
        from loom.devices import Eeprom93C46
        ee = Eeprom93C46(14, 15, 16, 8, [rnd.randrange(1 << 16) for _ in range(64)], busy_cycles=3000)
        return assemble(os.path.join(EX, "microwire.s")), [ee], {0: [34, 5, 0x107, 0xBEEF, 7]}
    if name == "cec":
        from loom.devices import CecFollower
        return assemble(os.path.join(EX, "cec.s")), [CecFollower(0, 0)], {0: [0x40 | 1 << 8, 0x04, 0x45]}
    if name == "rc6":
        return assemble(os.path.join(EX, "rc6.s")), [], {0: [rnd.randrange(1 << 16), 1]}
    if name == "usbpd":
        return assemble(os.path.join(EX, "usb_pd.s")), [], {0: [56, 0x0041, 0x1161, 0x912C, 0x2601]}
    if name == "usbtx":
        prog = assemble(os.path.join(EX, "usb_tx.s"))
        for i in range(20):
            DMEM_INIT[0x100 + i] = rnd.choice([0xFFFFFFFF, 0x7F7F7F7F, rnd.randrange(1 << 32)])
        low = rnd.randrange(2)
        brd = rnd.choice([24, 22]) if low else rnd.choice([3, 4])
        hdr = [rnd.choice([0xC3, 0x4B]) | rnd.randrange(0, 70) << 8 | 0x8000, 0xD2,
               0x69 | 2 << 8, 0xC3 | 0x8000, 0x4B | rnd.randrange(1, 9) << 8 | 0x8000]
        return prog, [], {0: [brd, low] + hdr}
    if name in ("eth10", "eth10idle"):
        prog = assemble(os.path.join(EX, "eth10_tx.s"))
        for i in range(48):
            DMEM_INIT[0x100 + i] = rnd.randrange(1 << 32)
        if name == "eth10idle":                 # link pulses only
            return prog, [], {0: [2]}
        return prog, [], {0: [rnd.choice([2, 4]), rnd.randrange(60, 190), rnd.randrange(60, 120)]}
    if name == "sdcard":
        prog = assemble(os.path.join(EX, "sdcard.s"))
        seq = [0x8000, 0, 0, 0, 8 | 1 << 8, 0, 0x1AA, 55 | 1 << 8, 0, 0, 41 | 3 << 8, 0x4030, 0,
               55 | 1 << 8, 0, 0, 41 | 3 << 8, 0x4030, 0, 2 | 2 << 8, 0, 0, 3 | 1 << 8, 0, 0]
        return prog, [dv.SdCard(14, 0)], {0: [20] + seq}
    if name == "avr_pdi":
        prog = assemble(os.path.join(EX, "avr_pdi.s"))
        seq = [0, 2, 0xC2, 0x05, 9, 0xE0] + dv.AvrPdi.NVM_KEY + [1 | 1 << 8, 0x80,
               5 | 1 << 8, 0x0C, 0x90 + rnd.randrange(3), 0x00, 0x00, 0x01]
        return prog, [dv.AvrPdi(14, 0)], {0: [20] + seq}
    if name == "capture":
        src = open(os.path.join(HERE, "..", "sw", "tests", "test_system.py")).read()
        text = src.split('CAPTURE = """')[1].split('"""')[0]
        prog = assemble(text=text)
        drv = dv.UartDriver(8, 37, [0x48, 0x69], start=100, gap=1)
        return prog, [drv], {0: []}
    # directed scenarios added after mutation testing showed these paths were never exercised
    if name == "usbdrift":                    # receiver 8 % slower than the sender: RESYNC works
        prog = assemble(os.path.join(EX, "usb_phy.s"))
        data = [0x80] + [rnd.randrange(256) for _ in range(8)] + [0xFF, 0xFF]
        return prog, [dv.Wire(16, 9)], {1: [26], 0: [24] + data}
    if name == "events":                      # EVWAIT / EVSET / EVCLR handshake, both levels
        prog = assemble(text="""
.entry 0 a
.entry 1 b
a:   li    r1, 0
la:  evwait 0
     evclr 0
     add   r1, r1, 1
     push  HOST, r1
     evset 1
     evwait 2, 0
     jmp   la
b:   li    r2, 6
lb:  wait  23
     evset 2
     evset 0
     evwait 1
     evclr 1
     evclr 2
     djnz  r2, lb
     li    r3, 0x8000
     push  HOST, r3
hb:  jmp   hb
""")
        return prog, [], {}
    if name == "replay1":                     # record and replay edges 1-3 cycles apart
        prog = assemble(os.path.join(EX, "replay.s"))
        drv = dv.UartDriver(8, 1, [rnd.randrange(256) for _ in range(6)], start=300, gap=rnd.randrange(1, 4))
        FEED_AT[drv.end + 400] = (0, [0x200, 0x300, 2, 0])
        return prog, [drv], {0: [0x100]}
    if name == "capidle":
        # capture that sees no change for more than 65,535 cycles: overflow entries
        prog = assemble(text="""
.entry 0 go
go:  li    r1, 0xFFFF
     cap   r1, 0
w:   gets  r3, CYC_HI
     bne   r3, 2, w                ; until cycle 131072
     capstop
     gets  r4, CAPPTR
     push  HOST, r4
     li    r5, 0
rd:  ldm   r6, r5, 0, 0
     push  HOST, r6
     ldm   r6, r5, 0, 1
     push  HOST, r6
     add   r5, r5, 1
     blt   r5, r4, rd
     halt
""")
        drv = dv.UartDriver(8, 50, [0x5A], start=rnd.randrange(60000, 80000))
        return prog, [drv], {0: []}
    raise SystemExit("unknown scenario " + name)


def main(name, seed, cycles, outdir):
    rnd = random.Random(seed)
    prog, devs, feeds = scenario(name, rnd)
    os.makedirs(outdir, exist_ok=True)
    words = prog.words + [0] * (isa.PMEM - len(prog.words))
    with open(os.path.join(outdir, "prog.hex"), "w") as f:
        f.write("".join(f"{w:08x}\n" for w in words))
    m = Loom(words, prog.entries, devices=devs)
    m.pullup &= ~PULL_DOWN
    for a, v in DMEM_INIT.items():
        m.dmem[a] = v
    with open(os.path.join(outdir, "dmem.hex"), "w") as f:
        f.write("".join(f"{m.dmem[a]:08x}\n" for a in range(isa.DMEM)))
    mask = sum(1 << t for t in prog.entries) or 1
    capture_stop_at = cycles // 2 if name == "capture" else None
    with open(os.path.join(outdir, "setup.txt"), "w") as f:
        f.write(" ".join(f"{prog.entries.get(t, 0):x}" for t in range(4))
                + f" {PRELUDE:x} {mask:x} {cycles:x}\n")
    pend = {t: list(v) for t, v in feeds.items()}
    pushes = {}                    # cycle -> (t, word) pushed between step c-1 and step c
    hout = {t: [] for t in range(4)}
    rows = []
    for c in range(cycles):
        if c == PRELUDE:
            m.start(mask)
        if capture_stop_at and c == capture_stop_at:
            pend[0] = [1]
        if c in FEED_AT:
            t_, w_ = FEED_AT[c]
            pend.setdefault(t_, []).extend(w_)
        # host pump before step c: at most one push per cycle (one host port); none before
        # cycle 1, because the RTL replays a push in the cycle before the model sees it
        for t in range(4):
            if c >= 1 and pend.get(t) and m.host_push(t, pend[t][0]):
                pushes[c] = (t, pend[t].pop(0))
                break
        for t in range(4):
            while True:
                v = m.host_pop(t)
                if v is None:
                    break
                hout[t].append(v)
        m.step()
        rows.append([m.trace[-1], m.vis_out & 0xFFFFF, m.vis_oe & 0xFFFFF, m._ex])
    for t in range(4):
        hout[t] += list(m.th[t].hout)
    with open(os.path.join(outdir, "cyc.txt"), "w") as f:
        for c, (lvl, vo, ve, ex) in enumerate(rows):
            # the RTL host port acts during cycle c for what the model pumped before c+1
            push = pushes.get(c + 1)
            ps = f"1 {push[0]:x} {push[1]:04x}" if push else "0 0 0000"
            exs = f"{ex[0]:x} {ex[1]:x} {ex[2]:03x} {ex[3]:x}" if ex else "0 0 000 0"
            f.write(f"{lvl:05x} {ps} {vo:05x} {ve:05x} {exs}\n")
    with open(os.path.join(outdir, "hout.txt"), "w") as f:
        for t in range(4):
            f.write("".join(f"{t:x} {v:04x}\n" for v in hout[t]))
    with open(os.path.join(outdir, "regs.txt"), "w") as f:
        f.write("".join(f"{m.th[i // 8].r[i % 8]:04x}\n" for i in range(32)))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4])
