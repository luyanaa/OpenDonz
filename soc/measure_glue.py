#!/usr/bin/env python3
"""Map locally-available integration glue to GF180 without OpenTitan; arithmetic area screen.

bridge : usb_u2f_bridge (self-contained EP0/HID controller + packet/endpoint registers).
mailbox: soc_memory_mailbox glue. The 16 KiB inferred RAM is kept as an unmapped $mem
         (it becomes an SRAM macro, counted separately) and firmware_rom is blackboxed
         (ROM area is measured separately), so only bus/MMIO/timer/button/NVM/RNG logic
         and the rx/tx HID mailbox registers are mapped and counted here.
"""
import argparse, glob, hashlib, json, os, pathlib, shlex, subprocess, sys
p = argparse.ArgumentParser(description=__doc__)
p.add_argument('target', choices=['bridge', 'mailbox'])
p.add_argument('--scl', default=os.environ.get('SCL', 'gf180mcu_fd_sc_mcu7t5v0'))
a = p.parse_args()
r = pathlib.Path(__file__).resolve().parent.parent
os.chdir(r)
sys.path.insert(0, str(r / 'p0'))
from select_liberty import find_liberty
scl = a.scl
pdk_root = pathlib.Path(os.environ.get('PDK_ROOT', pathlib.Path.home() / '.ciel'))
lib = find_liberty(scl, 'tt_025C_3v30', r / 'p0' / 'lib', pdk_root, os.environ.get('SCL_LIB_DIR'))


def pick_yosys():
    if os.environ.get('YOSYS'):
        return os.environ['YOSYS']
    c = sorted(glob.glob('/nix/store/*yosys-with-plugins*/bin/yosys'))
    return c[-1] if c else 'yosys'


def pick_slang():
    if os.environ.get('SLANG_PLUGIN'):
        return os.environ['SLANG_PLUGIN']
    c = sorted(glob.glob('/nix/store/*yosys-slang*/share/yosys/plugins/slang.so'))
    return c[-1] if c else 'slang'


yosys, slang = pick_yosys(), pick_slang()
b = r / 'soc/build' / scl
b.mkdir(parents=True, exist_ok=True)
read = 'read_slang --ignore-initial --top {top} -DSYNTHESIS -DASSERT(__name,__prop)= {files}'
if a.target == 'bridge':
    top = 'usb_u2f_bridge'
    files = [str(r / 'soc/rtl/usb_u2f_bridge.sv')]
    body = f'hierarchy -check -top {top}; synth -top {top}; dfflibmap -liberty {lib}; abc -liberty {lib}; stat -liberty {lib}; write_verilog {b}/bridge-mapped.v'
else:
    top = 'soc_memory_mailbox'
    bb = b / 'firmware_rom_blackbox.sv'
    bb.write_text('(* blackbox *) module firmware_rom(input logic [12:0] addr_i, output logic [31:0] data_o); endmodule\n')
    files = [str(r / 'soc/rtl/soc_memory_mailbox.sv'), str(bb)]
    body = (f'hierarchy -check -top {top}; proc; memory -nomap; opt -full; techmap; opt -full; '
            f'dfflibmap -liberty {lib}; abc -liberty {lib}; stat -liberty {lib}; write_verilog {b}/mailbox-mapped.v')
script = read.format(top=top, files=' '.join(files)) + '\n' + body + '\n'
ys = b / (a.target + '-read.ys')
ys.write_text(script)
cmd = [yosys, '-m', slang, '-s', str(ys)]
with (b / (a.target + '-gf180.log')).open('w') as f:
    subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT, check=True)
manifest = {f: hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest() for f in files}
manifest.update(scl=scl, liberty=str(lib), liberty_sha256=hashlib.sha256(lib.read_bytes()).hexdigest(),
                yosys=yosys, slang_plugin=slang, command=shlex.join(cmd),
                note='Local glue screen; no OpenTitan; mailbox RAM left as $mem (SRAM macro) and ROM blackboxed')
(b / (a.target + '-inputs.json')).write_text(json.dumps(manifest, indent=2) + '\n')
print(b / (a.target + '-gf180.log'))