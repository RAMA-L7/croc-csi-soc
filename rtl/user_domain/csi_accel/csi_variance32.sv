// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// 32-sample sliding-window variance (M2B), bit-exact against
// model/csi_fixed_golden.py:
//   var_int     = ((32*sumsq - sum*sum) >>> 10)
//   METRIC_OUT  = clamp_u32(var_int >>> 14)      (Q16.16)
//   metric = 0 until 32 valid samples entered since reset/soft_rst.
// Circular buffer: mem[wr_ptr] is the oldest sample when count==32.
// Proven bounds from csi_iir_filter.sv (x in 0..65535 => |lp/y_o| <= 131070):
//   x/pop  in signed [17:0]  (|y| <= 131070 < 2^17)
//   sq     in unsigned [35:0] (y^2 <= 17,179,344,900 < 2^34, 36b product)
//   sum    in signed [22:0]   (|sum| <= 4,194,240 < 2^22)
//   sumsq  in unsigned [39:0] (<= 549,739,036,800 < 2^39)
//   sum_sq in unsigned [44:0] (sum^2 < 2^44)
//   numer  in signed [45:0]   (32*sumsq-sum_sq < 2^45)
// Pipelined (3-stage) for 50 MHz SKY130 timing closure:
//   S1: capture x/pop (18b), sq_new/sq_pop (18x18) + mem/ptr update
//   S2: accumulate sum/sumsq/count (no multiply)
//   S3: sum_sq (23x23), numer/var/metric clamp -> out_valid_o/metric_o
// Latency: 3 cycles (in_valid_i -> out_valid_o). Core FSM is latency-agnostic.

module csi_variance32 (
  input  logic              clk_i,
  input  logic              rst_ni,
  input  logic              soft_rst_i,
  input  logic              in_valid_i,
  /* verilator lint_off UNUSEDSIGNAL */
  input  logic signed [31:0] x_i,
  /* verilator lint_on UNUSEDSIGNAL */
  output logic              out_valid_o,
  output logic [31:0]       metric_o
);

  logic signed [17:0] mem [0:31];
  logic [4:0]         wr_ptr_q;
  logic [5:0]         count_q;  // 0..32
  logic signed [22:0] sum_q;    // |sum| <= 4,194,240
  logic [39:0]        sumsq_q;  // <= 549,739,036,800

  // Stage 1 registers: sample capture + squaring (18x18)
  logic               vld_s1_q;
  logic signed [17:0] x_s1_q;
  logic signed [17:0] pop_s1_q;
  logic [35:0]        sq_new_s1_q;
  logic [35:0]        sq_pop_s1_q;

  // Stage 2 registers: updated accumulators/count
  logic               vld_s2_q;
  logic signed [22:0] sum_s2_q;
  logic [39:0]        sumsq_s2_q;
  logic [5:0]         count_s2_q;

  // Stage 1 combinational
  logic signed [17:0] popped_s1;
  logic signed [17:0] x18_s1;

  // Stage 2 combinational
  logic signed [22:0] sum_next_s2;
  logic [39:0]        sumsq_next_s2;
  logic [5:0]         count_next_s2;

  // Stage 3 combinational
  logic [45:0]        sum_sq_s3;
  logic signed [46:0] numer_s3;
  logic signed [46:0] var_int_s3;
  logic signed [46:0] metric64_s3;
  logic [31:0]        metric_next_s3;

  // --- Stage 1 combinational: read oldest sample, square new/old (18x18) ---
  always_comb begin
    if (count_q == 6'd32) begin
      popped_s1 = mem[wr_ptr_q];
    end else begin
      popped_s1 = 18'sd0;
    end
  end
  assign x18_s1 = x_i[17:0];

  // --- Stage 2 combinational: accumulate (no multiply) ---
  assign sum_next_s2   = sum_q + {{5{x_s1_q[17]}}, x_s1_q} - {{5{pop_s1_q[17]}}, pop_s1_q};
  assign sumsq_next_s2 = sumsq_q + {4'd0, sq_new_s1_q} - {4'd0, sq_pop_s1_q};
  assign count_next_s2 = (count_q < 6'd32) ? (count_q + 6'd1) : 6'd32;

  // --- Stage 3 combinational: sum*sum (23x23), numer, clamp ---
  assign sum_sq_s3   = $unsigned($signed({{23{sum_s2_q[22]}}, sum_s2_q}) * $signed({{23{sum_s2_q[22]}}, sum_s2_q}));
  assign numer_s3    = $signed({2'b0, sumsq_s2_q, 5'b0}) - $signed({1'b0, sum_sq_s3});
  assign var_int_s3  = numer_s3 >>> 10;
  assign metric64_s3 = var_int_s3 >>> 14;

  always_comb begin
    if (count_s2_q != 6'd32) begin
      metric_next_s3 = 32'd0;
    end else if (metric64_s3 > $signed(47'sd4294967295)) begin
      metric_next_s3 = 32'hFFFF_FFFF;
    end else if (metric64_s3 < $signed(47'sd0)) begin
      metric_next_s3 = 32'd0;
    end else begin
      metric_next_s3 = metric64_s3[31:0];
    end
  end

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      wr_ptr_q     <= 5'd0;
      count_q      <= 6'd0;
      sum_q        <= 23'sd0;
      sumsq_q      <= 40'd0;
      vld_s1_q     <= 1'b0;
      x_s1_q       <= 18'sd0;
      pop_s1_q     <= 18'sd0;
      sq_new_s1_q  <= 36'd0;
      sq_pop_s1_q  <= 36'd0;
      vld_s2_q     <= 1'b0;
      sum_s2_q     <= 23'sd0;
      sumsq_s2_q   <= 40'd0;
      count_s2_q   <= 6'd0;
      out_valid_o  <= 1'b0;
      metric_o     <= 32'd0;
    end else if (soft_rst_i) begin
      wr_ptr_q     <= 5'd0;
      count_q      <= 6'd0;
      sum_q        <= 23'sd0;
      sumsq_q      <= 40'd0;
      vld_s1_q     <= 1'b0;
      x_s1_q       <= 18'sd0;
      pop_s1_q     <= 18'sd0;
      sq_new_s1_q  <= 36'd0;
      sq_pop_s1_q  <= 36'd0;
      vld_s2_q     <= 1'b0;
      sum_s2_q     <= 23'sd0;
      sumsq_s2_q   <= 40'd0;
      count_s2_q   <= 6'd0;
      out_valid_o  <= 1'b0;
      metric_o     <= 32'd0;
    end else begin
      // Stage 1: capture + squaring (2x 18x18) + mem/ptr update
      vld_s1_q <= in_valid_i;
      if (in_valid_i) begin
        x_s1_q      <= x18_s1;
        pop_s1_q    <= popped_s1;
        sq_new_s1_q <= $unsigned($signed({{18{x18_s1[17]}}, x18_s1}) * $signed({{18{x18_s1[17]}}, x18_s1}));
        sq_pop_s1_q <= $unsigned($signed({{18{popped_s1[17]}}, popped_s1}) * $signed({{18{popped_s1[17]}}, popped_s1}));
        mem[wr_ptr_q] <= x18_s1;
        wr_ptr_q    <= wr_ptr_q + 5'd1;  // 5-bit wrap 31->0
      end

      // Stage 2: accumulate + count (no multiply)
      vld_s2_q <= vld_s1_q;
      if (vld_s1_q) begin
        sum_q      <= sum_next_s2;
        sumsq_q    <= sumsq_next_s2;
        count_q    <= count_next_s2;
        sum_s2_q   <= sum_next_s2;
        sumsq_s2_q <= sumsq_next_s2;
        count_s2_q <= count_next_s2;
      end

      // Stage 3: sum*sum (23x23) + metric clamp
      out_valid_o <= vld_s2_q;
      if (vld_s2_q) begin
        metric_o <= metric_next_s3;
      end
    end
  end

endmodule
