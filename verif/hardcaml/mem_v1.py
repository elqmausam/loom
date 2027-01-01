"""Rewrite the $mem_v2 cells in a yosys JSON netlist as the older $mem cells, which is what
hardcaml_of_verilog v0.16 reads. Only read ports without resets are allowed (LOOM's SRAM has
none); the transparency mask becomes RD_TRANSPARENT.

usage: python3 mem_v1.py NETLIST.json   (rewritten in place)"""
import json
import sys

KEEP = ["ABITS", "INIT", "MEMID", "OFFSET", "SIZE", "WIDTH", "RD_CLK_ENABLE",
        "RD_CLK_POLARITY", "RD_PORTS", "WR_CLK_ENABLE", "WR_CLK_POLARITY", "WR_PORTS"]
f = sys.argv[1]
d = json.load(open(f))
n = 0
for mod in d["modules"].values():
    for name, c in mod["cells"].items():
        if c["type"] != "$mem_v2":
            continue
        p = c["parameters"]
        for port in ("RD_ARST", "RD_SRST"):
            if any(b not in ("0", 0) for b in c["connections"].get(port, [])):
                sys.exit(f"{name}: read port with {port} is not supported")
        q = {k: p[k] for k in KEEP if k in p}
        q["RD_TRANSPARENT"] = 1 if int(str(p.get("RD_TRANSPARENCY_MASK", 0)), 0) else 0
        c["type"] = "$mem"
        c["parameters"] = q
        for port in ("RD_ARST", "RD_SRST"):
            c["connections"].pop(port, None)
            c.get("port_directions", {}).pop(port, None)
        n += 1
json.dump(d, open(f, "w"))
print(f"mem_v1: {n} memories rewritten")
