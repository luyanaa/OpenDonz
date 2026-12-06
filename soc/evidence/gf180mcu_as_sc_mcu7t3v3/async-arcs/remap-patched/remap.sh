#!/usr/bin/env bash
set -euo pipefail
YOSYS=/nix/store/4bmfi4470w0i3ixcaidfki18d3fyqvva-yosys-with-plugins-0.62/bin/yosys
PLUGIN=/nix/store/4bmfi4470w0i3ixcaidfki18d3fyqvva-yosys-with-plugins-0.62/share/yosys/plugins/slang.so
OT=/shared/opentitan
ROOT=/shared/opendonz
PRIM=$OT/hw/ip/prim/rtl
RTL=$OT/hw/ip/usbdev/rtl
GENERIC=$OT/hw/ip/prim_generic/rtl
SCL=gf180mcu_as_sc_mcu7t3v3
LIBDIR=/grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3/pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/lib
LOGD=/tmp/opencode/avalon-pe-patched
FILES="$RTL/usb_consts_pkg.sv $RTL/usb_fs_nb_in_pe.sv $RTL/usb_fs_nb_out_pe.sv $RTL/usb_fs_rx.sv $RTL/usb_fs_tx.sv $RTL/usb_fs_tx_mux.sv $RTL/usb_fs_nb_pe.sv $GENERIC/prim_flop.sv $ROOT/p0/src/usb_fs_nb_pe_top.sv"
FRONT="read_slang -DSYNTHESIS -DASSERT(__name,__prop)= -I$PRIM -I$RTL $FILES"
for corner in tt_025C_3v30 ss_125C_3v00; do
  LIB=$LIBDIR/${SCL}__${corner}.lib
  NETLIST=$ROOT/p0/reports/usb_fs_nb_pe_${SCL}__${corner}_mapped.v
  ABC=$ROOT/p0/sta/abc-${SCL}.constr
  MAP_CMD="$FRONT; read_liberty -lib $LIB; hierarchy -top usb_fs_nb_pe_top; proc; memory; opt; techmap; opt; dfflibmap -liberty $LIB; abc -liberty $LIB -constr $ABC -D 12000; clean; check -assert; stat -liberty $LIB; write_verilog -noattr $NETLIST"
  echo "== remap $corner (patched lib: $(sha256sum $LIB | cut -c1-16)) =="
  $YOSYS -m $PLUGIN -p "$MAP_CMD" > $LOGD/yosys-${corner}.log 2>&1
  echo "  yosys map: ok"
  SCL=$SCL SCL_LIBERTY=$LIB python3 /tmp/opencode/avalon-pe/buffer-reset-avalon.py $NETLIST
  $YOSYS -Q -p "read_liberty -lib $LIB; read_verilog $NETLIST; hierarchy -check -top usb_fs_nb_pe_top; check -assert; stat -liberty $LIB" > $LOGD/yosys-${corner}-buffered.log 2>&1
  echo "  buffered check: ok"
  shasum -a 256 $FILES $LIB $ROOT/p0/select_liberty.py $ROOT/p0/run-usb-fs.sh $ROOT/p0/buffer-reset.py /tmp/opencode/avalon-pe/buffer-reset-avalon.py $ABC $NETLIST > ${NETLIST}.inputs.sha256
  echo "  new netlist hash: $(sha256sum $NETLIST | cut -c1-16)"
done
