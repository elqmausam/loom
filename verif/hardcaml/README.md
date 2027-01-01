# LOOM in Hardcaml: a second simulator, a second language

`loom_tb.ml` reads LOOM's Verilog into [Hardcaml](https://github.com/janestreet/hardcaml)
with `hardcaml_of_verilog` (through yosys) and runs it in Hardcaml's cycle simulator,
Cyclesim. It replays the same scenarios as the iverilog lockstep bench (`../tb_core.v`), which
`../gen_core_vectors.py` writes from the Python golden model, and compares every cycle:

- all 20 pin outputs and output enables,
- which thread executed which instruction, and whether it completed,

and at the end every word each thread sent to the host and all 32 registers. Program and data
memory are loaded through the core's own host ports, not poked into the simulator.

So the same RTL is checked by two simulators that share no code (iverilog's event-driven
Verilog semantics, and yosys's synthesis read into OCaml), against a model written in a third
language.

## Install (WSL Ubuntu, once)

```bash
sudo apt install -y opam
opam init -y --disable-sandboxing
opam switch create loom 4.14.1          # Hardcaml v0.16 is built for OCaml 4.14
eval $(opam env --switch=loom)
opam install -y hardcaml.v0.16.0 hardcaml_of_verilog.v0.16.0 ppx_jane.v0.16.0
```

That takes about 15 minutes. yosys comes from OSS CAD Suite, which you already have.

## Run

```bash
eval $(opam env --switch=loom)
cd verif/hardcaml && ./run.sh            # 28 example scenarios + 20 random programs
./run.sh 100 5000                        # 100 random programs of 5000 cycles
```

It ends with `HARDCAML: ALL PASS`, or prints the first ten mismatches of each scenario.

Two things this bench has to do that the iverilog one does not: Cyclesim applies an
asynchronous reset only through `Cyclesim.reset` (holding `rst_n` low across a clock edge does
nothing), and `hardcaml_of_verilog` v0.16 predates yosys's `$mem_v2` memory cell and its
switch to bit-string parameters, so the yosys script maps small memories to registers, writes
the JSON with `-compat-int`, and `mem_v1.py` rewrites the two SRAM arrays as `$mem` cells.
