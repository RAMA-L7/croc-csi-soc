// Copyright 2026 Croc-CSI-SoC contributors.
// Solderpad Hardware License, Version 0.51, see LICENSE details.
//
// Thin Croc OBI subordinate wrapper: adapts csi_accel_core's flat register
// interface to the sbr side of the Croc crossbar (croc_pkg::SbrObiCfg).
//
// Handshake (docs/arch_spec.md sec.5, mirrors rtl/obi/obi_err_sbr.sv):
//   IDLE:   gnt_o=1 (from state register only -- no combinational path from
//           req_i, so no combinational loop through req/rdata). When
//           req_i&&gnt_o, the transfer is accepted that cycle: the core
//           is pulsed for exactly this cycle (reg_req_i), reads return
//           the core's combinational rdata of this cycle, captured here.
//   RESP:   exactly one cycle later, rvalid_o=1 for one cycle with the
//           captured rdata/err and rid=aid of the accepted request.
// The subordinate is serialize-only: one outstanding transaction; req is
// stalled (gnt=0) during RESP. The manager (xbar) must hold addr/we/be/
// wdata/aid stable while req&&!gnt, per OBI protocol.
//
// Address window: CSRs live in the first 256 B of the 4 KiB page at
// croc_pkg::UserBaseAddr (0x2000_0000). Core access requires both the
// 4 KiB page match (addr[31:12] == UserBaseAddr[31:12]) and
// addr[11:8] == 4'b0 (only addr[7:0] reaches the core). Any other
// address -- offsets >= 0x100 within the page or outside the page --
// gets an error response (err=1, rdata=0) without pulsing the core.
// Within the first 256 B, CSR decode/err (unaligned, >0x14, partial be)
// is the core's job.

module csi_accel_obi import croc_pkg::*; (
  input  logic         clk_i,
  input  logic         rst_ni,

  input  sbr_obi_req_t obi_req_i,
  output sbr_obi_rsp_t obi_rsp_o,

  output logic         irq_o
);

  typedef enum logic [0:0] {ST_IDLE, ST_RESP} state_e;
  state_e state_q;

  logic [SbrObiCfg.DataWidth-1:0] rdata_q;
  logic                           err_q;
  logic [SbrObiCfg.IdWidth-1:0]   rid_q;

  logic        in_window;
  logic        accept;
  logic [31:0] core_rdata;
  logic        core_err;
  logic        core_irq;

  assign in_window = (obi_req_i.a.addr[31:12] == UserBaseAddr[31:12]) &&
                     (obi_req_i.a.addr[11:8] == 4'b0);
  assign accept = obi_req_i.req && (state_q == ST_IDLE);

  csi_accel_core i_core (
    .clk_i        (clk_i),
    .rst_ni       (rst_ni),
    .reg_req_i    (accept && in_window),
    .reg_we_i     (obi_req_i.a.we),
    .reg_addr_i   (obi_req_i.a.addr[7:0]),
    .reg_wdata_i  (obi_req_i.a.wdata),
    .reg_be_i     (obi_req_i.a.be),
    .reg_rdata_o  (core_rdata),
    .reg_err_o    (core_err),
    .irq_o        (core_irq)
  );
  assign irq_o = core_irq;

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      state_q <= ST_IDLE;
      rdata_q <= '0;
      err_q   <= 1'b0;
      rid_q   <= '0;
    end else begin
      case (state_q)
        ST_IDLE: begin
          if (accept) begin
            rdata_q <= in_window ? core_rdata : 32'd0;
            err_q   <= in_window ? core_err : 1'b1;
            rid_q   <= obi_req_i.a.aid;
            state_q <= ST_RESP;
          end
        end
        ST_RESP: begin
          state_q <= ST_IDLE;
        end
        default: begin
          state_q <= ST_IDLE;
        end
      endcase
    end
  end

  always_comb begin
    obi_rsp_o = '0;
    obi_rsp_o.gnt = (state_q == ST_IDLE);
    obi_rsp_o.rvalid = (state_q == ST_RESP);
    obi_rsp_o.r.rdata = rdata_q;
    obi_rsp_o.r.rid = rid_q;
    obi_rsp_o.r.err = err_q;
    obi_rsp_o.r.r_optional = 1'b0;
  end

endmodule
