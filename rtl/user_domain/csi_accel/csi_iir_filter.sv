// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// Fixed-point IIR bandpass (M2B), bit-exact against
// model/csi_fixed_golden.py:
//   hp[n] = clamp32( (x[n]-x[n-1]) + ((hp[n-1]*31) >>> 5) )
//   lp[n] = clamp32( lp[n-1] + ((hp[n]-lp[n-1]) >>> 2) )
// x is the unsigned median magnitude (0..65535), zero-extended to signed.
// First sample: x_prev := x[0] (primed flag), hp/lp start at 0, so
// hp[0] = lp[0] = 0 exactly as in Python. All recurrence math is done in
// signed 64-bit intermediates, then clamped (saturate, never wrap) to
// signed 32-bit state; clamps are defensive (reachable |hp|,|lp| bounded
// by the 0..65535 input range). Registered output, 1-cycle latency.

module csi_iir_filter (
  input  logic              clk_i,
  input  logic              rst_ni,
  input  logic              soft_rst_i,
  input  logic              in_valid_i,
  input  logic [15:0]       x_i,
  output logic              out_valid_o,
  output logic signed [31:0] y_o
);

  logic [15:0]        x_prev_q;
  logic signed [31:0] hp_q;
  logic signed [31:0] lp_q;
  logic               primed_q;

  // Signed 64-bit combinational recurrence
  logic signed [63:0] x64;
  logic signed [63:0] x_prev64;
  logic signed [63:0] hp64;
  logic signed [63:0] lp64;
  logic signed [63:0] hp_next64;
  logic signed [63:0] lp_next64;
  logic signed [31:0] hp_clamped;
  logic signed [31:0] lp_clamped;
  logic signed [63:0] hp_clamped64;

  assign x64 = {48'd0, x_i};
  assign x_prev64 = primed_q ? {48'd0, x_prev_q} : {48'd0, x_i};
  assign hp64 = {{32{hp_q[31]}}, hp_q};
  assign lp64 = {{32{lp_q[31]}}, lp_q};
  assign hp_next64 = (x64 - x_prev64) + ((hp64 * 64'sd31) >>> 5);

  always_comb begin
    if (hp_next64 > 64'sd2147483647) begin
      hp_clamped = 32'sh7FFF_FFFF;
    end else if (hp_next64 < -64'sd2147483648) begin
      hp_clamped = 32'sh8000_0000;
    end else begin
      hp_clamped = hp_next64[31:0];
    end
  end

  // Sign-extend via a signed wire first: a bare concatenation operand is
  // unsigned, which would turn the >>> below into a logical shift.
  assign hp_clamped64 = {{32{hp_clamped[31]}}, hp_clamped};
  assign lp_next64 = lp64 + ((hp_clamped64 - lp64) >>> 2);

  always_comb begin
    if (lp_next64 > 64'sd2147483647) begin
      lp_clamped = 32'sh7FFF_FFFF;
    end else if (lp_next64 < -64'sd2147483648) begin
      lp_clamped = 32'sh8000_0000;
    end else begin
      lp_clamped = lp_next64[31:0];
    end
  end

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      x_prev_q    <= 16'd0;
      hp_q        <= 32'sd0;
      lp_q        <= 32'sd0;
      primed_q    <= 1'b0;
      y_o         <= 32'sd0;
      out_valid_o <= 1'b0;
    end else if (soft_rst_i) begin
      x_prev_q    <= 16'd0;
      hp_q        <= 32'sd0;
      lp_q        <= 32'sd0;
      primed_q    <= 1'b0;
      y_o         <= 32'sd0;
      out_valid_o <= 1'b0;
    end else begin
      out_valid_o <= in_valid_i;
      if (in_valid_i) begin
        hp_q     <= hp_clamped;
        lp_q     <= lp_clamped;
        y_o      <= lp_clamped;
        x_prev_q <= x_i;
        primed_q <= 1'b1;
      end
    end
  end

endmodule
