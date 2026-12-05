read_liberty /grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3/pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/lib/gf180mcu_as_sc_mcu7t3v3__ss_125C_3v00.lib
read_verilog /shared/opendonz/soc/build/gf180mcu_as_sc_mcu7t3v3/ibex-ss_125C_3v00-sta.v
link_design ibex_top
read_sdc /shared/opendonz/soc/sta/ibex.sdc
puts "CHECK_SETUP_BEGIN"
check_setup -verbose
puts "CHECK_SETUP_END"
puts "ENDPOINTS_BEGIN"
report_checks -path_delay max -group_path_count 20000 -format short -digits 4
puts "ENDPOINTS_END"
exit
