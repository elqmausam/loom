# Formal proofs

Two of LOOM's central claims are proven with SymbiYosys (k-induction), not just tested.
The properties live in the `.svh` files here and are pulled into the RTL only when a formal
define is set, so they never reach synthesis.

| Proof | Claim | Time |
|---|---|---|
| `core_isolation.sby` | In cycle c only thread c mod 4 can execute, and it executes exactly when its own run flag, halt flag and delay counter say so. A thread's pc, link, timer, delay, run/halt state and registers change only in its own slot (or by a host command naming it). | ~20 s |
| `lcu_tx_timing.sby` | A TX issued in cycle e drives bit k of the word for exactly cycles e+2+k·BRD … e+2+(k+1)·BRD−1, then releases the pin; with `DIFF` the clock pin carries the complement for exactly the same cycles, and with `EOP` both pins then give exactly two bit times of SE0 and one of J. Proven for **every** BRD (2–65,535), length (1–16), data word, bit order, inversion, open-drain, `DIFF` and `EOP` setting. | ~2 s |

Both are unbounded proofs: they hold for every reachable state, not just for a number of
cycles. Each also has a `cover` task showing the property isn't vacuous (every thread can
complete an instruction; a whole transfer can happen).

In the thread-isolation proof the line-coding units and SRAMs are cut out and replaced by
unconstrained values, so the result holds whatever they do.

**Do the proofs have teeth?** `mutate.sh` plants 12 bugs (another thread's flag gating
execution, a pc written in the wrong slot, register write-back tagged with the wrong thread,
a timer counting in other threads' slots, a bit one cycle too long, swapped bit order, a
dropped last bit, a wrong minimum BRD, a differential pin that isn't inverted or is driven
without `DIFF`, an end of packet with J instead of SE0 or one bit of SE0 too few). Each one
makes a proof fail with a counterexample.

```
cd formal
sby -f core_isolation.sby        # PASS (prove and cover)
sby -f lcu_tx_timing.sby         # PASS (prove and cover)
./mutate.sh                      # 12 of 12 planted bugs caught, about 3 minutes
```

Needs Yosys, SymbiYosys and the z3 solver (all in the OSS CAD Suite).

**Scope.** The timing proof covers unclocked NRZ transmit without bit stuffing. The other
line codes, clocked modes, receive and stuffing are checked against the golden model in
simulation (`verif/`), not proven. Isolation is about who executes and whose state changes;
threads still affect each other on purpose through the shared queues, events, pins and
memory they use.
