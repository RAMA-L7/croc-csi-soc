// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// M2B full fixed-point datapath: CORDIC magnitude -> 5-tap median ->
// IIR bandpass -> 32-sample variance. Same port contract as the M2A
// stub (csi_accel_core needs no FSM changes): in_valid_i pulses one
// sample; out_valid_o pulses when metric_o carries that sample's
// METRIC_OUT. Total latency = CORDIC 14 + median 1 + IIR 1 +
// variance 3 = 19 elapsed cycles (3-stage pipelined variance for 50 MHz).
// soft_rst_i flushes every stage to its reset/initial state.

module csi_datapath (
  input  logic        clk_i,
  input  logic        rst_ni,
  input  logic        soft_rst_i,
  input  logic        in_valid_i,
  input  logic [15:0] i_i,
  input  logic [15:0] q_i,
  output logic        out_valid_o,
  output logic [31:0] metric_o
);

  logic        cordic_valid;
  logic [15:0] cordic_mag;
  logic        median_valid;
  logic [15:0] median_val;
  logic        iir_valid;
  logic signed [31:0] iir_val;

  csi_cordic_mag i_cordic (
    .clk_i       (clk_i),
    .rst_ni      (rst_ni),
    .soft_rst_i  (soft_rst_i),
    .in_valid_i  (in_valid_i),
    .i_i         (i_i),
    .q_i         (q_i),
    .out_valid_o (cordic_valid),
    .mag_o       (cordic_mag)
  );

  csi_median5 i_median (
    .clk_i       (clk_i),
    .rst_ni      (rst_ni),
    .soft_rst_i  (soft_rst_i),
    .in_valid_i  (cordic_valid),
    .mag_i       (cordic_mag),
    .out_valid_o (median_valid),
    .median_o    (median_val)
  );

  csi_iir_filter i_iir (
    .clk_i       (clk_i),
    .rst_ni      (rst_ni),
    .soft_rst_i  (soft_rst_i),
    .in_valid_i  (median_valid),
    .x_i         (median_val),
    .out_valid_o (iir_valid),
    .y_o         (iir_val)
  );

  csi_variance32 i_variance (
    .clk_i       (clk_i),
    .rst_ni      (rst_ni),
    .soft_rst_i  (soft_rst_i),
    .in_valid_i  (iir_valid),
    .x_i         (iir_val),
    .out_valid_o (out_valid_o),
    .metric_o    (metric_o)
  );

endmodule
