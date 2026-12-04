#!/usr/bin/env python3
"""First-cut GF180 power estimate for already-mapped blocks via OpenSTA report_power.

Structuralizes the mapped netlist (clock-gating latch) with the same latch_map
flow as the Ibex STA runner, then reports OpenSTA activity-propagated power at
a global default activity. Order-of-magnitude screen for the USB power budget
only: default activity (not VCD-driven), ideal clock, no parasitics, no CTS,
pre-layout, not signoff. Excludes pad/PHY, SRAM macros, ROM macros and any
block not present in the requested netlist.
"""
import argparse
import datetime
import glob
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

r = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(r / 'p0'))
from select_liberty import find_liberty

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--scl', default=os.environ.get('SCL', 'gf180mcu_fd_sc_mcu7t5v0'))
p.add_argument('--corner', default='tt_025C_3v30')
p.add_argument('--block', default='boundary',
               choices=['boundary', 'ibex', 'bridge', 'mailbox', 'rom', 'debug', 'dtm', 'usbdev'])
p.add_argument('--period-ns', type=float, default=41.666667)
p.add_argument('--clock-name', default=None)
p.add_argument('--toggle', type=float, default=0.1)
p.add_argument('--duty', type=float, default=0.5)
p.add_argument('--extra-netlist', action='append', default=[],
               help='additional mapped netlist(s) read before the block, e.g. the '
                    'firmware_rom definition for the mailbox memory subsystem')
p.add_argument('--drop-mem', action='store_true',
               help='exclude behavioral $mem RAM (screened as SRAM macro) from the '
                    'estimate: delete the collected $mem cell; its read net is left '
                    'undriven and macro power is not modeled')
a = p.parse_args()

tops = {'boundary': 'soc_boundary_top', 'ibex': 'ibex_top', 'bridge': 'usb_u2f_bridge',
        'mailbox': 'soc_memory_mailbox', 'rom': 'firmware_rom', 'debug': 'dm_top',
        'dtm': 'dmi_jtag', 'usbdev': 'usbdev'}
clocks = {'boundary': 'clk_i', 'ibex': 'clk_i', 'bridge': 'clk_i', 'mailbox': 'clk_i',
          'rom': 'clk_i', 'debug': 'clk_i', 'dtm': 'clk_i', 'usbdev': 'clk_i'}
top, clk = tops[a.block], a.clock_name or clocks[a.block]

lib = find_liberty(a.scl, a.corner, r / 'p0' / 'lib',
                   pathlib.Path(os.environ.get('PDK_ROOT', pathlib.Path.home() / '.ciel')),
                   os.environ.get('SCL_LIB_DIR'))
build = r / 'soc/build' / a.scl
src = build / f'{a.block}-mapped.v'
if not src.is_file():
    raise SystemExit(f'BLOCKED: mapped netlist missing: {src}')


def nix_tool(env_name, pattern):
    if os.environ.get(env_name):
        return os.environ[env_name]
    hits = sorted(glob.glob(pattern))
    if not hits:
        raise SystemExit(f'BLOCKED: set {env_name}; no match for {pattern}')
    return hits[0]


yosys = nix_tool('YOSYS', '/nix/store/*yosys-with-plugins-0.62*/bin/yosys')
sta = nix_tool('STA', '/nix/store/*opensta*/bin/sta')

netlist = src
extra = [pathlib.Path(x).resolve() for x in a.extra_netlist]
for e in extra:
    if not e.is_file():
        raise SystemExit(f'BLOCKED: extra netlist missing: {e}')
if 'always @' in src.read_text():
    # Same structuralization contract as soc/sta_ibex.py: pure gate level for STA.
    latch_map = r / 'soc/sta/latch_map.v'
    if a.scl != 'gf180mcu_fd_sc_mcu7t5v0':
        raise SystemExit('BLOCKED: latch_map.v instantiates 7t5v0 cells; '
                         'extend it before running another SCL.')
    netlist = build / f'{a.block}-power.v'
    ys = build / f'{a.block}-power.ys'
    reads = ''.join(f'read_verilog {e}\n' for e in extra)
    drop = ('memory_collect\nselect -assert-count 1 t:$mem*\nselect -clear\n'
            'delete t:$mem*\n' if a.drop_mem else '')
    ys.write_text(f'read_liberty -lib {lib}\n{reads}read_verilog {src}\n'
                  f'hierarchy -check -top {top}\nproc\n{drop}simplemap\n'
                  f'techmap -map {latch_map}\nopt_clean\n'
                  f'write_verilog -noattr {netlist}\nstat -liberty {lib}\n')
    log = build / f'{a.block}-power.log'
    with log.open('w') as f:
        subprocess.run([yosys, '-s', str(ys)], stdout=f, stderr=subprocess.STDOUT, check=True)
    if 'always @' in netlist.read_text():
        raise SystemExit(f'BLOCKED: behavioral logic remains in {netlist}')
else:
    # Linkable as-is; keep the extra definitions for the STA reader too.
    pass

stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
reports = r / 'soc/reports'
reports.mkdir(exist_ok=True)
prefix = reports / f'power-{a.scl}-{a.corner}-{a.block}-{stamp}'
tcl = build / f'{a.block}-power-sta.tcl'
reads = ''.join(f'read_verilog {e}\n' for e in extra)
tcl.write_text(f'''read_liberty {lib}
{reads}read_verilog {netlist}
link_design {top}
create_clock -name core -period {a.period_ns} [get_ports {clk}]
set_power_activity -global -activity {a.toggle} -duty {a.duty}
report_power -digits 6
exit
''')
rpt = pathlib.Path(str(prefix) + '.rpt')
env = dict(os.environ)
with rpt.open('w') as f:
    rc = subprocess.run([sta, '-no_init', '-exit', str(tcl)],
                        stdout=f, stderr=subprocess.STDOUT, env=env).returncode
text = rpt.read_text()
print(text[-3000:])
if rc != 0 or 'Error' in text:
    raise SystemExit(f'FAIL: OpenSTA power exited {rc}; see {rpt}')

rows = re.findall(r'^\s*(Total|Sequential|Combinational|Clock|Macro|Pad)\s+'
                  r'([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)'
                  r'(?:\s+[0-9.]+%)?\s*$',
                  text, re.M)
if not rows:
    raise SystemExit(f'BLOCKED: no power table parsed from {rpt}')
power = {name: dict(internal=float(i), switching=float(s), leakage=float(l), total=float(t))
         for name, i, s, l, t in rows}
summary = dict(scl=a.scl, corner=a.corner, block=a.block, top=top,
               period_ns=a.period_ns, clock_mhz=1000.0 / a.period_ns,
               toggle=a.toggle, duty=a.duty,
               netlist_sha256=hashlib.sha256(netlist.read_bytes()).hexdigest(),
               extra_netlists={str(e): hashlib.sha256(e.read_bytes()).hexdigest()
                               for e in extra},
               liberty_sha256=hashlib.sha256(lib.read_bytes()).hexdigest(),
               power_w=power, note='Default-activity pre-layout screen; not VCD-driven, '
               'not signoff; excludes pads/PHY, SRAM/ROM macros and blocks absent '
               'from the netlist.')
(pathlib.Path(str(prefix) + '.json')).write_text(json.dumps(summary, indent=2) + '\n')
is_default = a.scl == 'gf180mcu_fd_sc_mcu7t5v0'
ev = r / 'soc/evidence' if is_default else r / 'soc/evidence' / a.scl
ev.mkdir(parents=True, exist_ok=True)
ev_name = f'power-{a.block}-{summary["clock_mhz"]:g}MHz-{a.corner}'
shutil.copyfile(rpt, ev / (ev_name + '.rpt'))
shutil.copyfile(pathlib.Path(str(prefix) + '.json'), ev / (ev_name + '.json'))
print(f'RESULT: {summary["power_w"]["Total"]["total"]:.6g} W total @ '
      f'{summary["clock_mhz"]:.3f} MHz ({a.block}, {a.scl} {a.corner}); '
      f'stamped {rpt}; evidence {ev / (ev_name + ".json")}')
