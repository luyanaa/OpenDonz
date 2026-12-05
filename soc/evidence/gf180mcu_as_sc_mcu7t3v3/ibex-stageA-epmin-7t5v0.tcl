read_liberty /home/yanlu/.ciel/ciel/gf180mcu/versions/792ef67037d74c8c51811eab3ce23cf793491296/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__ss_125C_3v00.lib
read_verilog /shared/opendonz/soc/build/gf180mcu_fd_sc_mcu7t5v0/ibex-ss_125C_3v00-sta.v
link_design ibex_top
read_sdc /shared/opendonz/soc/sta/ibex.sdc
set hp [find_timing_paths -path_delay min -endpoint_path_count 1 -group_path_count 1000000]
puts "MINCOVER [llength $hp]"
set rp [find_timing_paths -from [get_ports rst_ni] -path_delay min_max -group_path_count 1000000]
puts "RSTPATHS [llength $rp]"
exit
