// Map the negative-enable clock-gating latch to a GF180 latq (positive-enable,
// Q=D) plus an inverter on E. STA-only structuralization; area measurement is
// unchanged. __SCL__ is substituted by the calling runner (soc/sta_ibex.py,
// soc/power.py); every GF180 SCL used here provides clkinv_1 and latq_1.
module \$_DLATCH_N_ (input D, E, output Q);
  wire ne;
  __SCL____clkinv_1 inv (.I(E), .ZN(ne));
  __SCL____latq_1 lat (.D(D), .E(ne), .Q(Q));
endmodule
