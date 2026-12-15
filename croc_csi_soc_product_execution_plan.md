# Product & VLSI Execution Plan: `croc-csi-soc`
**Always-On Wi-Fi CSI Sensing RISC-V SoC (PULP Croc + SKY130)**

---

## 1. Executive Summary & Product Vision

| Attribute | Specification |
| :--- | :--- |
| **Product Codename** | `croc-csi-soc` (Rev 1.0) |
| **Target Application** | Ultra-low-power, always-on indoor motion, occupancy, and respiration sensing (aligned with IEEE 802.11bf Wi-Fi Sensing) |
| **Core Architecture** | Open-source **PULP Croc** (RV32 `CVE2` core + `OBI` interconnect) + custom **CSI Sensing Accelerator (`csi_accel_top`)** |
| **Target Technology Node** | **SkyWater 130nm (`sky130_fd_sc_hd`)** — Hierarchical Macro-First Flow |
| **Compute & Budget** | **₹0 / $0** (100% open-source EDA on Kaggle CPU/GPU + Google Colab + GitHub) |
| **Final Release Deliverable** | Signoff-clean SKY130 GDSII, bit-exact verified RTL, bare-metal RISC-V firmware, and reproducible CI/cloud notebooks |

### Product Value Proposition
Instead of keeping a host CPU awake to process high-rate Wi-Fi Channel State Information (CSI) packets, `croc-csi-soc` offloads raw complex subcarrier `(I, Q)` processing into a dedicated fixed-point hardware accelerator. The RISC-V core remains clock-gated/asleep until the accelerator detects a programmable motion or breathing signature and asserts a hardware wake-up interrupt (`csi_wake_irq`).

---

## 2. End-to-End Semiconductor Company Flow (Concept-to-GDSII)

In a tier-1 semiconductor company, chip development is governed by strict **Stage Gates (Milestones M0–M5)**. You do not move to the next stage until every **Exit Criterion** of the current stage is signed off.

```text
[M0: PRD & Arch Spec]
         │
         ▼
[M1: Golden Model & Dataset] ──► Python Fixed-Point (Q1.15) + Public CSI Vectors
         │
         ▼
[M2: RTL Freeze & Pre-Si Verif] ──► Verilator + cocotb + Bare-Metal RISC-V Sim
         │
         ▼
[M3: Macro Hardening (SKY130)] ──► LibreLane (Yosys/OpenROAD/OpenSTA/Magic/Netgen)
         │
         ▼
[M4: Top-Level SoC Integration] ──► Hierarchical PnR + Chip STA + DRC/LVS Signoff
         │
         ▼
[M5: Tapeout-Ready Release] ──► GDSII + Datasheet + Reproducible GitHub Release
```

---

## 3. System Architecture & Hardware/Software Partitioning

### 3.1 Block-Level Architecture
1. **Host Subsystem (PULP Croc Base):**
   * **CPU:** `CVE2` (RV32IMC)
   * **Interconnect:** OBI (Open Bus Interface)
   * **Memory:** On-chip SRAM (behavioral in M2; SKY130 OpenRAM macros in M4)
   * **Peripherals:** UART (console/logging), Timer, Interrupt Controller
2. **Custom IP (`csi_accel_top` in `user_domain`):**
   * **OBI Subordinate Wrapper (`csi_accel_obi.sv`):** Memory-mapped CSRs, 1-cycle `rvalid` handshake, W1C interrupt status.
   * **Input Buffer:** 16-deep synchronous FIFO for packed `{I[15:0], Q[15:0]}` subcarrier words.
   * **DSP Datapath (`csi_datapath.sv`):**
     * *Stage 1:* Pipelined **CORDIC** engine converting `(I, Q)` $\rightarrow$ Magnitude & Phase.
     * *Stage 2:* Streaming **Hampel / Median** outlier filter + **IIR Bandpass Filter** ($0.1\text{--}0.5\text{ Hz}$ for breathing; $1\text{--}5\text{ Hz}$ for walking).
     * *Stage 3:* Sliding-window **Variance / Energy Detector** with programmable wake threshold.
     * *Optional Phase 2 Upgrade:* Quantized **INT8 1D-CNN** MAC array gated by the variance wake-up signal.

### 3.2 Hardware / Software Partitioning
* **Hardware (RTL):** High-rate, deterministic, fixed-point sample processing and always-on threshold detection.
* **Firmware (Bare-Metal C):** CSR configuration (subcarrier mask, filter coefficients, thresholds), wake-up ISR handling, high-level state reporting (*Empty / Breathing / Walking*), and UART telemetry.

### 3.3 Register Map (CSR Specification)
*Offsets relative to `user_domain` base address in `rtl/croc_pkg.sv`:*

| Offset | Register | Access | Description |
| :--- | :--- | :--- | :--- |
| `+0x00` | `CTRL` | R/W | `[0]` `enable`, `[1]` `irq_en`, `[2]` `soft_rst` (self-clearing) |
| `+0x04` | `STATUS` | R/W1C | `[0]` `fifo_empty`, `[1]` `fifo_full`, `[2]` `wake_irq_pending` (W1C) |
| `+0x08` | `THRESH` | R/W | 32-bit unsigned wake-up threshold |
| `+0x0C` | `IQ_IN` | W | Packed `{I[15:0], Q[15:0]}` pushed to input FIFO |
| `+0x10` | `METRIC_OUT` | R | Current filtered magnitude/variance metric |
| `+0x14` | `DEV_ID` | R | Read-only IP identifier (`0xC510_0001`) |

---

## 4. Detailed Milestone & Stage-Gate Execution Plan

### Milestone M0: Specification & Environment Bring-Up (Week 1)
* **Owner Role:** SoC Architect / CAD Engineer
* **Platform:** GitHub + Kaggle CPU
* **Key Tasks:**
  * Initialize `croc-csi-soc` repository from upstream `pulp-platform/croc`.
  * Lock down CSR memory map, clock target ($50\text{ MHz}$ / $20\text{ ns}$ period), and reset strategy (active-low synchronous/asynchronous per Croc convention).
  * Create reproducible Kaggle CPU setup script (`01_sim_croc.ipynb`) installing Verilator, `cocotb`, `pytest`, and `riscv-gcc`.
* **Exit Criteria (Gate M0):**
  * [ ] Architecture spec frozen in `docs/arch_spec.md`.
  * [ ] Upstream PULP Croc "Hello World" compiles and passes in Verilator on Kaggle.

### Milestone M1: Algorithm & Bit-Exact Golden Model (Week 2)
* **Owner Role:** DSP / Systems Engineer
* **Platform:** Kaggle CPU (30 GB RAM)
* **Key Tasks:**
  * Download public Wi-Fi CSI dataset (**UT-HAR** or **Widar 3.0**) into Kaggle `/kaggle/input`.
  * Build floating-point reference pipeline in Python (`NumPy`/`SciPy`) for *Empty*, *Breathing*, and *Walking* traces.
  * Quantize pipeline to fixed-point (`Q1.15` / `INT16`) using `fxpmath` and measure SNR / classification accuracy degradation.
  * Export deterministic stimulus/expected-output hex files (`verif/vectors/*.hex`).
* **Exit Criteria (Gate M1):**
  * [ ] Fixed-point model achieves $< 2\%$ accuracy drop vs. floating-point reference.
  * [ ] Golden test vectors committed and versioned.

### Milestone M2: RTL Design & Pre-Silicon Verification (Weeks 3–5)
* **Owner Role:** RTL Design & DV Engineer
* **Platform:** Kaggle CPU
* **Key Tasks:**
  * **Phase 2A (Shell-First):** Implement `csi_accel_obi.sv` + `csi_datapath_stub.sv` (`|I| + |Q|`), integrate into `rtl/user_domain.sv`, and pass bare-metal C smoke test (`sw/csi_smoke/main.c`).
  * **Phase 2B (DSP Core):** Replace stub with pipelined CORDIC, Hampel/IIR bandpass filter, and sliding-window variance engine.
  * Build `cocotb` + `pytest` unit testbench driving real CSI golden vectors into `csi_accel_top`.
  * Run full-SoC Verilator regression with RISC-V firmware handling `csi_wake_irq`.
* **Exit Criteria (Gate M2 — RTL Freeze):**
  * [ ] `verilator --lint-only -Wall` reports **0 errors, 0 latches**.
  * [ ] `cocotb` unit tests match Python golden model within $\pm 1\text{ LSB}$ across all datasets.
  * [ ] Full PULP Croc bare-metal C regression prints `PASS`.
  * [ ] Yosys synthesis check confirms 0 inferred latches and 0 unresolved blackboxes.

### Milestone M3: Standalone Macro Hardening — SKY130 (Weeks 6–7)
* **Owner Role:** Physical Design (PD) / STA Engineer
* **Platform:** Google Colab Free (Official LibreLane Nix Notebook)
* **Key Tasks:**
  * Configure `flow/sky130_csi_macro/config.json` and `csi_accel_top.sdc` ($50\text{ MHz}$ clock, input/output delays, clock uncertainty).
  * Run full **LibreLane** flow (Yosys synthesis $\rightarrow$ OpenROAD floorplan, placement, CTS, routing $\rightarrow$ OpenSTA $\rightarrow$ Magic DRC $\rightarrow$ Netgen LVS).
  * Optimize utilization, clock skew, and power (add clock-gating cells where applicable).
  * Archive `.gds`, `.lef`, `.lib`, and signoff reports to Google Drive.
* **Exit Criteria (Gate M3 — Macro Signoff):**
  * [ ] Multi-corner STA (ss/tt/ff) meets $50\text{ MHz}$ with positive setup/hold slack ($WNS \ge 0$, $TNS = 0$).
  * [ ] **0 Magic DRC** violations, **0 Antenna** violations, **0 Netgen LVS** mismatches.
  * [ ] Macro `.lef` and `.lib` views exported for top-level integration.

### Milestone M4: Hierarchical Full-SoC Integration & Signoff (Weeks 8–9)
* **Owner Role:** Top-Level Physical Design & SoC Integration Engineer
* **Platform:** Kaggle CPU (30 GB RAM via `micromamba` / `conda-eda`)
* **Key Tasks:**
  * Swap Croc's IHP SRAM wrapper (`tc_sram_impl.sv`) with SKY130 OpenRAM / behavioral-mapped macro wrappers.
  * Place hardened `csi_accel_top` macro and SRAM macros in the top-level Croc floorplan with proper halos and PDN (Power Delivery Network) straps.
  * Run top-level PnR, chip-level STA, IR-drop/power estimation, and final DRC/LVS.
  * Render final chip layout PNG/SVG using `gdstk` / headless KLayout.
* **Exit Criteria (Gate M4 — Tapeout Signoff):**
  * [ ] Full-chip timing closure ($WNS \ge 0$ setup/hold).
  * [ ] Full-chip **0 DRC** and **0 LVS**.
  * [ ] Power, Performance, and Area (PPA) report finalized.

### Milestone M5: Optional TinyML Upgrade & Product Release (Week 10)
* **Owner Role:** Product / Applications Engineer
* **Platform:** Kaggle GPU (2× T4) + GitHub
* **Key Tasks:**
  * *(Optional)* Train a compact INT8 1D-CNN on Kaggle GPU to classify fine-grained activities and attach behind the same OBI interface.
  * Publish clean GitHub release with PPA summary table, layout images, waveform screenshots (Surfer), and 1-click reproducible notebooks.
* **Exit Criteria (Gate M5 — Release):**
  * [ ] Complete engineering datasheet (`docs/datasheet.md`) and tagged `v1.0` GitHub release.

---

## 5. Zero-Cost Cloud Tooling & Infrastructure Matrix

| Engineering Stage | Open-Source Tooling | Cloud Platform | Storage / Artifact Strategy |
| :--- | :--- | :--- | :--- |
| **Version Control** | Git, GitHub | GitHub (Free) | Single source of truth for RTL, C code, SDC, configs |
| **DSP & Datasets** | Python, NumPy, SciPy, `fxpmath` | Kaggle CPU (30 GB RAM) | Mount public CSI datasets via `/kaggle/input` |
| **RTL Sim & DV** | Verilator, `cocotb`, `pytest`, `riscv-gcc` | Kaggle CPU (headless *Save & Run All*) | View `.vcd`/`.fst` in browser via **Surfer** |
| **Macro RTL-to-GDS** | LibreLane (Yosys, OpenROAD, OpenSTA, Magic, Netgen) | Google Colab Free (Nix) | Cache `sky130A` tarball & save `runs/*.tar.gz` to Drive |
| **Top-Level PnR** | OpenROAD, Yosys, OpenSTA, Magic, Netgen | Kaggle CPU (30 GB RAM) | Save final `.gds` & signoff logs in `/kaggle/working` |
| **ML Training (Opt.)** | PyTorch, ONNX | Kaggle GPU (2× T4, 30 h/wk) | Export INT8 weights to Verilog ROM/header |

---

## 6. Repository Structure (Industry Standard)

```text
croc-csi-soc/
├── docs/
│   ├── arch_spec.md              # Microarchitecture, CSR map, timing budgets
│   └── datasheet.md              # Final PPA, pinout, and signoff summary
├── model/
│   ├── csi_golden_model.py       # Floating-point & Q1.15 fixed-point DSP
│   └── export_vectors.py         # Generates hex stimulus for cocotb/Verilator
├── rtl/
│   ├── croc/                     # Upstream PULP Croc core & interconnect
│   └── user_domain/
│       └── csi_accel/
│           ├── csi_accel_top.sv  # Top-level accelerator wrapper
│           ├── csi_accel_obi.sv  # OBI subordinate & CSR block
│           ├── csi_cordic.sv     # Pipelined magnitude/phase unit
│           ├── csi_filter.sv     # Hampel + IIR bandpass filter
│           └── csi_variance.sv   # Sliding-window wake-up detector
├── sw/
│   └── csi_smoke/                # Bare-metal RISC-V C driver & ISR test
├── verif/
│   ├── test_csi_accel.py         # cocotb + pytest standalone unit tests
│   └── vectors/                  # Real CSI golden test vectors
├── flow/
│   ├── sky130_csi_macro/         # LibreLane config.json & SDC for macro
│   └── sky130_soc_top/           # Top-level hierarchical PnR configs
└── notebooks/
    ├── 01_sim_croc.ipynb         # Kaggle CPU: Verilator + cocotb + C sim
    ├── 02_macro_sky130.ipynb     # Colab: LibreLane SKY130 macro GDSII
    └── 03_soc_top_pnr.ipynb      # Kaggle CPU: Full-chip PnR & signoff
```

---

## 7. Risk Register & Mitigation Plan

| Risk | Severity | Mitigation Strategy |
| :--- | :--- | :--- |
| **Upstream Croc targets IHP 130nm, not SKY130** | High | Harden `csi_accel_top` as a standalone SKY130 macro first (M3); isolate SRAM/padring porting to M4. |
| **Colab 12 GB RAM OOM during full-chip PnR** | High | Use Colab strictly for the `csi_accel_top` macro; move full-chip PnR to Kaggle's 30 GB RAM CPU runtime. |
| **Ephemeral cloud disk wipes EDA tools & runs** | Medium | Keep all code in GitHub; cache a compressed `sky130A` tarball; auto-archive every run to Drive / `/kaggle/working`. |
| **Fixed-point overflow / phase-wrap bugs** | Medium | Validate bit-exactness in Python (`fxpmath`) against real CSI traces *before* writing RTL (Gate M1). |
| **Scope creep (jumping straight to 1D-CNN)** | Medium | Enforce strict M2/M3 signoff with the lean CORDIC + Filter + Variance core first; treat TinyML as an M5 drop-in upgrade. |