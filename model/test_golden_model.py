"""M1 pytest suite: float reference vs bit-exact fixed golden model.

Run:  python -m pytest model/test_golden_model.py -v   (from repo root)
Covers: CORDIC accuracy (quadrants + saturation edges), no-wrap adversarial
robustness, float-vs-fixed accuracy drop < 2% on synthetic AND real ESP32
CSI, and bit-exact reproducibility of verif/vectors against the manifest.
"""

import csv
import hashlib
import json
import math
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

import synthetic_csi
from csi_fixed_golden import (
    THRESH_Q16_16, THRESH_WALK_Q16_16, clamp_s32, clamp_u32,
    classify_metric_q16, cordic_mag_phase, run_fixed,
)
from csi_float_ref import classify_metric, run_float_reference
import gen_vectors

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
VECTORS_DIR = REPO_ROOT / "verif" / "vectors"
REAL_CSV = REPO_ROOT / "model" / "data" / "esp32_csi_sample.csv"
WARMUP = 64

# Same boundaries for both models, in their native units (exact conversion).
THRESH_VAR = THRESH_Q16_16 / 65536.0
THRESH_WALK_VAR = THRESH_WALK_Q16_16 / 65536.0


def _accuracy(pred_labels, true_label):
    if not pred_labels:
        return 0.0
    return sum(p == true_label for p in pred_labels) / len(pred_labels)


def _confusion(pred_labels, true_label):
    c = {}
    for p in pred_labels:
        c[p] = c.get(p, 0) + 1
    return f"true={true_label}: {c}"


# ---------------------------------------------------------------- CORDIC ---
def test_cordic_accuracy_quadrants_and_edges():
    vals = [0, 1, -1, 7, -7, 100, -100, 1000, -1000, 8192, -8192,
            20000, -20000, 32767, -32768]
    max_err = 0.0
    sq_err = 0.0
    n = 0
    for i in vals:
        for q in vals:
            mag, phase = cordic_mag_phase(i, q)
            assert 0 <= mag <= 65535
            assert -524288 <= phase <= 524287  # signed 20-bit
            expected = math.hypot(i, q)
            err = abs(mag - expected)
            max_err, sq_err, n = max(max_err, err), sq_err + err * err, n + 1
    rmse = math.sqrt(sq_err / n)
    print(f"CORDIC grid n={n} max_abs_err={max_err:.3f} LSB rmse={rmse:.3f} LSB")
    assert max_err <= 16.0, f"CORDIC max err {max_err} LSB > 16 LSB bound"
    assert rmse <= 4.0, f"CORDIC rmse {rmse} LSB > 4 LSB bound"
    # Saturation/full-scale corners specifically: finite, in-range, accurate.
    for pair in [(32767, 32767), (-32768, -32768), (32767, -32768), (-32768, 32767),
                 (-32768, 0), (0, -32768)]:
        mag, _ = cordic_mag_phase(*pair)
        assert 0 <= mag <= 65535
        assert abs(mag - math.hypot(*pair)) <= 16.0


def test_clamps_never_wrap():
    assert clamp_s32(2**31) == 2147483647
    assert clamp_s32(-2**31 - 1) == -2147483648
    assert clamp_u32(-1) == 0
    assert clamp_u32(2**32) == 4294967295


# ------------------------------------------------------------ adversarial ---
def test_adversarial_no_wraparound():
    samples = synthetic_csi.generate_scenario("adversarial")
    out = run_fixed(samples)
    assert all(0 <= v <= 65535 for v in out["cordic_mag"])
    assert all(0 <= v <= 65535 for v in out["median"])
    # Reachable bound: input magnitude <= 65535 -> |hp|,|lp| <= 131070.
    assert all(abs(v) <= 131070 for v in out["iir"])
    assert all(0 <= v <= 4294967295 for v in out["metric"])
    assert all(isinstance(v, bool) for v in out["wake"])
    # Full-scale alternating stress: saturation logic, never wrap/sign-flip.
    stress = [(32767, 32767), (-32768, -32768), (32767, -32768), (-32768, 32767),
              (0, 0)] * 40
    out2 = run_fixed(stress)
    assert all(0 <= v <= 65535 for v in out2["cordic_mag"])
    assert all(abs(v) <= 131070 for v in out2["iir"])
    assert all(0 <= v <= 4294967295 for v in out2["metric"])


def test_synthetic_deterministic_and_bounded():
    a = synthetic_csi.generate_scenario("breathing")
    b = synthetic_csi.generate_scenario("breathing")
    assert a == b and len(a) == 500
    assert all(-32768 <= i <= 32767 and -32768 <= q <= 32767 for i, q in a)


# ------------------------------------------------- float vs fixed accuracy ---
def test_float_vs_fixed_synthetic_accuracy_drop_lt_2pct():
    scen = synthetic_csi.generate_all()
    results = {}
    for label in ("empty", "breathing", "walking"):
        samples = scen[label]
        f = run_float_reference(samples, THRESH_VAR)
        x = run_fixed(samples)
        f_pred = [classify_metric(m, THRESH_VAR, THRESH_WALK_VAR)
                  for m in f["metric"][WARMUP:]]
        x_pred = [classify_metric_q16(m, THRESH_Q16_16, THRESH_WALK_Q16_16)
                  for m in x["metric"][WARMUP:]]
        fa, xa = _accuracy(f_pred, label), _accuracy(x_pred, label)
        results[label] = (fa, xa)
        print(f"synthetic {label}: float_acc={fa:.4f} fixed_acc={xa:.4f} | "
              f"{_confusion(f_pred, label)} | {_confusion(x_pred, label)}")
    # Overall (equal class sizes): accuracy drop fixed-vs-float < 2.0 pp.
    f_all = sum(v[0] for v in results.values()) / 3
    x_all = sum(v[1] for v in results.values()) / 3
    print(f"synthetic overall: float={f_all:.4f} fixed={x_all:.4f} "
          f"drop={100*(f_all-x_all):.3f} pp")
    assert f_all >= 0.98 and x_all >= 0.98
    assert (f_all - x_all) < 0.02


def _load_real():
    by_label = {}
    with open(REAL_CSV, newline="") as f:
        for row in csv.DictReader(f):
            by_label.setdefault(row["label"], []).append(
                (int(row["I_q15"]), int(row["Q_q15"])))
    return by_label


def test_float_vs_fixed_real_esp32_agreement_and_drop():
    # Real labels map: empty->empty, sit->breathing (still person), walk->walking.
    label_map = {"empty": "empty", "sit": "breathing", "walk": "walking"}
    by_label = _load_real()
    total = agree_wake = agree_class = 0
    f_correct = x_correct = denom = 0
    for raw_label, samples in by_label.items():
        true_label = label_map[raw_label]
        f = run_float_reference(samples, THRESH_VAR)
        x = run_fixed(samples)
        for k in range(32, len(samples)):  # post window-warmup only
            total += 1
            agree_wake += f["wake"][k] == x["wake"][k]
            fp = classify_metric(f["metric"][k], THRESH_VAR, THRESH_WALK_VAR)
            xp = classify_metric_q16(x["metric"][k], THRESH_Q16_16,
                                     THRESH_WALK_Q16_16)
            agree_class += fp == xp
            f_correct += fp == true_label
            x_correct += xp == true_label
            denom += 1
    wake_agree = agree_wake / total
    class_agree = agree_class / total
    f_acc, x_acc = f_correct / denom, x_correct / denom
    print(f"real ESP32 (n={total}): wake_agreement={wake_agree:.4f} "
          f"class_agreement={class_agree:.4f} float_acc={f_acc:.4f} "
          f"fixed_acc={x_acc:.4f} drop={100*(f_acc-x_acc):.3f} pp")
    print("note: absolute real accuracy is limited by single-subcarrier "
          "separability; the M1 gate is float-vs-fixed drop < 2 pp (see report).")
    assert wake_agree >= 0.98
    assert class_agree >= 0.98
    assert (f_acc - x_acc) < 0.02


# ------------------------------------------------------------- stage errors ---
def test_stage_errors_float_vs_fixed_bounded():
    samples = synthetic_csi.generate_scenario("walking")
    f = run_float_reference(samples, THRESH_VAR)
    x = run_fixed(samples)
    med_err = max(abs(a * 32768 - b) for a, b in zip(f["median"], x["median"]))
    iir_err = max(abs(a * 32768 - b) for a, b in zip(f["iir"], x["iir"]))
    print(f"walking stage errs (LSB): median max={med_err:.2f} iir max={iir_err:.2f}")
    assert med_err <= 64.0
    assert iir_err <= 512.0


# ------------------------------------------------------------------ vectors ---
def test_vectors_bit_exact_vs_manifest():
    manifest = json.loads((VECTORS_DIR / "vectors_manifest.json").read_text())
    _streams, _stages, lines = gen_vectors.build_vectors()
    total = 0
    for fname, info in manifest["files"].items():
        blob = (VECTORS_DIR / fname).read_bytes()
        assert hashlib.sha256(blob).hexdigest() == info["sha256"], fname
        disk_lines = blob.decode("ascii").splitlines()
        assert len(disk_lines) == info["sample_count"] == manifest["total_samples"]
        assert disk_lines == lines[fname], f"{fname} not bit-exact vs regeneration"
        assert b"\r" not in blob
        total += len(disk_lines)
    assert manifest["total_samples"] == 2000
    spans = [(s["label"], s["start_index"], s["count"]) for s in manifest["scenarios"]]
    print(f"vectors OK: {len(manifest['files'])} files, spans={spans}")
