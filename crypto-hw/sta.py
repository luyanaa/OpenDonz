#!/usr/bin/env python3
"""Run reproducible diagnostic STA with selected SCL and pinned SRAM Liberty."""
import os
import pathlib
import subprocess
import sys

R = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(R.parent / 'p0'))
from select_liberty import find_liberty

STA = os.environ.get('STA', '/nix/store/s2g847svsh7lf0gkz0n1z1y6bq3lk95v-opensta/bin/sta')
DEFAULT_SCL = 'gf180mcu_as_sc_mcu7t3v3'

def main():
    import argparse
    p=argparse.ArgumentParser();p.add_argument('block',choices=['otbn','otbn8','otbn8-dmem16','hmac']);a=p.parse_args()
    scl=os.environ.get('SCL',DEFAULT_SCL)
    base=R/'build'/a.block
    b=base if scl==DEFAULT_SCL else base/scl
    if not (b/'mapped.v').exists():
        raise SystemExit(f'BLOCKED: mapped netlist is missing: {b / "mapped.v"}')
    lib=find_liberty(scl,'tt_025C_3v30',R.parent/'p0'/'lib',
                     pathlib.Path(os.environ.get('PDK_ROOT',R.parent/'gf180mcu')),
                     os.environ.get('SCL_LIB_DIR'))
    lines=['read_liberty '+str(lib)]
    if a.block!='hmac':lines+=['read_liberty '+str(R/'evidence/sram/gf180mcu_ocd_ip_sram__sram1024x8m8wm1__tt_025C_3v30.lib')]
    if a.block=='otbn8-dmem16':lines+=['read_liberty '+str(R/'evidence/sram-alternatives/gf180mcu_ocd_ip_sram__sram512x8m8wm1__tt_025C_3v30.lib')]
    lines+=['read_verilog '+str(b/'mapped.v'),'link_design '+('hmac' if a.block=='hmac' else 'otbn'),'create_clock -name core -period 41.6667 [get_ports clk_i]']
    if a.block!='hmac':lines+=['create_clock -name edn -period 41.6667 [get_ports clk_edn_i]','create_clock -name otp -period 41.6667 [get_ports clk_otp_i]']
    if a.block!='hmac':lines+=['set_input_delay 2 -clock core [get_ports {rst_ni tl_i* alert_rx_i* lc_escalate_en_i* lc_rma_req_i* ram_cfg_imem_i* ram_cfg_dmem_i* keymgr_key_i* kmac_app_i* keymgr_app_i* keymgr_sensitive_key_i*}]','set_input_delay 2 -clock edn [get_ports {rst_edn_ni edn_rnd_i* edn_urnd_i*}]','set_input_delay 2 -clock otp [get_ports {rst_otp_ni otbn_otp_key_i*}]']
    else:lines+=['set_input_delay 2 -clock core [all_inputs]']
    lines+=['set_output_delay 2 -clock core [all_outputs]','report_checks -path_delay max -group_path_count 3','report_clock_min_period','exit']
    (b/'timing.tcl').write_text('\n'.join(lines)+'\n')
    with (b/'timing.log').open('w') as f:subprocess.run([STA,'-exit',str(b/'timing.tcl')],stdout=f,stderr=subprocess.STDOUT,check=True)
if __name__=='__main__':main()
