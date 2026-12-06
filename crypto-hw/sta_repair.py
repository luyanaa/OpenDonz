#!/usr/bin/env python3
"""HMAC pre-layout OpenROAD repair_design feasibility screen (24 MHz).

The plain OpenSTA diagnostic (crypto-hw/sta.py) links the mapped netlist with
no physical repair: ~1000-fanout nets stay on single weak gates and dominate
the reported 2.6 MHz min period. This runner instead places the mapped netlist
on a trial 1500x1500 um floorplan, estimates placement wire parasitics, and
runs repair_design/repair_timing with max_fanout 8 so high-fanout nets get
buffer trees. Unbuilt (ideal) clock tree, no CTS/routing/extraction: a
pre-layout feasibility screen, not placement or signoff timing.
"""
import argparse
import datetime
import glob
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys

R = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(R.parent / 'p0'))
from select_liberty import find_liberty

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--scl', default=os.environ.get('SCL', 'gf180mcu_as_sc_mcu7t3v3'))
p.add_argument('--corner', default='tt_025C_3v30')
p.add_argument('--period-ns', type=float, default=41.6667)
p.add_argument('--die', type=float, default=1500.0,
               help='trial die edge in um (core inset 50 um); scale with SCL cell '
                    'area to keep placement utilization comparable across SCLs')
a = p.parse_args()

lib = find_liberty(a.scl, a.corner, R.parent / 'p0' / 'lib',
                   pathlib.Path(os.environ.get('PDK_ROOT', R.parent / 'gf180mcu')),
                   os.environ.get('SCL_LIB_DIR'))
base = R / 'build' / 'hmac'
b = base if a.scl == 'gf180mcu_as_sc_mcu7t3v3' else base / a.scl
netlist = b / 'mapped.v'
if not netlist.is_file():
    raise SystemExit(f'BLOCKED: mapped netlist missing: {netlist}')

libdir = lib.parent.parent
techlef = libdir / 'techlef' / f'{a.scl}__nom.tlef'
celllef = libdir / 'lef' / f'{a.scl}.lef'
if not techlef.is_file() or not celllef.is_file():
    raise SystemExit(f'BLOCKED: tech/cell LEF missing under {libdir}')
site = re.search(r'^SITE\s+(\S+)', techlef.read_text(), re.M).group(1)

or_candidates = sorted(glob.glob('/nix/store/*openroad*/bin/openroad'))
or_preferred = [c for c in or_candidates if '26Q3' in c] or or_candidates
or_exe = os.environ.get('OPENROAD') or (or_preferred or [shutil.which('openroad')])[0]
if not or_exe or not pathlib.Path(or_exe).is_file():
    raise SystemExit('BLOCKED: OpenROAD unavailable; set OPENROAD.')

stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
prefix = b / f'repair-hmac-{a.scl}-{a.corner}-{stamp}'
inputs = pathlib.Path(str(prefix) + '-inputs')
inputs.mkdir(parents=True, exist_ok=True)
sdc = inputs / 'hmac.sdc'
sdc.write_text(f'''create_clock -name core -period {a.period_ns} [get_ports clk_i]
set_input_delay 2 -clock core [all_inputs]
set_output_delay 2 -clock core [all_outputs]
''')
for f in (netlist, techlef, celllef):
    shutil.copyfile(f, inputs / f.name)
sha = {str(f): hashlib.sha256(f.read_bytes()).hexdigest()
       for f in (netlist, lib, sdc, techlef, celllef)}
(inputs / 'sha256.txt').write_text('\n'.join(f'{v}  {k}' for k, v in sha.items()) + '\n')

core = a.die - 50
tcl = inputs / 'hmac_openroad.tcl'
tcl.write_text(f'''read_lef {techlef}
read_lef {celllef}
read_liberty {lib}
read_verilog {inputs / netlist.name}
link_design hmac
read_sdc {sdc}
initialize_floorplan -site {site} -die_area {{0 0 {a.die} {a.die}}} -core_area {{50 50 {core} {core}}}
make_tracks
set_wire_rc -signal -layer Metal2
set_wire_rc -clock -layer Metal3
place_pins -hor_layers Metal3 -ver_layers Metal2
global_placement -density 0.70 -pad_left 2 -pad_right 2
estimate_parasitics -placement
set_max_fanout 8 [current_design]
set_max_transition 1.0 [current_design]
set_max_capacitance 0.5 [current_design]
repair_design
repair_timing -setup
set out {prefix}
check_setup -verbose > "${{out}}-check_timing.rpt"
report_checks -path_delay max -group_path_count 10000 -format full_clock_expanded -fields {{slew capacitance fanout input_pin net}} -digits 4 > "${{out}}-setup.rpt"
report_checks -path_delay min -group_path_count 10000 -format full_clock_expanded -fields {{slew capacitance fanout input_pin net}} -digits 4 > "${{out}}-hold.rpt"
report_check_types -violators -max_delay -min_delay -recovery -removal -max_slew -max_capacitance -min_pulse_width -digits 4 > "${{out}}-violations.rpt"
report_worst_slack -max -digits 4 > "${{out}}-slack.rpt"
report_worst_slack -min -digits 4 >> "${{out}}-slack.rpt"
report_tns -digits 4 >> "${{out}}-slack.rpt"
set fp [open "${{out}}-slack.rpt" a]
puts $fp "HMAC_SETUP_SLACK [sta::worst_slack -max]"
puts $fp "HMAC_MIN_SLACK [sta::worst_slack -min]"
close $fp
write_verilog "${{out}}-buffered.v"
puts "Reports written: $out"
exit
''')

log = pathlib.Path(str(prefix) + '.log')
print(f'OpenROAD repair_design + STA {a.scl} {a.corner} @ {a.period_ns} ns ({or_exe}) ...', flush=True)
with log.open('w') as f:
    rc = subprocess.run([or_exe, '-exit', str(tcl)], stdout=f, stderr=subprocess.STDOUT).returncode
print(log.read_text()[-2500:])
if rc != 0:
    raise SystemExit(f'FAIL: OpenROAD exited {rc}; see {log}')
if re.search(r'^(?:Error|Warning):', log.read_text(), re.M):
    raise SystemExit(f'BLOCKED: OpenROAD log contains Error/Warning lines; see {log}')
metrics = (b / (prefix.name + '-slack.rpt')).read_text()
print(metrics, end='')
setup = re.findall(r'^HMAC_SETUP_SLACK (\S+)$', metrics, re.M)
hold = re.findall(r'^HMAC_MIN_SLACK (\S+)$', metrics, re.M)
tns = re.findall(r'^tns max ([-+0-9.eE]+)$', metrics, re.M)
if len(setup) != 1 or len(hold) != 1 or len(tns) != 1:
    raise SystemExit(f'BLOCKED: slack metrics missing/duplicated in {prefix}-slack.rpt')
print('TIMING FAIL' if float(setup[0]) < 0 or float(tns[0]) < 0 or float(hold[0]) < 0 else 'TIMING PASS')
print(f'RESULT: prefix={prefix}')
