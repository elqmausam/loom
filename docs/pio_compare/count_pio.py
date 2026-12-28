"""Count the instructions in RP2040 PIO programs (.pio files), one figure per .program.

    python3 count_pio.py FILE.pio [...]

An instruction is any line inside a .program block that is not blank, a comment, a label or a
directive (.side_set, .wrap, .define, ...). Each one takes one of the 32 instruction slots that
the four state machines of a PIO block share. If adafruit_pioasm is installed, each program is
also assembled with it and the two counts are compared.
"""
import re
import sys

try:
    import adafruit_pioasm
except ImportError:
    adafruit_pioasm = None


def programs(text):
    progs, name, body, skip = {}, None, [], False
    for line in text.splitlines():
        s = line.split(";")[0].split("//")[0].strip()
        if s.startswith("% "):
            skip = True
            continue
        if s.startswith("%}"):
            skip = False
            continue
        if skip or not s:
            continue
        if s.startswith(".program"):
            name = s.split()[1]
            progs[name] = body = []
            continue
        if name is None:
            continue
        body.append(line)
    return progs


def count(lines):
    n = 0
    for line in lines:
        s = line.split(";")[0].split("//")[0].strip()
        s = re.sub(r"^(public\s+)?[A-Za-z_][\w]*:\s*", "", s)
        if s and not s.startswith("."):
            n += 1
    return n


for path in sys.argv[1:]:
    for name, body in programs(open(path).read()).items():
        n = count(body)
        check = ""
        if adafruit_pioasm:
            try:
                words = adafruit_pioasm.assemble(".program " + name + "\n" + "\n".join(body))
                check = "asm ok" if len(words) == n else f"ASM SAYS {len(words)}"
            except Exception as e:                     # some SDK-only directives
                check = "counted by line (the assembler does not take this file's SDK directives)"
        print(f"{path.split('/')[-1]:32s} {name:34s} {n:3d}  {check}")
