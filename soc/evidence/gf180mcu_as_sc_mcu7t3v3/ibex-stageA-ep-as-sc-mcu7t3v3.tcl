read_liberty /grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3/pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/lib/gf180mcu_as_sc_mcu7t3v3__ss_125C_3v00.lib
read_verilog /shared/opendonz/soc/build/gf180mcu_as_sc_mcu7t3v3/ibex-ss_125C_3v00-sta.v
link_design ibex_top
read_sdc /shared/opendonz/soc/sta/ibex.sdc
puts "REGD [llength [all_registers -data_pins]]"
set paths [find_timing_paths -path_delay max -endpoint_count 1 -group_path_count 1000000]
puts "EPCOVER [llength $paths]"
exit
