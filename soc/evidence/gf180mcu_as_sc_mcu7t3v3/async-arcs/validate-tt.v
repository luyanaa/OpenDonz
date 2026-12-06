module recov_test(input clk, input nr, input d, output q1, q2, q3, q4);
  gf180mcu_as_sc_mcu7t3v3__dfsrtp_2 f1 (.CLK(clk), .D(d), .RN(1'b1), .SN(1'b1), .Q(q1));
  gf180mcu_as_sc_mcu7t3v3__dfsrtp_2 f2 (.CLK(clk), .D(d), .RN(q1), .SN(1'b1), .Q(q2));
  gf180mcu_as_sc_mcu7t3v3__dfsrtp_2 f3 (.CLK(clk), .D(d), .RN(clk), .SN(1'b1), .Q(q3));
  gf180mcu_as_sc_mcu7t3v3__dfsrtp_2 f4 (.CLK(clk), .D(d), .RN(nr), .SN(1'b1), .Q(q4));
endmodule
