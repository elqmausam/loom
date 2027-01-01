"""Drive the golden model's LCU with random configurations, transfers and pin activity,
and write one line per cycle: the inputs, then every output the RTL must match.

    python3 gen_lcu_vectors.py SEED CYCLES > lcu_vectors.txt
"""
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sw"))
from loom.model import LCU  # noqa: E402

KINDS = {"tx": 0, "rx": 1, "trx": 2}


def rand_cfg(rnd):
    """A random but mostly sensible configuration, as (idx, value) writes."""
    d, i, c = rnd.randrange(22), rnd.randrange(22), rnd.randrange(22)
    if rnd.random() < 0.5:
        i = d                                   # half-duplex on one pin (I2C style)
    estart = rnd.random() < 0.5
    if estart:
        i = rnd.randrange(20)                   # edge start on a real pin
    pins = d | i << 5 | c << 10 | estart << 15
    brd = rnd.choice([0, 1, 2, 2, 3, 3, 4, 5, 6, 7, 8, 9, 12, 16, 23, rnd.randrange(2, 40)])
    mode = rnd.randrange(65536)
    code = rnd.choice([0, 0, 1, 2, 2, 3])
    mode = (mode & ~(3 << 4)) | code << 4
    if rnd.random() < 0.3:                      # I2C-like: clocked, open drain, stretching
        mode |= (1 << 1) | (1 << 12) | (1 << 13) | (1 << 14)
        c = d
        while c in (d, i):
            c = rnd.randrange(20)
        pins = (pins & ~(31 << 10)) | c << 10
    elif rnd.random() < 0.6:
        mode &= ~(1 << 14)
    aux = rnd.randrange(64) | rnd.randrange(8) << 8
    w = [(0, pins), (1, brd), (2, mode), (3, rnd.randrange(65536)), (4, rnd.randrange(65536)),
         (6, rnd.randrange(65536)), (7, aux), (5, rnd.randrange(65536))]
    rnd.shuffle(w[:7])
    return w


def main(seed, cycles):
    rnd = random.Random(seed)
    lcu = LCU()
    level_hist = [0xFFFFF, 0xFFFFF]            # pin levels of c-2, c-1
    level = 0xFFFFF
    ext = 0xFFFFF
    next_flip = 0
    loopback = False
    pending = False                            # an RX/TRX was issued and not retired
    cfg_queue = []
    seg_end = 0
    busy_for = 0
    out = sys.stdout
    for c in range(cycles):
        # ---- scenario segments --------------------------------------------------------
        if c >= seg_end and not lcu.busy() and not pending:
            cfg_queue = rand_cfg(rnd)
            loopback = rnd.random() < 0.5
            seg_end = c + rnd.randrange(300, 3000)
        # ---- pin levels: random external activity, optionally the LCU's own output looped
        if c >= next_flip:
            r = rnd.random()
            if r < 0.5 and lcu.din < 20:
                ext ^= 1 << lcu.din                 # mostly toggle the receive pin
            elif r < 0.6:
                ext ^= rnd.randrange(1 << 20)
            else:
                ext ^= 1 << rnd.randrange(20)
            next_flip = c + rnd.randrange(1, 3 * min(max(lcu.brd, 4), 48))
        stretch_low = getattr(lcu, "_stretch_low", 0)
        if lcu.ck < 20 and lcu.m(1 << 14) and lcu.ck != lcu.din:
            # a target holds the clock low only now and then, for a short while
            if stretch_low:
                lcu._stretch_low = stretch_low - 1
                ext &= ~(1 << lcu.ck)
            else:
                ext |= 1 << lcu.ck
                if rnd.random() < 0.01:
                    lcu._stretch_low = rnd.randrange(1, 60)
        level = ext
        if loopback and getattr(lcu, "_vis", None):
            for p, (o, e) in lcu._vis.items():
                if p < 20:
                    v = o if e else 1
                    level = (level & ~(1 << p)) | (v << p)
            dpin = lcu.dout
            if dpin < 20 and lcu.din < 20 and dpin in lcu._vis:
                level = (level & ~(1 << lcu.din)) | (((level >> dpin) & 1) << lcu.din)
        sync = level_hist[0]
        level_hist = [level_hist[1], level]

        # ---- thread actions ------------------------------------------------------------
        cfg_we = cfg_idx = cfg_d = 0
        req = rk = rw = rn = 0
        take_done = take_buf = abort = 0
        busy_for = busy_for + 1 if lcu.busy() else 0
        slot = (c % 4 == 0)                       # a thread acts once every 4 cycles
        if not slot:
            pass
        elif busy_for > 20 * 17 * max(lcu.brd, 4) or rnd.random() < 0.002:
            if rnd.random() < 0.5:
                abort = 1                                   # an RX/TRX timeout
            else:
                cfg_we, cfg_idx, cfg_d = 1, 2, lcu.mode     # rewrite MODE: also cancels
            pending = False
            busy_for = 0
        elif cfg_queue and rnd.random() < 0.7:
            cfg_we = 1
            cfg_idx, cfg_d = cfg_queue.pop(0)
        elif rnd.random() < 0.008:
            cfg_we, cfg_idx, cfg_d = 1, rnd.randrange(8), rnd.randrange(65536)   # mid-flight
            if cfg_idx == 2:
                pending = False
        if slot and not cfg_queue and not cfg_we and not abort:
            r = rnd.random()
            if lcu.rxcont and r < 0.2:
                if lcu.rx_buf is not None:
                    take_buf = 1
                elif not lcu.busy():
                    req, rk, rw, rn = 1, 1, 0, rnd.randrange(1, 17)
            elif pending:
                if not lcu.busy() and lcu.done_word is not None and r < 0.6:
                    take_done = 1
                    pending = False
            elif r < 0.3:
                kind = rnd.choice(["tx", "tx", "rx", "trx"])
                n = rnd.randrange(1, 17)
                w = rnd.randrange(65536)
                if kind == "tx":
                    if lcu.hold is None:
                        req, rk, rw, rn = 1, 0, w, n
                elif not lcu.busy():
                    req, rk, rw, rn = 1, KINDS[kind], w, n
                    take_done = 1
                    pending = True
        # apply in the model's order: config, take, request, then step
        if cfg_we:
            lcu.q_cfg(cfg_idx, cfg_d)
        if abort:
            lcu.q_cancel()
        if take_done:
            lcu.done_word = None
        if take_buf:
            lcu.rx_buf = None
        if req:
            lcu.q_req((["tx", "rx", "trx"][rk], rw, rn))
        ov = lcu.step(sync)
        lcu._vis = ov
        en = oo = oe = 0
        for p, (o, e) in ov.items():
            if p < 20:
                en |= 1 << p
                oo |= o << p
                oe |= e << p
        dv = lcu.done_word is not None
        bv = lcu.rx_buf is not None
        out.write(f"{cfg_we:x} {cfg_idx:x} {cfg_d:04x} {req:x} {rk:x} {rw:04x} {rn:02x} "
                  f"{take_done:x} {take_buf:x} {abort:x} {sync:05x} "
                  f"{en:05x} {oo:05x} {oe:05x} {int(lcu.active):x} {int(lcu.hold is not None):x} "
                  f"{int(dv):x} {(lcu.done_word or 0) & 0xFFFF:04x} {int(bv):x} "
                  f"{(lcu.rx_buf or 0) & 0xFFFF:04x} {lcu.crc:08x} {lcu.stuff_err:x} {lcu.overrun:x}\n")


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
