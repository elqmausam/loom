"""Helpers to run assembled programs on the golden model with a scripted host."""
from collections import deque
from .asm import assemble
from .model import Loom
from . import isa
import os

EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")


def load(src, devices=(), path=None, start_mask=None):
    """Assemble `src` (text, or a file name in examples/) and build a running model."""
    if "\n" not in src and src.endswith(".s"):
        path = src if os.path.exists(src) else os.path.join(EXAMPLES, src)
        prog = assemble(path)
    else:
        prog = assemble(text=src)
    m = Loom(prog.words, prog.entries, devices=list(devices))
    m.prog = prog
    if start_mask is None:
        start_mask = 0
        for t in prog.entries:
            start_mask |= 1 << t
        if not prog.entries:
            start_mask = 1
    m.start(start_mask)
    return m


class Host:
    """Feeds words into the per-thread host FIFOs as space frees up and collects output."""

    def __init__(self, m):
        self.m = m
        self.feed = {t: deque() for t in range(isa.NT)}
        self.got = {t: [] for t in range(isa.NT)}

    def send(self, t, *words):
        self.feed[t].extend(words)

    def pump(self):
        for t in range(isa.NT):
            q = self.feed[t]
            while q and self.m.host_push(t, q[0]):
                q.popleft()
            while True:
                v = self.m.host_pop(t)
                if v is None:
                    break
                self.got[t].append(v)

    def run(self, max_cycles, until=None, every=1):
        for i in range(max_cycles):
            if i % every == 0:
                self.pump()
            self.m.step()
            if until is not None and until(self):
                self.pump()
                return True
        self.pump()
        return False

    def run_until_out(self, t, n, max_cycles):
        return self.run(max_cycles, until=lambda h: len(h.got[t]) + self._pending(t) >= n)

    def _pending(self, t):
        return len(self.m.th[t].hout)
