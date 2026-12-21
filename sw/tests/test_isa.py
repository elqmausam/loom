"""Instruction semantics and exact timing on the golden model."""
import random
import pytest
from loom import isa
from loom.asm import assemble, AsmError
from loom.model import Loom, alu
from loom.sim import load, Host
from loom.devices import Recorder, Device


def run(src, cycles=400, devices=()):
    m = load(src, devices=devices)
    m.run(cycles)
    return m


def regs(src, cycles=400, t=0):
    return run(src, cycles).th[t].r


# ------------------------------------------------------------------ encoding / assembler
def test_encode_decode_roundtrip():
    rnd = random.Random(1)
    for name in isa.OPS:
        for _ in range(20):
            d, a, b, imm = rnd.randrange(16), rnd.randrange(8), rnd.randrange(8), rnd.randrange(65536)
            f = isa.decode(isa.encode(name, d, a, b, imm))
            assert (f["op"], f["d"], f["a"], f["b"], f["imm"]) == (name, d, a, b, imm)


@pytest.mark.parametrize("src,msg", [
    ("foo r1", "unknown instruction"),
    ("li r9, 1", "expected a register"),
    ("li r1, 70000", "16 bits"),
    ("jmp 600", "target"),
    ("pset 20, 1", "pin"),
    ("tx r1, 17", "bit count"),
    ("nop [16]", "delay"),
    ("x:\nx:\nnop", "defined twice"),
    ("li r1, undefined_sym", "unknown symbol"),
    ("outp r1, 15, 8", "past the last pin"),
])
def test_assembler_errors(src, msg):
    with pytest.raises(AsmError, match=msg):
        assemble(text=src)


def test_assembler_error_has_line_number():
    with pytest.raises(AsmError, match=":3:"):
        assemble(text="nop\nnop\nbogus r1\n")


def test_macros_and_local_labels():
    p = assemble(text="""
.macro spin n, reg
    li reg, n
loop@:
    djnz reg, loop@
.endm
    spin 3, r1
    spin 5, r2
    halt
""")
    assert len(p.words) == 5
    m = Loom(p.words, p.entries)
    m.start(1)
    m.run(200)
    assert m.th[0].halted and m.th[0].r[1] == 0 and m.th[0].r[2] == 0


# ------------------------------------------------------------------ ALU
@pytest.mark.parametrize("seed", range(5))
def test_alu_random(seed):
    rnd = random.Random(seed)
    lines, expect = [], {}
    vals = [rnd.randrange(65536) for _ in range(8)]
    for i, v in enumerate(vals):
        lines.append(f"li r{i}, {v}")
    r = list(vals)
    for _ in range(40):
        f = rnd.choice(isa.ALU_FUNCS)
        a, bb = rnd.randrange(8), rnd.randrange(8)
        if rnd.random() < 0.5:
            c = rnd.randrange(8)
            lines.append(f"{f.lower()} r{a}, r{bb}, r{c}")
            r[a] = alu(f, r[bb], r[c])
        else:
            k = rnd.randrange(20) if f in ("SHL", "SHR", "REV") else rnd.randrange(65536)
            lines.append(f"{f.lower()} r{a}, r{bb}, {k}")
            r[a] = alu(f, r[bb], k)
    lines.append("halt")
    assert regs("\n".join(lines), 2000) == r


def test_alu_reference_values():
    assert alu("REV", 0b1101, 4) == 0b1011
    assert alu("REV", 0x8000, 16) == 1
    assert alu("SHL", 1, 16) == 0 and alu("SHR", 0x8000, 15) == 1
    assert alu("SUB", 0, 1) == 0xFFFF


def test_mov_and_negative_immediate():
    r = regs("li r1, 1234\nmov r2, r1\nadd r3, r1, -1\nhalt")
    assert r[2] == 1234 and r[3] == 1233


# ------------------------------------------------------------------ control flow
def test_branches():
    src = """
    li r1, 5
    li r2, 7
    li r7, 0
    beq r1, r2, bad
    bne r1, r2, ok1
    jmp bad
ok1: blt r1, r2, ok2
    jmp bad
ok2: bge r2, r1, ok3
    jmp bad
ok3: beq r1, 5, ok4
    jmp bad
ok4: bne r1, 6, ok5
    jmp bad
ok5: bbs r1, 2, ok6
    jmp bad
ok6: bbc r1, 1, ok7
    jmp bad
ok7: call sub
    li r7, 1
    halt
sub: li r6, 99
    ret
bad: li r7, 0xBAD
    halt
"""
    r = regs(src, 1000)
    assert r[7] == 1 and r[6] == 99


def test_djnz_count():
    r = regs("li r1, 10\nli r2, 0\nl: add r2, r2, 3\ndjnz r1, l\nhalt", 1000)
    assert r[2] == 30 and r[1] == 0


# ------------------------------------------------------------------ timing
def pin_edges(src, pin, cycles=300, start=1):
    rec = Recorder([pin])
    m = load(src, devices=[rec], start_mask=start)
    m.run(cycles)
    return rec.edges()


@pytest.mark.parametrize("t", range(4))
def test_slot_timing_and_delay(t):
    """Thread t executes at cycles c = t (mod 4); a pin write is visible one cycle later;
    a delay of d adds exactly d slots."""
    src = f""".entry {t} go
go: pset OUT1, 1
    pset OUT1, 0 [2]
    pset OUT1, 1
    halt
.equ OUT1 13
"""
    e = pin_edges(src, 13, start=1 << t)
    assert e == [(t + 1, 1), (t + 5, 0), (t + 17, 1)]


def test_wait_and_timer():
    src = """
    pset 13, 1
    wait 10                ; 11 slots in all
    pset 13, 0
    tset 20                ; TWAIT finishes 20 slots after TSET
    twait
    pset 13, 1
    halt
"""
    e = pin_edges(src, 13, 400)
    # pset@0 -> 1; wait@4 occupies 11 slots -> pset@48 -> 49; tset@52; twait done @132; pset@136
    assert e == [(1, 1), (49, 0), (137, 1)]


def test_periodic_loop_is_exact():
    src = """
loop: twait
    tset 9
    xor r1, r1, 1
    outp r1, 13, 1
    jmp loop
"""
    e = pin_edges(src, 13, 2000)
    d = {e[i + 1][0] - e[i][0] for i in range(len(e) - 1)}
    assert d == {40}       # (9 + 1) slots * 4 cycles


class Pulse(Device):
    def __init__(self, pin, at, val):
        self.pin, self.at, self.val, self.v = pin, at, val, 1 - val

    def observe(self, c, lv):
        if c + 1 >= self.at:
            self.v = self.val

    def drive(self):
        return {self.pin: self.v}


@pytest.mark.parametrize("at", range(40, 48))
def test_waitp_latency_is_bounded(at):
    """WAITP reacts within SYNC + NT cycles + 1 output cycle of the input change."""
    rec = Recorder([13])
    m = load("waitp 8, 0\npset 13, 1\nhalt", devices=[Pulse(8, at, 0), rec])
    m.run(100)
    (c, v), = rec.edges()
    assert v == 1 and at + isa.SYNC + 1 <= c <= at + isa.SYNC + isa.NT + 4


def test_waitp_timeout():
    r = regs("""
    tset 10
    waitp 8, 0, 1          ; pin 8 never goes low (pull-up): times out
    btz timed_out
    li r1, 1
    halt
timed_out:
    li r1, 2
    halt
""", 200)
    assert r[1] == 2


# ------------------------------------------------------------------ queues, events, memory
def test_channels_between_threads():
    src = """
.entry 0 prod
.entry 1 cons
prod: li r1, 1
p:  push 2, r1
    add r1, r1, 1
    bne r1, 11, p
    halt
cons: li r3, 0
    li r4, 10
c:  pull r2, 2
    add r3, r3, r2
    djnz r4, c
    halt
"""
    m = run(src, 600)
    assert m.th[1].r[3] == 55 and m.th[0].halted and m.th[1].halted


def test_push_blocks_when_full():
    m = run(".entry 0 p\np: li r1, 7\nl: push 0, r1\njmp l", 400)
    assert len(m.chan[0]) == isa.QDEPTH


def test_events():
    src = """
.entry 0 a
.entry 1 b
a:  wait 30
    evset 3
    halt
b:  evwait 3
    gets r1, CYC_LO
    halt
"""
    m = run(src, 300)
    assert m.th[1].halted and m.th[1].r[1] > 120


def test_bqe_and_host():
    m = load("""
l:  bqe HOST, l
    pull r1, HOST
    add r1, r1, 1
    push HOST, r1
    jmp l
""")
    h = Host(m)
    h.send(0, 1, 2, 3)
    h.run(300)
    assert h.got[0] == [2, 3, 4]


def test_memory():
    r = regs("""
    li r1, 0x1234
    li r2, 0xABCD
    li r3, 100
    stm r1, r3, 5, 0
    stm r2, r3, 5, 1
    li r4, 105
    ldm r5, r4, 0, 1
    ldm r6, r4, 0, 0
    halt
""")
    assert r[5] == 0xABCD and r[6] == 0x1234


def test_gets():
    m = run(".entry 2 g\ng: gets r1, TID\ngets r2, CYC_LO\nhalt", 100, )
    assert m.th[2].r[1] == 2 and m.th[2].r[2] == 6     # second instruction runs at cycle 6


# ------------------------------------------------------------------ LCU timeout and cancel
def test_rx_timeout_returns_and_cancels():
    """RX with the timeout flag gives up when the timer runs out: the thread moves on,
    rd is unchanged and the LCU is idle again."""
    m = run("""
    cfgi  BRD, 8
    cfgi  PINS, pins(0, 8, 0, 1)      ; edge start on pin 8, which never falls (pull-up)
    li    r1, 0x1234
    tset  50
    rx    r1, 8, 1
    btz   timed_out
    li    r7, 1
    halt
timed_out:
    li    r7, 2
    gets  r6, STATUS
    halt
""", 800)
    r = m.th[0].r
    assert m.th[0].halted and r[7] == 2 and r[1] == 0x1234
    assert not (r[6] & isa.ST_LCU_BUSY)


def test_rx_without_timeout_waits_forever():
    m = run("cfgi PINS, pins(0, 8, 0, 1)\nrx r1, 8\nhalt", 2000)
    assert not m.th[0].halted and m.th[0].lcu.busy()


def test_mode_write_cancels_transfer():
    m = run("""
    cfgi  BRD, 1000
    cfgi  PINS, pins(13)
    li    r1, 0xFF
    tx    r1, 16                      ; 16,000 cycles
    wait  5
    cfgi  MODE, 0                     ; cancels it
    wait  2
    gets  r6, STATUS
    halt
""", 400)
    assert m.th[0].halted and not (m.th[0].r[6] & isa.ST_LCU_BUSY)


def test_tx_first_bit_two_cycles_after_instruction():
    """TX executed in cycle e reaches the LCU in e+1; the first bit is on the pin from e+2."""
    rec = Recorder([13])
    m = load("cfgi BRD, 8\ncfgi PINS, pins(13)\nli r1, 1\ntx r1, 1\nhalt", devices=[rec])
    m.run(100)
    (c, v), *_ = rec.edges()
    assert (c, v) == (3 * 4 + 2, 1)        # TX is the 4th instruction: cycle 12
