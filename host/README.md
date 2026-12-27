# Running LOOM from the Tiny Tapeout demo board

`loom_board.py` drives LOOM from the demo board's RP2350 with MicroPython and the `ttboard`
SDK. It bit-bangs LOOM's SPI host port (ui_in[0] CS, ui_in[1] SCK, ui_in[2] MOSI,
uo_out[0] MISO) and wraps every host command: load a program, start threads, push and pop
words, read and write data memory, set pins and events. Ready-made demos: `demo_uart`,
`demo_ws2812`, `demo_onewire`, `demo_replay`.

1. On your computer, assemble a program:
   `cd sw && python3 -m loom.asm examples/ws2812.s --json ws2812.json`
2. Copy `loom_board.py` and the `.json` file to the board (for example with `mpremote cp`).
3. On the board:

```python
from loom_board import LoomBoard, demo_ws2812
loom = LoomBoard()                     # selects tt_um_loom, 25 MHz clock
print(loom.status())                   # id 0x4c = LOOM is answering
demo_ws2812(loom, [(255, 0, 0), (0, 255, 0), (0, 0, 255)])   # strip on uo_out[6]
```

To try your own protocol: copy an example (`uart.s` is the shortest), change it, assemble it,
check it on the model (`sw/tests/test_uart.py` shows how), then `loom.load("mine.json")`,
`loom.run(mask)`, `loom.push(...)`, `loom.pop(...)`. No change to the chip is needed.

**What is tested:** the command encodings (`cmd_*`, `parse_*`) are the same functions that
`test/test.py::test_board_script_commands` uses to drive the RTL and the gate-level netlist,
loading `ws2812.s` and checking the LED data on the pin. **Not tested yet:** the bit-banging
layer and the `ttboard` calls, which need a real demo board.
