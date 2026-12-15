// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// M2A stub datapath: metric = |I| + |Q| (signed magnitudes, 1-cycle latency).
// Flat SV-2012 ports only (M3 macro boundary, see docs/arch_spec.md sec.8).
// M2B swap contract: keep this exact port list; the full
// CORDIC+median+IIR+variance pipeline may increase latency, signalling
// readiness only via out_valid_o. csi_accel_core must not assume 1 cycle.

module csi_datapath_stub (
  input  logic        clk_i,
  input  logic        rst_ni,
  input  logic        soft_rst_i,
  input  logic        in_valid_i,
  input  logic [15:0] i_i,
  input  logic [15:0] q_i,
  output logic        out_valid_o,
  output logic [31:0] metric_o
);

  // Unsigned 17-bit magnitudes: negate in the 16-bit domain first, then
  // zero-extend: |-32768| = 32768 (16'h8000) fits exactly, never overflows.
  logic [16:0] i_abs;
  logic [16:0] q_abs;
  assign i_abs = i_i[15] ? {1'b0, (~i_i + 16'd1)} : {1'b0, i_i};
  assign q_abs = q_i[15] ? {1'b0, (~q_i + 16'd1)} : {1'b0, q_i};

  logic [17:0] sum;
  assign sum = {1'b0, i_abs} + {1'b0, q_abs};  // max 65536

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      metric_o    <= 32'd0;
      out_valid_o <= 1'b0;
    end else if (soft_rst_i) begin
      metric_o    <= 32'd0;
      out_valid_o <= 1'b0;
    end else if (in_valid_i) begin
      metric_o    <= {14'd0, sum};
      out_valid_o <= 1'b1;
    end else begin
      out_valid_o <= 1'b0;  // metric_o holds last completed value
    end
  end

endmodule
