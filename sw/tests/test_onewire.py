"""1-Wire controller in firmware (examples/onewire.s) against a reference 1-Wire target that
checks the standard-speed timing in microseconds (30 ns per cycle = 33.3 MHz)."""
import pytest
from loom.sim import load, Host
from loom.devices import OneWireDevice, crc8_dallas

DQ = 4                                   # UIO4
ROM = [0x28, 0xFF, 0x64, 0x1E, 0x0F, 0x16, 0x03]
ROM = ROM + [crc8_dallas(ROM)]           # family code, serial, CRC: like a DS18B20


def session(cmds, dev=None, cycles=400000):
    m = load("onewire.s", devices=[dev] if dev else [])
    h = Host(m)
    replies = sum(1 for c in cmds if c >> 8 in (1, 3))
    h.send(0, *cmds)
    h.run(cycles, until=lambda h: len(h.got[0]) >= replies)
    return h.got[0]


@pytest.mark.parametrize("hold_us", [15, 30, 60])
def test_read_rom(hold_us):
    """reset, READ ROM (0x33), read 8 bytes: the ROM code comes back and its CRC checks.
    hold_us = how long the target holds a 0 bit: 15 us is the datasheet minimum."""
    dev = OneWireDevice(DQ, ROM, hold_us=hold_us)
    got = session([0x100, 0x233] + [0x300] * 8, dev)
    assert got[0] == 0                   # presence pulse seen
    assert got[1:] == ROM
    assert crc8_dallas(got[1:8]) == got[8]
    assert dev.errors == []
    assert dev.log == [("reset",), ("W", 0x33)]


def test_write_bytes():
    """reset, SKIP ROM (0xCC), CONVERT T (0x44): what a DS18B20 temperature read starts with."""
    dev = OneWireDevice(DQ, ROM)
    got = session([0x100, 0x2CC, 0x244, 0x100], dev)
    assert got == [0, 0]
    assert dev.errors == []
    assert dev.log == [("reset",), ("W", 0xCC), ("W", 0x44), ("reset",)]


def test_no_device():
    """Nobody on the bus: the pull-up keeps the line high, no presence."""
    assert session([0x100]) == [1]


def test_sample_point_matters():
    """A target that holds its 0 bits for only 10 us (shorter than the 1-Wire minimum of
    15 us) is read wrongly: the test can tell a good sample point from a bad one."""
    dev = OneWireDevice(DQ, ROM, hold_us=10)
    got = session([0x100, 0x233] + [0x300] * 8, dev)
    assert got[1:] != ROM
