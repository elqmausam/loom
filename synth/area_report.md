# Early area estimate (IHP SG13G2, typical 1.2 V, yosys 0.33 + ABC)

Area-model RTL in `area_rtl/` has the same state and datapath widths as the golden model,
but it is not functionally verified. The numbers are for deciding the configuration;
the real RTL replaces them in week 2. Each block is synthesized on its own (`synth_block.sh`),
so nothing is optimized across block boundaries.

## 4 threads

| Block | Cell area (µm²) |
|---|---:|
| Line-coding units (4 x 31,685) | 126,739 |
| Register file (8 x 16 bit per thread)  | 47,559 |
| Pipeline, decode, ALU, branch, per-thread PC/timer  | 45,118 |
| FIFOs (4 channels + host in/out per thread, depth 4)  | 64,515 |
| Pin sync and overlay combine  | 7,359 |
| Capture / replay engine  | 13,727 |
| Host SPI interface  | 7,631 |
| **Standard-cell logic** | **312,649** |
| 2 SRAM macros `RM_IHPSG13_1P_512x32_c2_bm_bist` (416.64 × 191.34 µm each) | 159,440 |
| **Total** | **472,089** (= 0.47 mm²) |

## 8 threads

| Block | Cell area (µm²) |
|---|---:|
| Line-coding units (8 x 31,685) | 253,478 |
| Register file (8 x 16 bit per thread)  | 95,198 |
| Pipeline, decode, ALU, branch, per-thread PC/timer  | 63,857 |
| FIFOs (4 channels + host in/out per thread, depth 4)  | 107,508 |
| Pin sync and overlay combine  | 10,175 |
| Capture / replay engine  | 13,727 |
| Host SPI interface  | 7,631 |
| **Standard-cell logic** | **551,575** |
| 2 SRAM macros `RM_IHPSG13_1P_512x32_c2_bm_bist` (416.64 × 191.34 µm each) | 159,440 |
| **Total** | **711,015** (= 0.71 mm²) |

## Does it fit?

- An 8x4 IHP tile is 1724.16 × 710.64 µm = 1.225 mm² (measured: LEF from the template's
  GDS run on the IHP shuttle branch).
- After the two SRAM macros and ~0.05 mm² for macro halos and power straps, and at a
  60% placement density, about **0.61 mm²** of standard cells fit.
- 4 threads: 0.31 mm² of cells = **51%** of that. Fits, with room for the real RTL to grow.
- 8 threads: 0.55 mm² = **90%**. Too close: no margin for the real RTL, routing or timing fixes.

**Decision: 4 threads.**

## Timing

ABC's longest combinational path (no wire load) is 2.9 ns in the LCU and 2.7 ns in the core,
against 16.7 ns at 60 MHz. Wires will add to this, but the margin is large.

## Levers if the real RTL comes out bigger

- Register file in latches (`sg13g2_dlhq_1`, 30.8 µm² vs 49.0 µm² per bit): saves ~10,000 µm².
- Host FIFOs depth 2 instead of 4: saves ~15,000 µm².
- Capture SRAM 256 × 32 instead of 512 × 32 (236.8 × 118.78 µm): saves ~51,000 µm².

## Update 21 Dec: real LCU RTL

`rtl/loom_lcu.v` (cycle-exact with the model, 2 million random cycles compared) synthesizes to
**48,235 µm²**, 52% more than the area model's 31,685 µm². It holds more state: the
registered thread interface, CRC masks, the receive buffer and its flags.

With 4 real LCUs, standard-cell logic becomes about **378,848 µm²** = 62% of the
0.61 mm² that fits. Still comfortable, and 4 threads remains the decision.

Timing of the LCU (ABC, typical corner, no wires): 10.1 ns without buffering, **5.0 ns** with
buffering and gate sizing as the real flow does. The thread-to-LCU register keeps instruction
decode out of this path.

## Update 21 Dec: whole core RTL

`rtl/loom_core.v` (threads, decode, ALU, 4 LCUs, queues, events, pins, capture, replay; the two
SRAMs as `RM_IHPSG13_1P_512x32_c2_bm_bist` macros) synthesizes to **386,511 µm²** of standard
cells (25,354 cells, 3,552 flip-flops), plus 159,440 µm² for the two macros. The host SPI port
(~8,000 µm² estimated) is still to come.

That is **63%** of the ~0.61 mm² of standard cells that fit in the 8x4 tile at 60% density.

Longest path (ABC, typical corner, with buffering and sizing, no wires): **5.7 ns** against
16.7 ns at 60 MHz.

## Update 21 Dec (evening): first hardening attempt, and area cut

The first LibreLane run placed the design at 51% utilization (61.5% after timing repair at
60 MHz) and global routing overflowed in 4,251 places. Detailed routing went from 38,774
violations to 1,366 in five passes of 15-35 minutes each and was still running when GitHub
stopped the job at 6 hours.

Changes, all checked against the model again (LCU 1.5 M random cycles, core 172 scenarios,
model 96 tests, cocotb 5 tests):
- register file 3 read ports -> 2 (register-form ALU ops read rt through port A)
- one shared thread -> LCU action register in the core instead of one per LCU
- CRC width masks computed instead of registered; only INIT_HI stored
- LCU pin overlay sent as pin number + level (16 bits) and decoded in the core (was 60 bits)
- host port: one shared byte accumulator instead of six data registers
- host FIFOs 2 deep instead of 4 (ISA v1.1 note)
- clock target 25 ns (40 MHz) instead of 16.67 ns; detailed routing capped at 30 passes

Standard cells (yosys + ABC, flattened): 387,652 -> **332,459 µm²**; flip-flops 3,552 -> 3,058.
Per LCU 47,339 -> 36,917 µm² (+1,588 for its decoder); host port 30,652 -> 18,655 µm².

## Update 23 Dec: hardened
The 8x4 GDS now builds, routes with 0 violations, and passes precheck and the gate-level test.
- The flow had picked ABC strategy `DELAY 4`, which added 8,290 buffers (~87,000 µm²). With
  `SYNTH_STRATEGY: AREA 0` the netlist matches local synthesis (~334,000 µm²), and Metal3 (the
  only horizontal routing layer for projects on CMOS5L) dropped from 81% to 57% use, with zero
  global-routing overflow.
- Placement blockage between the two SRAMs, and Metal4 routing blockage over both macros.
- IR-drop report skipped: its only findings were VPWR stripes crossing the SRAM LEF's obstruction
  over the empty gap between each VDD! and VDDARRAY! column segment (both tied to VPWR; no Metal4
  in that gap in the macro GDS).
- Clock 30 ns (33.3 MHz): setup slack +1.6 ns at nom_slow_1p08V_125C, +12.3 ns typical. At 25 ns
  the slow corner failed by 3.4 ns; the worst paths start at the program SRAM (6.8 ns clock to
  data out at the slow corner).
