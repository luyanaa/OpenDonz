read_liberty /home/yanlu/.ciel/ciel/gf180mcu/versions/792ef67037d74c8c51811eab3ce23cf793491296/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu9t5v0/lib/gf180mcu_fd_sc_mcu9t5v0__ss_125C_3v00.lib
read_verilog soc/build/gf180mcu_fd_sc_mcu9t5v0/ibex-ss_125C_3v00-sta.v
link_design ibex_top
read_sdc soc/sta/ibex.sdc
report_worst_slack -max -digits 4
report_worst_slack -min -digits 4
report_tns -digits 4
exit
