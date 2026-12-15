"""Bit-exact fixed-point CSI hardware golden model (M1) -- future M2 RTL spec.

ZERO floating-point operations in the datapath below: every stage is exact
integer arithmetic that SystemVerilog RTL must reproduce bit-for-bit.
Frozen hardware parameters (M1):

  Input      : I, Q signed Q1.15 integers [-32768, 32767] (IQ_IN packing
               {I[31:16], Q[15:0]} per docs/arch_spec.md sec.7).
  CORDIC     : 12 vectoring iterations i=0..11, quadrant pre-rotation when
               I<0 (negate both, 18-bit path avoids -32768 overflow).
               x/y: signed 18-bit, input-LSB units (range +-131071,
               reachable |x|<=76338). Shifts are arithmetic (floor).
               Angle z: signed 20-bit, Q4.15 radians, constants
               ATAN_Q15 = round(atan(2^-i)*32768).
               Gain K12 = 1.6467601927; compensation multiply by
               INV_K_Q16 = 39797 (Q0.16 of 1/K12) in a 34-bit product,
               then >>16. Magnitude output: unsigned 16-bit in input-LSB
               units (Q1.15 scale), saturated to [0, 65535] (reachable
               max 46341, so saturation is defensive only). Phase output
               is computed for debug but NOT consumed downstream.
  Median     : 5-tap streaming median of magnitude, window pre-filled by
               replicating the first sample; exact median (sorting network
               in RTL gives identical result). Unsigned 16-bit in/out.
  IIR        : DC-blocker HPF + LPF cascade, signed 32-bit states:
                 hp[n] = clamp32( (x[n]-x[n-1]) + ((hp[n-1]*31) >> 5) )
                 lp[n] = clamp32( lp[n-1] + ((hp[n]-lp[n-1]) >> 2) )
               x = median (0..65535); x_prev/hp/lp init 0 except x_prev
               takes first sample (hp[0]=0). Reachable |hp|,|lp| <= 131070;
               int32 clamp is defensive saturation, never wraps.
  Variance   : sliding window W=32 over lp; metric=0 until window full.
               sum: signed (RTL 32-bit, reachable +-4194240),
               sumsq: unsigned (RTL 64-bit, reachable < 2^36).
               var_int = ((32*sumsq - sum*sum) >> 10)   [divide by W^2]
               METRIC_OUT = clamp_u32(var_int >> 14)    [Q16.16 of the
                 real-units variance: var_real = var_int / 2^30, times
                 2^16 = var_int / 2^14; truncation toward zero]
  Wake       : wake = (METRIC_OUT > THRESH) with THRESH unsigned Q16.16.
Saturation policy (arch_spec sec.7): clamp at every stage, never wrap.
All right shifts of signed values are arithmetic shifts (floor), matching
Verilog >>> on signed operands.
"""

# --- Frozen M1 hardware parameters ---
CORDIC_ITERS = 12
ATAN_Q15 = [25736, 15193, 8027, 4075, 2045, 1024, 512, 256, 128, 64, 32, 16]
INV_K_Q16 = 39797
MEDIAN_TAPS = 5
HP_NUM, HP_SHIFT = 31, 5      # alpha = 31/32
LP_SHIFT = 2                  # alpha = 1/4
W = 32
# Frozen from synthetic float distributions (see docs/m1_golden_model_report.md):
# empty max 2.1e-5 < wake 4.58e-5 < breathing p10 1.0e-4 (real-units variance);
# breathing max 9.3e-4 < walk 3.01e-3 < walking p10 6.6e-3.
THRESH_Q16_16 = 3             # Q16.16 of 4.578e-5 real-units variance
THRESH_WALK_Q16_16 = 197      # Q16.16 of 3.006e-3; firmware classifier level 2 (not a CSR)


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def clamp_s32(v):
    return clamp(v, -2147483648, 2147483647)


def clamp_u32(v):
    return clamp(v, 0, 4294967295)


def cordic_mag_phase(i_q15, q_q15):
    """One sample: (magnitude_u16, phase_q4_15). Integers only."""
    x, y = i_q15, q_q15
    z = 0
    if x < 0:  # quadrant pre-rotation by pi (18-bit path holds +32768)
        x, y = -x, -y
        z += 4 * ATAN_Q15[0]  # +pi in Q4.15 radians (4*atan(1)*32768 = 102944)
    for it in range(CORDIC_ITERS):
        xs = x >> it  # arithmetic shift (floor), as Verilog >>>
        ys = y >> it
        if y >= 0:    # rotate clockwise: drive y to zero
            x, y = x + ys, y - xs
            z -= ATAN_Q15[it]
        else:
            x, y = x - ys, y + xs
            z += ATAN_Q15[it]
    mag = clamp((x * INV_K_Q16) >> 16, 0, 65535)
    return mag, clamp(z, -524288, 524287)  # signed 20-bit saturation


class FixedPipeline:
    """Sample-by-sample integer pipeline; step() exposes every stage."""

    def __init__(self, thresh_q16_16=THRESH_Q16_16):
        self.thresh = thresh_q16_16
        self._med_win = None
        self._x_prev = 0
        self._hp = 0
        self._lp = 0
        self._hist = []
        self._sum = 0
        self._sumsq = 0

    def step(self, i_q15, q_q15):
        mag, phase = cordic_mag_phase(i_q15, q_q15)
        if self._med_win is None:
            self._med_win = [mag] * MEDIAN_TAPS
            self._x_prev = mag
        self._med_win = self._med_win[1:] + [mag]
        med = sorted(self._med_win)[2]
        hp = clamp_s32((med - self._x_prev) + ((self._hp * HP_NUM) >> HP_SHIFT))
        self._x_prev = med
        self._hp = hp
        lp = clamp_s32(self._lp + ((hp - self._lp) >> LP_SHIFT))
        self._lp = lp
        self._hist.append(lp)
        self._sum += lp
        self._sumsq += lp * lp
        if len(self._hist) > W:
            old = self._hist.pop(0)
            self._sum -= old
            self._sumsq -= old * old
        if len(self._hist) == W:
            var_int = ((W * self._sumsq - self._sum * self._sum) >> 10)
            metric = clamp_u32(var_int >> 14)
        else:
            metric = 0
        return {"cordic_mag": mag, "phase_q15": phase, "median": med,
                "iir": lp, "metric": metric, "wake": metric > self.thresh}


def run_fixed(samples, thresh_q16_16=THRESH_Q16_16):
    """samples: iterable[(I_q15,Q_q15)] -> dict of per-stage int lists."""
    pipe = FixedPipeline(thresh_q16_16)
    out = {"cordic_mag": [], "phase_q15": [], "median": [], "iir": [],
           "metric": [], "wake": []}
    for (i_int, q_int) in samples:
        r = pipe.step(i_int, q_int)
        for k in out:
            out[k].append(r[k])
    return out


def classify_metric_q16(metric_q16, thresh_wake_q16, thresh_walk_q16):
    if metric_q16 > thresh_walk_q16:
        return "walking"
    if metric_q16 > thresh_wake_q16:
        return "breathing"
    return "empty"
