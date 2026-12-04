#!/usr/bin/env python3
"""Re-export fixed local OpenTitan dependencies and map actual blocks to GF180."""
import argparse, os, pathlib, subprocess, sys, json, hashlib, shlex
p=argparse.ArgumentParser(); p.add_argument('target',choices=['ibex','usbdev','debug','rom','boundary','dtm','firmware_top','usb_top']);p.add_argument('--export',action='store_true');p.add_argument('--corner',default='tt_025C_3v30');p.add_argument('--abc-delay',type=int,default=None);a=p.parse_args()
r=pathlib.Path(__file__).resolve().parent.parent; os.chdir(r)
sys.path.insert(0, str(r/'p0'))
from select_liberty import find_liberty
scl=os.environ.get('SCL','gf180mcu_fd_sc_mcu7t5v0')
pdk_root=pathlib.Path(os.environ.get('PDK_ROOT',r/'gf180mcu'))
lib=find_liberty(scl,a.corner,r/'p0'/'lib',pdk_root,os.environ.get('SCL_LIB_DIR'))
ot=pathlib.Path(os.environ.get('OPENTITAN',str(r.parent/'opentitan'))).resolve()
expected='2e20836f9c9787bad82c84b5ba704223f06c8890'
assert subprocess.check_output(['git','-C',str(ot),'rev-parse','HEAD'],text=True).strip()==expected,'OpenTitan revision mismatch'
b=r/'soc/build'/scl;b.mkdir(parents=True,exist_ok=True)
sfx='' if a.corner=='tt_025C_3v30' else '-'+a.corner
base='usbdev' if a.target in ['usbdev','debug','dtm'] else 'ibex'
if a.export:
 env=dict(os.environ,PYTHONPATH=str(r/'soc/.tools'))
 env['FUSESOC_BUILD_ROOT']=str(r/'soc/build/fusesoc'/scl)
 subprocess.run([sys.executable,str(r/'soc/.tools/bin/fusesoc'),'--cores-root='+str(ot),'--cores-root=soc','run','--setup','--build-root='+env['FUSESOC_BUILD_ROOT'],'opendonz:measure:'+base],env=env,check=True)
import yaml
fusesoc_build=r/'soc/build/fusesoc'/scl
d=fusesoc_build/f'opendonz_measure_{base}_0.1/default-yosys'; e=yaml.safe_load((d/f'opendonz_measure_{base}_0.1.eda.yml').read_text())
files=[];incs=[]
for f in e['files']:
 q=(d/f['name']).resolve()
 if f.get('is_include_file'):incs.append(str(q.parent))
 elif f.get('file_type') in ['systemVerilogSource','verilogSource']:files.append(str(q))
top={'ibex':'ibex_top','usbdev':'usbdev','debug':'dm_top','dtm':'dmi_jtag','rom':'firmware_rom','boundary':'soc_boundary_top','firmware_top':'soc_firmware_top','usb_top':'soc_usb_top'}[a.target]
params=' -G RV32ZC=ibex_pkg::RV32Zca' if a.target=='ibex' else ''
romfile=None
if a.target in ('rom','firmware_top','usb_top'):
 from elftools.elf.elffile import ELFFile
 with (r/'firmware/build/u2f.elf').open('rb') as f:
  elf=ELFFile(f); image=bytearray(32768)
  for seg in elf.iter_segments():
   if seg['p_type']=='PT_LOAD' and seg['p_paddr']<32768:
    start=seg['p_paddr'];image[start:start+seg['p_filesz']]=seg.data()
 lines=['module firmware_rom(input logic [12:0] addr_i, output logic [31:0] data_o);','always_comb case(addr_i)']
 for i in range(0,len(image),4):
  val=int.from_bytes(image[i:i+4],'little')
  if val:lines.append(f"13'd{i//4}: data_o = 32'h{val:08x};")
 lines+=['default: data_o=0;','endcase','endmodule']
 q=b/'firmware_rom.sv';q.write_text('\n'.join(lines)+'\n');romfile=str(q)
 if a.target=='rom':files=[romfile];incs=[]
if a.target in ('boundary','usb_top'):
 ud=fusesoc_build/'opendonz_measure_usbdev_0.1/default-yosys'; ue=yaml.safe_load((ud/'opendonz_measure_usbdev_0.1.eda.yml').read_text())
 for f in ue['files']:
  bn=f['name'].split('/')[-1]
  if (bn.startswith('usb_fs_') or bn=='usb_consts_pkg.sv') and not f.get('is_include_file'):files.append(str((ud/f['name']).resolve()))
 files += [str(r/'p0/src/usb_fs_nb_pe_top.sv')]
if a.target=='boundary':
 files += [str(r/'soc/rtl/soc_boundary_top.sv')]
if a.target in ('firmware_top','usb_top'):
 files += [str(r/'soc/rtl/soc_memory_mailbox.sv'),str(r/'soc/rtl/soc_firmware_top.sv'),romfile]
if a.target=='usb_top':
 files += [str(r/'soc/rtl/usb_u2f_bridge.sv'),str(r/'soc/rtl/soc_usb_top.sv')]
bb=' --blackboxed-module firmware_rom' if a.target in ('firmware_top','usb_top') else ''
read='read_slang --ignore-initial'+bb+' --top '+top+params+' -DSYNTHESIS -DASSERT(__name,__prop)= '+' '.join('-I'+x for x in dict.fromkeys(incs))+' '+' '.join(files)
if a.target in ('firmware_top','usb_top'):
 body=f'synth -top {top} -run begin:coarse; opt -fast -full; opt -full; techmap; opt -fast; abc -fast; opt -fast; dfflibmap -liberty {lib}; abc -liberty {lib} -D {a.abc_delay or 12000}; stat -liberty {lib}; write_verilog {b}/{a.target}{sfx}-mapped.v'
else:
 if a.abc_delay:
  abcscript=b/(a.target+sfx+'-abc.script')
  abcscript.write_text(f'strash\nscorr\ndc2\ndretime\nstrash\nmap -D {a.abc_delay}\n')
  abc_cmd=f'abc -liberty {lib} -script {abcscript}'
 else:
  abc_cmd=f'abc -liberty {lib}'
 body=f'hierarchy -check -top {top}; synth -top {top}; dfflibmap -liberty {lib}; {abc_cmd}; stat -liberty {lib}; write_verilog {b}/{a.target}{sfx}-mapped.v'
script=read+'\n'+body+'\n'
ys=b/(a.target+sfx+'-read.ys');ys.write_text(script)
cmd=[os.environ.get('YOSYS','yosys'),'-m',os.environ.get('SLANG_PLUGIN','slang'),'-s',str(ys)]
with (b/(a.target+sfx+'-gf180.log')).open('w') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,check=True)
manifest={f:hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest() for f in files}
manifest.update(scl=scl,corner=a.corner,liberty=str(lib),liberty_sha256=hashlib.sha256(lib.read_bytes()).hexdigest(),opentitan_commit=expected,command=shlex.join(cmd))
(b/(a.target+sfx+'-inputs.json')).write_text(json.dumps(manifest,indent=2)+'\n')
print(b/(a.target+sfx+'-gf180.log'))
