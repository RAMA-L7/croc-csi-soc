# csi_accel_core -- SKY130 macro PNR/repair timing constraints (M3, 18.0 ns over-constraint)
# Used as PNR_SDC_FILE for Yosys/repair/CTS/GRT optimization only.
# Signoff remains csi_accel_core.sdc at 25.0 ns (40 MHz SS corner).
# Port names match rtl/user_domain/csi_accel/csi_accel_core.sv 1:1.

# Primary clock: 18.0 ns (over-constrained for SS/PNR repair margin)
create_clock -name clk_i -period 18.0 [get_ports clk_i]
set_clock_uncertainty 0.25 [get_clocks clk_i]

# Async reset: synchronized upstream (rstgen); false-path macro boundary.
set_false_path -from [get_ports rst_ni]

# Register-bus inputs: 3.0 ns over-constrained input delay budget.
set_input_delay -max 3.0 -clock clk_i [get_ports {reg_req_i reg_we_i reg_addr_i reg_wdata_i reg_be_i}]
set_input_delay -min 3.0 -clock clk_i [get_ports {reg_req_i reg_we_i reg_addr_i reg_wdata_i reg_be_i}]
set_driving_cell -lib_cell sky130_fd_sc_hd__buf_4 [get_ports {reg_req_i reg_we_i reg_addr_i reg_wdata_i reg_be_i}]

# Outputs: 3.0 ns over-constrained output delay budget, 0.05 pF load.
set_output_delay -max 3.0 -clock clk_i [get_ports {reg_rdata_o reg_err_o irq_o}]
set_output_delay -min 3.0 -clock clk_i [get_ports {reg_rdata_o reg_err_o irq_o}]
set_load 0.05 [get_ports {reg_rdata_o reg_err_o irq_o}]
