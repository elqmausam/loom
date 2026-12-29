# Two sigrok decoders, fixed

LOOM's waveforms are exact to the clock cycle, and that showed up two off-by-one bugs in the
decoders that ship with libsigrokdecode 0.5.3 (Ubuntu 24.04). Both decoders are copied here
unchanged except for the fix, under new ids so the stock ones still work. Both are GPL-3.0,
like the rest of libsigrokdecode.

- **ps2fix** (from `ps2`): a PS/2 frame is 11 bits, but the stock decoder finished a frame only
  on the 12th falling clock edge. That edge is the next frame's start bit, so with frames one
  after another every frame after the first came out shifted, with a parity error. Fixed by
  completing the frame on the 11th edge.
- **dmx512fix** (from `dmx512`): DMX512 allows zero mark time between slots. The stock decoder
  takes its last stop-bit sample exactly where the next start bit begins, then waits for the
  line to fall, and so skipped the start bit of every back-to-back slot. Fixed by starting the
  next slot at once when that sample is already low.

`oracles/check_all.py` runs both the stock and the fixed decoder on the same recording, so the
difference is visible.
