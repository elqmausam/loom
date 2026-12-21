# LOOM RTL

| File | Block | Status |
|---|---|---|
| `loom_lcu.v` | line-coding unit (one per thread) | cycle-exact with `sw/loom/model.py`, 2,000,000 random cycles |

## Checking the LCU against the golden model

`tb/gen_lcu_vectors.py` drives the model's LCU with random configurations, transfers, cancels
and pin activity (one thread action every 4 cycles, as on the chip) and writes every input and
every output for each cycle. `tb/tb_lcu.v` replays the inputs into the RTL and compares all
outputs every cycle: pin overlays, busy flags, received words, buffer, CRC, error flags.

```
cd rtl/tb
./run_lcu_seeds.sh 1 40 50000        # 40 seeds x 50,000 cycles, about a minute
python3 coverage.py 7 40000 /tmp/v.txt   # which LCU paths a seed exercises
```

Planted bugs are caught: an off-by-one Manchester sample point (9,107 bad cycles), clocked data
changing one cycle late (463), and continuous receive losing its SEAMLESS flag (4,554).
