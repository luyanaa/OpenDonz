# Ibex 9t decomposition probe: exact mirror of the 7t 093859Z recipe
# (repair_design/repair_timing with set_wire_rc, NO placement, NO parasitics).
foreach name {OR_TECHLEF OR_CELLLEF OR_LIB OR_NETLIST OR_SDC OR_PREFIX OR_SITE} {
  if {![info exists env($name)] || $env($name) eq ""} { error "Missing $name" }
}
read_lef $env(OR_TECHLEF)
read_lef $env(OR_CELLLEF)
read_liberty $env(OR_LIB)
read_verilog $env(OR_NETLIST)
link_design ibex_top
read_sdc $env(OR_SDC)
initialize_floorplan -site $env(OR_SITE) -die_area {0 0 1200 1200} -core_area {50 50 1150 1150}
set_wire_rc -signal -layer Metal2
set_wire_rc -clock -layer Metal3
set_max_fanout 8 [current_design]
set_max_transition 1.0 [current_design]
set_max_capacitance 0.5 [current_design]
repair_design
repair_timing -setup
set out $env(OR_PREFIX)
report_worst_slack -max -digits 4 > "${out}-slack.rpt"
report_worst_slack -min -digits 4 >> "${out}-slack.rpt"
report_tns -digits 4 >> "${out}-slack.rpt"
set fp [open "${out}-slack.rpt" a]
puts $fp "IBEX_SETUP_SLACK [sta::worst_slack -max]"
puts $fp "IBEX_MIN_SLACK [sta::worst_slack -min]"
close $fp
write_verilog "${out}-buffered.v"
puts "IBEX_NOWIRE_DONE"
exit
