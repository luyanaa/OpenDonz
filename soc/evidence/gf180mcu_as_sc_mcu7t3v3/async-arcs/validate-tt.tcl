read_liberty /tmp/opencode/async_char_pex/gf180mcu_as_sc_mcu7t3v3__dfsrtp_2__tt_025C_3v30.patched.lib
read_verilog /tmp/opencode/async_char_pex/validate-tt.v
link_design recov_test
create_clock -name clk -period 1.0 {clk}
create_clock -name nrc -period 0.3 {nr}
set_input_delay -clock clk 0.1 {d}
puts "== recovery/removal =="
report_checks -path_delay min_max -digits 4
puts "== check types (incl. min pulse width) =="
report_check_types -violators -digits 4
exit
