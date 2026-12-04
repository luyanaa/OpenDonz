#!/usr/bin/env python3
"""Report the worst setup path that does NOT end in a performance counter.

The 64-bit mcycle/minstret incrementer (ibex_counter.sv) is a yosys ripple-carry
artifact. This isolates the functional-core worst slack by scanning the setup
report (sorted worst-first) for the first endpoint outside ibex_counter.sv.
"""
import re
import sys
from pathlib import Path

prefix, netlist = map(Path, sys.argv[1:])
cell_src = {}
src = None
for line in netlist.read_text().splitlines():
    m = re.search(r'src = "([^"]*)"', line)
    if m:
        src = m.group(1)
    m = re.search(r'gf180mcu_fd_sc_mcu7t5v0__\w+\s+(_\d+_)\s*\(', line)
    if m:
        cell_src[m.group(1)] = src or ''
        src = None

text = Path(str(prefix) + '-setup.rpt').read_text()
blocks = re.split(r'(?=^Startpoint:)', text, flags=re.M)
core = None
counter_seen = 0
for b in blocks:
    if not re.search(r'^Path Group:\s+ibex24\s*$', b, re.M):
        continue
    ep = re.search(r'^Endpoint:\s+(_\d+_)', b, re.M)
    sl = re.search(r'([-+0-9.eE]+)\s+slack \((VIOLATED|MET)\)', b)
    if not ep or not sl:
        continue
    s = cell_src.get(ep.group(1), '')
    if 'ibex_counter.sv' in s:
        counter_seen += 1
        continue
    core = (float(sl.group(1)), sl.group(2), ep.group(1), s)
    break

print(f'counter-endpoint paths scanned (worst-first): {counter_seen}')
if core:
    slack, status, cell, s = core
    short = s.split('/')[-1] if s else '?'
    print(f'CORE_WORST_SLACK {slack:.4f} ({status}) endpoint={cell} src={short}')
else:
    print('CORE_WORST_SLACK none (all reported paths end in counters)')