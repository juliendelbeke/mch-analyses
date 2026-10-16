#!/usr/bin/env python3
"""Characterization tests for spinupdown.soundings.

The fixtures pin eight real Payerne profiles and the inversion layers the notebook code found
in them *before* the helper was moved into the package. Nothing here asserts that the layers
are scientifically right -- only that moving the code did not change what it computes. That is
the property the restructuring has to preserve.

Profiles are trimmed to the lowest 2000 m, which was verified to leave every layer unchanged
(the scan only looks at the lowest 500 m).

Runs standalone on the plain login-node python3 -- no pytest, no uenv:

    python3 test/test_soundings.py

and is also collected by pytest where that is available (pyproject sets testpaths = ["test"]).
"""

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from spinupdown.soundings import (  # noqa: E402
    find_inversion_layers,
    regime_mask,
    surface_inversion_dt,
)

FIXTURES = Path(__file__).parent / "fixtures"
KEYS = ["base_height", "top_height", "depth", "deltaT", "mean_gradient"]


def _cases():
    arrays = np.load(FIXTURES / "payerne_profiles.npz")
    expected = json.loads((FIXTURES / "payerne_expected_layers.json").read_text())
    for case in expected:
        i = case["i"]
        yield case, arrays[f"z{i}"], arrays[f"t{i}"]


def test_layers_match_pinned_notebook_output():
    """Every layer the notebook code found, the package finds identically."""
    n_layers = 0
    for case, z, temp in _cases():
        got = find_inversion_layers(z, temp)
        want = case["layers"]
        assert len(got) == len(want), (
            f"{case['file']} {case['termin']}: {len(got)} layers, expected {len(want)}")
        for g, w in zip(got, want):
            assert bool(g["surface_based"]) == bool(w["surface_based"]), case["file"]
            for k in KEYS:
                assert np.isclose(float(g[k]), float(w[k]), rtol=0, atol=0), (
                    f"{case['file']} {case['termin']}: {k} {g[k]!r} != {w[k]!r}")
            n_layers += 1
    assert n_layers == sum(len(c["layers"]) for c, _, _ in _cases())
    print(f"  layers match pinned output: {n_layers} layers over "
          f"{sum(1 for _ in _cases())} profiles")


def test_surface_inversion_dt_agrees_with_layers():
    """The scalar helper reports exactly the surface-based layer's deltaT, or NaN."""
    seen_inversion = seen_none = 0
    for case, z, temp in _cases():
        dt = surface_inversion_dt(z, temp)
        sb = [l for l in case["layers"] if l["surface_based"]]
        if sb:
            assert np.isclose(dt, sb[0]["deltaT"]), case["file"]
            seen_inversion += 1
        else:
            assert np.isnan(dt), f"{case['file']}: expected NaN, got {dt}"
            seen_none += 1
    assert seen_inversion and seen_none, "fixtures must cover both outcomes"
    print(f"  surface_inversion_dt: {seen_inversion} with an inversion, {seen_none} without")


def test_regimes_are_nested():
    """strong implies inversion implies all, and 'none' is exactly the complement."""
    dt = np.array([np.nan, -0.5, 0.0, 0.3, 1.0, 2.5])
    all_, inv = regime_mask(dt, "all"), regime_mask(dt, "inversion")
    strong, none = regime_mask(dt, "strong"), regime_mask(dt, "none")
    assert all_.all()
    assert (strong <= inv).all(), "strong must be a subset of inversion"
    assert (inv <= all_).all()
    assert (none == ~inv).all(), "'none' must be the exact complement of 'inversion'"
    assert not (inv & none).any()
    print("  regimes nested: strong <= inversion <= all, none == ~inversion")


def test_degenerate_profiles_do_not_raise():
    """Too-short and flat profiles return no layers rather than failing."""
    assert find_inversion_layers(np.array([0.0, 10.0]), np.array([5.0, 6.0])) == []
    assert find_inversion_layers(np.array([]), np.array([])) == []
    flat = find_inversion_layers(np.linspace(0, 400, 40), np.full(40, 7.0))
    assert all(l["deltaT"] == 0 for l in flat)
    assert np.isnan(surface_inversion_dt(np.array([0.0, 1.0]), np.array([2.0, 3.0])))
    print("  degenerate profiles handled")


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
