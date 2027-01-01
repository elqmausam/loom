"""Make a Tiny Tapeout gate-level netlist readable by yosys's functional cell models.

The netlist in the tt_submission artifact is the powered one: every cell has .VDD/.VSS pins
and the top module has VPWR/VGND ports. The cell models come from the Liberty file, which keeps
power pins as pg_pin groups, not pins, so those connections are dropped here. Filler, decap,
tap and antenna cells have no logic and are dropped too.

usage: python3 strip_power.py IN.v OUT.v"""
import re
import sys

src = open(sys.argv[1]).read()
n0 = len(src)
src = re.sub(r"`ifdef\s+USE_POWER_PINS.*?`endif\s*", "", src, flags=re.S)
src = re.sub(r",?\s*\.(VDD|VSS|VPWR|VGND|VPB|VNB)\s*\([^)]*\)", "", src)
src = re.sub(r"\(\s*,", "(", src)
phys = r"sg13cmos5l_(fill|decap|tap|antennanp|sighold)\w*"
src = re.sub(r"\n\s*" + phys + r"\s+\S+\s*\([^;]*\);", "", src)
src = re.sub(r"\n\s*" + phys + r"\s+\S+\s*;", "", src)
src = re.sub(r"\b(input|output|inout|wire)\s+(VPWR|VGND|VDD|VSS)\s*;", "", src)
src = re.sub(r"\(\s*(VPWR|VGND)\s*,\s*", "(", src)
src = re.sub(r",\s*(VPWR|VGND)\b(?=[\s,)])", "", src)
open(sys.argv[2], "w").write(src)
print("stripped %d -> %d bytes" % (n0, len(src)))
