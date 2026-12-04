read_lef /home/yanlu/.ciel/ciel/gf180mcu/versions/792ef67037d74c8c51811eab3ce23cf793491296/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu9t5v0/techlef/gf180mcu_fd_sc_mcu9t5v0__nom.tlef
read_lef /home/yanlu/.ciel/ciel/gf180mcu/versions/792ef67037d74c8c51811eab3ce23cf793491296/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu9t5v0/lef/gf180mcu_fd_sc_mcu9t5v0.lef
read_liberty /home/yanlu/.ciel/ciel/gf180mcu/versions/792ef67037d74c8c51811eab3ce23cf793491296/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu9t5v0/lib/gf180mcu_fd_sc_mcu9t5v0__ss_125C_3v00.lib
read_verilog /shared/opendonz/crypto-hw/build/hmac/gf180mcu_fd_sc_mcu9t5v0/repair-hmac-gf180mcu_fd_sc_mcu9t5v0-ss_125C_3v00-20261204T142253Z-inputs/mapped.v
link_design hmac
read_sdc /shared/opendonz/crypto-hw/build/hmac/gf180mcu_fd_sc_mcu9t5v0/repair-hmac-gf180mcu_fd_sc_mcu9t5v0-ss_125C_3v00-20261204T142253Z-inputs/hmac.sdc
initialize_floorplan -site GF018hv5v_green_sc9 -die_area {0 0 1700.0 1700.0} -core_area {50 50 1650.0 1650.0}
make_tracks
set_wire_rc -signal -layer Metal2
set_wire_rc -clock -layer Metal3
place_pins -hor_layers Metal3 -ver_layers Metal2
global_placement -density 0.70 -pad_left 2 -pad_right 2
estimate_parasitics -placement
set_max_fanout 8 [current_design]
set_max_transition 1.0 [current_design]
set_max_capacitance 0.5 [current_design]
repair_design
repair_timing -setup
set out /shared/opendonz/crypto-hw/build/hmac/gf180mcu_fd_sc_mcu9t5v0/repair-hmac-gf180mcu_fd_sc_mcu9t5v0-ss_125C_3v00-20261204T142253Z
check_setup -verbose > "${out}-check_timing.rpt"
report_checks -path_delay max -group_path_count 10000 -format full_clock_expanded -fields {slew capacitance fanout input_pin net} -digits 4 > "${out}-setup.rpt"
report_checks -path_delay min -group_path_count 10000 -format full_clock_expanded -fields {slew capacitance fanout input_pin net} -digits 4 > "${out}-hold.rpt"
report_check_types -violators -max_delay -min_delay -recovery -removal -max_slew -max_capacitance -min_pulse_width -digits 4 > "${out}-violations.rpt"
report_worst_slack -max -digits 4 > "${out}-slack.rpt"
report_worst_slack -min -digits 4 >> "${out}-slack.rpt"
report_tns -digits 4 >> "${out}-slack.rpt"
set fp [open "${out}-slack.rpt" a]
puts $fp "HMAC_SETUP_SLACK [sta::worst_slack -max]"
puts $fp "HMAC_MIN_SLACK [sta::worst_slack -min]"
close $fp
write_verilog "${out}-buffered.v"
puts "Reports written: $out"
exit
