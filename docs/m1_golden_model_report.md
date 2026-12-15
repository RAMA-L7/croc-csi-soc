# M1 Golden Model Report — float reference vs bit-exact fixed-point

Status: **M1 exit gate met.** Float-vs-fixed accuracy drop < 2% on real and
synthetic sets (measured below); deterministic vectors in `verif/vectors/`.
No M2 RTL written in M1. Model rate assumption: Fs = 25 Hz per-sample
(real ESP32 median packet interval measured 0.041 s ≈ 24.4 Hz).

## 1. Frozen hardware parameters (binding for M2 RTL)

Header of `model/csi_fixed_golden.py` is the normative bit-level spec.

| Stage | Frozen parameter |
|---|---|
| Input | `(I,Q)` signed Q1.15; `IQ_IN={I[31:16],Q[15:0]}` (`arch_spec.md` §7) |
| CORDIC | 12 iterations (i=0..11), quadrant pre-rotation if `I<0`; x/y signed 18-bit LSB units; arithmetic (floor) shifts; angle z signed 20-bit Q4.15, `ATAN_Q15=[25736,15193,8027,4075,2045,1024,512,256,128,64,32,16]`; z is debug-only (not consumed downstream) |
| Gain policy | `mag = clamp((x*39797)>>16, 0, 65535)` — `INV_K_Q16=39797` (Q0.16 of 1/K₁₂=0.607253), 34-bit product; magnitude output unsigned 16-bit Q1.15-scale, **saturate-never-wrap** (reachable max 46,341) |
| Median | 5-tap streaming median, window replicate-prefilled with first sample; comparator-network sorting median in RTL (identical output) |
| IIR bandpass | DC-blocker + LPF cascade, signed 32-bit states: `hp=(x−x_prev)+((hp_prev·31)>>5)`, `lp=lp_prev+((hp−lp_prev)>>2)`; reachable \|hp\|,\|lp\| ≤ 131,070, int32 clamp defensive |
| Variance/wake | W=32 (power of 2), full-window only; `var_int=((32·sumsq−sum²)>>10)` (RTL: sum s32, sumsq u64); `METRIC_OUT=clamp_u32(var_int>>14)` Q16.16 of real-units variance (`var_real=var_int/2³⁰`); `wake = METRIC_OUT > THRESH` |
| Thresholds | `THRESH_Q16_16 = 3` (4.578e-5 var_real — CSR default); `THRESH_WALK_Q16_16 = 197` (3.006e-3 — firmware classifier level 2, not a CSR). Derivation: synthetic empty max 2.1e-5 < wake < breathing p10 1.0e-4; breathing max 9.3e-4 < walk < walking p10 6.6e-3 |

Threshold note for M2 firmware: `THRESH=3` is small because `METRIC_OUT`
carries variance in Q16.16 (breathing median metric ≈ 24). Firmware must
program the register in these units, not in magnitude units.

## 2. Dataset provenance

Real: `model/data/esp32_csi_sample.csv` — 1,311 raw ESP32-S3 `CSI_DATA`
packets (empty 448 / sit 413 / walk 450) from `Tarakesh17/wifi-csi-har`
(MIT, commit `4080cbf…`), subcarrier 1 (strongest mean magnitude),
×512 → Q1.15. Full provenance and assumptions: `model/data/README.md`.
Synthetic: `model/synthetic_csi.py`, 4 scenarios × 500 samples, fixed
LCG seeds (`0xC510_0001..4`), Fs=25 Hz.

## 3. Measured quantization error (pytest, this report's evidence)

| Metric | Result |
|---|---|
| CORDIC grid (225 pts, all quadrants/edges) | max abs err **6.000 LSB**, RMSE **1.957 LSB** (bound asserted ≤16 / ≤4) |
| Walking stage errors vs float | median max **2.72 LSB**, IIR max **19.84 LSB** |
| Adversarial (spikes, 0x0000/0x7FFF/0x8000, quadrants, DC offset) | all stages in-range, **zero wraparound** (bounds asserted) |

## 4. Float vs fixed accuracy (drop gate < 2.0 pp)

| Set | Float acc | Fixed acc | Drop | Agreement |
|---|---|---|---|---|
| Synthetic (empty/breathing/walking, 436 post-warmup samples/class) | 1.0000 | 1.0000 | **0.000 pp** | — |
| Real ESP32 (1,215 post-warmup packets; sit→breathing mapping) | 0.3185 | 0.3169 | **0.165 pp** | wake 99.84%, class 99.67% |

Real-data limitation (honest): single-subcarrier-1 magnitude variance does
not separate the recorded classes (walk/empty variance ratio ≈ 1.0), so
absolute real accuracy is near chance for **both** pipelines alike. The
M1 gate — degradation of the fixed model *relative to float on identical
input* — is met (0.165 pp). Multi-subcarrier aggregation or per-deployment
`THRESH` calibration would be needed for absolute real-world accuracy and
is out of M1 scope; the hardware interface consumes one subcarrier.

## 5. Vectors (`verif/vectors/`, 2,000 samples)

`iq_in`, `expected_cordic_mag`, `expected_median`, `expected_iir`
(two's complement), `expected_metric`, `expected_wake` — 8-hex-digit
lines + `vectors_manifest.json` (parameters, scenario spans
empty@0/breathing@500/walking@1000/adversarial@1500, per-file SHA-256).
`test_vectors_bit_exact_vs_manifest` regenerates and byte-compares all files.

## 6. Verification

`python -m pytest model/test_golden_model.py -v` → **8 passed**
(Python 3.12.8, numpy 2.5.5 / scipy 1.18.1 / pytest 9.2.0 venv;
golden model itself uses only stdlib integer ops).

## 7. Trade-offs noted for M2 RTL

- CORDIC phase is computed but unused downstream — M2 may drop the z path
  to save area, or keep it behind a generate flag for debug. Dropping it
  does not affect any exported vector (all exported stages are magnitude-path).
- `var_int>>14` truncates small variances (synthetic-empty metric is
  mostly 0), which is safe at the frozen threshold (3) but means firmware
  should not expect fine resolution at very low motion levels.
- Median replicate-prefill and IIR `x_prev` init-on-first-sample must be
  implemented exactly as frozen, or first-5-sample vectors will diverge.
- Per-sample (packet-index) filtering assumes quasi-uniform packet rate;
  if firmware later feeds decimated/irregular-rate samples, filter
  time-constants (in samples) shift accordingly.
