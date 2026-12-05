read_lef /grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3/pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/techlef/gf180mcu_as_sc_mcu7t3v3__nom.tlef
read_lef /grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3/pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/lef/gf180mcu_as_sc_mcu7t3v3.lef
read_liberty /grid/gf180mcu/gf180mcu_as_sc_mcu7t3v3/pdk/libs.ref/gf180mcu_as_sc_mcu7t3v3/lib/gf180mcu_as_sc_mcu7t3v3__ss_125C_3v00.lib
read_verilog /shared/opendonz/crypto-hw/build/hmac/gf180mcu_as_sc_mcu7t3v3/repair-hmac-gf180mcu_as_sc_mcu7t3v3-ss_125C_3v00-20261205T012302Z-inputs/mapped.v
link_design hmac
read_sdc /shared/opendonz/crypto-hw/build/hmac/gf180mcu_as_sc_mcu7t3v3/repair-hmac-gf180mcu_as_sc_mcu7t3v3-ss_125C_3v00-20261205T012302Z-inputs/hmac.sdc
initialize_floorplan -site unithd -die_area {0 0 1600.0 1600.0} -core_area {50 50 1550.0 1550.0}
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
set out /shared/opendonz/crypto-hw/build/hmac/gf180mcu_as_sc_mcu7t3v3/repair-hmac-gf180mcu_as_sc_mcu7t3v3-ss_125C_3v00-20261205T012302Z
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
