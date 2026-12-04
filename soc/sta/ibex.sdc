# Ibex functional-mode pre-layout boundary contract. ns and pF.
# 24 MHz core clock (period 41.666667 ns); ideal clock, no RC/CTS.
# Synchronous memory/IRQ/debug/control I/O constrained; reset recovery/removal enabled.
# Functional mode: scan/test disabled so DFT mux paths do not pollute functional timing.
create_clock -name ibex24 -period 41.666667 [get_ports clk_i]
set_clock_uncertainty -setup 0.5 [get_clocks ibex24]
set_clock_uncertainty -hold 0.1 [get_clocks ibex24]
set_clock_transition 0.2 [get_clocks ibex24]
set_case_analysis 0 [get_ports test_en_i]
set_case_analysis 1 [get_ports scan_rst_ni]
# rst_ni is an asynchronous reset whose deassertion is synchronized at SoC level.
# Override its min input delay (last write wins) to model the reset-tree min insertion
# delay after the launching clock edge, which must exceed the dffrnq library removal
# time (0.993 ns) + hold uncertainty so reset removal closes.
set sync_inputs [all_inputs -no_clocks]
set_input_delay -clock ibex24 -max 3.0 $sync_inputs
set_input_delay -clock ibex24 -min 0.5 $sync_inputs
set_input_transition 0.2 $sync_inputs
set_input_delay -clock ibex24 -min 1.5 [get_ports rst_ni]
set_output_delay -clock ibex24 -max 3.0 [all_outputs]
set_output_delay -clock ibex24 -min 0.5 [all_outputs]
set_load 0.05 [all_outputs]