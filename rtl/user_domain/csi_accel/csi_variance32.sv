// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// 32-sample sliding-window variance (M2B), bit-exact against
// model/csi_fixed_golden.py:
//   var_int     = ((32*sumsq - sum*sum) >>> 10)
//   METRIC_OUT  = clamp_u32(var_int >>> 14)      (Q16.16)
//   metric = 0 until 32 valid samples entered since reset/soft_rst.
// Circular buffer: mem[wr_ptr] is the oldest sample when count==32.
// Accumulator bounds (reachable |lp| <= 131070 from csi_iir_filter):
//   |sum| <= 32*131070 = 4,194,240          -> signed 64-bit used (margin)
//   sumsq <= 32*131070^2 = 5.5e11 < 2^40    -> unsigned 64-bit used
//   numerator <= 32*sumsq <= 1.8e13 < 2^44  -> unsigned 64-bit exact
// Registered output: in_valid_i cycle -> out_valid_o next cycle.

module csi_variance32 (
  input  logic              clk_i,
  input  logic              rst_ni,
  input  logic              soft_rst_i,
  input  logic              in_valid_i,
  input  logic signed [31:0] x_i,
  output logic              out_valid_o,
  output logic [31:0]       metric_o
);

  logic signed [31:0] mem [0:31];
  logic [4:0]         wr_ptr_q;
  logic [5:0]         count_q;  // 0..32
  logic signed [63:0] sum_q;
  logic [63:0]        sumsq_q;

  // Combinational next-state values for this sample
  logic signed [63:0] x64;
  logic signed [63:0] popped64;
  logic signed [63:0] sum_next;
  logic [63:0]        sq_new;
  logic [63:0]        sq_popped;
  logic [63:0]        sumsq_next;
  logic [63:0]        sum_sq;
  logic [63:0]        numer;
  logic [63:0]        var_int;
  logic [63:0]        metric64;
  logic [31:0]        metric_next;
  logic [5:0]         count_next;

  assign x64 = {{32{x_i[31]}}, x_i};
  always_comb begin
    if (count_q == 6'd32) begin
      popped64 = {{32{mem[wr_ptr_q][31]}}, mem[wr_ptr_q]};
    end else begin
      popped64 = 64'sd0;
    end
  end
  assign sum_next = sum_q + x64 - popped64;
  assign sq_new = x64 * x64;
  assign sq_popped = popped64 * popped64;
  assign sumsq_next = sumsq_q + sq_new - sq_popped;
  assign sum_sq = sum_next * sum_next;
  assign numer = (sumsq_next << 5) - sum_sq;
  assign var_int = numer >> 10;
  assign metric64 = var_int >> 14;
  assign count_next = (count_q < 6'd32) ? (count_q + 6'd1) : 6'd32;

  always_comb begin
    if (count_next != 6'd32) begin
      metric_next = 32'd0;
    end else if (metric64 > 64'h0000_0000_FFFF_FFFF) begin
      metric_next = 32'hFFFF_FFFF;
    end else begin
      metric_next = metric64[31:0];
    end
  end

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      wr_ptr_q    <= 5'd0;
      count_q     <= 6'd0;
      sum_q       <= 64'sd0;
      sumsq_q     <= 64'd0;
      metric_o    <= 32'd0;
      out_valid_o <= 1'b0;
    end else if (soft_rst_i) begin
      wr_ptr_q    <= 5'd0;
      count_q     <= 6'd0;
      sum_q       <= 64'sd0;
      sumsq_q     <= 64'd0;
      metric_o    <= 32'd0;
      out_valid_o <= 1'b0;
    end else begin
      out_valid_o <= in_valid_i;
      if (in_valid_i) begin
        mem[wr_ptr_q] <= x_i;
        wr_ptr_q      <= wr_ptr_q + 5'd1;  // 5-bit wrap 31->0
        count_q       <= count_next;
        sum_q         <= sum_next;
        sumsq_q       <= sumsq_next;
        metric_o      <= metric_next;
      end
    end
  end

endmodule
