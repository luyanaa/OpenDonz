// Screen-only structuralization for gf180mcu_as_sc_mcu7t3v3: $_DLATCH_N_ maps
// directly to dlxtn_2 (negative-enable latch; liberty enable : "(!ENA)",
// transparent at ENA=0). Mirrors the soc/sta/latch_map.v shape used for fd SCLs.
module \$_DLATCH_N_ (input D, E, output Q);
  gf180mcu_as_sc_mcu7t3v3__dlxtn_2 lat (.D(D), .ENA(E), .Q(Q));
endmodule
