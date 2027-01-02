"""Mutation testing of the RTL against the lockstep regression.

Each mutant is one small change to loom_core.v or loom_lcu.v: an operator swapped (== / !=,
&& / ||, & / |, + / -, < / <=, > / >=), a constant bit flipped (1'b0 / 1'b1), a ~ or !
dropped, or an if-condition negated. Every mutant is compiled and run against model vectors
made once in advance (random programs first, then protocol programs). A mutant is killed as
soon as one run differs from the model in any pin or instruction in any cycle; one that
does not compile is not counted. Code inside `ifdef FORMAL is left alone.

    python3 mutate_rtl.py [--max N] [--jobs 2]     # writes mutants.md
"""
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "..", "src")
FILES = ["loom_core.v", "loom_lcu.v"]
VEC = os.path.join(tempfile.gettempdir(), "loom_mut_vectors")
SCEN = [("random", s, 5000) for s in range(1, 9)] + [
    ("uart", 1, 20000), ("spi", 1, 20000), ("i2c", 1, 30000), ("usb", 1, 20000), ("crc", 1, 20000),
    ("bridge", 1, 30000), ("replay", 1, 30000), ("can", 1, 40000), ("swd", 1, 25000),
    ("jtag", 1, 40000), ("i2c_target", 1, 40000), ("spi_target", 1, 30000), ("quadrature", 1, 12000),
    ("dshot", 1, 20000), ("servo", 1, 30000)]

OPS = [(r"==", "!="), (r"!=", "=="), (r"&&", "||"), (r"\|\|", "&&"),
       (r"(?<=[\w\)\]]) & (?=[\w\(~!{])", " | "), (r"(?<=[\w\)\]]) \| (?=[\w\(~!{])", " & "),
       (r"(?<=[\w\)\]]) \+ (?=[\w\(])", " - "), (r"(?<=[\w\)\]]) - (?=[\w\(])", " + "),
       (r"1'b0", "1'b1"), (r"1'b1", "1'b0"),
       (r"~(?=[\w\(])", ""), (r"!(?=[\w\(])", "")]


def candidates():
    out = []
    for fn in FILES:
        lines = open(os.path.join(SRC, fn)).read().split("\n")
        formal = 0
        for i, line in enumerate(lines):
            s = line.strip()
            if s.startswith("`ifdef FORMAL") or s.startswith("`ifdef FORMAL_"):
                formal += 1
            if formal:
                if s.startswith("`endif"):
                    formal -= 1
                continue
            code = line.split("//")[0]
            if not code.strip() or code.strip().startswith(("`", "module", "input", "output", "parameter",
                                                            "localparam", "wire", "reg", "integer")):
                continue
            if "for (" in code or "generate" in code:      # loop bounds: a mutant would not end
                continue
            for pat, rep in OPS:
                for mt in re.finditer(pat, code):
                    new = code[:mt.start()] + rep + code[mt.end():]
                    out.append((fn, i, line, new + line[len(code):]))
            # relational operators, only inside an if ( ... ) condition
            m = re.match(r"(\s*(?:else\s+)?if\s*\()(.*)(\)\s*(?:begin)?\s*)$", code)
            if m:
                cond = m.group(2)
                for mt in re.finditer(r"(?<![<>=!])(<|>|<=|>=)(?![<>=])", cond):
                    rep = {"<": "<=", "<=": "<", ">": ">=", ">=": ">"}[mt.group(1)]
                    nc = cond[:mt.start()] + rep + cond[mt.end():]
                    out.append((fn, i, line, m.group(1) + nc + m.group(3) + line[len(code):]))
                out.append((fn, i, line, m.group(1) + "!(" + cond + ")" + m.group(3) + line[len(code):]))
    seen, uniq = set(), []
    for m in out:
        if m[3] != m[2] and (m[0], m[1], m[3]) not in seen:
            seen.add((m[0], m[1], m[3]))
            uniq.append(m)
    return uniq


def make_vectors():
    os.makedirs(VEC, exist_ok=True)
    for name, seed, cyc in SCEN:
        d = os.path.join(VEC, f"{name}_{seed}")
        if not os.path.exists(os.path.join(d, "cyc.txt")):
            subprocess.run([sys.executable, os.path.join(HERE, "gen_core_vectors.py"), name, str(seed),
                            str(cyc), d], check=True, capture_output=True)


def run_mutant(idx, mut):
    fn, i, old, new = mut
    d = tempfile.mkdtemp(prefix="mut")
    try:
        for f in FILES + ["loom_sram.v", "loom_latch_mem.v"]:
            shutil.copy(os.path.join(SRC, f), d)
        lines = open(os.path.join(d, fn)).read().split("\n")
        lines[i] = new
        open(os.path.join(d, fn), "w").write("\n".join(lines))
        vvp = os.path.join(d, "tb.vvp")
        r = subprocess.run(["iverilog", "-g2012", "-DLOOM_BEHAV_SRAM", "-o", vvp, os.path.join(HERE, "tb_core.v")]
                           + [os.path.join(d, f) for f in FILES + ["loom_sram.v", "loom_latch_mem.v"]], capture_output=True)
        if r.returncode:
            return idx, "invalid", None
        for name, seed, cyc in SCEN:
            try:
                r = subprocess.run(["vvp", "-n", vvp, f"+dir={os.path.join(VEC, f'{name}_{seed}')}"],
                                   capture_output=True, text=True, timeout=120)
                out = r.stdout
            except subprocess.TimeoutExpired:
                return idx, "killed", f"{name}_{seed} (hung)"
            m = re.search(r"CORE: (\d+) cycles compared, (\d+) errors", out)
            if not m or int(m.group(2)) > 0:
                return idx, "killed", f"{name}_{seed}"
        return idx, "survived", None
    finally:
        shutil.rmtree(d, ignore_errors=True)


# for --recheck: the rest of the full regression (run_core_all.sh, runs up to 300 k cycles),
# the directed scenarios added after the first pass, and 32 more random programs
EXTRA = [("usbdrift", 1, 20000), ("events", 1, 4000), ("replay1", 1, 20000)] + \
    [("random", s, 5000) for s in range(9, 41)] + [
    ("ws2812", 1, 40000), ("onewire", 1, 300000), ("dmx512", 1, 60000), ("lin", 1, 60000),
    ("modbus", 1, 60000), ("ps2kbd", 1, 60000), ("sbus", 1, 120000), ("midi", 1, 30000),
    ("dali", 1, 40000), ("sent", 1, 60000), ("dht22", 1, 260000), ("sr04", 1, 100000),
    ("dsi", 1, 40000), ("i2s", 1, 20000), ("sdcard", 1, 60000), ("avr_pdi", 1, 60000),
    ("capidle", 1, 140000), ("usb", 2, 20000), ("uart", 2, 20000), ("i2c", 2, 30000)]


def recheck():
    """Runs every first-pass survivor against EXTRA; writes mutants.md with both passes."""
    global SCEN
    log = os.path.join(tempfile.gettempdir(), "loom_mutants.jsonl")
    rows = [json.loads(l) for l in open(log)]
    cands = candidates()
    random.Random(2027).shuffle(cands)
    first = {r["idx"]: r for r in rows}
    surv = [i for i, r in first.items() if r["state"] == "survived"]
    SCEN = EXTRA
    make_vectors()
    second = {}
    with ThreadPoolExecutor(2) as ex:
        for idx, state, by in ex.map(lambda i: run_mutant(i, cands[i]), surv):
            second[idx] = (state, by)
            print(idx, state, by, flush=True)
    n = len(first)
    k1 = sum(1 for r in first.values() if r["state"] == "killed")
    k2 = sum(1 for s, _ in second.values() if s == "killed")
    left = [i for i in surv if second[i][0] == "survived"]
    with open(os.path.join(HERE, "mutants.md"), "w") as f:
        f.write("# RTL mutation testing\n\n"
                f"{len(cands)} possible mutants of loom_core.v and loom_lcu.v (operators swapped, "
                "constants flipped, ~ or ! dropped, if-conditions negated); "
                f"{n} chosen at random (seed 2027); all compiled.\n\n"
                f"- First pass, 23 fast runs: **{k1} of {n} killed**.\n"
                f"- The {len(surv)} survivors against the rest of the regression, 32 more random "
                f"programs and 3 directed scenarios: **{k2} more killed**.\n"
                f"- In all: **{k1 + k2} of {n} killed ({100 * (k1 + k2) / n:.1f} %)**; "
                f"{len(left)} survive.\n\n"
                "Second-pass kills, by the run that caught them:\n\n")
        by = {}
        for i in surv:
            if second[i][0] == "killed":
                key = second[i][1].rsplit("_", 1)[0]
                by[key] = by.get(key, 0) + 1
        for k, v in sorted(by.items(), key=lambda x: -x[1]):
            f.write(f"- {k}: {v}\n")
        f.write("\nSurvivors, each classified in docs/verification.md:\n\n")
        for i in left:
            fn, ln, old, new = cands[i]
            f.write(f"- `{fn}:{ln + 1}`: `{old.strip()}` → `{new.strip()}`\n")
    print(f"killed {k1} + {k2} of {n}; {len(left)} survive")


def main(argv):
    if "--recheck" in argv:
        return recheck()
    mx = int(argv[argv.index("--max") + 1]) if "--max" in argv else 400
    jobs = int(argv[argv.index("--jobs") + 1]) if "--jobs" in argv else 2
    cands = candidates()
    random.Random(2027).shuffle(cands)
    muts = cands[:mx]
    print(f"{len(cands)} possible mutants, running {len(muts)}", flush=True)
    make_vectors()
    log = os.path.join(tempfile.gettempdir(), "loom_mutants.jsonl")
    res = {}
    if os.path.exists(log):                       # resume: keep what is already done
        for line in open(log):
            r = json.loads(line)
            if r["new"] == muts[r["idx"]][3]:
                res[r["idx"]] = (r["state"], r["by"])
    todo = [(i, m) for i, m in enumerate(muts) if i not in res]
    print(f"{len(res)} already done, {len(todo)} to run", flush=True)
    with ThreadPoolExecutor(jobs) as ex, open(log, "a") as lf:
        for k, (idx, state, by) in enumerate(ex.map(lambda a: run_mutant(*a), todo)):
            res[idx] = (state, by)
            lf.write(json.dumps({"idx": idx, "new": muts[idx][3], "state": state, "by": by}) + "\n")
            lf.flush()
            if k % 10 == 0:
                print(len(res), state, by, flush=True)
    valid = [i for i in res if res[i][0] != "invalid"]
    killed = [i for i in valid if res[i][0] == "killed"]
    surv = [i for i in valid if res[i][0] == "survived"]
    by = {}
    for i in killed:
        k = res[i][1].split("_")[0]
        by[k] = by.get(k, 0) + 1
    with open(os.path.join(HERE, "mutants.md"), "w") as f:
        f.write(f"# RTL mutation testing\n\n{len(cands)} possible mutants of loom_core.v and loom_lcu.v; "
                f"{len(muts)} chosen at random (seed 2027), {len(muts) - len(valid)} did not compile.\n\n"
                f"**{len(killed)} of {len(valid)} killed** ({100 * len(killed) / max(1, len(valid)):.1f} %).\n\n"
                "First run that caught each killed mutant:\n\n| Run | Mutants |\n|---|---|\n")
        for k, v in sorted(by.items(), key=lambda x: -x[1]):
            f.write(f"| {k} | {v} |\n")
        f.write("\nSurvivors (each one is looked at in verification.md):\n\n")
        for i in surv:
            fn, ln, old, new = muts[i]
            f.write(f"- `{fn}:{ln + 1}`: `{old.strip()}` → `{new.strip()}`\n")
    print(f"killed {len(killed)} / {len(valid)}; survived {len(surv)}; invalid {len(muts) - len(valid)}")


if __name__ == "__main__":
    main(sys.argv)
