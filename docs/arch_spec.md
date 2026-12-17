# `croc-csi-soc` Architecture Spec — M0 Frozen

Product plan: `croc_csi_soc_product_execution_plan.md` (repo root, preserved unchanged).
Upstream: `pulp-platform/croc` @ `e9a7744a115869db338876a47eb3924217e08d43` (remote `upstream`).
Status: M0 frozen. No M2 RTL in M0. All symbols below verified in that tree.

## 1. Block diagram

| Block | Upstream source | `csi` role |
|---|---|---|
| CVE2 core (`core_wrap`) | `rtl/core_wrap.sv`, `rv32` config there | Bare-metal firmware, sleeps in WFI until wake IRQ |
| Main OBI xbar (`NumXbarManagers=4`) | `rtl/croc_domain.sv`, `rtl/croc_pkg.sv` | Core instr/data, debug, user-manager ports |
| Peripherals | `rtl/croc_domain.sv` | UART, GPIO, CLINT, OBI timer, SoC ctrl, bootrom |
| SRAM banks ×2, 512×32b each | `croc_pkg::NumSramBanks/SramBankNumWords`, `tc_sram_impl` (IHP in M0) | SKY130 OpenRAM swap is M4 only |
| `user_domain` | `rtl/user_domain.sv`, `rtl/user_pkg.sv` | Hosts `csi_accel_top` (M2); M0 placeholder is `obi_err_sbr` (`RspData=32'hBADCAB1E`) at `i_your_design_goes_here` |

CSI datapath (M2): `IQ_IN` pushes → 16-deep FIFO → CORDIC magnitude/phase → Hampel + IIR bandpass → sliding-window variance → `METRIC_OUT` / `csi_wake_irq(=interrupts_o[0])`. Optional INT8 1D-CNN is M5 only.

## 2. Clock / reset (verified)

| Signal | Meaning |
|---|---|
| `croc_soc.clk_i / rst_ni / ref_clk_i / testmode_i` | Top inputs (`rtl/croc_soc.sv`) |
| `synced_rst_n` | `rstgen` output in `croc_soc`; feeds both domains as `rst_ni` (active-low, synchronized) |
| `user_domain.clk_i, ref_clk_i, rst_ni, testmode_i` | Domain clock (core clock), reference clock ( CLINT RTC), active-low reset |
| Upstream TB clocks | `rtl/test/tb_croc_pkg.sv`: `ClkPeriodSys=50ns` (20 MHz), `ClkPeriodRef=30518ns` (~32 kHz) |
| Product target | 40 MHz / 25.0 ns is the **M3 macro** signoff target for `csi_accel_core` (worst-case SS 100C/1.60V; TT/FF pass at 50 MHz), not the upstream TB clock |

`user_domain` manager port (`user_mgr_obi_req_o/rsp_i`) is tied to `'0` upstream and stays unused by CSI (OBI subordinate only).

## 3. Memory map (verified)

`croc_pkg::UserBaseAddr = get_croc_start_addr(XbarUser) = 32'h2000_0000`.
Xbar rule: `XbarUser 0x2000_0000–0x8000_0000` (`CrocAddrMap`, end exclusive as in SRAM bank rules).
User demux rule (`user_pkg::UserAddrMap`): `UserDesign [0x2000_0000, 0x2000_0000+0x1000_0000)` = `[0x2000_0000,0x3000_0000)`; outside → `UserError`. Recommendation upstream: 4 KiB subordinate boundaries — CSI CSRs occupy the first 4 KiB.

| Absolute | Offset | Register | Acc | Frozen semantics |
|---|---|---|---|---|
| `0x2000_0000` | `+0x00` | `CTRL` | R/W | `[0]enable [1]irq_en [2]soft_rst` (self-clearing; resets FIFO/datapath/status, keeps `THRESH`) |
| `0x2000_0004` | `+0x04` | `STATUS` | R/W1C | `[0]fifo_empty [1]fifo_full [2]wake_irq_pending` (W1C, §5) |
| `0x2000_0008` | `+0x08` | `THRESH` | R/W | Unsigned Q16.16 wake threshold (§6) |
| `0x2000_000C` | `+0x0C` | `IQ_IN` | W | FIFO push (§6); reads return 0 |
| `0x2000_0010` | `+0x10` | `METRIC_OUT` | R | Unsigned Q16.16 saturated metric (§6); sticky latest completed metric — reads do **not** pop the FIFO (M2A-resolved) |
| `0x2000_0014` | `+0x14` | `DEV_ID` | R | `32'hC510_0001` |

Firmware uses aligned 32-bit accesses only (`reg32()` style, `sw/lib/inc/util.h`).

## 4. OBI interface (verified types, `rtl/croc_pkg.sv`)

- Subordinate (into `user_domain`): `sbr_obi_req_t{a{addr[31:0],we,be[3:0],wdata[31:0],aid[IdW-1:0],a_optional},req}`,
  `sbr_obi_rsp_t{r{rdata[31:0],rid,err,r_optional},gnt,rvalid}`.
- `SbrObiCfg`: Addr 32, Data 32, `IdWidth=1+idx_width(NumXbarManagers=4)`, `BeFull=1`, `UseRReady=0`, `CombGnt=0`, `Integrity=0`.
- Manager cfg `MgrObiCfg` differs only in `IdWidth=1` — CSI is subordinate-only, so only `SbrObiCfg` matters in M2.

## 5. OBI handshake + IRQ rules (M2 contract, frozen)

- One outstanding transaction in `csi_accel_obi`: sample request on `req&&gnt`; assert `rvalid` for exactly 1 cycle, 1 clock after acceptance, with `rdata/err` valid that cycle and `rid=aid`. No `rready` (upstream `UseRReady=0`). Writes take effect on the accepted cycle; their `rvalid` pulses the next cycle with `rdata=0`.
- Push to full FIFO: sample dropped, `fifo_full` reads 1; no wrap.
- `wake_irq_pending` (STATUS[2]): HW sets on threshold crossing when `CTRL.enable` (M2A refinement: `irq_en` gates only the output level, so enabling `irq_en` later still asserts a latched pending); SW W1C clears; HW set wins over a simultaneous W1C. `interrupts_o[0]` is the level `wake_irq_pending && CTRL.irq_en`. ISR must W1C STATUS[2] before re-enabling, else immediate re-trap.

## 6. Interrupt decision (verified — no new upstream hook needed)

`user_domain.interrupts_o[NumExternalIrqs-1:0]` already exists (default 4, `user_domain.sv:24`), currently tied `'0` at line 27. `croc_soc.sv:49,83,103` wires it to `croc_domain.interrupts_i`; `croc_domain.sv:67` maps `interrupts[4+:4]=interrupts_i`; `core_wrap.sv:164` routes `interrupts[15:0]` to CVE2 `irq_fast_i`, i.e. RISC-V fast IRQs 16–31 (`core_wrap.sv:20`, `sw/config.h:35-38`).

**Decision: M2 replaces only the `'0` tie-off inside `user_domain.sv`; drive `interrupts_o[0]` = `csi_wake_irq` → RISC-V IRQ 20** (`mie` bit 20), handled via bootrom trap (`mtvec=0x0200_0200`) → SRAM vector `0x1000_0008` → `croc_interrupt_handler(cause)` pattern proven by `sw/test/test_interrupts.c`. `irq_external_i` is tied `1'b0` upstream and is not used.

## 7. Fixed-point data contract (frozen)

| Item | Contract |
|---|---|
| `IQ_IN[31:16]` | `I`, signed Q1.15 (`[-32768,32767]` → `[-1,1)`) |
| `IQ_IN[15:0]` | `Q`, signed Q1.15 |
| Magnitude (CORDIC) | Unsigned, ≥Q2.15 internal; converted to unsigned Q16.16 metric, saturating at `32'hFFFF_FFFF` (never the signed `32'h7FFF_FFFF` misreading) |
| `METRIC_OUT`, `THRESH` | Unsigned Q16.16 (`[31:16]` integer, `[15:0]` fraction) |
| Overflow policy | **Saturate, never wrap**, at every stage boundary: stage outputs clamp to Q1.15 signed range; metric/threshold path clamps to `32'hFFFF_FFFF`. Internal accumulators ≥32-bit. |
| Ordering | One `{I,Q}` word per `IQ_IN` write, in-order FIFO; filter windows advance only on consumed samples when `CTRL.enable=1` |

## 8. M3 synthesis boundary (frozen)

| File (M2 creates, M0 does not) | May use | Role |
|---|---|---|
| `csi_accel_obi.sv` | `croc_pkg::sbr_obi_*`, `SbrObiCfg`, SV structs | OBI subordinate + CSRs (§3–5), instantiates flat core |
| `csi_accel_core.sv` | Flat SV-2012 ports only; **no structs/interfaces/packages/imports** | LibreLane SKY130 macro top: `clk_i, rst_ni, testmode_i, req_i, gnt_o, rvalid_o, addr_i[31:0], we_i, be_i[3:0], wdata_i[31:0], rdata_o[31:0], err_o, aid_i[2:0], rid_o[2:0], wake_irq_o` (aid/rid width follows `SbrObiCfg.IdWidth`), 40 MHz / 25.0 ns SDC (SS signoff; TT/FF >50 MHz) |

## 9. Upstream toolchain (verified, for the Kaggle notebook)

| Item | Exact upstream value | Source |
|---|---|---|
| Compiler prefix | `RISCV_PREFIX ?= riscv64-unknown-elf-` → `riscv64-unknown-elf-gcc/-g++/-objdump/-objcopy/-as/-ar/-ld/-strip` | `sw/Makefile:13-21` |
| `-march / -mabi` | `rv32i_zicsr` / `ilp32` (defaults; both overridable `?=`) | `sw/Makefile:10-12` |
| Default flags | `-mcmodel=medany -static -std=gnu99 -Os -nostdlib -fno-builtin -ffreestanding` | `sw/Makefile:24-27` |
| SW build | `make -C sw` (target `all→compile`; `bin/*.elf/.dump/.hex`) | `sw/Makefile:64,103`, `.github/scripts/run_sim_flow.sh:114` |
| Bender filelist | `bender script flist-plus -t rtl -t verilator -t synthesis -D VERILATOR=1 -D COMMON_CELLS_ASSERTS_OFF=1 > croc_rtl.f` | `verilator/run_verilator.sh:148-163` |
| Verilator build | `./run_verilator.sh --build` (`verilator … --binary --timing --trace --trace-structs --top tb_croc_soc -f croc_rtl.f`, log `croc_rtl_build.log`) | `verilator/run_verilator.sh:80-110` |
| Verilator run | `./run_verilator.sh --run ../sw/bin/helloworld.hex` (runs `obj_dir_rtl/Vtb_croc_soc +binary=…`, log `croc_rtl.log`) | `verilator/run_verilator.sh:184-191` |
| PASS string | `[UART] Hello World from Croc!` (`helloworld.c:14` via VIP UART print) | CI assert `run_sim_flow.sh:132` |

Gotchas: `croc_rtl.f` is generated, not committed; vendored deps live under `rtl/<IP>` with `Bender.local` path overrides (keep Bender ≥0.28.2 per `README.md:317`); `run_verilator.sh` sources `env.sh` → `scripts/setup_technology.sh` creates `technology → ihp13/pdk` (committed mirror, submodules not needed for RTL sim). Git submodules (`artistic`, `ihp13/sg13*`) are uninitialized and irrelevant to M0 sim. Default `-march=rv32i_zicsr` has no M/C despite CVE2 — do not change upstream defaults in M0.

## 10. M0–M5 exit gates

| Gate | Exit criteria (from plan §1/§4, unchanged) |
|---|---|
| M0 | This spec frozen; upstream Hello World passes in Verilator on Kaggle (`notebooks/01_sim_croc.ipynb`, PASS string above) |
| M1 | Q1.15 model <2% accuracy drop vs float; golden vectors in `verif/vectors/` |
| M2 | `verilator --lint-only -Wall` 0 err/latches; cocotb ±1 LSB vs golden; C regression PASS; Yosys 0 latches/blackboxes |
| M3 | LibreLane macro: ss/tt/ff STA @40 MHz (25.0 ns) WNS>=0/TNS=0; 0 DRC/antenna/LVS; `.lef/.lib` exported (TT/FF also clean at 50 MHz) |
| M4 | Full-chip STA + 0 DRC/LVS; PPA finalized |
| M5 | Optional INT8 CNN; datasheet + tagged `v1.0` release |

## 11. M1 addendum — frozen datapath parameters (binding for M2)

Normative bit-level spec: header of `model/csi_fixed_golden.py`; measured
evidence: `docs/m1_golden_model_report.md`. This addendum clarifies §7:
`METRIC_OUT` is the **sliding-window variance of the IIR output**
(W=32), converted to unsigned Q16.16 — not a filtered magnitude.

| Item | Frozen M1 value |
|---|---|
| CORDIC | 12 iterations, quadrant pre-rotation (`I<0`), 18-bit x/y, `mag=clamp((x·39797)>>16,0,65535)` u16; phase (20b Q4.15) debug-only, may be dropped in M2 |
| Median | 5-tap, replicate-prefill with first sample, u16 in/out |
| IIR | `hp=(x−x_prev)+((hp·31)>>5)`, `lp+= (hp−lp)>>2`, s32 states (reachable ≤131070) |
| Metric | `var_int=((32·sumsq−sum²)>>10)`; `METRIC_OUT=clamp_u32(var_int>>14)` Q16.16; 0 until window full; RTL sum s32 / sumsq u64 |
| Default `THRESH` | `3` (Q16.16 = 4.578e-5 var); firmware walk level `197` (not a CSR) |
| Model rate | Fs=25 Hz per-sample assumption (real median packet interval 0.041 s) |

M1 gate evidence: CORDIC max err 6 LSB (225-pt grid); float-vs-fixed drop
0.000 pp synthetic (100% both) and 0.165 pp on real ESP32 CSI (99.67%
classifier agreement; absolute real accuracy near chance for both models —
single-subcarrier limitation, see M1 report §4). Vectors: `verif/vectors/`.

## 12. M2B pipeline addendum (measured)

RTL modules in `rtl/user_domain/csi_accel/` (flat ports; `csi_accel_core`
is the M3 macro top): `csi_cordic_mag` (12 pipelined iterations, scalar
stage registers, `z` path dropped as unused — magnitude-path only),
`csi_median5` (9-comparator sorting network, dead outputs pruned),
`csi_iir_filter` (64-bit intermediates → s32 clamped states),
`csi_variance32` (circular buffer, s64/u64 accumulators sized for the
reachable |lp| ≤ 131070 bound), composed by `csi_datapath`.
**Latency (measured, elapsed cycles):** CORDIC 14 + median 1 + IIR 1 +
variance 3 = **19 elapsed cycles** from the `in_valid_i` cycle to
`out_valid_o`.
Bit-exactness: all 2,000 golden vectors pass at 0 LSB on every stage
(cordic_mag / median / iir / metric / wake) in RTL simulation; the core
FSM is latency-agnostic (pop → wait `out_valid`), so pipeline depth does
not affect CSR/FIFO semantics (sticky `METRIC_OUT`, §3/§5 refinements).
