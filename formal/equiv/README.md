# Netlist equivalence: do the chip's gates do what the RTL says?

**Status: work in progress, not yet a fully passing check.**

The simulations and proofs elsewhere in this repository are about the RTL in `src/`. What gets
made is the gate-level netlist that the GDS build writes after synthesis, placement, clock-tree
buffering and timing repair. The gate-level cocotb run (`test/`, Tiny Tapeout `gl_test`)
already simulates that netlist; this folder aims at a proof that the two are the same circuit,
with yosys's own equivalence passes (`equiv.ys`).

How it works:

- **Matching.** Every flip-flop output and top-level port is paired by name between the RTL
  (gold) and the netlist (gate). On the RTL side only flip-flop outputs keep their names, with
  every alias their net goes by, so the designs are cut only at state: synthesis is free to
  share combinational logic, and a cut at a combinational signal would be a free input on one
  side only.
- **Proof.** `equiv_simple` proves each flip-flop's next state and each output, assuming the
  flip-flops it reads are already equal; `equiv_induct` takes what is left by induction.
- **Cells.** The standard cells' logic is read from the IHP PDK's Liberty file. Power pins and
  cells with no logic (fill, decap, tap, antenna) are removed first by `strip_power.py`.
- **SRAM macros.** Both sides use the stand-in in `sram_cut.v`, so what is checked is that the
  macro's pins are driven the same way and that both designs do the same with what it returns.

Where it stands:

- On the chip's own netlist from the 27.5 ns build, **2,568 of 3,496** pairs are proven and
  none is shown different. Almost all of the rest depend on 71 registers that reset to 1: the
  IHP flip-flop only resets to 0, so synthesis stores them complemented under generated names
  (`_00246_`), and they have no partner.
- v1.7 now stores those registers XORed with their reset value in the RTL itself (`brd_x`,
  `crcw_x`, `prev0_n`, `s1_n`, ...), so every flip-flop resets to 0 and keeps its name. Same
  behaviour: the full lockstep regression, both proofs, the planted bugs, cocotb and Hardcaml
  all pass on the changed RTL. On a netlist synthesised here from it, **3,254 of 3,558** pairs
  are proven; the rest are the two-entry host FIFOs' storage (and the three buses that carry
  it), which this sandbox's older yosys builds differently. The next GDS build gives the
  chip's own netlist for the same run.

## Run it

You need the netlist from a passing GDS build. In WSL, from the repository:

```bash
id=$(gh run list --workflow gds.yaml --branch main --status success --limit 1 --json databaseId --jq '.[0].databaseId')
rm -rf /tmp/tts && gh run download $id -n tt_submission -D /tmp/tts
find /tmp/tts -name '*.v'                      # the netlist, tt_um_loom.v
# (if the artifact is named differently, gh run view $id lists the artifacts)
cd formal/equiv && ./run.sh /tmp/tts/tt_um_loom.v
```

`run.sh` fetches the Liberty file from the IHP PDK repository the first time (or set
`LIB=/path/to/sg13cmos5l_stdcell_typ_1p20V_25C.lib`), runs for about ten minutes, and prints how
many pairs are proven; the full log is `equiv.log`.
