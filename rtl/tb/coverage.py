"""Run the vector generator with counters on the model's LCU paths (printed to stderr)."""
import collections, io, os, sys, contextlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sw"))
from loom import model
import gen_lcu_vectors as g

cov = collections.Counter()
L = model.LCU
orig = {k: getattr(L, k) for k in ("start", "finish", "sample", "next_bit", "abort", "step")}

def start(self):
    k = self.hold[0]
    cov["start_" + k] += 1
    if len(self.hold) > 3 and self.hold[3]: cov["rearm_seamless"] += 1
    if self.just_ended: cov["contiguous_start"] += 1
    if self.m(model.M_CLK): cov["clocked_" + k] += 1
    cov["code_%d" % self.code] += 1
    orig["start"](self)
    if self.wait_edge: cov["estart_wait"] += 1
def finish(self):
    cov["finish_" + self.kind] += 1
    if self.kind == "rx" and self.rxcont:
        cov["rxcont_word" if self.rx_buf is None else "overrun_event"] += 1
    orig["finish"](self)
def next_bit(self):
    orig["next_bit"](self)
    if self.cur_is_stuff: cov["tx_stuff_bit"] += 1
def sample(self, lvl):
    before = self.stuff_err
    due = self.kind == "rx" and self.rx_stuff_due()
    orig["sample"](self, lvl)
    cov["samples"] += 1
    if due: cov["rx_destuff"] += 1
    if self.stuff_err and not before: cov["stuff_err_set"] += 1
    if self.m(model.M_CRC): cov["crc_bits_rx"] += 1
def step(self, s):
    w, off, act = getattr(self, "wait_edge", False), getattr(self, "off", 0), self.active
    ov = orig["step"](self, s)
    if act and w and not self.wait_edge: cov["estart_edge"] += 1
    if act and self.kind == "rx" and self.resync and self.active and off not in (0,) and self.off == 0 and not w:
        cov["resync_or_bitend"] += 1
    if act and self.m(model.M_STRETCH) and self.m(model.M_CLK) and self.active and self.off == off and not w:
        cov["stretch_hold"] += 1
    return ov
def abort(self):
    cov["abort"] += 1
    orig["abort"](self)
for k, f in dict(start=start, finish=finish, next_bit=next_bit, sample=sample, step=step, abort=abort).items():
    setattr(L, k, f)

seed, cyc, path = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
with open(path, "w") as f, contextlib.redirect_stdout(f):
    g.main(seed, cyc)
print(f"seed {seed}: " + ", ".join(f"{k}={v}" for k, v in sorted(cov.items())), file=sys.stderr)
