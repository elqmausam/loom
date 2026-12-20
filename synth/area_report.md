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

- An 8x4 IHP tile is about 1728 × 632 µm ≈ 1.09 mm² (extrapolated from the 1x1, 1x2 and 2x2
  sizes; the template's GDS run will report the exact figure).
- After the two SRAM macros and ~0.05 mm² for macro halos and power straps, and at a
  60% placement density, about **0.53 mm²** of standard cells fit.
- 4 threads: 0.31 mm² of cells = **59%** of that. Fits, with room for the real RTL to grow.
- 8 threads: 0.55 mm² = **104%**. Does not fit.

**Decision: 4 threads.**

## Timing

ABC's longest combinational path (no wire load) is 2.9 ns in the LCU and 2.7 ns in the core,
against 16.7 ns at 60 MHz. Wires will add to this, but the margin is large.

## Levers if the real RTL comes out bigger

- Register file in latches (`sg13g2_dlhq_1`, 30.8 µm² vs 49.0 µm² per bit): saves ~10,000 µm².
- Host FIFOs depth 2 instead of 4: saves ~15,000 µm².
- Capture SRAM 256 × 32 instead of 512 × 32 (236.8 × 118.78 µm): saves ~51,000 µm².
