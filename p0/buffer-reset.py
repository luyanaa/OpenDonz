#!/usr/bin/env python3
"""Repair mapped sequential drive and reset distribution with real SCL cells."""
import os
import re
import sys
from pathlib import Path

p = Path(sys.argv[1])
scl = os.environ.get("SCL", "gf180mcu_fd_sc_mcu7t5v0")
liberty = os.environ.get("SCL_LIBERTY")
if not re.fullmatch(r"[A-Za-z0-9_]+", scl):
    raise SystemExit(f"Invalid SCL name: {scl!r}")
if not liberty or not Path(liberty).is_file():
    raise SystemExit("SCL_LIBERTY must name the Liberty used for mapping")
cell_re = re.compile(r'\bcell\s*\(\s*"?([^"()\s]+)"?\s*\)')
lib_cells = set(cell_re.findall(Path(liberty).read_text()))

def choose(base, strengths):
    for strength in strengths:
        candidate = f"{scl}__{base}_{strength}"
        if candidate in lib_cells:
            return candidate, strength
    raise SystemExit(f"SCL {scl} lacks a required {base} drive variant: {strengths}")

# The external reset delay is deliberately kept at minimum drive; Liberty
# selection makes the existing cell-delay repair portable between compatible SCLs.
external_cell, _ = choose("buf", (1,))
leaf_cell, leaf_strength = choose("buf", (4, 2, 1))
root_cell, root_strength = choose("buf", (8, 4, 2, 1))

s = p.read_text()
dff_replacements = {}
for base in ("dffrnq", "dffsnq"):
    variants = [(strength, f"{scl}__{base}_{strength}") for strength in (4, 2, 1)
                if f"{scl}__{base}_{strength}" in lib_cells]
    if variants:
        dff_replacements[f"{scl}__{base}_1"] = variants[0][1]
for source, target in dff_replacements.items():
    s = s.replace(source, target)
print(f"Sequential drive repair: {len(dff_replacements)} flop families upgraded where supported")

s, external = re.subn(r"\.RN\(rst_ni\)", ".RN(reset_external_3)", s)
if external != 2:
    raise SystemExit(f"Expected 2 external reset synchronizer sinks, got {external}")
pattern = r"\.(RN|SETN)\(\\dut\.rst_ni \)"
n = len(re.findall(pattern, s))
if n != 244:
    raise SystemExit(f"Expected 244 internal reset sinks, got {n}")
i = 0
def sink(m):
    global i
    group = i // 8
    i += 1
    return f".{m.group(1)}(reset_leaf_{group})"
s = re.sub(pattern, sink, s)
count = (n + 7) // 8
cells_out = []
for stage in range(4):
    source = "rst_ni" if stage == 0 else f"reset_external_{stage-1}"
    cells_out += [f"  wire reset_external_{stage};", f"  {external_cell} reset_external_buf_{stage} (.I({source}), .Z(reset_external_{stage}));"]
for root in range((count + 7) // 8):
    cells_out += [f"  wire reset_root_{root};", f"  {root_cell} reset_root_buf_{root} (.I(\\dut.rst_ni ), .Z(reset_root_{root}));"]
for leaf in range(count):
    cells_out += [f"  wire reset_leaf_{leaf};", f"  {leaf_cell} reset_leaf_buf_{leaf} (.I(reset_root_{leaf // 8}), .Z(reset_leaf_{leaf}));"]
s = s.replace("endmodule", "\n".join(cells_out) + "\nendmodule")
p.write_text(s)
print(f"Reset tree: {n} sinks, {count} {leaf_strength}-drive leaves, {(count+7)//8} {root_strength}-drive roots")
