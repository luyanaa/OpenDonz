read_liberty /grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3/pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/lib/gf180mcu_as_sc_mcu7t3v3__ss_125C_3v00.lib
read_verilog soc/build/gf180mcu_as_sc_mcu7t3v3/ibex-ss_125C_3v00-sta.v
link_design ibex_top
read_sdc soc/sta/ibex.sdc
report_worst_slack -max -digits 4
report_worst_slack -min -digits 4
report_tns -digits 4
exit
