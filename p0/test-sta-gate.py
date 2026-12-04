#!/usr/bin/env python3
"""Real Liberty/OpenSTA pass/fail smoke fixture; never alters PE constraints."""
import os
from pathlib import Path
import subprocess

root=Path(__file__).resolve().parent
scl=os.environ.get('SCL','gf180mcu_fd_sc_mcu7t5v0')
pdk_root=Path(os.environ.get('PDK_ROOT',root.parent/'gf180mcu'))
scl_lib_dir=os.environ.get('SCL_LIB_DIR')
selector=root/'select_liberty.py'
base=root/'reports'/'sta-gate-fixture'/scl
out=base if scl=='gf180mcu_fd_sc_mcu7t5v0' else base
out.mkdir(parents=True,exist_ok=True)
lib_args=['--scl',scl,'--p0-lib-dir',str(root/'lib'),'--pdk-root',str(pdk_root)]
if scl_lib_dir: lib_args += ['--scl-lib-dir',scl_lib_dir]
buf1=f'{scl}__buf_1'; xor2=f'{scl}__xor2_1'; dff=f'{scl}__dffrnq_1'
net=out/'fixture.v'
net.write_text("module usb_fs_nb_pe_top(input clk_i,rst_ni,d,usb_d_i,usb_dp_i,usb_dn_i,output q);\nwire r0,r1,r2,r3,x0,x1,x2;\n" + "\n".join(f"{buf1} b{i} (.I({'rst_ni' if i==0 else 'r'+str(i-1)}), .Z(r{i}));" for i in range(4)) + f"\n{xor2} xora (.A1(d),.A2(usb_d_i),.Z(x0));\n{xor2} xorb (.A1(x0),.A2(usb_dp_i),.Z(x1));\n{xor2} xorc (.A1(x1),.A2(usb_dn_i),.Z(x2));\n{dff} ff (.CLK(clk_i),.RN(r3),.D(x2),.Q(q));\nendmodule\n")
for corner in ('tt_025C_3v30','ss_125C_3v00'):
    lib=subprocess.check_output(['python3',str(selector),*lib_args,'--corner',corner],text=True).strip()
    prefix=out/corner
    log=out/(corner+'.log')
    env=dict(os.environ,STA_TOP='usb_fs_nb_pe_top',STA_CORNER=corner,STA_LIB=lib,STA_NETLIST=str(net),STA_SDC=str(root/'sta'/'usb-fs-pe.sdc'),STA_PREFIX=str(prefix))
    with log.open('w') as f:
        subprocess.run(['sta','-no_splash','-exit',str(root/'sta'/'run.tcl')],env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
    result=subprocess.run(['python3',str(root/'sta'/'check-results.py'),str(prefix),str(log)])
    if result.returncode != 0: raise SystemExit(result.returncode)
    bad=out/(corner+'-bad.v')
    bad.write_text(net.read_text().replace('.RN(r3)', '.RN(rst_ni)'))
    env['STA_NETLIST']=str(bad); env['STA_PREFIX']=str(prefix)+'-bad'
    badlog=out/(corner+'-bad.log')
    with badlog.open('w') as f:
        subprocess.run(['sta','-no_splash','-exit',str(root/'sta'/'run.tcl')],env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
    result=subprocess.run(['python3',str(root/'sta'/'check-results.py'),env['STA_PREFIX'],str(badlog)])
    if result.returncode != 1: raise SystemExit('Negative fixture must return 1')
print(f'Real mapped fixtures: pass=0 and actual removal failure=1, both corners, SCL={scl}')
