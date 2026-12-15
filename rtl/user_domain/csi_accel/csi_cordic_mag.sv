// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// Pipelined vectoring CORDIC magnitude unit (M2B), bit-exact against
// model/csi_fixed_golden.py cordic_mag_phase() with the z (angle) path
// dropped -- unused downstream, saves area/power (M1 report sec.7).
//   - Quadrant pre-rotation when I<0 (negate both in 18-bit signed path,
//     so |-32768| = 32768 without overflow).
//   - 12 iterations, one per pipeline stage; arithmetic (floor) shifts.
//   - x/y signed 18-bit scalar stage registers (reachable |x|,|y| <=
//     76338 < 2^17, no wrap).
//   - Gain: mag = clamp((x * 39797) >>> 16, 0, 65535), 34-bit product.
//   - Latency: in_valid_i cycle -> out_valid_o cycle = 15 cycles
//     (stage0 register + 12 iteration registers + output register;
//     measured in the M2B vector TB).
// Accepts a new sample every cycle (valid pipeline); soft_rst_i flushes
// all pipeline registers (valid bits cleared, first priority).

module csi_cordic_mag (
  input  logic                 clk_i,
  input  logic                 rst_ni,
  input  logic                 soft_rst_i,
  input  logic                 in_valid_i,
  input  logic signed [15:0]   i_i,
  input  logic signed [15:0]   q_i,
  output logic                 out_valid_o,
  output logic [15:0]          mag_o
);

  // Quadrant pre-rotation (combinational, before stage 0 register)
  logic signed [17:0] x0;
  logic signed [17:0] y0;
  logic signed [17:0] i_ext;
  logic signed [17:0] q_ext;
  assign i_ext = {{2{i_i[15]}}, i_i};
  assign q_ext = {{2{q_i[15]}}, q_i};
  assign x0 = i_i[15] ? -i_ext : i_ext;
  assign y0 = i_i[15] ? -q_ext : q_ext;
  logic signed [17:0] px0;
  logic signed [17:0] py0;
  logic               pv0;  logic signed [17:0] px1;
  logic signed [17:0] py1;
  logic               pv1;  logic signed [17:0] px2;
  logic signed [17:0] py2;
  logic               pv2;  logic signed [17:0] px3;
  logic signed [17:0] py3;
  logic               pv3;  logic signed [17:0] px4;
  logic signed [17:0] py4;
  logic               pv4;  logic signed [17:0] px5;
  logic signed [17:0] py5;
  logic               pv5;  logic signed [17:0] px6;
  logic signed [17:0] py6;
  logic               pv6;  logic signed [17:0] px7;
  logic signed [17:0] py7;
  logic               pv7;  logic signed [17:0] px8;
  logic signed [17:0] py8;
  logic               pv8;  logic signed [17:0] px9;
  logic signed [17:0] py9;
  logic               pv9;  logic signed [17:0] px10;
  logic signed [17:0] py10;
  logic               pv10;  logic signed [17:0] px11;
  logic signed [17:0] py11;
  logic               pv11;  logic signed [17:0] px12;
  logic               pv12;
  // Stage 0: input register (post pre-rotation)
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px0 <= 18'sd0;
      py0 <= 18'sd0;
      pv0 <= 1'b0;
    end else if (soft_rst_i) begin
      px0 <= 18'sd0;
      py0 <= 18'sd0;
      pv0 <= 1'b0;
    end else begin
      px0 <= x0;
      py0 <= y0;
      pv0 <= in_valid_i;
    end
  end
  // Iteration 0: shift 0
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px1 <= 18'sd0;
      py1 <= 18'sd0;
      pv1 <= 1'b0;
    end else if (soft_rst_i) begin
      px1 <= 18'sd0;
      py1 <= 18'sd0;
      pv1 <= 1'b0;
    end else begin
      pv1 <= pv0;
      if (py0 >= 18'sd0) begin
        px1 <= px0 + (py0 >>> 0);
        py1 <= py0 - (px0 >>> 0);
      end else begin
        px1 <= px0 - (py0 >>> 0);
        py1 <= py0 + (px0 >>> 0);
      end
    end
  end
  // Iteration 1: shift 1
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px2 <= 18'sd0;
      py2 <= 18'sd0;
      pv2 <= 1'b0;
    end else if (soft_rst_i) begin
      px2 <= 18'sd0;
      py2 <= 18'sd0;
      pv2 <= 1'b0;
    end else begin
      pv2 <= pv1;
      if (py1 >= 18'sd0) begin
        px2 <= px1 + (py1 >>> 1);
        py2 <= py1 - (px1 >>> 1);
      end else begin
        px2 <= px1 - (py1 >>> 1);
        py2 <= py1 + (px1 >>> 1);
      end
    end
  end
  // Iteration 2: shift 2
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px3 <= 18'sd0;
      py3 <= 18'sd0;
      pv3 <= 1'b0;
    end else if (soft_rst_i) begin
      px3 <= 18'sd0;
      py3 <= 18'sd0;
      pv3 <= 1'b0;
    end else begin
      pv3 <= pv2;
      if (py2 >= 18'sd0) begin
        px3 <= px2 + (py2 >>> 2);
        py3 <= py2 - (px2 >>> 2);
      end else begin
        px3 <= px2 - (py2 >>> 2);
        py3 <= py2 + (px2 >>> 2);
      end
    end
  end
  // Iteration 3: shift 3
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px4 <= 18'sd0;
      py4 <= 18'sd0;
      pv4 <= 1'b0;
    end else if (soft_rst_i) begin
      px4 <= 18'sd0;
      py4 <= 18'sd0;
      pv4 <= 1'b0;
    end else begin
      pv4 <= pv3;
      if (py3 >= 18'sd0) begin
        px4 <= px3 + (py3 >>> 3);
        py4 <= py3 - (px3 >>> 3);
      end else begin
        px4 <= px3 - (py3 >>> 3);
        py4 <= py3 + (px3 >>> 3);
      end
    end
  end
  // Iteration 4: shift 4
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px5 <= 18'sd0;
      py5 <= 18'sd0;
      pv5 <= 1'b0;
    end else if (soft_rst_i) begin
      px5 <= 18'sd0;
      py5 <= 18'sd0;
      pv5 <= 1'b0;
    end else begin
      pv5 <= pv4;
      if (py4 >= 18'sd0) begin
        px5 <= px4 + (py4 >>> 4);
        py5 <= py4 - (px4 >>> 4);
      end else begin
        px5 <= px4 - (py4 >>> 4);
        py5 <= py4 + (px4 >>> 4);
      end
    end
  end
  // Iteration 5: shift 5
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px6 <= 18'sd0;
      py6 <= 18'sd0;
      pv6 <= 1'b0;
    end else if (soft_rst_i) begin
      px6 <= 18'sd0;
      py6 <= 18'sd0;
      pv6 <= 1'b0;
    end else begin
      pv6 <= pv5;
      if (py5 >= 18'sd0) begin
        px6 <= px5 + (py5 >>> 5);
        py6 <= py5 - (px5 >>> 5);
      end else begin
        px6 <= px5 - (py5 >>> 5);
        py6 <= py5 + (px5 >>> 5);
      end
    end
  end
  // Iteration 6: shift 6
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px7 <= 18'sd0;
      py7 <= 18'sd0;
      pv7 <= 1'b0;
    end else if (soft_rst_i) begin
      px7 <= 18'sd0;
      py7 <= 18'sd0;
      pv7 <= 1'b0;
    end else begin
      pv7 <= pv6;
      if (py6 >= 18'sd0) begin
        px7 <= px6 + (py6 >>> 6);
        py7 <= py6 - (px6 >>> 6);
      end else begin
        px7 <= px6 - (py6 >>> 6);
        py7 <= py6 + (px6 >>> 6);
      end
    end
  end
  // Iteration 7: shift 7
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px8 <= 18'sd0;
      py8 <= 18'sd0;
      pv8 <= 1'b0;
    end else if (soft_rst_i) begin
      px8 <= 18'sd0;
      py8 <= 18'sd0;
      pv8 <= 1'b0;
    end else begin
      pv8 <= pv7;
      if (py7 >= 18'sd0) begin
        px8 <= px7 + (py7 >>> 7);
        py8 <= py7 - (px7 >>> 7);
      end else begin
        px8 <= px7 - (py7 >>> 7);
        py8 <= py7 + (px7 >>> 7);
      end
    end
  end
  // Iteration 8: shift 8
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px9 <= 18'sd0;
      py9 <= 18'sd0;
      pv9 <= 1'b0;
    end else if (soft_rst_i) begin
      px9 <= 18'sd0;
      py9 <= 18'sd0;
      pv9 <= 1'b0;
    end else begin
      pv9 <= pv8;
      if (py8 >= 18'sd0) begin
        px9 <= px8 + (py8 >>> 8);
        py9 <= py8 - (px8 >>> 8);
      end else begin
        px9 <= px8 - (py8 >>> 8);
        py9 <= py8 + (px8 >>> 8);
      end
    end
  end
  // Iteration 9: shift 9
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px10 <= 18'sd0;
      py10 <= 18'sd0;
      pv10 <= 1'b0;
    end else if (soft_rst_i) begin
      px10 <= 18'sd0;
      py10 <= 18'sd0;
      pv10 <= 1'b0;
    end else begin
      pv10 <= pv9;
      if (py9 >= 18'sd0) begin
        px10 <= px9 + (py9 >>> 9);
        py10 <= py9 - (px9 >>> 9);
      end else begin
        px10 <= px9 - (py9 >>> 9);
        py10 <= py9 + (px9 >>> 9);
      end
    end
  end
  // Iteration 10: shift 10
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px11 <= 18'sd0;
      py11 <= 18'sd0;
      pv11 <= 1'b0;
    end else if (soft_rst_i) begin
      px11 <= 18'sd0;
      py11 <= 18'sd0;
      pv11 <= 1'b0;
    end else begin
      pv11 <= pv10;
      if (py10 >= 18'sd0) begin
        px11 <= px10 + (py10 >>> 10);
        py11 <= py10 - (px10 >>> 10);
      end else begin
        px11 <= px10 - (py10 >>> 10);
        py11 <= py10 + (px10 >>> 10);
      end
    end
  end
  // Iteration 11: shift 11 (y12 residue is not needed for magnitude: pruned)
  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      px12 <= 18'sd0;
      pv12 <= 1'b0;
    end else if (soft_rst_i) begin
      px12 <= 18'sd0;
      pv12 <= 1'b0;
    end else begin
      pv12 <= pv11;
      if (py11 >= 18'sd0) begin
        px12 <= px11 + (py11 >>> 11);
      end else begin
        px12 <= px11 - (py11 >>> 11);
      end
    end
  end
  // Gain compensation: (x * 39797) >>> 16, saturate to unsigned 16-bit
  logic signed [33:0] x34;
  logic signed [33:0] prod;
  logic signed [33:0] scaled;
  logic [15:0]        mag_next;
  assign x34 = {{16{px12[17]}}, px12};
  assign prod = x34 * 34'sd39797;
  assign scaled = prod >>> 16;
  always_comb begin
    if (scaled < 34'sd0) begin
      mag_next = 16'd0;
    end else if (scaled > 34'sd65535) begin
      mag_next = 16'hFFFF;
    end else begin
      mag_next = scaled[15:0];
    end
  end

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      mag_o       <= 16'd0;
      out_valid_o <= 1'b0;
    end else if (soft_rst_i) begin
      mag_o       <= 16'd0;
      out_valid_o <= 1'b0;
    end else begin
      out_valid_o <= pv12;
      if (pv12) begin
        mag_o <= mag_next;
      end
    end
  end

endmodule
