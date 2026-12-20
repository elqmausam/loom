# Early area synthesis

`area_rtl/` is area-model Verilog for each block: same state and datapath widths as the golden
model, not functionally verified. Results are in `area_report.md` and `area_blocks.csv`.

```
export LIB=<IHP-Open-PDK>/ihp-sg13g2/libs.ref/sg13g2_stdcell/lib/sg13g2_stdcell_typ_1p20V_25C.lib
./synth_block.sh area_rtl/lcu.v lcu            # one LCU
./synth_block.sh area_rtl/regs.v regs 4 2      # register file, 4 threads
```
