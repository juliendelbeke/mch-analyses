#!/usr/bin/env python3
"""Tests for spinupdown.ensemble, .localisation and .thermo.

The point of the ensemble tests is the equivalence argument: the pairwise-complete
`ensemble_correlation` must agree with the two notebook forms it replaces on the kinds of
column that actually occur -- fully covered, and entirely NaN -- while being correct on the
partially-covered column that neither handled properly.

    python3 test/test_ensemble.py
"""

import sys
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from spinupdown.ensemble import ensemble_correlation, effective_n, mean_r  # noqa: E402
from spinupdown.localisation import (  # noqa: E402
    GC_SCALE, gaspari_cohn, localisation_lv, localisation_weight,
)
from spinupdown.thermo import relative_humidity, saturation_qv, temperature_from_native  # noqa: E402


def _plain(x, y):
    """The form in FG_ensemble_correlation and _allhours, verbatim."""
    xa = x - x.mean()
    ya = y - y.mean(axis=0, keepdims=True)
    cov = (xa[:, None] * ya).sum(axis=0)
    den = np.sqrt((xa ** 2).sum() * (ya ** 2).sum(axis=0))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, cov / den, np.nan)


def _nan_aware(x, y):
    """The form in FG_ensemble_correlation_TEMP, verbatim.

    An all-NaN column makes np.nanmean warn "Mean of empty slice"; that is part of what this
    form did, so it is silenced here rather than avoided.
    """
    xa = x - x.mean()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        ya = y - np.nanmean(y, axis=0, keepdims=True)
    cov = np.nansum(xa[:, None] * ya, axis=0)
    den = np.sqrt((xa ** 2).sum() * np.nansum(ya ** 2, axis=0))
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(den > 0, cov / den, np.nan)


def _sample(seed=7, n=40, nlev=6):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=n)
    y = np.column_stack([(0.3 + 0.1 * k) * x + rng.normal(size=n) for k in range(nlev)])
    return x, y


def test_matches_both_notebook_forms_when_fully_covered():
    """No NaN anywhere: all three definitions must agree exactly."""
    for seed in (1, 7, 99):
        x, y = _sample(seed)
        got = ensemble_correlation(x, y)
        assert np.allclose(got, _plain(x, y), rtol=0, atol=1e-12), seed
        assert np.allclose(got, _nan_aware(x, y), rtol=0, atol=1e-12), seed
    print("  fully-covered columns: pairwise == plain == nan-aware")


def test_matches_both_notebook_forms_when_column_all_nan():
    """A column NaN for every member: all three must return NaN, not a number."""
    x, y = _sample()
    y[:, 2] = np.nan
    got, plain, nan_aware = ensemble_correlation(x, y), _plain(x, y), _nan_aware(x, y)
    assert np.isnan(got[2]) and np.isnan(plain[2]) and np.isnan(nan_aware[2])
    others = [k for k in range(y.shape[1]) if k != 2]
    assert np.allclose(got[others], plain[others], rtol=0, atol=1e-12)
    print("  all-NaN column: all three return NaN; other columns unaffected")


def test_partial_coverage_is_where_they_diverge():
    """The case the measurement found zero of -- documented here so it cannot regress."""
    x, y = _sample()
    rng = np.random.default_rng(3)
    y[rng.choice(40, 20, replace=False), 2] = np.nan        # half the members gone
    got, plain, nan_aware = ensemble_correlation(x, y), _plain(x, y), _nan_aware(x, y)
    assert np.isnan(plain[2]), "plain should poison the whole column"
    assert np.isfinite(nan_aware[2]) and np.isfinite(got[2])
    assert abs(nan_aware[2]) < abs(got[2]), "nan-aware underestimates; that was the bug"
    m = np.isfinite(y[:, 2])
    a, b = x[m] - x[m].mean(), y[m, 2] - y[m, 2].mean()
    assert np.isclose(got[2], (a * b).sum() / np.sqrt((a ** 2).sum() * (b ** 2).sum()))
    print(f"  partial coverage: pairwise={got[2]:.4f}  nan-aware={nan_aware[2]:.4f}  plain=nan")


def test_correlation_bounds_and_perfect_cases():
    x = np.linspace(-2, 2, 40)
    assert np.isclose(ensemble_correlation(x, x[:, None])[0], 1.0)
    assert np.isclose(ensemble_correlation(x, -x[:, None])[0], -1.0)
    assert np.isnan(ensemble_correlation(x, np.ones((40, 1)))[0]), "zero variance -> NaN"
    x2, y2 = _sample()
    assert np.all(np.abs(ensemble_correlation(x2, y2)) <= 1.0 + 1e-12)
    print("  bounds: r in [-1, 1]; perfect +/-1 recovered; zero variance -> NaN")


def test_effective_n():
    rng = np.random.default_rng(5)
    white = rng.normal(size=500)
    assert 300 < effective_n(white) <= 500, effective_n(white)
    ar = np.zeros(500)
    for i in range(1, 500):
        ar[i] = 0.9 * ar[i - 1] + rng.normal()
    assert effective_n(ar) < effective_n(white) / 3, "correlated series must have fewer"
    assert effective_n(np.array([1.0, 2.0])) == 2.0, "n < 4 returns the raw count"
    assert effective_n(np.array([np.nan, np.nan])) == 1.0
    print(f"  effective_n: white={effective_n(white):.0f}/500  AR(0.9)={effective_n(ar):.0f}/500")


def test_mean_r_averages_in_z_space():
    c = np.array([[0.9, 0.5], [np.nan, np.nan]])
    out = mean_r(c)
    assert np.isclose(out[0], np.tanh(np.mean(np.arctanh([0.9, 0.5]))))
    assert out[0] > np.mean([0.9, 0.5]), "z-space mean must exceed the naive mean"
    assert np.isnan(out[1]), "a row NaN at every cycle stays NaN"
    print(f"  mean_r: z-space {out[0]:.4f} > naive {np.mean([0.9, 0.5]):.4f}; all-NaN row stays NaN")


def test_gaspari_cohn_shape():
    assert np.isclose(gaspari_cohn(0.0, 1.0), 1.0)
    assert np.isclose(gaspari_cohn(2.5, 1.0), 0.0), "exactly zero beyond 2*f_l"
    assert np.isclose(gaspari_cohn(3.0, 1.0), 0.0)
    d = np.linspace(0, 3, 200)
    w = gaspari_cohn(d, 1.0)
    assert np.all(np.diff(w) <= 1e-12), "must decrease monotonically"
    assert np.all(w >= 0.0)
    print("  gaspari_cohn: 1 at 0, monotone, exactly 0 beyond 2*f_l")


def test_localisation_weight_decays_from_the_observation():
    p_obs = 95100.0
    assert np.isclose(localisation_weight(p_obs, p_obs), 1.0)
    p = np.array([95100.0, 90000.0, 80000.0, 50000.0])
    w = localisation_weight(p, p_obs)
    assert np.all(np.diff(w) <= 1e-12), "weight must fall with height"
    assert w[-1] == 0.0, "far above the observation the weight is exactly zero"
    assert np.isclose(localisation_lv(p_obs) * GC_SCALE,
                      localisation_lv(p_obs) * np.sqrt(10.0 / 3.0))
    print(f"  localisation: 1.0 at the obs, {w[1]:.3f} at 900 hPa, 0 at 500 hPa")


def test_thermo_round_trip():
    """RH at saturation is 1.0 (a fraction, not a percentage), and T/p invert consistently."""
    t, p = 280.0, 90000.0
    assert np.isclose(relative_humidity(t, p, saturation_qv(t, p)), 1.0), \
        "relative_humidity must return a FRACTION: FG_ensemble_correlation compares it " \
        "directly against RH2M in the feedback file, which is a fraction"
    assert relative_humidity(t, p, 0.5 * saturation_qv(t, p)) < 1.0
    assert saturation_qv(300.0, p) > saturation_qv(280.0, p), "warmer air holds more"
    theta_v, den, qv = 300.0, 1.1, 0.005
    t_out, p_out = temperature_from_native(theta_v, den, qv)
    assert 200.0 < t_out < 330.0 and 1e4 < p_out < 1.1e5, (t_out, p_out)
    assert np.isclose(p_out / (den * 287.06 * t_out * (1 + 0.608 * qv)), 1.0, rtol=1e-6), \
        "must satisfy the ideal gas law with virtual temperature"
    print(f"  thermo: RH at saturation 1.0 (fraction), T={t_out:.1f} K p={p_out/100:.1f} hPa consistent")


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"PASS {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
