read_liberty /home/yanlu/.ciel/ciel/gf180mcu/versions/792ef67037d74c8c51811eab3ce23cf793491296/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu9t5v0/lib/gf180mcu_fd_sc_mcu9t5v0__ss_125C_3v00.lib
read_verilog /shared/opendonz/soc/build/gf180mcu_fd_sc_mcu9t5v0/ibex-ss_125C_3v00-sta.v
link_design ibex_top
read_sdc /shared/opendonz/soc/sta/ibex.sdc
puts "CHECK_SETUP_BEGIN"
check_setup -verbose
puts "CHECK_SETUP_END"
puts "ENDPOINTS_BEGIN"
report_checks -path_delay max -group_path_count 20000 -format short -digits 4
puts "ENDPOINTS_END"
exit
