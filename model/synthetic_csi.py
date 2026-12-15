"""Deterministic synthetic multipath OFDM CSI generator (M1).

Produces labeled complex (I, Q) sample streams as signed Q1.15 integers
in [-32768, 32767], matching the frozen IQ_IN packing in docs/arch_spec.md.
Own LCG + Box-Muller (no library RNG): streams are bit-reproducible across
runs/platforms for a fixed seed. Float math here is dataset generation only;
the hardware golden model (csi_fixed_golden.py) uses integer ops exclusively.
"""

import math

FS_HZ = 25.0
Q15_SCALE = 32768
SEEDS = {"empty": 0xC510_0001, "breathing": 0xC510_0002,
         "walking": 0xC510_0003, "adversarial": 0xC510_0004}
N_SAMPLES_DEFAULT = 500


class Lcg:
    """Numerical Recipes LCG; gauss() via Box-Muller with spare caching."""

    def __init__(self, seed):
        self._state = seed & 0xFFFF_FFFF
        self._spare = None

    def uniform(self):
        self._state = (1664525 * self._state + 1013904223) & 0xFFFF_FFFF
        return (self._state + 1) / 4294967297.0  # (0, 1]

    def gauss(self):
        if self._spare is not None:
            v, self._spare = self._spare, None
            return v
        u1, u2 = self.uniform(), self.uniform()
        r = math.sqrt(-2.0 * math.log(u1))
        self._spare = r * math.sin(2.0 * math.pi * u2)
        return r * math.cos(2.0 * math.pi * u2)


def _quantize(z):
    """Complex float (full scale ~1.0) -> saturated signed Q1.15 int pair."""
    def q(v):
        return max(-32768, min(32767, int(round(v * Q15_SCALE))))
    return q(z.real), q(z.imag)


def _static_paths():
    return [(0.30, 0.4), (0.12, 2.1), (0.05, -0.9)]  # (amplitude, phase rad)


def _awgn(rng, sigma):
    return complex(rng.gauss() * sigma, rng.gauss() * sigma)


def generate_scenario(name, n=N_SAMPLES_DEFAULT, fs=FS_HZ, seed=None):
    """Return list[(I_q15, Q_q15)] for empty|breathing|walking|adversarial."""
    if name not in SEEDS:
        raise ValueError(f"unknown scenario {name!r}")
    rng = Lcg(SEEDS[name] if seed is None else seed)
    paths = _static_paths()
    out = []
    for idx in range(n):
        t = idx / fs
        z = sum(a * complex(math.cos(p), math.sin(p)) for a, p in paths)
        if name == "breathing":
            # Chest micro-displacement: 0.3 Hz sinusoidal path modulation.
            mod = 0.055 * math.sin(2.0 * math.pi * 0.3 * t)
            z += mod * complex(math.cos(1.1), math.sin(1.1))
            z += _awgn(rng, 0.008)
        elif name == "walking":
            # Body Doppler: per-path rotating phasors, 0.7/-1.9/2.8 Hz.
            for amp, fd, ph in ((0.16, 0.7, 0.0), (0.11, -1.9, 1.7), (0.07, 2.8, 4.0)):
                ang = 2.0 * math.pi * fd * t + ph
                z += amp * complex(math.cos(ang), math.sin(ang))
            z += _awgn(rng, 0.010)
        else:  # empty / adversarial base: static multipath + AWGN only
            z += _awgn(rng, 0.008)
        out.append(_quantize(z))

    if name == "adversarial":
        _inject_adversarial(out, rng)
    return out


EXTREME_PAIRS = [(32767, 32767), (-32768, -32768), (0, 0),
                 (32767, -32768), (-32768, 32767)]


def _inject_adversarial(out, rng):
    # Impulsive spikes (full-scale / zero) every 37 samples.
    for j, idx in enumerate(range(19, len(out), 37)):
        out[idx] = EXTREME_PAIRS[j % len(EXTREME_PAIRS)]
    # Quadrant sweep with large magnitude (all sign combinations).
    quads = [(20000, 20000), (20000, -20000), (-20000, 20000), (-20000, -20000)]
    for j, idx in enumerate(range(100, min(164, len(out)))):
        out[idx] = quads[j % 4]
    # DC offset segment: constant (+12000, +12000) added, saturated.
    for idx in range(200, min(250, len(out))):
        i, q = out[idx]
        out[idx] = (max(-32768, min(32767, i + 12000)),
                    max(-32768, min(32767, q + 12000)))
    # Saturation edges verbatim.
    for idx, pair in zip((300, 301, 302, 303, 304), EXTREME_PAIRS):
        if idx < len(out):
            out[idx] = pair


def generate_all(n=N_SAMPLES_DEFAULT, fs=FS_HZ):
    """Ordered dict scenario -> samples (exporter order is this order)."""
    return {name: generate_scenario(name, n=n, fs=fs)
            for name in ("empty", "breathing", "walking", "adversarial")}
