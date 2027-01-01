#!/bin/bash
# Equivalence of the RTL in src/ and a gate-level netlist of LOOM (yosys, OSS CAD Suite).
# usage: ./run.sh path/to/tt_um_loom.v          see README.md for where the netlist comes from
set -e
cd "$(dirname "$0")"
[ -f "$1" ] || { echo "usage: $0 NETLIST.v"; exit 2; }
# The standard cells' logic comes from the IHP PDK's Liberty file (typical corner; the logic is
# the same in every corner). LIB= picks a local copy; otherwise it is fetched once from the PDK
# repository, at the commit this check was written against.
PDK_REV=${PDK_REV:-a1101c1ac59873c8600dac26cfebee1080b91953}
if [ -n "$LIB" ]; then cp "$LIB" cells.lib
elif [ ! -s cells.lib ]; then
  curl -fsSL -o cells.lib "https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/$PDK_REV/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib"
fi
python3 strip_power.py "$1" gate.v
yosys -q -l equiv.log equiv.ys > /dev/null 2>&1 || true
grep -E "^Found [0-9]+ .equiv cells|are proven" equiv.log | tail -2
grep -qE "Of those cells [0-9]+ are proven and 0 are unproven|Equivalence successfully proven" equiv.log && echo PASS || { echo "not all proven: see equiv.log"; exit 1; }
