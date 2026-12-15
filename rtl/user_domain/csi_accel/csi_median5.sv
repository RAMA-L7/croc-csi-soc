// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// 5-tap streaming median (M2B), bit-exact against model/csi_fixed_golden.py:
// window = {current, previous 4 magnitudes}; before the first accepted
// sample the window is replicate-prefilled with that sample (primed flag:
// history registers are loaded with the first sample, so sample 2 sees
// {m2, m1, m1, m1, m1} exactly like the Python window). Median via the
// 9-comparator sorting network (0,1)(3,4)(2,4)(2,3)(1,4)(0,3)(0,2)(1,3)
// (1,2) -- verified exhaustive over all 5-tuples of small values.
// Registered output: in_valid_i cycle -> out_valid_o next cycle.

module csi_median5 (
  input  logic        clk_i,
  input  logic        rst_ni,
  input  logic        soft_rst_i,
  input  logic        in_valid_i,
  input  logic [15:0] mag_i,
  output logic        out_valid_o,
  output logic [15:0] median_o
);

  logic [15:0] h1_q, h2_q, h3_q, h4_q;  // previous samples, h1 newest
  logic        primed_q;

  logic [15:0] v0, v1, v2, v3, v4;
  assign v0 = mag_i;
  assign v1 = primed_q ? h1_q : mag_i;
  assign v2 = primed_q ? h2_q : mag_i;
  assign v3 = primed_q ? h3_q : mag_i;
  assign v4 = primed_q ? h4_q : mag_i;

  // Sorting network, compare-exchange stages (min/max via ternary).
  // Outputs that cannot influence the median (index 2) are pruned at the
  // source so no signal is left unused (-Wall clean); the retained
  // network is the same 9-comparator network.
  logic [15:0] a0, a1, a2, a3, a4;
  logic [15:0] b0, b1, b2, b3, b4;
  logic [15:0] c0, c1, c2, c3, c4;
  logic [15:0] d0, d1, d2, d3;
  logic [15:0] e0, e1, e2, e3;
  logic [15:0] f1, f2, f3;
  logic [15:0] g1;
  logic [15:0] median_comb;

  // Stage A: (0,1) (3,4)
  assign a0 = (v0 <= v1) ? v0 : v1;
  assign a1 = (v0 <= v1) ? v1 : v0;
  assign a2 = v2;
  assign a3 = (v3 <= v4) ? v3 : v4;
  assign a4 = (v3 <= v4) ? v4 : v3;
  // Stage B: (2,4)
  assign b0 = a0;
  assign b1 = a1;
  assign b2 = (a2 <= a4) ? a2 : a4;
  assign b3 = a3;
  assign b4 = (a2 <= a4) ? a4 : a2;
  // Stage C: (2,3)
  assign c0 = b0;
  assign c1 = b1;
  assign c2 = (b2 <= b3) ? b2 : b3;
  assign c3 = (b2 <= b3) ? b3 : b2;
  assign c4 = b4;
  // Stage D: (1,4) -- only the min at index 1 can influence the median
  assign d0 = c0;
  assign d1 = (c1 <= c4) ? c1 : c4;
  assign d2 = c2;
  assign d3 = c3;
  // Stage E: (0,3)
  assign e0 = (d0 <= d3) ? d0 : d3;
  assign e1 = d1;
  assign e2 = d2;
  assign e3 = (d0 <= d3) ? d3 : d0;
  // Stage F: (0,2) -- only max at index 2, plus pass-throughs f1/e1, f3/e3
  assign f1 = e1;
  assign f2 = (e0 <= e2) ? e2 : e0;
  assign f3 = e3;
  // Stage G: (1,3) -- only min at index 1; then (1,2): median = max(g1, f2)
  assign g1 = (f1 <= f3) ? f1 : f3;
  assign median_comb = (g1 <= f2) ? f2 : g1;

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      h1_q        <= 16'd0;
      h2_q        <= 16'd0;
      h3_q        <= 16'd0;
      h4_q        <= 16'd0;
      primed_q    <= 1'b0;
      median_o    <= 16'd0;
      out_valid_o <= 1'b0;
    end else if (soft_rst_i) begin
      h1_q        <= 16'd0;
      h2_q        <= 16'd0;
      h3_q        <= 16'd0;
      h4_q        <= 16'd0;
      primed_q    <= 1'b0;
      median_o    <= 16'd0;
      out_valid_o <= 1'b0;
    end else begin
      out_valid_o <= in_valid_i;
      if (in_valid_i) begin
        median_o <= median_comb;
        if (!primed_q) begin
          h1_q <= mag_i;
          h2_q <= mag_i;
          h3_q <= mag_i;
          h4_q <= mag_i;
        end else begin
          h4_q <= h3_q;
          h3_q <= h2_q;
          h2_q <= h1_q;
          h1_q <= mag_i;
        end
        primed_q <= 1'b1;
      end
    end
  end

endmodule
