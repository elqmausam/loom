"""WS2812 LED strip in firmware (examples/ws2812.s), checked by a decoder that knows only the
WS2812B datasheet timing in nanoseconds (30 ns per cycle = 33.3 MHz)."""
import random
from loom.sim import load, Host
from loom.devices import WS2812Chain

DOUT = 18                       # OUT6
THIRD = 14                      # cycles per third of a bit at 33.3 MHz


def run_frames(colours_per_frame, base=40):
    n = max(len(c) for c in colours_per_frame)
    strip = WS2812Chain(DOUT, n)
    m = load("ws2812.s", devices=[strip])
    h = Host(m)
    h.send(0, THIRD)
    for colours in colours_per_frame:
        for i, (r, g, b) in enumerate(colours):
            m.dmem[base + i] = (r << 16) | (g << 8) | b
        acks = len(h.got[0])
        h.send(0, base, len(colours))
        ok = h.run(24 * 3 * THIRD * len(colours) + 20000, until=lambda h: len(h.got[0]) > acks)
        assert ok and h.got[0][-1] == 0x8000
    return strip


def test_colours_reach_the_strip():
    colours = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (0x12, 0x34, 0x56), (0, 0, 0), (255, 255, 255)]
    strip = run_frames([colours])
    assert strip.errors == []
    assert strip.frames == [colours]


def test_pulse_widths_exact():
    """Every high pulse is exactly one third (0) or two thirds (1) of a bit: 0.42 / 0.84 us."""
    strip = run_frames([[(0xA5, 0x5A, 0xF0)]])
    assert set(strip.highs) == {THIRD, 2 * THIRD}


def test_long_strip_and_second_frame():
    rng = random.Random(7)
    f1 = [tuple(rng.randrange(256) for _ in range(3)) for _ in range(30)]
    f2 = [tuple(rng.randrange(256) for _ in range(3)) for _ in range(30)]
    strip = run_frames([f1, f2])
    assert strip.errors == []
    assert strip.frames == [f1, f2]


def test_decoder_catches_wrong_timing():
    """The same program with 8-cycle thirds (0.24 / 0.48 us pulses) is out of spec, and the
    reference decoder must say so: it doesn't just accept whatever LOOM sends."""
    strip = WS2812Chain(DOUT, 1)
    m = load("ws2812.s", devices=[strip])
    m.dmem[0] = 0x00FF00
    h = Host(m)
    h.send(0, 8, 0, 1)
    h.run(30000, until=lambda h: h.got[0])
    assert strip.errors
