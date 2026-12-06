#!/usr/bin/env python3
"""Ibex pre-layout OpenSTA feasibility run (24 MHz) on a GF180-mapped netlist.

Maps Ibex at the requested PVT corner via soc/measure.py, structuralizes the
clock-gating latch (dfflibmap is DFF-only) so the netlist is pure gate-level,
then runs OpenROAD repair_design/repair_timing on a trial 1200x1200 um floorplan
with global placement and placement-estimated wire parasitics, using the
functional-mode soc/sta/ibex.sdc contract. Unbuilt (ideal) clock tree, no
CTS/routing/extraction: a pre-layout feasibility screen, not placement or
signoff timing.
"""
import argparse
import glob
import hashlib
import os
import pathlib
import re
import shutil
import subprocess
import sys
import datetime

r = pathlib.Path(__file__).resolve().parent.parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--scl', default=os.environ.get('SCL', 'gf180mcu_as_sc_mcu7t3v3'))
p.add_argument('--corner', default='ss_125C_3v00')
p.add_argument('--abc-delay', type=int, default=20, help='ABC map -D delay target in liberty ns units (delay-driven mapping for STA)')
p.add_argument('--skip-map', action='store_true', help='reuse an existing corner-mapped netlist')
a = p.parse_args()
scl, corner = a.scl, a.corner
sys.path.insert(0, str(r / 'p0'))
from select_liberty import find_liberty

pdk_root = pathlib.Path(os.environ.get('PDK_ROOT', pathlib.Path.home() / '.ciel'))
lib = find_liberty(scl, corner, r / 'p0' / 'lib', pdk_root, os.environ.get('SCL_LIB_DIR'))
build = r / 'soc/build' / scl
build.mkdir(parents=True, exist_ok=True)
sfx = '' if corner == 'tt_025C_3v30' else '-' + corner
netlist = build / f'ibex{sfx}-mapped.v'
sta_netlist = build / f'ibex{sfx}-sta.v'


def nix_tool(env_name, pattern):
    if os.environ.get(env_name):
        return os.environ[env_name]
    hits = sorted(glob.glob(pattern))
    if not hits:
        raise SystemExit(f'BLOCKED: set {env_name}; no match for {pattern}')
    return hits[0]


yosys_exe = nix_tool('YOSYS', '/nix/store/*yosys-with-plugins-0.62*/bin/yosys')
slang = nix_tool('SLANG_PLUGIN', '/nix/store/*yosys-slang*/share/yosys/plugins/slang.so')

if not a.skip_map or not netlist.is_file():
    env = dict(os.environ)
    env['PYTHONPATH'] = str(r / 'soc/.tools') + os.pathsep + env.get('PYTHONPATH', '')
    env['YOSYS'] = yosys_exe
    env['SLANG_PLUGIN'] = slang
    env.setdefault('PDK_ROOT', str(pdk_root))
    print(f'Mapping Ibex at {scl} {corner} ...', flush=True)
    subprocess.run([sys.executable, str(r / 'soc/measure.py'), 'ibex', '--corner', corner,
                    '--abc-delay', str(a.abc_delay)], env=env, check=True, cwd=str(r))
if not netlist.is_file():
    raise SystemExit(f'BLOCKED: mapped netlist missing: {netlist}')

# Structuralize the clock-gating latch so OpenSTA reads a pure gate-level netlist.
# Render the per-SCL latch map from the __SCL__ template (9t/7t both provide
# clkinv_1/latq_1; the template keeps the map SCL-agnostic).
latch_map = build / f'latch_map-{scl}.v'
latch_map.write_text((r / 'soc/sta/latch_map.v').read_text().replace('__SCL__', scl))
ys = build / f'ibex{sfx}-sta.ys'
ys.write_text(f'read_liberty -lib {lib}\nread_verilog {netlist}\n'
              f'hierarchy -check -top ibex_top\nproc\nsimplemap\n'
              f'techmap -map {latch_map}\nopt_clean\n'
              f'write_verilog -noattr {sta_netlist}\nstat -liberty {lib}\n')
struct_log = build / f'ibex{sfx}-sta.log'
with struct_log.open('w') as f:
    subprocess.run([yosys_exe, '-s', str(ys)], stdout=f, stderr=subprocess.STDOUT, check=True)
if 'always @' in sta_netlist.read_text():
    raise SystemExit(f'BLOCKED: behavioral logic remains in {sta_netlist}')

or_candidates = sorted(glob.glob('/nix/store/*openroad*/bin/openroad'))
or_preferred = [c for c in or_candidates if '26Q3' in c] or or_candidates
or_exe = os.environ.get('OPENROAD') or (or_preferred or [shutil.which('openroad')])[0]
if not or_exe or not pathlib.Path(or_exe).is_file():
    raise SystemExit('BLOCKED: OpenROAD unavailable; set OPENROAD or enter the pinned Nix shell.')
libdir = lib.parent.parent
techlef = libdir / 'techlef' / f'{scl}__nom.tlef'
celllef = libdir / 'lef' / f'{scl}.lef'
if not techlef.is_file() or not celllef.is_file():
    raise SystemExit(f'BLOCKED: tech/cell LEF missing under {libdir}')
site = re.search(r'^SITE\s+(\S+)', techlef.read_text(), re.M).group(1)
stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
reports = r / 'soc/reports'
reports.mkdir(exist_ok=True)
prefix = reports / f'sta-ibex-{scl}-{corner}-{stamp}'
inputs = pathlib.Path(str(prefix) + '-inputs')
inputs.mkdir(exist_ok=True)
sdc = r / 'soc/sta/ibex.sdc'
run_tcl = r / 'soc/sta/ibex_openroad.tcl'
checker = r / 'soc/sta/check-results.py'
for f in (sdc, run_tcl, checker, latch_map, sta_netlist, techlef, celllef):
    shutil.copyfile(f, inputs / f.name)
shutil.copyfile(build / f'ibex{sfx}-inputs.json', inputs / 'mapping-inputs.json')
shutil.copyfile(ys, inputs / 'structuralize.ys')
(inputs / 'design.sdc').write_text(sdc.read_text())
sha = {str(f): hashlib.sha256(f.read_bytes()).hexdigest() for f in (sta_netlist, lib, sdc, run_tcl, checker, latch_map, techlef, celllef)}
(inputs / 'sha256.txt').write_text('\n'.join(f'{v}  {k}' for k, v in sha.items()) + '\n')

log = pathlib.Path(str(prefix) + '.log')
env = dict(os.environ, OR_TECHLEF=str(techlef), OR_CELLLEF=str(celllef), OR_LIB=str(lib),
           OR_NETLIST=str(inputs / sta_netlist.name), OR_SDC=str(inputs / 'design.sdc'),
           OR_PREFIX=str(prefix), OR_SITE=site)
print(f'OpenROAD repair_design + STA {scl} {corner} @ 24 MHz ({or_exe}) ...', flush=True)
with log.open('w') as f:
    rc = subprocess.run([or_exe, '-exit', str(run_tcl)], env=env,
                        stdout=f, stderr=subprocess.STDOUT).returncode
print(log.read_text()[-4000:])
if rc != 0:
    raise SystemExit(f'FAIL: OpenROAD exited {rc}; see {log}')
result = subprocess.run([sys.executable, str(checker), str(prefix), str(log)])
is_default = scl == 'gf180mcu_as_sc_mcu7t3v3'
ev = r / 'soc/evidence' if is_default else r / 'soc/evidence' / scl
ev.mkdir(parents=True, exist_ok=True)
shutil.copyfile(pathlib.Path(str(prefix) + '-slack.rpt'), ev / 'ibex-sta-slack.rpt')
(ev / 'ibex-sta-summary.txt').write_text(
    'Ibex pre-layout placement-parasitics STA snapshot (24 MHz contract; not signoff)\n'
    f'scl: {scl}\ncorner: {corner}\nrun: {prefix.name}\nopenroad: {or_exe}\n'
    f'checker exit: {result.returncode} (0=TIMING PASS, 1=TIMING FAIL)\n\n'
    '# slack metrics\n' + pathlib.Path(str(prefix) + '-slack.rpt').read_text().rstrip() + '\n\n'
    '# log tail\n' + '\n'.join(log.read_text().splitlines()[-60:]).rstrip() + '\n\n'
    '# input sha256\n' + (inputs / 'sha256.txt').read_text().rstrip() + '\n')
print(f'RESULT: status={result.returncode} scl={scl} corner={corner} prefix={prefix} '
      f'evidence={ev / "ibex-sta-summary.txt"}')
raise SystemExit(result.returncode)