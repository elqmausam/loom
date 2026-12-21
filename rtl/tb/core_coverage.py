"""Which instructions a random-program seed executes (completed / stalled) in the model."""
import collections, os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sw"))
import gen_core_vectors as g
from loom.model import Loom
from loom import isa

def run(seed, cycles):
    rnd = random.Random(seed)
    prog, devs, feeds = g.scenario("random", rnd)
    words = prog.words + [0] * (512 - len(prog.words))
    m = Loom(words, prog.entries, devices=devs)
    done, stall = collections.Counter(), collections.Counter()
    applies = caps = 0
    pend = {t: list(v) for t, v in feeds.items()}
    for c in range(cycles):
        if c == g.PRELUDE: m.start(15)
        for t in range(4):
            if c >= 1 and pend.get(t) and m.host_push(t, pend[t][0]): pend[t].pop(0); break
        for t in range(4):
            while m.host_pop(t) is not None: pass
        cp = m.capptr
        m.step()
        if m._ex:
            op = isa.decode(m.pmem[m._ex[2]])["op"]
            (done if m._ex[3] else stall)[op] += 1
        caps += m.capptr != cp
        if m.play and m.play.get("applied"): applies += 1
    return done, stall, caps, applies, [t.halted for t in m.th]

tot_d, tot_s = collections.Counter(), collections.Counter()
for seed in range(1, int(sys.argv[1]) + 1):
    d, s, caps, ap, h = run(seed, int(sys.argv[2]))
    tot_d += d; tot_s += s
    print(f"seed {seed}: {sum(d.values())} completed, {sum(s.values())} stalled slots, capture writes {caps}, replay-active cycles {ap}, halted {h}")
missing = [o for o in isa.OPS if tot_d[o] == 0]
print("never completed:", missing)
print("least completed:", sorted(((tot_d[o], o) for o in isa.OPS if tot_d[o]), key=lambda x: x[0])[:10])
print("stalled ops:", dict(tot_s.most_common(8)))
