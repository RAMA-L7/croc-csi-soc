# csi_accel_core -- SKY130 macro timing constraints (M3, 40 MHz / 25.0 ns)
# Boundary: this macro is instantiated inside croc user_domain; clk_i is the
# SoC core clock and rst_ni is the rstgen-synchronized reset (croc_soc).
# Every port name below matches rtl/user_domain/csi_accel/csi_accel_core.sv.

# Primary clock: 25.0 ns (40 MHz) on clk_i
create_clock -name clk_i -period 25.0 [get_ports clk_i]
set_clock_uncertainty 0.25 [get_clocks clk_i]
set_propagated_clock [get_clocks clk_i]

# Async reset: rst_ni is synchronized by rstgen upstream in the SoC, so
# setup/removal to this macro are covered by that synchronizer -- false-path
# the macro boundary instead of constraining recovery/removal here.
set_false_path -from [get_ports rst_ni]

# Register-bus inputs (all non-clock inputs except rst_ni above):
# 4.0 ns input delay budget from the upstream OBI wrapper registers,
# driven by a medium-strength sky130_fd_sc_hd buffer.
set_input_delay -max 4.0 -clock clk_i [get_ports {reg_req_i reg_we_i reg_addr_i reg_wdata_i reg_be_i}]
set_input_delay -min 4.0 -clock clk_i [get_ports {reg_req_i reg_we_i reg_addr_i reg_wdata_i reg_be_i}]
set_driving_cell -lib_cell sky130_fd_sc_hd__buf_4 [get_ports {reg_req_i reg_we_i reg_addr_i reg_wdata_i reg_be_i}]

# Outputs: 4.0 ns output delay budget into the OBI wrapper / IRQ routing,
# 0.05 pF boundary load per output pin.
set_output_delay -max 4.0 -clock clk_i [get_ports {reg_rdata_o reg_err_o irq_o}]
set_output_delay -min 4.0 -clock clk_i [get_ports {reg_rdata_o reg_err_o irq_o}]
set_load 0.05 [get_ports {reg_rdata_o reg_err_o irq_o}]
