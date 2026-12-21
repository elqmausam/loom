# LOOM verification against the golden model

The RTL is in `src/` (Tiny Tapeout needs it there). These benches compare it with the Python
model in `sw/`; `test/` holds Tiny Tapeout's cocotb test, which drives the chip through its pins.

| File (in `src/`) | Block | Status |
|---|---|---|
| `loom_lcu.v` | line-coding unit (one per thread) | cycle-exact with `sw/loom/model.py`, 2,000,000 random cycles |
| `loom_core.v` | threads, decode, ALU, queues, events, pins, capture, replay, 4 LCUs | cycle-exact with the model: 222 scenarios, 0 errors |
| `loom_sram.v` | 512 x 32 SRAM (IHP macro; behavioural with `LOOM_BEHAV_SRAM`) and the depth-4 FIFO | |
| `loom_host.v` | SPI host port (commands in the file header) | cocotb: `test/` |
| `tt_um_loom.v` | Tiny Tapeout top: pins, reset synchroniser | cocotb: `test/` |

## Checking the LCU against the golden model

`tb/gen_lcu_vectors.py` drives the model's LCU with random configurations, transfers, cancels
and pin activity (one thread action every 4 cycles, as on the chip) and writes every input and
every output for each cycle. `tb/tb_lcu.v` replays the inputs into the RTL and compares all
outputs every cycle: pin overlays, busy flags, received words, buffer, CRC, error flags.

```
cd verif
./run_lcu_seeds.sh 1 40 50000        # 40 seeds x 50,000 cycles, about a minute
python3 coverage.py 7 40000 /tmp/v.txt   # which LCU paths a seed exercises
```

Planted bugs are caught: an off-by-one Manchester sample point (9,107 bad cycles), clocked data
changing one cycle late (463), and continuous receive losing its SEAMLESS flag (4,554).

## Checking the core against the golden model

`tb/gen_core_vectors.py` runs the whole model (minus the host SPI port) and records, every
cycle, the pin levels, the host traffic, the pin outputs and which instruction each thread
executed. `tb/tb_core.v` replays it into `loom_core` and compares, every cycle, the pin outputs
and the executed instruction (thread, PC, completed or stalled); at the end, every word the
threads sent to the host and all 32 registers.

Scenarios: the example programs with their reference devices (`uart`, `spi`, `i2c`, `usb`,
`crc`, `capture`, `bridge` with four protocols at once), `capidle` (a 140,000-cycle capture that
must write overflow entries) and `random` (constrained-random programs on all four threads,
random pin activity, random host traffic; every instruction completes across the seeds:
`python3 core_coverage.py 20 5000`).

```
cd verif
./run_core.sh uart 1 8000          # one scenario
./run_core_all.sh 200 5000         # all scenarios x 3 seeds + 200 random seeds, ~2.5 minutes
```

Planted bugs it catches: the wait instruction losing its extra slots, a replay step of 0
not counting as 1, `SHR` by 16 or more, `BTZ` reading the timer before its decrement (random
seed 8, thanks to the small-`TSET` bias), and capture missing its overflow entry (`capidle`).
