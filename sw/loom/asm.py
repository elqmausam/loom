"""LOOM assembler.

    label:
        mnemonic operand, operand ... [delay]      ; comment

Directives: .equ NAME expr | .entry THREAD label | .org addr | .word expr
            .macro name p1, p2 ... .endm  (labels ending in '@' are made unique per expansion)
            .include "file"
Expressions: integers (0x.., 0b..), symbols, + - * / % << >> & | ^ ~ ( ),
             pins(dout, din, ck)
"""
import ast
import json
import os
import re
import sys

from . import isa

REG = re.compile(r"^r([0-7])$", re.I)

PREDEF = {
    # CFG indices and GETS indices
    **isa.CFG_NAMES, **isa.GETS_NAMES,
    # MODE bits
    "MSB": isa.M_MSB, "CLK": isa.M_CLK, "CPOL": isa.M_CPOL, "CPHA": isa.M_CPHA, "DIFF": isa.M_DIFF, "EOP": isa.M_EOP,
    "NRZ": 0, "NRZI": isa.CODE_NRZI << isa.M_CODE_SHIFT, "MANCH": isa.CODE_MAN << isa.M_CODE_SHIFT,
    "STUFF_ONES": isa.STUFF_ONES << isa.M_STUFF_SHIFT,
    "STUFF_EQUAL": isa.STUFF_EQUAL << isa.M_STUFF_SHIFT,
    "KSHIFT": isa.M_K_SHIFT, "CRC": isa.M_CRC, "ODD": isa.M_ODD, "ODC": isa.M_ODC,
    "STRETCH": isa.M_STRETCH, "INV": isa.M_INV,
    "HOST": isa.HOSTQ,
    # STATUS bits
    "ST_CAP": isa.ST_CAP, "ST_PLAY": isa.ST_PLAY, "ST_CAPFULL": isa.ST_CAPFULL,
    "ST_LCU_BUSY": isa.ST_LCU_BUSY, "ST_STUFF_ERR": isa.ST_STUFF_ERR, "ST_RX_OVR": isa.ST_RX_OVR,
    "RXCONT": isa.AUX_RXCONT, "SEAMLESS": isa.AUX_SEAMLESS, "RESYNC": isa.AUX_RESYNC,
}
FUNCS = {"pins": lambda d, i=0, c=0, estart=0: (d & 31) | ((i & 31) << 5) | ((c & 31) << 10) | ((estart & 1) << 15)}

ALIASES3 = {m: (m + "I", m) for m in isa.ALU_FUNCS}   # add -> ADDI / ADD


class AsmError(Exception):
    pass


def eval_expr(text, syms):
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except SyntaxError:
        raise AsmError(f"bad expression '{text}'")

    def ev(n):
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, int):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in syms:
                return syms[n.id]
            raise AsmError(f"unknown symbol '{n.id}'")
        if isinstance(n, ast.UnaryOp):
            v = ev(n.operand)
            return {ast.USub: -v, ast.UAdd: v, ast.Invert: ~v}[type(n.op)]
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b,
                   ast.FloorDiv: lambda: a // b, ast.Div: lambda: a // b, ast.Mod: lambda: a % b,
                   ast.LShift: lambda: a << b, ast.RShift: lambda: a >> b,
                   ast.BitAnd: lambda: a & b, ast.BitOr: lambda: a | b, ast.BitXor: lambda: a ^ b}
            if type(n.op) not in ops:
                raise AsmError(f"operator not allowed in '{text}'")
            return ops[type(n.op)]()
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS:
            return FUNCS[n.func.id](*[ev(x) for x in n.args])
        raise AsmError(f"not allowed in expression: '{text}'")
    return ev(tree)


def split_ops(s):
    out, depth, cur = [], 0, ""
    for ch in s:
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
            continue
        depth += ch == "("
        depth -= ch == ")"
        cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


class Assembler:
    def __init__(self, include_dirs=()):
        self.include_dirs = list(include_dirs)
        self.macros = {}
        self.uniq = 0

    # ---------------------------------------------------------------- source handling
    def read_lines(self, path, text=None):
        if text is None:
            with open(path) as f:
                text = f.read()
        base = os.path.dirname(path) if path else "."
        lines = []
        for no, raw in enumerate(text.splitlines(), 1):
            line = raw.split(";")[0].split("//")[0].rstrip()
            m = re.match(r'^\s*\.include\s+"([^"]+)"', line)
            if m:
                fn = m.group(1)
                for d in [base] + self.include_dirs:
                    p = os.path.join(d, fn)
                    if os.path.exists(p):
                        lines += self.read_lines(p)
                        break
                else:
                    raise AsmError(f"{path}:{no}: cannot find include '{fn}'")
                continue
            lines.append((path, no, line))
        return lines

    def expand_macros(self, lines):
        out, i = [], 0
        while i < len(lines):
            path, no, line = lines[i]
            m = re.match(r"^\s*\.macro\s+(\w+)\s*(.*)$", line)
            if m:
                name, params = m.group(1).lower(), [p.strip() for p in m.group(2).split(",") if p.strip()]
                body = []
                i += 1
                while i < len(lines) and not re.match(r"^\s*\.endm\b", lines[i][2]):
                    body.append(lines[i])
                    i += 1
                if i == len(lines):
                    raise AsmError(f"{path}:{no}: .macro without .endm")
                self.macros[name] = (params, body)
                i += 1
                continue
            tok = line.strip().split(None, 1)
            if tok and tok[0].lower() in self.macros and not tok[0].endswith(":"):
                params, body = self.macros[tok[0].lower()]
                args = split_ops(tok[1]) if len(tok) > 1 else []
                if len(args) != len(params):
                    raise AsmError(f"{path}:{no}: macro {tok[0]} needs {len(params)} arguments")
                self.uniq += 1
                exp = []
                for (_, bno, bline) in body:
                    for p, a in zip(params, args):
                        bline = re.sub(rf"\b{re.escape(p)}\b", a, bline)
                    bline = bline.replace("@", f"_{self.uniq}")
                    exp.append((path, no, bline))
                out += self.expand_macros(exp)
                i += 1
                continue
            out.append(lines[i])
            i += 1
        return out

    # ---------------------------------------------------------------- assembly
    def assemble(self, path=None, text=None):
        lines = self.expand_macros(self.read_lines(path or "<text>", text))
        syms = dict(PREDEF)
        # pass 1: addresses
        pc, items, entries_src = 0, [], []
        for path_, no, line in lines:
            where = f"{path_}:{no}"
            s = line.strip()
            while True:
                m = re.match(r"^([A-Za-z_]\w*)\s*:(.*)$", s)
                if not m:
                    break
                if m.group(1) in syms:
                    raise AsmError(f"{where}: '{m.group(1)}' defined twice")
                syms[m.group(1)] = pc
                s = m.group(2).strip()
            if not s:
                continue
            if s.startswith("."):
                d, _, rest = s.partition(" ")
                d = d.lower()
                if d == ".equ":
                    name, _, expr = rest.strip().partition(" ")
                    if "," in name:
                        name, expr = name.split(",", 1)
                    syms[name.strip()] = eval_expr(expr, syms)
                elif d == ".org":
                    pc = eval_expr(rest, syms)
                elif d == ".entry":
                    ops_ = split_ops(rest) if "," in rest else rest.split()
                    if len(ops_) != 2:
                        raise AsmError(f"{where}: .entry THREAD label")
                    entries_src.append((where, ops_))
                elif d == ".word":
                    items.append((where, pc, ".word", rest))
                    pc += 1
                else:
                    raise AsmError(f"{where}: unknown directive {d}")
                continue
            items.append((where, pc, "insn", s))
            pc += 1
        if pc > isa.PMEM:
            raise AsmError(f"program is {pc} words; program memory holds {isa.PMEM}")
        # pass 2
        words = [0] * pc
        listing = []
        for where, addr, kind, s in items:
            try:
                w = eval_expr(s, syms) & 0xFFFFFFFF if kind == ".word" else self.encode_line(s, syms)
            except AsmError as e:
                raise AsmError(f"{where}: {e}") from None
            words[addr] = w
            listing.append((addr, w, s))
        entries = {}
        for where, ops in entries_src:
            t, lab = eval_expr(ops[0], syms), eval_expr(ops[1], syms)
            if not 0 <= t < isa.NT:
                raise AsmError(f"{where}: thread {t} does not exist")
            entries[t] = lab
        return Program(words, entries, syms, listing)

    def encode_line(self, s, syms):
        delay = 0
        m = re.match(r"^(.*)\[\s*([^\]]+)\]\s*$", s)
        if m:
            s, delay = m.group(1).strip(), eval_expr(m.group(2), syms)
            if not 0 <= delay <= 15:
                raise AsmError("delay must be 0..15")
        mn, _, rest = s.partition(" ")
        mn = mn.upper()
        ops = split_ops(rest)
        isreg = lambda x: bool(REG.match(x))

        def reg(x):
            mm = REG.match(x)
            if not mm:
                raise AsmError(f"expected a register, got '{x}'")
            return int(mm.group(1))

        def val(x, lo, hi, what="value"):
            v = eval_expr(x, syms)
            if not lo <= v <= hi:
                raise AsmError(f"{what} {v} out of range {lo}..{hi}")
            return v

        def imm16(x):
            v = eval_expr(x, syms)
            if not -32768 <= v <= 65535:
                raise AsmError(f"immediate {v} does not fit in 16 bits")
            return v & 0xFFFF

        def target(x):
            return val(x, 0, isa.PMEM - 1, "target")

        def need(n, lo=None):
            lo = n if lo is None else lo
            if not lo <= len(ops) <= n:
                raise AsmError(f"{mn} takes {n} operands")

        # aliases ----------------------------------------------------------
        if mn == "MOV":
            need(2)
            mn, ops = "ORI", [ops[0], ops[1], "0"]
        if mn in ALIASES3:
            need(3)
            mn = ALIASES3[mn][1] if isreg(ops[2]) else ALIASES3[mn][0]
        if mn in ("BEQ", "BNE") and len(ops) == 3 and not isreg(ops[1]):
            mn += "I"
        if mn == "CFG" and len(ops) == 2 and not isreg(ops[1]):
            mn = "CFGI"
        if mn == "WAIT" and len(ops) == 1 and isreg(ops[0]):
            mn = "WAITR"
        if mn == "TSET" and len(ops) == 1 and isreg(ops[0]):
            mn = "TSETR"
        if mn not in isa.OPS:
            raise AsmError(f"unknown instruction '{mn}'")
        fmt = isa.OPS[mn][1]
        a = b = imm = 0
        if fmt == "N":
            need(0)
        elif fmt == "RI":
            need(2); a, imm = reg(ops[0]), imm16(ops[1])
        elif fmt == "RRI":
            need(3); a, b = reg(ops[0]), reg(ops[1])
            imm = imm16(ops[2])
        elif fmt == "RRR":
            need(3); a, b, imm = reg(ops[0]), reg(ops[1]), reg(ops[2])
        elif fmt == "T":
            need(1); imm = target(ops[0])
        elif fmt == "RT":
            need(2); a, imm = reg(ops[0]), target(ops[1])
        elif fmt == "RRT":
            need(3); a, b, imm = reg(ops[0]), reg(ops[1]), target(ops[2])
        elif fmt == "RIT":
            need(3); a = reg(ops[0])
            imm = (val(ops[1], 0, 127, "compare value") << 9) | target(ops[2])
        elif fmt == "RBT":
            need(3); a = reg(ops[0])
            imm = (val(ops[1], 0, 15, "bit") << 9) | target(ops[2])
        elif fmt == "PT":
            need(2); imm = (val(ops[0], 0, isa.NPINS - 1, "pin") << 9) | target(ops[1])
        elif fmt == "QT":
            need(2); imm = (val(ops[0], 0, 4, "queue") << 9) | target(ops[1])
        elif fmt == "PV":
            need(2); imm = val(ops[0], 0, isa.NPINS - 1, "pin") | (val(ops[1], 0, 1) << 5)
        elif fmt == "RPW":
            need(3); a = reg(ops[0])
            base, width = val(ops[1], 0, isa.NPINS - 1, "base pin"), val(ops[2], 1, 16, "width")
            if base + width > isa.NPINS:
                raise AsmError("pin group runs past the last pin")
            imm = base | ((width - 1) << 5)
        elif fmt == "WP":
            need(3, 2)
            imm = val(ops[0], 0, isa.NPINS - 1, "pin") | (val(ops[1], 0, 1) << 5)
            if len(ops) == 3:
                imm |= val(ops[2], 0, 1, "timeout flag") << 6
        elif fmt == "I":
            need(1); imm = val(ops[0], 0, 65535)
        elif fmt == "S":
            need(1); b = reg(ops[0])
        elif fmt == "GS":
            need(2); a, imm = reg(ops[0]), val(ops[1], 0, 15, "status index")
        elif fmt == "CI":
            need(2); a, imm = val(ops[0], 0, 7, "config index"), imm16(ops[1])
        elif fmt == "CR":
            need(2); a, b = val(ops[0], 0, 7, "config index"), reg(ops[1])
        elif fmt == "TXF":
            need(2); b, imm = reg(ops[0]), val(ops[1], 1, 16, "bit count") - 1
        elif fmt == "RXF":
            need(3, 2); a, imm = reg(ops[0]), val(ops[1], 1, 16, "bit count") - 1
            if len(ops) == 3:
                imm |= val(ops[2], 0, 1, "timeout flag") << 4
        elif fmt == "TRXF":
            need(4, 3); a, b, imm = reg(ops[0]), reg(ops[1]), val(ops[2], 1, 16, "bit count") - 1
            if len(ops) == 4:
                imm |= val(ops[3], 0, 1, "timeout flag") << 4
        elif fmt == "PUSH":
            need(2); imm, b = val(ops[0], 0, 4, "queue"), reg(ops[1])
        elif fmt == "PULL":
            need(2); a, imm = reg(ops[0]), val(ops[1], 0, 4, "queue")
        elif fmt == "E":
            need(1); imm = val(ops[0], 0, 7, "event")
        elif fmt == "EW":
            need(2, 1); imm = val(ops[0], 0, 7, "event") | ((val(ops[1], 0, 1) if len(ops) > 1 else 1) << 3)
        elif fmt == "MEM":
            need(4, 2); a, b = reg(ops[0]), reg(ops[1])
            off = val(ops[2], 0, 511, "offset") if len(ops) > 2 else 0
            half = val(ops[3], 0, 1, "half") if len(ops) > 3 else 0
            imm = (off << 1) | half
        elif fmt == "CAP":
            need(2); b, imm = reg(ops[0]), val(ops[1], 0, 511, "base")
        elif fmt == "PLAY":
            need(3); a, b, imm = reg(ops[0]), reg(ops[1]), val(ops[2], 0, 65535, "mask")
        else:
            raise AsmError(f"internal: format {fmt}")
        return isa.encode(mn, delay, a, b, imm)


class Program:
    def __init__(self, words, entries, syms, listing):
        self.words, self.entries, self.syms, self.listing = words, entries, syms, listing

    def to_json(self):
        return json.dumps({"words": [f"{w:08x}" for w in self.words],
                           "entries": self.entries}, indent=1)

    def to_hex(self):
        return "\n".join(f"{w:08x}" for w in self.words) + "\n"

    def list(self):
        return "\n".join(f"{a:03x}  {w:08x}  {s}" for a, w, s in self.listing)


def assemble(path=None, text=None, include_dirs=()):
    return Assembler(include_dirs).assemble(path, text)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="LOOM assembler")
    ap.add_argument("src")
    ap.add_argument("-o", "--out", help="output .hex (one 32-bit word per line)")
    ap.add_argument("--json", help="output .json with words and thread entries")
    ap.add_argument("-l", "--listing", action="store_true")
    args = ap.parse_args(argv)
    try:
        p = assemble(args.src)
    except AsmError as e:
        print("error:", e, file=sys.stderr)
        return 1
    if args.out:
        open(args.out, "w").write(p.to_hex())
    if args.json:
        open(args.json, "w").write(p.to_json())
    if args.listing or not (args.out or args.json):
        print(p.list())
    print(f"{len(p.words)} words, entries {p.entries}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
