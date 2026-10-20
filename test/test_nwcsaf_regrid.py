#!/usr/bin/env python3
"""Tests for spinupdown.regrid and spinupdown.nwcsaf.

The parallax tests matter most: `ParallaxGrid.correct` must reproduce the notebook function it
replaces exactly, not merely plausibly. The notebook form is reproduced verbatim here, reading
the grid geometry from module-level globals as it did, and the two are run against the same
synthetic scenes.

The regrid tests use a small synthetic triangular mesh rather than real ICON data, so they
check the properties that make the scheme conservative -- partition of unity, exactness on a
constant field, mass conservation -- without needing /store.

    python3 test/test_nwcsaf_regrid.py
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from spinupdown.nwcsaf import (  # noqa: E402
    CT_FRACTIONAL, CT_SEMITRANSP, ParallaxGrid, decode_flags, geos_y_angle,
)
from spinupdown.regrid import (  # noqa: E402
    build_weights, check_partition_of_unity, remap, triangle_polygons,
)

# ----------------------------------------------------------------- a small target grid
LON = np.linspace(5.0, 11.0, 25)
LAT = np.linspace(45.0, 48.0, 13)
DLON = float(np.median(np.diff(LON)))
DLAT = float(np.median(np.diff(LAT)))
SHAPE = (LAT.size, LON.size)


def _mesh(seed=4, n=600):
    """A synthetic triangular mesh covering the target grid with a margin."""
    rng = np.random.default_rng(seed)
    cx = rng.uniform(LON.min() - 0.5, LON.max() + 0.5, n)
    cy = rng.uniform(LAT.min() - 0.5, LAT.max() + 0.5, n)
    ang = rng.uniform(0, 2 * np.pi, (n, 1)) + np.array([0, 2.094, 4.189])
    r = 0.12
    vlon = cx[:, None] + r * np.cos(ang)
    vlat = cy[:, None] + r * np.sin(ang)
    return vlon, vlat


# ----------------------------------------------------------------- regrid
def test_partition_of_unity_holds():
    vlon, vlat = _mesh()
    sub, ti, ci, w, cov = build_weights(LON, LAT, DLON, DLAT, vlon, vlat, verbose=False)
    err = check_partition_of_unity(sub, ti, w, vlon, vlat, LON, LAT, DLON, DLAT, verbose=False)
    assert err < 1e-9, err
    print(f"  partition of unity: max |sum(overlap)/area - 1| = {err:.2e}")


def test_remap_is_exact_on_a_constant_field():
    """A conservative average of a constant must be that constant, wherever it is defined."""
    vlon, vlat = _mesh()
    sub, ti, ci, w, cov = build_weights(LON, LAT, DLON, DLAT, vlon, vlat, verbose=False)
    vals = np.full(vlon.shape[0], 7.25)
    out = remap(vals, sub, ti, ci, w, cov, SHAPE, min_coverage=0.0)
    ok = np.isfinite(out)
    assert ok.any(), "nothing was remapped"
    assert np.allclose(out[ok], 7.25, rtol=0, atol=1e-12)
    print(f"  constant field exact over {ok.sum()}/{out.size} cells")


def test_remap_conserves_the_weighted_mean():
    vlon, vlat = _mesh()
    sub, ti, ci, w, cov = build_weights(LON, LAT, DLON, DLAT, vlon, vlat, verbose=False)
    rng = np.random.default_rng(11)
    vals = rng.normal(size=vlon.shape[0])
    out = remap(vals, sub, ti, ci, w, cov, SHAPE, min_coverage=0.0)
    ok = np.isfinite(out.ravel())
    # total mass on the target equals the overlap-weighted mass from the source
    tgt = float((out.ravel()[ok] * np.bincount(ci, weights=w, minlength=out.size)[ok]).sum())
    src = float((w * vals[sub][ti]).sum())
    assert np.isclose(tgt, src, rtol=1e-10), (tgt, src)
    print(f"  mass conserved: target {tgt:.6f} vs source {src:.6f}")


def test_min_coverage_blanks_partially_covered_cells():
    vlon, vlat = _mesh()
    sub, ti, ci, w, cov = build_weights(LON, LAT, DLON, DLAT, vlon, vlat, verbose=False)
    vals = np.full(vlon.shape[0], 1.0)
    loose = remap(vals, sub, ti, ci, w, cov, SHAPE, min_coverage=0.0)
    strict = remap(vals, sub, ti, ci, w, cov, SHAPE, min_coverage=0.999)
    assert np.isfinite(strict).sum() <= np.isfinite(loose).sum()
    assert np.all(np.isfinite(loose)[np.isfinite(strict)]), "strict must be a subset of loose"
    print(f"  min_coverage: {np.isfinite(loose).sum()} cells at 0.0, "
          f"{np.isfinite(strict).sum()} at 0.999")


def test_triangle_polygons_are_closed():
    vlon, vlat = _mesh(n=5)
    polys = triangle_polygons(vlon, vlat, np.arange(5))
    assert len(polys) == 5
    import shapely
    assert np.all(shapely.is_valid(polys))
    assert np.all(shapely.area(polys) > 0)
    print("  triangle polygons closed and positive-area")


# ----------------------------------------------------------------- parallax
_PG = ParallaxGrid(LON, LAT, DLON, DLAT, sat_lon=0.0)


def _notebook_parallax(sat, hsurf_km, strict_quality=False, in_domain=None):
    """CLCT_threshold_corrected's parallax_correct, verbatim, with its globals bound here."""
    LAT2, LON2 = _PG.LAT2, _PG.LON2
    DLAT_PER_KM, DLON_PER_KM = _PG.DLAT_PER_KM, _PG.DLON_PER_KM
    lat, lon, dlat, dlon = _PG.lat, _PG.lon, _PG.dlat, _PG.dlon

    cma = sat["cma"]
    ny, nx = cma.shape
    cloudy = cma == 1
    clear = cma == 0
    h_km = sat["alti"] / 1000.0
    ok_h = np.isfinite(h_km)
    ok_h &= ~sat["meth"].get("No_reliable_method", np.zeros_like(ok_h))
    if strict_quality:
        ok_h &= ~sat["qual"].get("bad", np.zeros_like(ok_h))
    movable = cloudy & ok_h
    lost = cloudy & ~ok_h

    def scatter(mask, z_km):
        i0, j0 = np.nonzero(mask)
        lat_t = LAT2[i0, j0] + DLAT_PER_KM[i0, j0] * z_km[i0, j0]
        lon_t = LON2[i0, j0] + DLON_PER_KM[i0, j0] * z_km[i0, j0]
        i1 = np.rint((lat_t - lat[0]) / dlat).astype(int)
        j1 = np.rint((lon_t - lon[0]) / dlon).astype(int)
        keep = (i1 >= 0) & (i1 < ny) & (j1 >= 0) & (j1 < nx)
        cnt = np.zeros((ny, nx), dtype=np.int32)
        np.add.at(cnt, (i1[keep], j1[keep]), 1)
        return cnt, int((~keep).sum())

    n_cloud, off_c = scatter(movable, np.where(ok_h, h_km, 0.0))
    n_clear, off_k = scatter(clear, hsurf_km)
    out = np.full((ny, nx), np.nan)
    out[n_clear > 0] = 0.0
    out[n_cloud > 0] = 1.0
    n_lost, _ = scatter(lost, hsurf_km)
    out[(n_lost > 0) & (n_cloud == 0)] = np.nan
    return out


def _scene(seed, lost_frac=0.1):
    """A synthetic NWCSAF-like scene: a cloud mask, cloud-top heights, and method flags."""
    rng = np.random.default_rng(seed)
    cma = rng.choice([0.0, 1.0], size=SHAPE, p=[0.55, 0.45])
    alti = rng.uniform(500.0, 9000.0, SHAPE)          # metres
    no_method = rng.random(SHAPE) < lost_frac
    bad = rng.random(SHAPE) < 0.28
    sat = {"cma": cma, "alti": alti,
           "meth": {"No_reliable_method": no_method},
           "qual": {"bad": bad}}
    hsurf_km = rng.uniform(0.2, 2.5, SHAPE)
    return sat, hsurf_km


def test_parallax_matches_the_notebook_form():
    for seed in (1, 5, 17):
        sat, hsurf = _scene(seed)
        got, _ = _PG.correct(sat, hsurf)
        want = _notebook_parallax(sat, hsurf)
        assert (np.isnan(got) == np.isnan(want)).all(), f"NaN pattern differs, seed {seed}"
        m = np.isfinite(want)
        assert np.array_equal(got[m], want[m]), f"values differ, seed {seed}"
    print("  parallax matches the notebook form exactly on 3 scenes")


def test_parallax_matches_under_strict_quality():
    sat, hsurf = _scene(3)
    got, diag = _PG.correct(sat, hsurf, strict_quality=True)
    want = _notebook_parallax(sat, hsurf, strict_quality=True)
    assert (np.isnan(got) == np.isnan(want)).all()
    m = np.isfinite(want)
    assert np.array_equal(got[m], want[m])
    loose, _ = _PG.correct(sat, hsurf, strict_quality=False)
    assert np.isfinite(got).sum() <= np.isfinite(loose).sum(), \
        "strict gating can only lose observations"
    print(f"  strict_quality matches; observed cells {np.isfinite(loose).sum()} -> "
          f"{np.isfinite(got).sum()}")


def test_zero_height_is_no_displacement():
    """With every cloud top at the ground, the corrected mask is the original."""
    sat, hsurf = _scene(9, lost_frac=0.0)
    sat["alti"] = np.zeros(SHAPE)
    out, _ = _PG.correct(sat, np.zeros(SHAPE))
    assert np.array_equal(out, sat["cma"]), "zero height must be the identity"
    print("  zero height is the identity")


def test_cloud_wins_a_collision_and_lost_cloud_is_unobserved():
    cma = np.zeros(SHAPE)
    cma[6, 12] = 1.0                       # one cloudy pixel among clear
    sat = {"cma": cma, "alti": np.zeros(SHAPE),
           "meth": {"No_reliable_method": np.zeros(SHAPE, bool)},
           "qual": {"bad": np.zeros(SHAPE, bool)}}
    out, _ = _PG.correct(sat, np.zeros(SHAPE))
    assert out[6, 12] == 1.0, "cloud must win where it lands"

    sat["meth"]["No_reliable_method"] = cma == 1       # that pixel is now uncorrectable
    out2, diag = _PG.correct(sat, np.zeros(SHAPE))
    assert np.isnan(out2[6, 12]), "lost cloud must be NaN, not clear"
    assert diag["n_lost"] == 1 and diag["n_movable"] == 0
    print("  cloud wins collisions; uncorrectable cloud becomes NaN not clear")


def test_displacement_is_towards_the_sub_satellite_point():
    """North of the satellite (which sits on the equator), cloud shifts south."""
    assert np.all(_PG.DLAT_PER_KM < 0), "all these latitudes are north of the sub-sat point"
    assert np.all(_PG.VZA > 0)
    centre = (SHAPE[0] // 2, SHAPE[1] // 2)
    shift_km = abs(_PG.DLAT_PER_KM[centre]) * 111.32
    assert 0.5 < shift_km < 3.0, f"{shift_km} km per km of height looks wrong"
    print(f"  displacement at centre: {shift_km:.2f} km south per km of height, "
          f"VZA {np.rad2deg(_PG.VZA[centre]):.1f} deg")


def test_geos_y_angle_sign_and_scan_fraction():
    assert geos_y_angle(10.0, 0.0) < 0 < geos_y_angle(-10.0, 0.0), "positive south"
    assert abs(geos_y_angle(0.0, 0.0)) < 1e-12, "sub-satellite point is zero"
    north, south = _PG.scan_fraction(48.0, 8.0), _PG.scan_fraction(45.0, 8.0)
    assert north > south, "scan fraction must increase northwards"
    assert 0.0 < south < north < 1.0
    print(f"  scan fraction 45N={south:.3f} -> 48N={north:.3f}")


def test_ct_classes_do_not_overlap():
    """Decision 14: class 10 is Fractional_clouds, not semi-transparent."""
    assert 10 in CT_FRACTIONAL and 10 not in CT_SEMITRANSP
    assert set(CT_FRACTIONAL) & set(CT_SEMITRANSP) == set()
    assert CT_SEMITRANSP == (11, 12, 13, 14, 15)
    print("  CT_SEMITRANSP excludes 10; no overlap with CT_FRACTIONAL")


class _DA:
    def __init__(self, values, attrs):
        self.values, self.attrs = values, attrs


def test_decode_flags_on_a_real_bitmask():
    """The case that occurs: ctth_method/ctth_quality, powers of two, with flag_mask."""
    ai = np.array([[1, 2], [4, 6]])          # 6 = 2 | 4, two flags set at once
    da = _DA(ai, {"flag_meanings": "Cloud-free No_reliable_method Opaque",
                  "flag_values": [1, 2, 4], "flag_mask": [1, 2, 4]})
    out = decode_flags(da)
    assert set(out) == {"Cloud-free", "No_reliable_method", "Opaque"}
    assert out["Cloud-free"].sum() == 1
    assert out["No_reliable_method"].sum() == 2, "must catch the combined 6 as well as 2"
    assert out["Opaque"].sum() == 2
    print("  decode_flags on a real bitmask: combined flags decode correctly")


def test_decode_flags_handles_non_finite_without_warning():
    """ctth_quality is ~half NaN; the cast must be defined, not undefined-but-lucky."""
    import warnings
    ai = np.array([[1.0, np.nan], [2.0, np.nan]])
    da = _DA(ai, {"flag_meanings": "a b", "flag_values": [1, 2], "flag_mask": [1, 2]})
    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        out = decode_flags(da)                 # must not raise "invalid value in cast"
    assert out["a"].sum() == 1 and out["b"].sum() == 1
    assert not out["a"][0, 1] and not out["b"][0, 1], "NaN pixels belong to no layer"
    print("  non-finite input decodes without warning; NaN joins no layer")


def test_decode_flags_disambiguates_repeated_meanings():
    dup = _DA(np.array([1, 2]), {"flag_meanings": "x x",
                                 "flag_values": [1, 2], "flag_mask": [1, 2]})
    assert set(decode_flags(dup)) == {"x", "x__2"}
    print("  decode_flags disambiguates repeated meanings")


def test_decode_flags_fallback_is_wrong_for_enumerated_classes():
    """Pins the documented trap: ct and cma are classes, not bitfields.

    Behaviour inherited from the notebooks and kept deliberately. The point of the test is
    that if anyone ever points decode_flags at `ct`, this records what they will get.
    """
    ct = _DA(np.array([1, 2, 3, 4, 5]),
             {"flag_meanings": "a b c d e", "flag_values": [1, 2, 3, 4, 5]})
    out = decode_flags(ct)
    assert out["a"].sum() == 3, "(ct & 1) == 1 catches every odd class, not just class 1"
    assert not np.array_equal(out["a"], np.array([1, 2, 3, 4, 5]) == 1)

    cma = _DA(np.array([0, 1, 0, 1]), {"flag_meanings": "Cloud_free Cloudy",
                                       "flag_values": [0, 1]})
    got = decode_flags(cma)
    assert got["Cloud_free"].all(), "(ai & 0) == 0 matches every pixel"
    assert got["Cloudy"].sum() == 2, "the non-zero class happens to come out right"
    print("  enumerated-class fallback pinned: use np.isin(ct, ...) instead")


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
