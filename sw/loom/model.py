"""Cycle-exact golden model of the LOOM protocol processor.

Every rule here is written down in docs/isa.md; the RTL must match this model
cycle for cycle on the protocol pins.

Order of work inside one clock cycle c:
  1. resolve pin levels from what the chip and the external devices drove at the end of c-1
  2. external devices observe the levels and decide their drive for c+1
  3. thread (c mod NT) executes one slot           (reads synchronised inputs = level(c-2))
  4. every line-coding unit (LCU) steps            (same synchronised inputs)
  5. capture / replay engine steps
  6. visible outputs for c+1 are computed (pin registers + LCU and replay overlays)
  7. the input synchroniser shifts
"""
from collections import deque
from . import isa
from .isa import (NT, PMEM, DMEM, NPINS, NQ, QDEPTH, HDEPTH, SYNC, HOSTQ,
                  M_MSB, M_CLK, M_CPOL, M_CPHA, M_CODE_SHIFT, M_STUFF_SHIFT, M_K_SHIFT,
                  M_CRC, M_ODD, M_ODC, M_STRETCH, M_INV, M_DIFF,
                  CODE_NRZ, CODE_NRZI, CODE_MAN, STUFF_OFF, STUFF_ONES, STUFF_EQUAL)

M16 = 0xFFFF


def bit(v, i):
    return (v >> i) & 1


class LCU:
    """Line-coding unit of one thread."""

    def __init__(self):
        self.pins = 0
        self.brd = 4
        self.mode = 0
        self.poly = 0
        self.init = 0
        self.crcw = 16
        self.crc = 0
        self.reset_line_state()
        self.hold = None          # (kind, txword, n) waiting to start
        self.active = False
        self.done_word = None     # received word of the last finished RX/TRX
        self.rxcont = False
        self.seamless = False
        self.resync = False
        self.rx_buf = None
        self.overrun = 0
        self.just_ended = False
        self.prev_sym = (1, 1)
        self.cur_sym = None
        self.queued = []          # thread actions from this cycle
        self.delayed = []         # thread actions from the previous cycle, applied now

    # --- thread side: config writes, requests and cancels reach the LCU one cycle later
    def q_cfg(self, idx, v):
        self.queued.append(("cfg", idx, v))

    def q_req(self, hold):
        self.queued.append(("req", hold))

    def q_cancel(self):
        self.queued.append(("cancel",))

    def pending(self):
        return bool(self.queued or self.delayed)

    def apply_delayed(self):
        acts, self.delayed, self.queued = self.delayed, self.queued, []
        for a in acts:
            if a[0] == "cfg":
                self.write_cfg(a[1], a[2])
            elif a[0] == "req":
                self.hold = a[1]
            else:
                self.abort()

    # --- configuration ----------------------------------------------------
    def reset_line_state(self):
        self.tx_level = 1         # NRZI line level (idle = 1)
        self.rx_level = 1
        self.tx_run = 0           # stuffing run length / last bit
        self.tx_last = 1
        self.rx_run = 0
        self.rx_last = 1
        self.stuff_err = 0

    def write_cfg(self, idx, v):
        if idx == isa.CFG_PINS:
            self.pins = v
        elif idx == isa.CFG_BRD:
            self.brd = max(2, v)
        elif idx == isa.CFG_MODE:
            self.mode = v
            self.reset_line_state()
            self.abort()                         # writing MODE cancels any transfer
        elif idx == isa.CFG_POLY_LO:
            self.poly = (self.poly & 0xFFFF0000) | v
        elif idx == isa.CFG_POLY_HI:
            self.poly = (self.poly & 0xFFFF) | (v << 16)
        elif idx == isa.CFG_INIT_LO:
            self.init = (self.init & 0xFFFF0000) | v
            self.crc = self.init & self.crc_mask()
        elif idx == isa.CFG_INIT_HI:
            self.init = (self.init & 0xFFFF) | (v << 16)
        elif idx == isa.CFG_CRCW:            # AUX: [5:0] CRC width, [8] continuous RX
            self.crcw = max(1, min(32, v & 63))
            self.rxcont = bool(v >> 8 & 1)
            self.seamless = bool(v >> 9 & 1)
            self.resync = bool(v >> 10 & 1)
            self.rx_buf = None
            self.overrun = 0

    def abort(self):
        self.active = False
        self.hold = None
        self.just_ended = False

    def crc_mask(self):
        return (1 << self.crcw) - 1

    @property
    def dout(self):
        return self.pins & 31

    @property
    def din(self):
        return (self.pins >> 5) & 31

    @property
    def ck(self):
        return (self.pins >> 10) & 31

    def m(self, flag):
        return bool(self.mode & flag)

    @property
    def code(self):
        return (self.mode >> M_CODE_SHIFT) & 3

    @property
    def stuff(self):
        return (self.mode >> M_STUFF_SHIFT) & 3

    @property
    def K(self):
        return (self.mode >> M_K_SHIFT) & 7

    def busy(self):
        return self.active or self.hold is not None

    # --- data path helpers ---------------------------------------------------
    def crc_bit(self, b):
        if not self.m(M_CRC):
            return
        top = (self.crc >> (self.crcw - 1)) & 1
        self.crc = (self.crc << 1) & self.crc_mask()
        if top ^ b:
            self.crc ^= self.poly & self.crc_mask()

    def word_bits(self, w, n):
        if self.m(M_MSB):
            return [bit(w, n - 1 - i) for i in range(n)]
        return [bit(w, i) for i in range(n)]

    def stuff_due_tx(self):
        if self.stuff not in (STUFF_ONES, STUFF_EQUAL) or self.K == 0:   # 3 = reserved = off
            return False
        return self.tx_run >= self.K

    def emit_tx(self, b, is_stuff):
        """Track the stuffing run for an emitted bit and return its line symbol(s)."""
        if self.stuff == STUFF_ONES:
            self.tx_run = self.tx_run + 1 if (b == 1 and not is_stuff) else 0
        elif self.stuff == STUFF_EQUAL:
            if b == self.tx_last:
                self.tx_run += 1
            else:
                self.tx_run = 1
            self.tx_last = b
        if self.code == CODE_NRZI:
            if b == 0:
                self.tx_level ^= 1
            return (self.tx_level, self.tx_level)
        if self.code == CODE_MAN:
            return (b ^ 1, b)
        return (b, b)

    # --- starting a transfer ---------------------------------------------------
    def start(self):
        kind, w, n = self.hold[:3]
        noedge = len(self.hold) > 3 and self.hold[3]
        self.hold = None
        self.active = True
        self.kind = kind                      # 'tx', 'rx', 'trx'
        self.tx_bits = self.word_bits(w, n) if kind != "rx" else []
        if kind == "eop":                     # USB end of packet: SE0, SE0, J (see finish)
            self.tx_bits = [0, 0, 1]
            self.tx_level, self.tx_run, self.tx_last = 1, 0, 1   # the line is idle (J) after it
        self.n = n
        self.rx_word = 0
        self.rx_count = 0
        self.off = 0
        self.first = True
        self.contig = self.just_ended
        self.wait_edge = bool(self.pins >> 15 & 1) and kind not in ("tx", "eop") and not noedge
        self.estart_xfer = self.wait_edge
        self.dp_prev = None
        self.edge_prev = None
        self.next_bit()

    def next_bit(self):
        """Choose the symbol for the bit that starts now."""
        self.cur_is_stuff = False
        if self.kind == "rx":
            self.cur_sym = None
            self.cur_data = None
            return
        if self.kind == "eop":
            b = self.tx_bits.pop(0)
            self.cur_data = b
            self.cur_sym = (b, b)                 # 0 = SE0 (both pins low), 1 = J
            return
        if self.stuff_due_tx():
            b = 0 if self.stuff == STUFF_ONES else self.tx_last ^ 1
            self.cur_is_stuff = True
            if self.stuff == STUFF_ONES:
                self.tx_run = 0
        else:
            b = self.tx_bits.pop(0)
            self.crc_bit(b)
        self.cur_data = b
        self.cur_sym = self.emit_tx(b, self.cur_is_stuff)

    def tx_finished(self):
        """True when no more TX bits remain (including a trailing stuff bit)."""
        return not self.tx_bits and not self.stuff_due_tx()

    # --- one clock cycle ---------------------------------------------------------
    def step(self, sync_level):
        """Advance one cycle.  Returns the overlay {pin: (out, oe)} that becomes visible
        on the pins in the next cycle."""
        self.apply_delayed()
        if not self.active and self.hold is not None:
            self.start()
        if not self.active:
            self.just_ended = False
            return {}
        brd = self.brd
        h, q = brd >> 1, brd >> 2
        clocked = self.m(M_CLK)
        inv = 1 if self.m(M_INV) else 0
        if self.wait_edge:
            # ESTART: bit timing begins at the first falling edge of din.  The edge is seen
            # SYNC cycles late, and sampling also reads inputs SYNC cycles late, so calling
            # this cycle offset 0 puts every sample exactly at the bit centre.
            lvl = bit(sync_level, self.din) ^ inv
            prev, self.edge_prev = self.edge_prev, lvl
            if not (prev == 1 and lvl == 0):
                self.just_ended = False
                return {}
            self.wait_edge = False
            self.off = 0
        if self.kind == "rx" and self.resync and not clocked and self.code != CODE_MAN:
            # re-align the bit phase on every data edge (edges sit on bit boundaries)
            lvl = bit(sync_level, self.din) ^ inv
            prev, self.dp_prev = self.dp_prev, lvl
            if prev is not None and lvl != prev and self.off != 0:
                if self.off < h:
                    self.off = 0                   # edge came late: restart this bit
                else:                              # edge came early: this bit is over
                    self.off = 0
                    if self.bit_end_rx_early():
                        self.finish()
                        return {}
        off = self.off
        ov = {}

        if clocked:
            cpol = 1 if self.m(M_CPOL) else 0
            first_half = off < h
            if self.m(M_CPHA):
                lvl = (cpol ^ 1) if first_half else cpol
            else:
                lvl = cpol if first_half else cpol ^ 1
            ov[self.ck] = self.drive(lvl, self.m(M_ODC))

        if self.kind != "rx":
            if clocked:
                # data changes a quarter bit after the bit starts (hold time after the clock edge)
                if off >= q:
                    sym = self.cur_sym[0]
                elif self.first and not self.contig:
                    sym = None
                else:
                    sym = self.prev_sym[0]
            else:
                sym = self.cur_sym[0] if off < h else self.cur_sym[1]
            if sym is not None and self.kind == "eop" and sym == 0:
                ov[self.ck] = self.drive(0, self.m(M_ODC))       # SE0: both pins low
                ov[self.dout] = self.drive(0, self.m(M_ODD))
            elif sym is not None:
                if not clocked and self.m(M_DIFF):
                    # differential pair: the clock pin carries the complement (USB D-, TD-)
                    ov[self.ck] = self.drive(sym ^ inv ^ 1, self.m(M_ODC))
                ov[self.dout] = self.drive(sym ^ inv, self.m(M_ODD))

        sample_at = h + q if self.code == CODE_MAN else h
        advance = True
        if off == h and clocked and self.m(M_STRETCH) and not bit(sync_level, self.ck):
            advance = False                        # a target is stretching the clock
        if advance and off == sample_at and self.kind not in ("tx", "eop"):
            self.sample(bit(sync_level, self.din) ^ inv)
            if (self.kind == "rx" and self.estart_xfer and not self.seamless
                    and self.rx_count >= self.n and not self.rx_stuff_due()):
                self.finish()                      # ESTART receive ends at its last sample
                return ov
        if advance:
            self.off += 1
        self.just_ended = False
        if self.off >= brd:
            self.off = 0
            self.first = False
            if self.cur_sym is not None:
                self.prev_sym = self.cur_sym
            if self.bit_end():
                self.finish()
        return ov

    def finish(self):
        self.active = False
        self.just_ended = True
        if self.kind == "tx":
            # EOP (CPHA in an unclocked DIFF mode): when the last queued word ends, the pair
            # goes on with a USB end of packet: two bit times of SE0, then one of J
            if self.m(M_DIFF) and self.m(M_CPHA) and not self.m(M_CLK) and self.hold is None:
                self.hold = ("eop", 0, 3)
            return
        if self.kind == "eop":
            return
        if self.kind == "rx" and self.rxcont:
            if self.rx_buf is None:
                self.rx_buf = self.rx_word
            else:
                self.overrun = 1
            # re-arm at once; SEAMLESS keeps the bit clock running instead of waiting for an edge
            self.hold = ("rx", 0, self.n, self.seamless)
        else:
            self.done_word = self.rx_word

    def bit_end_rx_early(self):
        self.first = False
        return self.rx_count >= self.n and not self.rx_stuff_due()

    def bit_end(self):
        """End of a bit: returns True when the transfer is over, else picks the next bit."""
        if self.kind == "rx":
            done = self.rx_count >= self.n and not self.rx_stuff_due()
        else:
            done = self.tx_finished()
        if done:
            return True
        self.next_bit()
        return False

    def rx_stuff_due(self):
        if self.stuff not in (STUFF_ONES, STUFF_EQUAL) or self.K == 0:
            return False
        return self.rx_run >= self.K

    def sample(self, lvl):
        if self.kind == "trx":
            if self.cur_is_stuff:
                return
            b = lvl
            if self.code == CODE_NRZI:
                b = 1 if lvl == self.rx_level else 0
                self.rx_level = lvl
            self.shift_in(b)
            return
        # plain RX: decode then de-stuff
        if self.code == CODE_NRZI:
            b = 1 if lvl == self.rx_level else 0
            self.rx_level = lvl
        else:
            b = lvl
        if self.rx_stuff_due():
            expect = 0 if self.stuff == STUFF_ONES else self.rx_last ^ 1
            if b != expect:
                self.stuff_err = 1
            if self.stuff == STUFF_ONES:
                self.rx_run = 0
            else:
                self.rx_run = 1
                self.rx_last = b
            return
        if self.stuff == STUFF_ONES:
            self.rx_run = self.rx_run + 1 if b == 1 else 0
        elif self.stuff == STUFF_EQUAL:
            self.rx_run = self.rx_run + 1 if b == self.rx_last else 1
            self.rx_last = b
        self.crc_bit(b)
        self.shift_in(b)

    def shift_in(self, b):
        if self.rx_count >= self.n:
            return
        if self.m(M_MSB):
            self.rx_word = (self.rx_word << 1) | b
        else:
            self.rx_word |= b << self.rx_count
        self.rx_count += 1

    @staticmethod
    def drive(level, od):
        if od:
            return (0, 0) if level else (0, 1)     # release for 1, pull low for 0
        return (level, 1)


class Thread:
    def __init__(self, tid):
        self.tid = tid
        self.pc = 0
        self.r = [0] * 8
        self.link = 0
        self.timer = 0
        self.delay = 0
        self.running = False
        self.halted = False
        self.issued = False        # a blocking LCU instruction has started its transfer
        self.slots = 0
        self.lcu = LCU()
        self.hin = deque()         # host -> thread
        self.hout = deque()        # thread -> host
        self.retired = 0
        self.extra = 0


class Loom:
    def __init__(self, program=None, entries=None, devices=None, trace=True):
        self.pmem = [0] * PMEM
        self.dmem = [0] * DMEM
        self.th = [Thread(t) for t in range(NT)]
        self.chan = [deque() for _ in range(NQ)]
        self.events = 0
        self.out = 0               # pin output registers
        self.oe = 0                # pin output-enable registers
        self.vis_out = 0
        self.vis_oe = 0
        self.sync = [0xFFFFF] * SYNC   # sync[-1] is what instructions read
        self.level = 0xFFFFF
        self.cycle = 0
        self.devices = devices or []
        self.dev_drive = {}
        self.pullup = (1 << NPINS) - 1
        self.trace = [] if trace else None
        # capture / replay
        self.cap = None
        self.play = None
        self.capptr = 0
        self.capfull = False
        self.lcu_overlay = {}
        if program is not None:
            self.load(program, entries or {})

    # ------------------------------------------------------------------ host side
    def load(self, words, entries):
        for i, w in enumerate(words):
            self.pmem[i] = w
        for t, pc in entries.items():
            self.th[t].pc = pc

    def start(self, mask=(1 << NT) - 1):
        for t in range(NT):
            if mask >> t & 1:
                self.th[t].running = True
                self.th[t].halted = False

    def host_push(self, t, v):
        q = self.th[t].hin
        if len(q) >= HDEPTH:
            return False
        q.append(v & M16)
        return True

    def host_pop(self, t):
        q = self.th[t].hout
        return q.popleft() if q else None

    # ------------------------------------------------------------------ pins
    def resolve(self):
        lv = 0
        for p in range(NPINS):
            drives = []
            if p in isa.OUTPUT_ONLY:
                drives.append(bit(self.vis_out, p))
            elif p in isa.BIDIR and bit(self.vis_oe, p):
                drives.append(bit(self.vis_out, p))
            d = self.dev_drive.get(p)
            if d is not None:
                drives.extend(d)
            if 0 in drives:
                v = 0
            elif 1 in drives:
                v = 1
            else:
                v = bit(self.pullup, p)
            lv |= v << p
        return lv

    def set_dev_drives(self):
        dd = {}
        for dev in self.devices:
            for p, v in dev.drive().items():
                if v is not None:
                    dd.setdefault(p, []).append(v)
        self.dev_drive = dd

    # ------------------------------------------------------------------ main loop
    def step(self):
        c = self.cycle
        self.level = self.resolve()
        if self.trace is not None:
            self.trace.append(self.level)
        for dev in self.devices:
            dev.observe(c, self.level)
        self.set_dev_drives()
        s = self.sync[0]                      # level(c - SYNC)
        self._ex = None                       # (1, thread, pc, completed) for verification
        self.exec_slot(self.th[c % NT], s)
        overlays = {}
        for t in self.th:
            ov = t.lcu.step(s)
            for p, v in ov.items():
                overlays.setdefault(p, v)      # lower thread id wins
        self.capture_step(s)
        play_ov = self.replay_step()
        out, oe = self.out, self.oe
        for p, (o, e) in play_ov.items():
            out = (out & ~(1 << p)) | (o << p)
            oe = (oe & ~(1 << p)) | (e << p)
        for p, (o, e) in overlays.items():
            out = (out & ~(1 << p)) | (o << p)
            oe = (oe & ~(1 << p)) | (e << p)
        self.vis_out, self.vis_oe = out, oe
        self.sync = self.sync[1:] + [self.level]
        self.cycle += 1

    def run(self, cycles, until=None):
        for _ in range(cycles):
            self.step()
            if until is not None and until(self):
                return True
        return False

    # ------------------------------------------------------------------ capture / replay
    def capture_step(self, s):
        cap = self.cap
        if cap is None:
            return
        v = s & cap["mask"]
        cap["dt"] += 1
        if v != cap["last"] or cap["dt"] == M16:
            self.cap_write(v, cap["dt"])
            cap["last"] = v
            cap["dt"] = 0

    def cap_write(self, v, dt):
        if self.capptr >= DMEM:
            self.capfull = True
            self.cap = None
            return
        self.dmem[self.capptr] = (v << 16) | dt
        self.capptr += 1

    def replay_step(self):
        """Replay engine, written the way the hardware uses its one-port SRAM: one read per
        cycle, data one cycle after the read.
          issue: a read was issued this cycle (by PLAY)        -> rd
          rd:    the entry read last cycle is here
          count: waiting out an entry's time step
        PLAY in cycle e reads entry 0, which is applied in e+1.  Entry k is applied
        max(dt_k, 1) cycles after entry k-1."""
        pl = self.play
        if pl is None:
            return {}
        st = pl["state"]
        if st == "issue":
            pl["state"] = "rd"
        elif st == "rd":
            e = self.dmem[pl["ptr"]]             # = what the SRAM read last cycle returns
            if not pl["applied"]:
                self.replay_apply(e)
            else:
                dly = max(e & M16, 1)
                if dly == 1:
                    self.replay_apply(e)
                else:
                    pl["buf"], pl["wait"], pl["state"] = e, dly - 2, "count"
        elif st == "count":
            if pl["wait"] == 0:
                self.replay_apply(pl["buf"])
            else:
                pl["wait"] -= 1
        if not pl["applied"]:
            return {}
        return {p: (bit(pl["cur"], p), 1) for p in range(16) if pl["mask"] >> p & 1}

    def replay_apply(self, e):
        pl = self.play
        pl["cur"] = e >> 16
        pl["applied"] = True
        pl["left"] = (pl["left"] - 1) & M16
        pl["ptr"] = (pl["ptr"] + 1) % DMEM
        pl["state"] = "rd" if pl["left"] else "done"   # next read issued this cycle

    def play_seq(self):
        return self.play is not None and self.play["state"] in ("issue", "rd", "count")

    # ------------------------------------------------------------------ execution
    def exec_slot(self, t, s):
        if not t.running or t.halted:
            return
        t.slots += 1
        if t.timer > 0:
            t.timer -= 1
        if t.delay > 0:
            t.delay -= 1
            return
        w = self.pmem[t.pc % PMEM]
        f = isa.decode(w)
        pc0 = t.pc
        done, nxt = self.execute(t, f, s)
        self._ex = (1, t.tid, pc0 % PMEM, int(done))
        if done:
            t.pc = nxt % PMEM
            t.delay = f["d"] + t.extra
            t.extra = 0
            t.retired += 1

    def execute(self, t, f, s):
        """Returns (completed, next_pc).  Not completed = the thread stalls this slot."""
        op, a, b, imm, r = f["op"], f["a"], f["b"], f["imm"], t.r
        pc1 = t.pc + 1
        tgt = imm & 0x1FF
        lcu = t.lcu

        if op == "NOP":
            return True, pc1
        if op == "HALT":
            t.halted = True
            t.running = False
            return True, pc1
        if op == "LI":
            r[a] = imm
            return True, pc1
        if 0x08 <= isa.OPS[op][0] <= 0x17:
            x = r[b]
            y = imm if isa.OPS[op][0] < 0x10 else r[imm & 7]
            func = isa.ALU_FUNCS[isa.OPS[op][0] & 7]
            r[a] = alu(func, x, y)
            return True, pc1
        if op == "JMP":
            return True, tgt
        if op == "CALL":
            t.link = pc1
            return True, tgt
        if op == "RET":
            return True, t.link
        if op == "DJNZ":
            r[a] = (r[a] - 1) & M16
            return True, (tgt if r[a] else pc1)
        if op in ("BEQ", "BNE", "BLT", "BGE"):
            x, y = r[a], r[b]
            cond = {"BEQ": x == y, "BNE": x != y, "BLT": x < y, "BGE": x >= y}[op]
            return True, (tgt if cond else pc1)
        if op in ("BEQI", "BNEI"):
            k = imm >> 9
            cond = (r[a] == k) if op == "BEQI" else (r[a] != k)
            return True, (tgt if cond else pc1)
        if op in ("BBS", "BBC"):
            v = bit(r[a], (imm >> 9) & 15)
            return True, (tgt if v == (op == "BBS") else pc1)
        if op in ("BPS", "BPC"):
            v = bit(s, (imm >> 9) & 31)
            return True, (tgt if v == (op == "BPS") else pc1)
        if op == "BTZ":
            return True, (tgt if t.timer == 0 else pc1)
        if op == "BQE":
            qi = (imm >> 9) & 7
            q = t.hin if qi == HOSTQ else self.chan[qi & 3]
            return True, (tgt if not q else pc1)
        if op in ("PSET", "POE"):
            p, v = imm & 31, (imm >> 5) & 1
            if op == "PSET":
                self.out = (self.out & ~(1 << p)) | (v << p)
            else:
                self.oe = (self.oe & ~(1 << p)) | (v << p)
            return True, pc1
        if op in ("OUTP", "OEP", "INP"):
            base, width = imm & 31, ((imm >> 5) & 15) + 1
            msk = ((1 << width) - 1) << base
            if op == "INP":
                r[a] = (s >> base) & ((1 << width) - 1)
            elif op == "OUTP":
                self.out = (self.out & ~msk) | ((r[a] << base) & msk)
            else:
                self.oe = (self.oe & ~msk) | ((r[a] << base) & msk)
            return True, pc1
        if op == "WAITP":
            p, lvl, to = imm & 31, (imm >> 5) & 1, (imm >> 6) & 1
            if bit(s, p) == lvl or (to and t.timer == 0):
                return True, pc1
            return False, t.pc
        if op in ("WAIT", "WAITR"):
            t.extra = imm if op == "WAIT" else r[b]
            return True, pc1
        if op in ("TSET", "TSETR"):
            t.timer = imm if op == "TSET" else r[b]
            return True, pc1
        if op == "TWAIT":
            return (t.timer == 0), (pc1 if t.timer == 0 else t.pc)
        if op == "GETS":
            r[a] = self.gets(t, imm & 15, s)
            return True, pc1
        if op == "CFGI":
            lcu.q_cfg(a, imm)
            return True, pc1
        if op == "CFG":
            lcu.q_cfg(a, r[b])
            return True, pc1
        if op == "TX":
            if lcu.hold is not None:
                return False, t.pc
            lcu.q_req(("tx", r[b], (imm & 15) + 1))
            return True, pc1
        timeout = (op in ("RX", "TRX")) and bool(imm >> 4 & 1) and t.timer == 0
        if op == "RX" and lcu.rxcont:
            if lcu.rx_buf is not None:
                r[a] = lcu.rx_buf & M16
                lcu.rx_buf = None
                return True, pc1
            if timeout:
                lcu.q_cancel()
                return True, pc1
            if not lcu.busy():
                lcu.q_req(("rx", 0, (imm & 15) + 1))
            return False, t.pc
        if op in ("RX", "TRX"):
            if t.issued and not lcu.busy() and lcu.done_word is not None:
                r[a] = lcu.done_word & M16
                lcu.done_word = None
                t.issued = False
                return True, pc1
            if timeout:                          # give up: cancel the transfer, rd unchanged
                lcu.q_cancel()
                t.issued = False
                return True, pc1
            if not t.issued:
                if lcu.busy():
                    return False, t.pc
                kind = "rx" if op == "RX" else "trx"
                lcu.q_req((kind, r[b] if op == "TRX" else 0, (imm & 15) + 1))
                lcu.done_word = None
                t.issued = True
                return False, t.pc
            if lcu.busy() or lcu.done_word is None:
                return False, t.pc
            r[a] = lcu.done_word & M16
            lcu.done_word = None
            t.issued = False
            return True, pc1
        if op == "PUSH":
            qi = imm & 7
            q = t.hout if qi == HOSTQ else self.chan[qi & 3]
            if len(q) >= (HDEPTH if qi == HOSTQ else QDEPTH):
                return False, t.pc
            q.append(r[b])
            return True, pc1
        if op == "PULL":
            qi = imm & 7
            q = t.hin if qi == HOSTQ else self.chan[qi & 3]
            if not q:
                return False, t.pc
            r[a] = q.popleft()
            return True, pc1
        if op in ("EVSET", "EVCLR"):
            n = imm & 7
            self.events = (self.events | (1 << n)) if op == "EVSET" else (self.events & ~(1 << n))
            return True, pc1
        if op == "EVWAIT":
            n, lvl = imm & 7, (imm >> 3) & 1
            return (bit(self.events, n) == lvl), (pc1 if bit(self.events, n) == lvl else t.pc)
        if op in ("LDM", "STM"):
            if self.cap is not None or self.play_seq():
                return False, t.pc
            addr = (r[b] + ((imm >> 1) & 0x1FF)) % DMEM
            hsel = imm & 1
            if op == "LDM":
                r[a] = (self.dmem[addr] >> (16 * hsel)) & M16
            else:
                sh = 16 * hsel
                self.dmem[addr] = (self.dmem[addr] & ~(M16 << sh)) | (r[a] << sh)
            return True, pc1
        if op == "CAP":
            self.capptr = imm & 0x1FF
            self.capfull = False
            mask = r[b]
            v = s & mask
            self.play = None
            self.cap = dict(mask=mask, last=v, dt=0)
            self.cap_write(v, 0)
            return True, pc1
        if op == "CAPSTOP":
            self.cap = None
            self.play = None
            return True, pc1
        if op == "PLAY":
            self.cap = None
            self.play = dict(ptr=r[b] % DMEM, left=r[a], mask=imm, wait=0, cur=0, buf=0,
                             applied=False, state="issue" if r[a] else "done")
            return True, pc1
        raise ValueError("unknown op " + op)

    def gets(self, t, idx, s):
        if idx == isa.S_TID:
            return t.tid
        if idx == isa.S_TIMER:
            return t.timer
        if idx == isa.S_CRC_LO:
            return t.lcu.crc & M16
        if idx == isa.S_CRC_HI:
            return (t.lcu.crc >> 16) & M16
        if idx == isa.S_CAPPTR:
            return self.capptr
        if idx == isa.S_STATUS:
            return ((self.cap is not None) * isa.ST_CAP | self.play_seq() * isa.ST_PLAY
                    | self.capfull * isa.ST_CAPFULL | t.lcu.busy() * isa.ST_LCU_BUSY
                    | t.lcu.stuff_err * isa.ST_STUFF_ERR | t.lcu.overrun * isa.ST_RX_OVR)
        if idx == isa.S_PINS_LO:
            return s & M16
        if idx == isa.S_PINS_HI:
            return (s >> 16) & 15
        if idx == isa.S_CYC_LO:
            return self.cycle & M16
        if idx == isa.S_CYC_HI:
            return (self.cycle >> 16) & M16
        if idx == isa.S_EVENTS:
            return self.events
        return 0


def alu(func, x, y):
    if func == "ADD":
        return (x + y) & M16
    if func == "SUB":
        return (x - y) & M16
    if func == "AND":
        return x & y
    if func == "OR":
        return x | y
    if func == "XOR":
        return (x ^ y) & M16
    if func == "SHL":
        n = y & 31
        return (x << n) & M16 if n < 16 else 0
    if func == "SHR":
        n = y & 31
        return x >> n if n < 16 else 0
    if func == "REV":
        n = min(y & 31, 16)
        return sum(bit(x, i) << (n - 1 - i) for i in range(n))
    raise ValueError(func)
