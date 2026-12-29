"""Bridge from LOOM simulations to sigrok's protocol decoders (libsigrokdecode), so that
protocols are checked by decoders that this project did not write.

A Recorder's pin changes become a VCD file; sigrok-cli decodes it and its annotations are
returned as text. Needs sigrok-cli (apt install sigrok-cli)."""
import os
import shutil
import subprocess
import tempfile

NS = 30                                     # one LOOM cycle at 33.3 MHz
# two stock decoders with off-by-one bugs, fixed (see decoders/README.md): ps2fix, dmx512fix
FIXES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "decoders")


def available():
    return shutil.which("sigrok-cli") is not None


def write_vcd(rec, names, path, invert=()):
    """rec: a loom.devices.Recorder; names: one VCD signal name per recorded pin.
    Times are in ns. invert: names whose level is flipped (an inverting line driver)."""
    ids = [chr(33 + i) for i in range(len(names))]
    with open(path, "w") as f:
        f.write("$timescale 1 ns $end\n$scope module loom $end\n")
        for i, n in zip(ids, names):
            f.write(f"$var wire 1 {i} {n} $end\n")
        f.write("$upscope $end\n$enddefinitions $end\n")
        last = None
        for c, v in rec.changes:
            v = tuple(x ^ (1 if n in invert else 0) for x, n in zip(v, names))
            f.write(f"#{c * NS}\n")
            for k, (i, x) in enumerate(zip(ids, v)):
                if last is None or last[k] != x:
                    f.write(f"{x}{i}\n")
            last = v
        f.write(f"#{(rec.changes[-1][0] + 100000) * NS}\n")


def decode(rec, names, decoders, annotations, downsample=30, invert=()):
    """Run sigrok-cli on the recording. decoders: list of -P specs, stacked in order
    (e.g. ["uart:rx=rx:baudrate=9600", "midi"]). annotations: the -A spec.
    downsample: VCD samples per sigrok sample (30 -> one sample per LOOM cycle).
    Returns the annotation lines with the decoder prefix removed."""
    d = tempfile.mkdtemp()
    try:
        p = os.path.join(d, "w.vcd")
        write_vcd(rec, names, p, invert)
        cmd = ["sigrok-cli", "-i", p, "-I", f"vcd:downsample={downsample}",
               "-P", ",".join(decoders), "-A", annotations]
        # sigrok-cli runs its decoders in its own embedded Python. A PYTHONHOME or PYTHONPATH
        # meant for another Python (OSS CAD Suite, ROS, a venv) breaks it, so leave them out.
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH")}
        env["SIGROKDECODE_DIR"] = FIXES
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600, env=env)
        if r.returncode:
            raise RuntimeError(r.stderr)
        return [l.split(": ", 1)[1] if ": " in l else l for l in r.stdout.splitlines()]
    finally:
        shutil.rmtree(d)
