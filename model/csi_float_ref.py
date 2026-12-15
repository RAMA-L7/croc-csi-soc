"""Floating-point (float64) CSI reference pipeline (M1).

Mirrors the fixed-point hardware structure stage-for-stage:
  magnitude sqrt(I^2+Q^2) -> 5-tap median -> DC-blocker HPF + LPF (bandpass)
  -> sliding-window variance (W=32) -> wake decision (metric > threshold).
Input: list of (I, Q) signed Q1.15 integers (same contract as hardware).
No thresholds are baked in: callers pass thresh (real-units variance).
"""

import math

W = 32
HP_ALPHA = 31.0 / 32.0   # DC blocker pole, per sample
LP_ALPHA = 0.25          # LPF step toward HP output, per sample
SCALE = 32768.0          # Q1.15 integer -> float full scale


def _median5(window):
    return sorted(window)[2]


def run_float_reference(samples, thresh_var):
    """samples: iterable[(I_q15, Q_q15)] -> dict of per-stage float lists."""
    magnitude, phase, median, iir, metric, wake = [], [], [], [], [], []
    win = []
    hp = 0.0
    lp = 0.0
    x_prev = None
    hist = []  # iir history for window variance
    sq_sum = 0.0
    lin_sum = 0.0
    for (i_int, q_int) in samples:
        ii, qq = i_int / SCALE, q_int / SCALE
        mag = math.hypot(ii, qq)
        magnitude.append(mag)
        phase.append(math.atan2(qq, ii))
        if x_prev is None:
            win = [mag] * 5
            x_prev = mag
        win = win[1:] + [mag]
        med = _median5(win)
        median.append(med)
        hp = (med - x_prev) + HP_ALPHA * hp
        x_prev = med
        lp = lp + LP_ALPHA * (hp - lp)
        iir.append(lp)
        # Sliding window variance over last W iir samples (0 until full).
        hist.append(lp)
        lin_sum += lp
        sq_sum += lp * lp
        if len(hist) > W:
            old = hist.pop(0)
            lin_sum -= old
            sq_sum -= old * old
        if len(hist) == W:
            var = sq_sum / W - (lin_sum / W) ** 2
            var = max(var, 0.0)
        else:
            var = 0.0
        metric.append(var)
        wake.append(var > thresh_var)
    return {"magnitude": magnitude, "phase": phase, "median": median,
            "iir": iir, "metric": metric, "wake": wake}


def classify_metric(metric_var, thresh_wake_var, thresh_walk_var):
    """empty < wake <= breathing < walk <= walking (real-units variance)."""
    if metric_var > thresh_walk_var:
        return "walking"
    if metric_var > thresh_wake_var:
        return "breathing"
    return "empty"
