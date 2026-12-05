#!/usr/bin/env python3
"""Avalon mirror of p0/buffer-reset.py for the gf180mcu_as_sc_mcu7t3v3 PE screen.

Documented adaptations vs the committed fd script:
- buffer ladder buff_2/4/8 (AV spells buffers 'buff'; buff_2 is the min drive,
  area-identical to fd buf_1 at 13.17 um2, so suffixes keep fd drive semantics)
- async-set flops use pin SN (liberty preset "!SN"); fd used SETN on dffsnq
- no flop drive upgrade: AV has only single-strength dfsrtp_2 (fd upgraded
  dffrnq_1/dffsnq_1 to _4); keeping _2 is conservative for AV's numbers
- buffer pin names are auto-detected from the mapping Liberty
"""
import os, re, sys
from pathlib import Path
p = Path(sys.argv[1])
scl = os.environ.get("SCL", "gf180mcu_as_sc_mcu7t3v3")
liberty = os.environ.get("SCL_LIBERTY")
if not liberty or not Path(liberty).is_file():
    raise SystemExit("SCL_LIBERTY must name the Liberty used for mapping")
cell_re = re.compile(r'\bcell\s*\(\s*"?([^"()\s]+)"?\s*\)')
lib_cells = set(cell_re.findall(Path(liberty).read_text(errors='replace')))
def choose(base, strengths):
    for strength in strengths:
        candidate = f"{scl}__{base}_{strength}"
        if candidate in lib_cells:
            return candidate, strength
    raise SystemExit(f"SCL {scl} lacks a required {base} drive variant: {strengths}")
external_cell, _ = choose("buff", (2,))          # fd external = buf_1 (min drive)
leaf_cell, leaf_strength = choose("buff", (4, 2))   # fd leaf = buf_4
root_cell, root_strength = choose("buff", (8, 4, 2)) # fd root = buf_8
# auto-detect buffer pin names from liberty buff_4
txt = Path(liberty).read_text(errors='replace').replace('\\\n', ' ')
ms = list(cell_re.finditer(txt))
inpin = outpin = None
for i, m in enumerate(ms):
    if not m.group(1).endswith('__buff_4'):
        continue
    body = txt[m.end(): ms[i+1].start() if i+1 < len(ms) else len(txt)]
    pinpat = re.compile(r'pin\s*\(\s*"?([A-Za-z0-9_]+)"?\s*\)\s*\{')
    pms = list(pinpat.finditer(body))
    for j, pm in enumerate(pms):
        pb = body[pm.end(): pms[j+1].start() if j+1 < len(pms) else len(body)]
        if pm.group(1) in ('VDD','VSS','VNW','VPW'):
            continue
        d = re.search(r'direction\s*:\s*(\w+)', pb)
        if d and d.group(1) == 'input' and inpin is None:
            inpin = pm.group(1)
        elif d and d.group(1) == 'output' and outpin is None:
            outpin = pm.group(1)
    break
if not inpin or not outpin:
    raise SystemExit("could not detect buff_4 pin names")
print(f"buffer pins detected: .{inpin}/.{outpin}")
s = p.read_text()
s, external = re.subn(r"\.RN\(rst_ni\)", ".RN(reset_external_3)", s)
if external != 2:
    raise SystemExit(f"Expected 2 external reset synchronizer sinks, got {external}")
pattern = r"\.(RN|SN)\(\\dut\.rst_ni \)"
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
    cells_out += [f"  wire reset_external_{stage};", f"  {external_cell} reset_external_buf_{stage} (.{inpin}({source}), .{outpin}(reset_external_{stage}));"]
for root in range((count + 7) // 8):
    cells_out += [f"  wire reset_root_{root};", f"  {root_cell} reset_root_buf_{root} (.{inpin}(\\dut.rst_ni ), .{outpin}(reset_root_{root}));"]
for leaf in range(count):
    cells_out += [f"  wire reset_leaf_{leaf};", f"  {leaf_cell} reset_leaf_buf_{leaf} (.{inpin}(reset_root_{leaf // 8}), .{outpin}(reset_leaf_{leaf}));"]
s = s.replace("endmodule", "\n".join(cells_out) + "\nendmodule")
p.write_text(s)
print(f"Avalon reset tree: {n} sinks, {count} {leaf_strength}-drive leaves, {(count+7)//8} {root_strength}-drive roots (no flop upgrade: single-strength dfsrtp_2)")
