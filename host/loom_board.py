# SPDX-FileCopyrightText: © 2026 Saniya Kureshi
# SPDX-License-Identifier: Apache-2.0
"""Drive LOOM from the Tiny Tapeout demo board (RP2350, MicroPython, ttboard SDK).

Copy this file and an assembled program (.json from `python3 -m loom.asm prog.s --json p.json`)
to the board, then:

    from loom_board import LoomBoard
    loom = LoomBoard()                 # selects tt_um_loom and starts its clock
    loom.load("uart.json")             # write program memory, set each thread's start address
    loom.run(0b0011)                   # start threads 0 and 1
    loom.push(0, [16, 0x48, 0x69])     # UART example: cycles per bit, then bytes to send
    print(loom.pop(1))                 # bytes the receiver thread got

The SPI host port is bit-banged on ui_in[0] (CS), ui_in[1] (SCK), ui_in[2] (MOSI) and
uo_out[0] (MISO), mode 0. LOOM oversamples SPI with its own clock, so SCK must stay below
clk/10; bit-banging from MicroPython is far slower than that.

The command encodings are plain functions (cmd_*, parse_*), so the same code is checked
against the RTL by test/test.py (test_board_script_commands).
"""

# ------------------------------------------------------------------ command encodings
def _be32(words):
    out = []
    for w in words:
        out += [(w >> 24) & 255, (w >> 16) & 255, (w >> 8) & 255, w & 255]
    return out


def cmd_write_prog(addr, words):
    return [0x01, addr >> 8, addr & 255] + _be32(words)


def cmd_write_dmem(addr, words):
    return [0x03, addr >> 8, addr & 255] + _be32(words)


def cmd_read_mem(data, addr, n):
    """data = True: data memory (04), False: program memory (02)."""
    return [0x04 if data else 0x02, addr >> 8, addr & 255, 0] + [0] * (4 * n)


def parse_read_mem(reply, n):
    d = reply[4:]
    return [(d[4 * i] << 24) | (d[4 * i + 1] << 16) | (d[4 * i + 2] << 8) | d[4 * i + 3]
            for i in range(n)]


def cmd_run(mask):
    return [0x10, mask & 15]


def cmd_set_pc(thread, pc):
    return [0x11, thread, pc >> 8, pc & 255]


def cmd_push(thread, words):
    out = [0x20, thread]
    for w in words:
        out += [(w >> 8) & 255, w & 255]
    return out


def cmd_pop(thread, n):
    return [0x21, thread, 0] + [0] * (3 * n)


def parse_pop(reply, n):
    out = []
    for i in range(n):
        v, hi, lo = reply[3 + 3 * i], reply[4 + 3 * i], reply[5 + 3 * i]
        if v & 1:
            out.append((hi << 8) | lo)
    return out


def cmd_status():
    return [0x30] + [0] * 7


def parse_status(reply):
    """run / halted: thread bit masks; hin / hout: words waiting in each thread's host FIFOs."""
    def counts(lo, hi):                 # one nibble per thread, threads 1|0 then 3|2
        return [lo & 7, (lo >> 4) & 7, hi & 7, (hi >> 4) & 7]
    return {"run": reply[1] & 15, "halted": reply[1] >> 4, "events": reply[2],
            "hin": counts(reply[3], reply[4]), "hout": counts(reply[5], reply[6]),
            "id": reply[7]}


def cmd_thread(thread):
    return [0x31, thread, 0] + [0] * 18


def parse_thread(reply):
    pc = (reply[3] << 8) | reply[4]
    return pc, [(reply[5 + 2 * i] << 8) | reply[6 + 2 * i] for i in range(8)]


def cmd_pins(out, oe):
    return [0x40, (out >> 16) & 255, (out >> 8) & 255, out & 255,
            (oe >> 16) & 255, (oe >> 8) & 255, oe & 255]


def cmd_events(set_mask, clear_mask):
    return [0x50, set_mask & 255, clear_mask & 255]


def load_json(path):
    """Read the assembler's .json output: (words, {thread: start address})."""
    import json
    with open(path) as f:
        p = json.load(f)
    return [int(w, 16) for w in p["words"]], {int(t): a for t, a in p["entries"].items()}


HDEPTH = 2          # words in each host FIFO


# ------------------------------------------------------------------ the board
class LoomBoard:
    def __init__(self, tt=None, clock_hz=25_000_000, project="tt_um_loom"):
        if tt is None:
            from ttboard.demoboard import DemoBoard
            from ttboard.mode import RPMode
            tt = DemoBoard.get()
            tt.mode = RPMode.ASIC_RP_CONTROL
            getattr(tt.shuttle, project).enable()
        self.tt = tt
        self.ui_high = 0            # levels the RP2350 drives on ui_in[7:3] (LOOM p8..p12)
        self.ui = 0b001             # CS high, SCK low, MOSI low
        self._ui(self.ui)
        if clock_hz:
            tt.clock_project_PWM(clock_hz)
        tt.reset_project(True)          # pulse the project's reset
        tt.reset_project(False)

    # pin access, kept in one place in case the SDK spells it differently
    def _ui(self, v):
        self.tt.ui_in.value = (self.ui_high << 3) | (v & 7)

    def _miso(self):
        return self.tt.uo_out.value & 1

    def inputs(self, p8_to_p12):
        """Drive LOOM's input pins p8..p12 (ui_in[7:3]) from the RP2350."""
        self.ui_high = p8_to_p12 & 31
        self._ui(self.ui)

    def xfer(self, out):
        """One SPI transaction (mode 0, MSB first). Returns the bytes LOOM sent back."""
        self._ui(0b000)             # CS low
        got = []
        for byte in out:
            v = 0
            for i in range(7, -1, -1):
                mosi = ((byte >> i) & 1) << 2
                self._ui(mosi)                      # data while SCK is low
                v = (v << 1) | self._miso()
                self._ui(mosi | 0b010)              # SCK rises: LOOM samples MOSI
            self._ui(mosi)                          # SCK low again
            got.append(v)
        self._ui(0b001)             # CS high
        return got

    # ---------------------------------------------------------------- operations
    def status(self):
        s = parse_status(self.xfer(cmd_status()))
        if s["id"] != 0x4C:
            raise RuntimeError("no LOOM answering: ID byte %02x" % s["id"])
        return s

    def stop(self):
        self.xfer(cmd_run(0))

    def run(self, mask):
        self.xfer(cmd_run(mask))

    def load(self, path_or_words, entries=None):
        """Stop all threads, write a program (a .json path, or words + entries), set PCs."""
        if isinstance(path_or_words, str):
            words, entries = load_json(path_or_words)
        else:
            words = path_or_words
        self.stop()
        for i in range(0, len(words), 32):          # 32 words per transaction
            self.xfer(cmd_write_prog(i, words[i:i + 32]))
        for t, pc in (entries or {0: 0}).items():
            self.xfer(cmd_set_pc(t, pc))
        return entries

    def write_dmem(self, addr, words):
        for i in range(0, len(words), 32):
            self.xfer(cmd_write_dmem(addr + i, words[i:i + 32]))

    def read_dmem(self, addr, n):
        return parse_read_mem(self.xfer(cmd_read_mem(True, addr, n)), n)

    def push(self, thread, words, timeout_ms=2000):
        """Send words to a thread, waiting for room: a push into a full FIFO would be lost."""
        import time
        t0 = time.ticks_ms()
        words = list(words)
        while words:
            free = HDEPTH - self.status()["hin"][thread]
            if free > 0:
                self.xfer(cmd_push(thread, words[:free]))
                words = words[free:]
            elif time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
                raise RuntimeError("thread %d is not taking words" % thread)

    def pop(self, thread, n=None, timeout_ms=1000):
        """Collect words from a thread: n words (waiting up to timeout_ms), or whatever is there."""
        import time
        t0 = time.ticks_ms()
        out = []
        while n is None or len(out) < n:
            k = self.status()["hout"][thread]
            if k:
                out += parse_pop(self.xfer(cmd_pop(thread, k)), k)
            elif n is None or time.ticks_diff(time.ticks_ms(), t0) > timeout_ms:
                break
        return out

    def thread(self, t):
        """(pc, [r0..r7]) of a thread, for debugging."""
        return parse_thread(self.xfer(cmd_thread(t)))

    def pins(self, out, oe):
        self.xfer(cmd_pins(out, oe))

    def events(self, set_mask=0, clear_mask=0):
        self.xfer(cmd_events(set_mask, clear_mask))


# ------------------------------------------------------------------ demos
def demo_uart(loom, cpb=16):
    """examples/uart.s with a wire from uio[2] (TX) to ui_in[3] (RX): bytes go round."""
    loom.load("uart.json")
    loom.run(0b11)
    loom.push(1, [cpb])
    loom.push(0, [cpb] + list(b"LOOM"))
    return bytes(loom.pop(1, 4))


def demo_ws2812(loom, colours, third=10):
    """examples/ws2812.s: a NeoPixel strip on uo_out[6]. third = clock cycles per third of a
    bit: 0.42 us, so 10 at 25 MHz and 14 at 33.3 MHz. colours = [(r, g, b), ...]"""
    loom.load("ws2812.json")
    loom.write_dmem(16, [(r << 16) | (g << 8) | b for r, g, b in colours])
    loom.run(0b1)
    loom.push(0, [third, 16, len(colours)])
    return loom.pop(0, 1) == [0x8000]


def demo_replay(loom, copies=3, gap_slots=1000):
    """examples/replay.s: record whatever arrives on ui_in[3] until you press Enter, then play
    it back on uio[2]. Returns the number of entries recorded."""
    loom.load("replay.json")
    loom.run(0b1)
    loom.push(0, [0x100])
    input("recording ui_in[3]; press Enter to stop ")
    loom.push(0, [0x200])
    n = loom.pop(0, 1)[0]
    loom.push(0, [0x300, copies, gap_slots])
    loom.pop(0, 1, timeout_ms=10000)
    return n


def demo_onewire(loom):
    """examples/onewire.s on uio[4] (4.7 kOhm pull-up): read a device's 64-bit ROM code.
    The example's timing is for a 33.3 MHz clock."""
    loom.load("onewire.json")
    loom.run(0b1)
    loom.push(0, [0x100])
    if loom.pop(0, 1) != [0]:
        return None                          # no presence pulse
    loom.push(0, [0x233] + [0x300] * 8)
    return loom.pop(0, 8, timeout_ms=2000)
