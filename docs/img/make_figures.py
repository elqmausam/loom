"""Waveform figures for the README, drawn from the cycle-exact model (sw/).
    cd sw && python3 ../docs/img/make_figures.py"""
import os
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
sys.path.insert(0, os.getcwd())
from loom.sim import load, Host
from loom import devices as dv

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)))
NS = 30
plt.rcParams.update({"font.size": 9, "font.family": "DejaVu Sans"})


def steps(ax, rec, i, y, t0, t1, scale, label, color="#1f4e79"):
    xs, ys, last = [t0], [], None
    pts = [(c * NS / scale, v[i]) for c, v in rec.changes]
    v0 = [v for t, v in pts if t <= t0][-1:] or [pts[0][1]]
    xs, ys = [t0], [v0[0]]
    for t, v in pts:
        if t0 < t < t1:
            xs += [t, t]
            ys += [ys[-1], v]
    xs.append(t1)
    ys.append(ys[-1])
    ax.plot(xs, [y + 0.7 * v for v in ys], color=color, lw=1.2)
    ax.text(t0 - (t1 - t0) * 0.01, y + 0.35, label, ha="right", va="center")


def fig_servos():
    rec = dv.Recorder([13, 14, 15, 16])
    m = load("servo.s", devices=[rec])
    h = Host(m)
    for t, us in enumerate([1000, 1500, 2000, 1234]):
        h.send(t, us)
    h.run(1_500_000)
    fig, ax = plt.subplots(figsize=(7.5, 2.4))
    t0 = rec.edges(0)[0][0] * NS / 1000 - 100
    for i, us in enumerate([1000, 1500, 2000, 1234]):
        steps(ax, rec, i, 3 - i, t0, t0 + 2600, 1000, f"thread {i}  ")
        ax.text(t0 + 2620, 3 - i + 0.35, f"{us} µs", va="center", color="#555")
    ax.set_xlim(t0 - 50, t0 + 2900)
    ax.set_yticks([])
    ax.set_xlabel("µs")
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_title("servo.s: one program on all four threads, each pulse exact to 60 ns", loc="left")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "servos.png"), dpi=150)


def fig_swd():
    t = dv.SwdTarget(13, 0)
    rec = dv.Recorder([13, 0])
    m = load("swd.s", devices=[t, rec])
    h = Host(m)
    h.send(0, 8, 0x100, 0b0010)
    h.run(30000, until=lambda h: len(h.got[0]) >= 4)
    clk = [c for c, v in rec.edges(0) if v == 1]
    # the DPIDR read: from the request's start bit
    start = [c for c in clk if c > clk[0] + 150 * 8][0] if False else None
    rises = clk
    k0 = len(rises) - 46 - 8
    t0, t1 = rises[k0] * NS / 1000 - 0.3, rises[-1] * NS / 1000 + 0.5
    fig, ax = plt.subplots(figsize=(7.5, 1.9))
    steps(ax, rec, 0, 1.2, t0, t1, 1000, "SWCLK  ")
    steps(ax, rec, 1, 0, t0, t1, 1000, "SWDIO  ")
    spans = [(0, 8, "request (host)", "#dbe8f5"), (8, 9, "", "#eeeeee"), (9, 12, "ACK", "#fbe3c8"),
             (12, 45, "DPIDR = 0x2BA01477 (target)", "#fbe3c8"), (45, 46, "", "#eeeeee")]
    for a, bnd, txt, col in spans:
        xa = rises[k0 + a] * NS / 1000 - 0.12
        xb = rises[min(k0 + bnd, len(rises) - 1)] * NS / 1000 - 0.12
        ax.axvspan(xa, xb, ymin=0.0, ymax=0.45, color=col, zorder=0)
        if txt:
            ax.text((xa + xb) / 2, -0.35, txt, ha="center", fontsize=8)
    ax.set_yticks([])
    ax.set_ylim(-0.6, 2.1)
    ax.set_xlabel("µs")
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_title("swd.s reading a Cortex-M debug port: SWDIO changes direction twice per transfer",
                 loc="left")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "swd.png"), dpi=150)


def fig_i2c_stretch():
    ctl = dv.I2CController(6, 7, 400, [("w", 0x42, [0x10])])
    rec = dv.Recorder([6, 7])
    m = load("i2c_target.s", devices=[ctl, rec])
    h = Host(m)
    h.send(0, 0x42)
    h.run(100000, until=lambda h: ctl.done)
    e = rec.changes
    t0, t1 = e[1][0] * NS / 1000 - 1, e[-1][0] * NS / 1000 + 1
    fig, ax = plt.subplots(figsize=(7.5, 1.7))
    steps(ax, rec, 0, 1.2, t0, t1, 1000, "SCL  ")
    steps(ax, rec, 1, 0, t0, t1, 1000, "SDA  ")
    ax.set_yticks([])
    ax.set_xlabel("µs")
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.set_title("i2c_target.s at 400 kHz: LOOM stretches SCL after each byte while it decides to ACK",
                 loc="left")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "i2c_stretch.png"), dpi=150)


if __name__ == "__main__":
    fig_servos()
    fig_swd()
    fig_i2c_stretch()
