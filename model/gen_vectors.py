"""Export deterministic M1 verification vectors to verif/vectors/.

Streams: synthetic scenarios (empty, breathing, walking, adversarial),
500 samples each, concatenated in that order. Each .hex file has one
sample per line, 8 uppercase hex digits (32-bit word), LF endings:
  iq_in.hex               packed {I[31:16], Q[15:0]} two's complement
  expected_cordic_mag.hex unsigned magnitude (zero-extended u16)
  expected_median.hex     unsigned median (zero-extended u16)
  expected_iir.hex        signed IIR output (two's complement u32)
  expected_metric.hex     unsigned Q16.16 METRIC_OUT
  expected_wake.hex       0/1 wake decision at THRESH_Q16_16
vectors_manifest.json records parameters, per-scenario spans, and the
SHA-256 of every file for bit-exact reproducibility checks in M2 cocotb.
"""

import hashlib
import json
import pathlib

import synthetic_csi
from csi_fixed_golden import (
    ATAN_Q15, CORDIC_ITERS, HP_NUM, HP_SHIFT, INV_K_Q16, LP_SHIFT,
    THRESH_Q16_16, THRESH_WALK_Q16_16, W, run_fixed,
)

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
VECTORS_DIR = REPO_ROOT / "verif" / "vectors"
SCENARIO_ORDER = ("empty", "breathing", "walking", "adversarial")
N_PER_SCENARIO = 500
FILE_FORMATS = {
    "iq_in.hex": "u32 packed {I[31:16],Q[15:0]}",
    "expected_cordic_mag.hex": "u32 zero-extended u16 magnitude",
    "expected_median.hex": "u32 zero-extended u16 median",
    "expected_iir.hex": "u32 two's-complement signed IIR",
    "expected_metric.hex": "u32 Q16.16 metric",
    "expected_wake.hex": "u32 0/1 wake",
}


def build_vectors(n_per_scenario=N_PER_SCENARIO):
    """Return (streams, stage_lists, lines) without touching disk."""
    streams = synthetic_csi.generate_all(n=n_per_scenario)
    flat = [s for name in SCENARIO_ORDER for s in streams[name]]
    stages = run_fixed(flat, THRESH_Q16_16)
    lines = {
        "iq_in.hex": [f"{((i & 0xFFFF) << 16) | (q & 0xFFFF):08X}" for i, q in flat],
        "expected_cordic_mag.hex": [f"{v:08X}" for v in stages["cordic_mag"]],
        "expected_median.hex": [f"{v:08X}" for v in stages["median"]],
        "expected_iir.hex": [f"{v & 0xFFFFFFFF:08X}" for v in stages["iir"]],
        "expected_metric.hex": [f"{v:08X}" for v in stages["metric"]],
        "expected_wake.hex": [f"{1 if v else 0:08X}" for v in stages["wake"]],
    }
    return streams, stages, lines


def expected_manifest(streams, lines):
    files = {}
    for fname, flines in lines.items():
        blob = "".join(l + "\n" for l in flines).encode("ascii")
        files[fname] = {"sha256": hashlib.sha256(blob).hexdigest(),
                        "sample_count": len(flines), "format": FILE_FORMATS[fname]}
    scenarios = []
    start = 0
    for name in SCENARIO_ORDER:
        scenarios.append({"label": name, "start_index": start,
                          "count": len(streams[name])})
        start += len(streams[name])
    return {
        "format_version": 1,
        "total_samples": start,
        "parameters": {
            "fs_hz_model": synthetic_csi.FS_HZ,
            "input": "signed Q1.15 (I,Q); iq word {I[31:16],Q[15:0]}",
            "cordic_iterations": CORDIC_ITERS,
            "cordic_atan_q15": ATAN_Q15,
            "cordic_inv_k_q16": INV_K_Q16,
            "cordic_gain_policy": "x*INV_K_Q16>>16, 34-bit product, u16 saturate",
            "median_taps": 5,
            "iir": f"HP alpha {HP_NUM}/2^{HP_SHIFT} + LP alpha 1/2^{LP_SHIFT}, s32 states",
            "window_W": W,
            "metric": "clamp_u32(var_int>>14), var_int=((W*sumsq-sum^2)>>10), Q16.16",
            "thresh_q16_16": THRESH_Q16_16,
            "thresh_walk_q16_16": THRESH_WALK_Q16_16,
            "seeds": synthetic_csi.SEEDS,
        },
        "scenarios": scenarios,
        "files": files,
        "provenance": {
            "synthetic": "model/synthetic_csi.py (LCG seed per scenario, Fs=25 Hz)",
            "real_sample_not_in_vectors": (
                "model/data/esp32_csi_sample.csv from Tarakesh17/wifi-csi-har "
                "(MIT), commit 4080cbf8fcf0677c96d20ff2243b1c8a8fd0d970; "
                "used by pytest float-vs-fixed agreement tests only"),
        },
    }


def main():
    VECTORS_DIR.mkdir(parents=True, exist_ok=True)
    streams, _stages, lines = build_vectors()
    for fname, flines in lines.items():
        (VECTORS_DIR / fname).write_bytes(
            "".join(l + "\n" for l in flines).encode("ascii"))
    manifest = expected_manifest(streams, lines)
    (VECTORS_DIR / "vectors_manifest.json").write_bytes(
        (json.dumps(manifest, indent=2) + "\n").encode("ascii"))
    print(f"wrote {len(lines)} files, {manifest['total_samples']} samples to {VECTORS_DIR}")


if __name__ == "__main__":
    main()
