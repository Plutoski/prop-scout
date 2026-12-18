"""test_edge_winchance.py - Run: python test_edge_winchance.py"""
import numpy as np

import edge_winchance as w


def synth(n, seed, flip=False):
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        h = int(rng.random() < 0.5)
        p = 0.7 if (h == 1) != flip else 0.3
        out.append({"trend_strength": rng.normal(), "atr_pct": rng.random(), "htf_agree": h,
                    "london_ny": int(rng.random() < 0.5), "stop_atr": 2.0, "is_crypto": 1.0,
                    "r": 1.0 if rng.random() < p else -1.0})
    return out


def test_learns_signal():
    m = w.fit(synth(1500, 1), w.traits_for("4h"))
    p1 = w.predict(m, [{"htf_agree": 1, "trend_strength": 0, "atr_pct": .5, "london_ny": 0, "stop_atr": 2, "is_crypto": 1}])[0]
    p0 = w.predict(m, [{"htf_agree": 0, "trend_strength": 0, "atr_pct": .5, "london_ny": 0, "stop_atr": 2, "is_crypto": 1}])[0]
    assert p1 - p0 > 0.2


def test_calibrated_model_passes():
    out = w.build(synth(1500, 1), synth(1200, 2), "4h")
    assert out["source"] == "model"


def test_calibration_flags_bad():
    rng = np.random.default_rng(3)
    y = (rng.random(600) < 0.5).astype(float)
    cal = w.calibrate(np.full(600, 0.9), y, 0.5)
    assert cal["ok"] is False


def test_small_sample_cannot_pass():
    cal = w.calibrate(np.full(100, 0.5), np.ones(100), 0.5)
    assert cal["ok"] is False and "too few" in cal["reason"]


def test_falls_back_to_plain_when_signal_flips():
    out = w.build(synth(1500, 1), synth(1200, 2, flip=True), "4h")
    assert out["source"] == "plain"
    assert [a["source"] for a in out["attempts"]] == ["model", "table"]


def test_1d_has_no_session_trait():
    assert "london_ny" not in w.traits_for("1d") and len(w.traits_for("1d")) == 5


def test_chance_range_and_source():
    out = w.build(synth(1500, 1), synth(1200, 2), "4h")
    p, lo, hi, src, n = w.chance(out, {"htf_agree": 1, "trend_strength": 0, "atr_pct": .5,
                                        "london_ny": 1, "stop_atr": 2, "is_crypto": 1})
    assert lo < p < hi and src == "model" and n >= 30
    plain = {"source": "plain", "plain": 0.41, "n": 212}
    p, lo, hi, src, n = w.chance(plain, {})
    assert abs(p - 0.41) < 1e-9 and n == 212 and 0.34 < lo < 0.36 and 0.47 < hi < 0.49


def test_wilson_and_break_even():
    lo, hi = w.wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert abs(w.break_even(2.0, 0.0) - 1 / 3) < 1e-9 and w.break_even(None, 0) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
