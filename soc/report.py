#!/usr/bin/env python3
"""Recreate a per-SCL resource snapshot; this is an arithmetic screen, not a floorplan."""
import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import yaml

r=pathlib.Path(__file__).resolve().parent.parent
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--scl',default=os.environ.get('SCL','gf180mcu_fd_sc_mcu7t5v0'))
a=p.parse_args()
scl=a.scl
if not re.fullmatch(r'[A-Za-z0-9_]+',scl):
    raise SystemExit(f'Invalid SCL name: {scl!r}')
s=r/'soc'; build=s/'build'/scl
is_default=scl=='gf180mcu_fd_sc_mcu7t5v0'
ev=s/'evidence' if is_default else s/'evidence'/scl
ev.mkdir(parents=True,exist_ok=True)
areas={}
for name in ['ibex','usbdev','debug','dtm','rom','boundary']:
    t=(build/f'{name}-gf180.log').read_text()
    areas[name]=float(re.findall(r"Chip area for module .*?: ([0-9.]+)",t)[-1])
    (ev/(name+'-mapping-summary.txt')).write_text('\n'.join(line.rstrip() for line in t.splitlines()[-90:]).rstrip()+'\n')
    shutil.copyfile(build/(name+'-inputs.json'),ev/(name+'-inputs.json'))
pe_log=r/'p0'/'logs'/f'yosys-{scl}-ss_125C_3v00-buffered.log'
if not pe_log.is_file():
    raise SystemExit(f'Missing selected-library USB PE area report: {pe_log}')
pe_text=pe_log.read_text()
pe_areas=re.findall(r"Chip area for module .*?: ([0-9.]+)",pe_text)
if not pe_areas:
    raise SystemExit(f'No mapped USB PE area found in {pe_log}')
pe_area=float(pe_areas[-1])
glue={}
for name in ['bridge','mailbox']:
    glog=build/f'{name}-gf180.log'
    if glog.is_file():
        ga=re.findall(r"Chip area for module .*?: ([0-9.]+)",glog.read_text())
        if ga:glue[name]=float(ga[-1])
glue_area=sum(glue.values())
for name in glue:
    t=(build/f'{name}-gf180.log').read_text()
    (ev/(name+'-mapping-summary.txt')).write_text('\n'.join(line.rstrip() for line in t.splitlines()[-90:]).rstrip()+'\n')
    shutil.copyfile(build/(name+'-inputs.json'),ev/(name+'-inputs.json'))
integrated={}
ilog=build/'usb_top-gf180.log'
if ilog.is_file():
    it=ilog.read_text()
    ia=re.findall(r"Chip area for module .*?: ([0-9.]+)",it)
    if ia:
        integrated['usb_top_logic_um2']=sum(float(x) for x in ia)
        integrated['harvard_rom_x2_um2']=areas['rom']*2
        integrated['light_cell_um2']=integrated['usb_top_logic_um2']+areas['rom']*2
        (ev/'usb_top-mapping-summary.txt').write_text('\n'.join(line.rstrip() for line in it.splitlines()[-120:]).rstrip()+'\n')
        shutil.copyfile(build/'usb_top-inputs.json',ev/'usb_top-inputs.json')
lef=ev/'sram1024x8.lef' if is_default else s/'evidence'/'sram1024x8.lef'
w,h=map(float,re.search(r'SIZE ([0-9.]+) BY ([0-9.]+)',lef.read_text()).groups())
macro=w*h
slots={}
for f in (r/'librelane/slots').glob('*.yaml'):
    bounds=yaml.safe_load(f.read_text())['CORE_AREA']
    slots[f.stem]=dict(core_um2=(bounds[2]-bounds[0])*(bounds[3]-bounds[1]),bounds=bounds)
logic=areas['ibex']+pe_area+areas['debug']+areas['dtm']+areas['rom']+glue_area
unmeasured='RNG entropy source, QSPI/NVM storage macro, full GPIO, clocks/PLL, pad/PHY, power network, OTBN/HMAC'
if not integrated:
    unmeasured+=', full soc_usb_top integration (OpenTitan Ibex/PE), Harvard dual-ROM'
scenarios=[]
for ram in [8,16]:
    for usb in ['light','full']:
        cells=logic if usb=='light' else logic-pe_area+areas['usbdev']
        scenarios.append(dict(ram_kib=ram,usb=usb,macro_um2=macro*ram,cell_um2=cells,occupied_um2=macro*ram+cells,planning_core_um2_at_50pct_cells_10pct_macro=macro*ram*1.1+cells/0.5,unmeasured=unmeasured))
if integrated:
    ic=integrated['light_cell_um2']
    integrated['ram8k_occupied_um2']=macro*8+ic
    integrated['ram8k_planning_core_um2']=macro*8*1.1+ic/0.5
    integrated['slot_0p5x1_core_um2']=slots['slot_0p5x1']['core_um2']
    integrated['ram8k_planning_pct_of_0p5x1']=100*(macro*8*1.1+ic/0.5)/slots['slot_0p5x1']['core_um2']
size_txt=(r/'firmware/build/size.txt').read_text()
secs={m[0]:int(m[1]) for m in re.findall(r'^(\.\w+)\s+(\d+)',size_txt,re.M)}
static_ram=secs.get('.data',0)+secs.get('.bss',0)
if integrated:
    integ_note='and full soc_usb_top integration (Ibex+PE+bridge+mailbox mapped together, 16 KiB RAM as SRAM macro, Harvard firmware_rom x2 blackboxed and counted separately)'
else:
    integ_note='(16 KiB RAM as SRAM macro, firmware_rom counted separately); full OpenTitan soc_usb_top integration pending'
capacity=dict(scl=scl,areas_um2=areas,usb_pe_area_um2=pe_area,glue_um2=glue,integrated_um2=integrated,sram=dict(width_um=w,height_um=h,area_um2=macro,source_commit='efdbf734d806c2ac3b858d281a5b832625a8e928',sha256=hashlib.sha256(lef.read_bytes()).hexdigest()),slots=slots,scenarios=scenarios,note='Arithmetic capacity screen, NOT placement, timing, DRC or signoff; includes measured usb_u2f_bridge + soc_memory_mailbox glue '+integ_note+'; excludes OTBN/HMAC; generic usbdev SRAM-to-flop area does not disqualify macro-adapted OpenTitan',crypto_priority='OpenTitan OTBN P256 + OT HMAC preferred; measured image is Mbed TLS reference/development backend only',software_reference_static_ram_bytes=static_ram)
(ev/'capacity.json').write_text(json.dumps(capacity,indent=2)+'\n')
if is_default:
    fe=r/'firmware/evidence';fe.mkdir(exist_ok=True)
    for f in ['size.txt','elf.txt','inputs.json','stack.json','execution.json','crypto-edge.json']:
        shutil.copyfile(r/'firmware/build'/f,fe/f)
    shutil.copyfile(ev/'capacity.json',fe/'capacity.json')
print(f'Resource evidence refreshed for {scl} at {ev}; no physical signoff claimed.')
