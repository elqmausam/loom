# SPDX-FileCopyrightText: © 2026 Saniya Kureshi
# SPDX-License-Identifier: Apache-2.0
"""LOOM on its real pins: a Python SPI host loads assembled programs, runs threads, talks to
them through the host FIFOs, and checks protocol output decoded straight off the pins.
Runs on the RTL and, after hardening, on the gate-level netlist."""
import os
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "sw"))
from loom.asm import assemble  # noqa: E402

HALF = 6                    # SCK half period in clk cycles (SCK = clk / 12)


class Host:
    def __init__(self, dut):
        self.dut = dut
        self.ui = 0b001     # CS high, SCK low, MOSI low

    def _set(self, bit, v):
        self.ui = (self.ui & ~(1 << bit)) | (int(v) << bit)
        self.dut.ui_in.value = self.ui

    async def xfer(self, out):
        """One SPI transaction: send the bytes in `out`, return the bytes received."""
        dut = self.dut
        self._set(0, 0)
        await ClockCycles(dut.clk, 12)
        got = []
        for byte in out:
            v = 0
            for i in range(7, -1, -1):
                self._set(2, (byte >> i) & 1)
                await ClockCycles(dut.clk, HALF)
                v = (v << 1) | (int(dut.uo_out.value) & 1)     # sample MISO, then raise SCK
                self._set(1, 1)
                await ClockCycles(dut.clk, HALF)
                self._set(1, 0)
            got.append(v)
        await ClockCycles(dut.clk, HALF)
        self._set(0, 1)
        await ClockCycles(dut.clk, 12)
        return got

    async def status(self):
        r = await self.xfer([0x30] + [0] * 7)
        return dict(run=r[1] & 15, halted=r[1] >> 4, events=r[2], id=r[7])

    async def write_prog(self, addr, words):
        b = [0x01, addr >> 8, addr & 255]
        for w in words:
            b += [(w >> 24) & 255, (w >> 16) & 255, (w >> 8) & 255, w & 255]
        await self.xfer(b)

    async def read_mem(self, cmd, addr, n):
        r = await self.xfer([cmd, addr >> 8, addr & 255, 0] + [0] * (4 * n))
        d = r[4:]
        return [(d[4 * i] << 24) | (d[4 * i + 1] << 16) | (d[4 * i + 2] << 8) | d[4 * i + 3] for i in range(n)]

    async def write_dmem(self, addr, words):
        b = [0x03, addr >> 8, addr & 255]
        for w in words:
            b += [(w >> 24) & 255, (w >> 16) & 255, (w >> 8) & 255, w & 255]
        await self.xfer(b)

    async def set_pc(self, t, pc):
        await self.xfer([0x11, t, pc >> 8, pc & 255])

    async def run(self, mask):
        await self.xfer([0x10, mask])

    async def push(self, t, words):
        b = [0x20, t]
        for w in words:
            b += [w >> 8, w & 255]
        return await self.xfer(b)

    async def pop(self, t, n):
        r = await self.xfer([0x21, t, 0] + [0] * (3 * n))
        out = []
        for i in range(n):
            v, hi, lo = r[3 + 3 * i: 6 + 3 * i]
            if v & 1:
                out.append((hi << 8) | lo)
        return out

    async def thread(self, t):
        r = await self.xfer([0x31, t, 0] + [0] * 18)
        pc = (r[3] << 8) | r[4]
        regs = [(r[5 + 2 * i] << 8) | r[6 + 2 * i] for i in range(8)]
        return pc, regs

    async def load(self, prog):
        await self.run(0)
        await self.write_prog(0, prog.words)
        for t, pc in prog.entries.items():
            await self.set_pc(t, pc)


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    dut.ena.value = 1
    dut.ui_in.value = 0b001
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 10)
    return Host(dut)


@cocotb.test()
async def test_status(dut):
    h = await start(dut)
    st = await h.status()
    assert st["id"] == 0x4C, st
    assert st["run"] == 0 and st["halted"] == 0


@cocotb.test()
async def test_program_memory_and_echo_thread(dut):
    """Load a program, read it back, run it, and talk to it through the host FIFOs."""
    h = await start(dut)
    prog = assemble(text="""
.entry 2 echo
echo:
    pset  13, 1                 ; uo_out[1] high: the thread is alive
loop:
    pull  r1, HOST
    add   r1, r1, 1
    push  HOST, r1
    jmp   loop
""")
    await h.load(prog)
    back = await h.read_mem(0x02, 0, len(prog.words))
    assert back == prog.words, (back, prog.words)
    await h.run(1 << 2)
    await ClockCycles(dut.clk, 20)
    assert (int(dut.uo_out.value) >> 1) & 1 == 1
    await h.push(2, [41, 0x1233, 0xFFFF])
    await ClockCycles(dut.clk, 50)
    got = await h.pop(2, 4)
    assert got == [42, 0x1234, 0x0000], got
    pc, regs = await h.thread(2)
    assert regs[1] == 0x0000 and prog.entries[2] <= pc < len(prog.words), (pc, regs)
    st = await h.status()
    assert st["run"] == 0b0100, st


@cocotb.test()
async def test_data_memory(dut):
    h = await start(dut)
    words = [0x12345678, 0xDEADBEEF, 0, 0xFFFFFFFF, 0x0F0F0F0F]
    await h.write_dmem(100, words)
    assert await h.read_mem(0x04, 100, len(words)) == words
    # a thread reads data memory written by the host
    prog = assemble(text="""
.entry 0 go
go: li    r1, 100
    ldm   r2, r1, 1, 1          ; upper half of word 101
    push  HOST, r2
    halt
""")
    await h.load(prog)
    await h.run(1)
    await ClockCycles(dut.clk, 60)
    assert await h.pop(0, 1) == [0xDEAD]
    assert (await h.status())["halted"] == 1


async def uart_rx(dut, bit, cpb, n):
    """Decode n 8N1 bytes from uio_out[bit] at cpb clock cycles per bit."""
    out = []
    # the line counts only once the thread drives it and it idles high
    while not ((int(dut.uio_oe.value) >> bit) & 1 and (int(dut.uio_out.value) >> bit) & 1):
        await RisingEdge(dut.clk)
    for _ in range(n):
        while (int(dut.uio_out.value) >> bit) & 1:
            await RisingEdge(dut.clk)
        await ClockCycles(dut.clk, cpb // 2)
        assert ((int(dut.uio_out.value) >> bit) & 1) == 0, "start bit"
        v = 0
        for i in range(8):
            await ClockCycles(dut.clk, cpb)
            v |= ((int(dut.uio_out.value) >> bit) & 1) << i
        await ClockCycles(dut.clk, cpb)
        assert ((int(dut.uio_out.value) >> bit) & 1) == 1, "stop bit"
        out.append(v)
    return out


@cocotb.test()
async def test_uart_example(dut):
    """sw/examples/uart.s on the chip: the transmitter thread sends host bytes on uio[2]."""
    h = await start(dut)
    prog = assemble(os.path.join(HERE, "..", "sw", "examples", "uart.s"))
    await h.load(prog)
    await h.run(0b01)                       # transmitter thread only
    cpb = 16
    rx = cocotb.start_soon(uart_rx(dut, 2, cpb, 3))
    await h.push(0, [cpb] + list(b"LMx"))
    for _ in range(200):
        if rx.done():
            break
        await ClockCycles(dut.clk, 50)
    assert rx.done(), "no UART frames"
    assert bytes(rx.result()) == b"LMx"
    assert (int(dut.uio_oe.value) >> 2) & 1 == 1


@cocotb.test()
async def test_pins_and_events(dut):
    """Host writes the pin registers (safe levels before a program starts) and event flags."""
    h = await start(dut)
    out = (1 << 13) | (1 << 3) | (1 << 19)          # uo_out[1], uio[3], uo_out[7]
    oe = (1 << 3) | (1 << 5)                        # drive uio[3] and uio[5]
    await h.xfer([0x40, out >> 16, (out >> 8) & 255, out & 255, oe >> 16, (oe >> 8) & 255, oe & 255])
    await ClockCycles(dut.clk, 5)
    uo, uio_out, uio_oe = int(dut.uo_out.value), int(dut.uio_out.value), int(dut.uio_oe.value)
    assert (uo >> 1) & 1 == 1 and (uo >> 7) & 1 == 1 and (uo >> 2) & 1 == 0, hex(uo)
    assert uio_oe == 0b00101000 and (uio_out >> 3) & 1 == 1 and (uio_out >> 5) & 1 == 0
    await h.xfer([0x50, 0b10100101, 0])
    assert (await h.status())["events"] == 0b10100101
    await h.xfer([0x50, 0, 0b00000101])
    assert (await h.status())["events"] == 0b10100000
    # a thread waits on an event the host sets
    prog = assemble(text="""
.entry 1 w
w:  evwait 6
    li     r1, 77
    push   HOST, r1
    halt
""")
    await h.load(prog)
    await h.run(0b10)
    await ClockCycles(dut.clk, 40)
    assert await h.pop(1, 1) == []
    await h.xfer([0x50, 1 << 6, 0])
    await ClockCycles(dut.clk, 40)
    assert await h.pop(1, 1) == [77]


@cocotb.test()
async def test_board_script_commands(dut):
    """host/loom_board.py's command encodings (the demo-board script) drive the chip: load
    examples/ws2812.s, write LED colours into data memory, and decode the strip on uo_out[6]
    with a WS2812B timing checker (20 ns clock here, so 21 cycles per third of a bit)."""
    sys.path.insert(0, os.path.join(HERE, "..", "host"))
    import loom_board as lb
    from loom.devices import WS2812Chain
    h = await start(dut)
    prog = assemble(os.path.join(HERE, "..", "sw", "examples", "ws2812.s"))
    await h.xfer(lb.cmd_run(0))
    await h.xfer(lb.cmd_write_prog(0, prog.words))
    for t, pc in prog.entries.items():
        await h.xfer(lb.cmd_set_pc(t, pc))
    colours = [(255, 0, 0), (0x12, 0x34, 0x56), (0, 0, 255)]
    await h.xfer(lb.cmd_write_dmem(16, [(r << 16) | (g << 8) | b for r, g, b in colours]))
    assert lb.parse_read_mem(await h.xfer(lb.cmd_read_mem(True, 16, 3)), 3)[1] == 0x123456
    await h.xfer(lb.cmd_run(1))
    strip = WS2812Chain(0, len(colours), ns=20)

    async def watch():
        c = 0
        while True:
            await RisingEdge(dut.clk)
            strip.observe(c, (int(dut.uo_out.value) >> 6) & 1)
            c += 1
    cocotb.start_soon(watch())
    for w in [21, 16, len(colours)]:               # push only while there is room
        while lb.parse_status(await h.xfer(lb.cmd_status()))["hin"][0] >= lb.HDEPTH:
            pass
        await h.xfer(lb.cmd_push(0, [w]))
    for _ in range(100):
        s = lb.parse_status(await h.xfer(lb.cmd_status()))
        if s["hout"][0]:
            break
        await ClockCycles(dut.clk, 500)
    assert lb.parse_pop(await h.xfer(lb.cmd_pop(0, 1)), 1) == [0x8000]
    await ClockCycles(dut.clk, 3000)
    assert strip.errors == []
    assert strip.frames == [colours]
