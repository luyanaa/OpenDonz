// Map the negative-enable clock-gating latch to GF180 latq (positive-enable, Q=D)
// plus an inverter on E. STA-only structuralization; area measurement is unchanged.
module \$_DLATCH_N_ (input D, E, output Q);
  wire ne;
  gf180mcu_fd_sc_mcu7t5v0__clkinv_1 inv (.I(E), .ZN(ne));
  gf180mcu_fd_sc_mcu7t5v0__latq_1 lat (.D(D), .E(ne), .Q(Q));
endmodule