#!/usr/bin/env python3
"""Tests for spinupdown.geometry.

Assertions are invariants and independently-known values, not numbers read back out of the
same code: a transect must start and end on its endpoints, a bearing must round-trip through
`destination`, a degree of latitude must be ~111.2 km, and the nearest cell to a grid point
must be that point. Checking against the functions' own output would only prove they are
consistent with themselves.

    python3 test/test_geometry.py
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from spinupdown.geometry import (  # noqa: E402
    destination, great_circle_km, initial_bearing, nearest_cells, transect_points,
)

PAYERNE = (46.8123, 6.9422)       # radiosonde site, (lat, lon)
ST_GALLEN = (47.4200, 9.3700)     # the eastern end of the section in clc_section_frames


def test_great_circle_against_known_distances():
    """A degree of latitude is ~111.2 km; a degree of longitude shrinks with cos(lat)."""
    assert np.isclose(great_circle_km(0.0, 0.0, 1.0, 0.0), 111.195, atol=0.01)
    assert np.isclose(great_circle_km(0.0, 0.0, 0.0, 1.0), 111.195, atol=0.01)
    at_47 = great_circle_km(47.0, 0.0, 47.0, 1.0)
    assert np.isclose(at_47, 111.195 * np.cos(np.deg2rad(47.0)), rtol=1e-3), at_47
    assert great_circle_km(0.0, 0.0, 0.0, 0.0) == 0.0
    # a quarter of the way round the planet
    assert np.isclose(great_circle_km(0.0, 0.0, 90.0, 0.0), 6371.0 * np.pi / 2, rtol=1e-9)
    print(f"  distances: 1 deg lat = 111.195 km, 1 deg lon at 47N = {at_47:.2f} km")


def test_payerne_st_gallen_is_about_190_km():
    """Two real sites the notebooks use, against an independently known separation."""
    d = great_circle_km(PAYERNE[0], PAYERNE[1], ST_GALLEN[0], ST_GALLEN[1])
    assert 180.0 < d < 200.0, d
    print(f"  Payerne -> St. Gallen = {d:.1f} km")


def test_bearing_and_destination_round_trip():
    """Walking the reported bearing for the reported distance must arrive at the target."""
    brg = initial_bearing(PAYERNE, ST_GALLEN)
    dist = great_circle_km(PAYERNE[0], PAYERNE[1], ST_GALLEN[0], ST_GALLEN[1])
    got = destination(PAYERNE, brg, dist)
    assert np.isclose(got[0], ST_GALLEN[0], atol=1e-6), got
    assert np.isclose(got[1], ST_GALLEN[1], atol=1e-6), got
    assert 60.0 < brg < 90.0, f"St. Gallen is east and slightly north of Payerne, got {brg}"
    print(f"  bearing {brg:.2f} deg over {dist:.1f} km lands on St. Gallen")


def test_destination_cardinal_directions():
    """Due north increases latitude only; due east increases longitude only."""
    north = destination((0.0, 0.0), 0.0, 111.195)
    assert np.isclose(north[0], 1.0, atol=1e-4) and np.isclose(north[1], 0.0, atol=1e-9)
    east = destination((0.0, 0.0), 90.0, 111.195)
    assert np.isclose(east[0], 0.0, atol=1e-9) and np.isclose(east[1], 1.0, atol=1e-4)
    print("  cardinal directions: north moves lat only, east moves lon only")


def test_transect_endpoints_and_spacing():
    """The transect must begin at p0, end at p1, and advance monotonically."""
    lat, lon, dist = transect_points(PAYERNE, ST_GALLEN, 300)
    assert len(lat) == len(lon) == len(dist) == 300
    assert np.isclose(lat[0], PAYERNE[0], atol=1e-9)
    assert np.isclose(lon[0], PAYERNE[1], atol=1e-9)
    assert np.isclose(lat[-1], ST_GALLEN[0], atol=1e-9)
    assert np.isclose(lon[-1], ST_GALLEN[1], atol=1e-9)
    assert dist[0] == 0.0
    assert np.all(np.diff(dist) > 0), "distance must increase along the transect"
    total = great_circle_km(PAYERNE[0], PAYERNE[1], ST_GALLEN[0], ST_GALLEN[1])
    assert np.isclose(dist[-1], total, rtol=1e-9)
    # every sampled point must lie on the great circle, i.e. its distance from p0 matches
    d_from_p0 = great_circle_km(PAYERNE[0], PAYERNE[1], lat, lon)
    assert np.allclose(d_from_p0, dist, atol=1e-6), "points drift off the great circle"
    print(f"  transect: 300 points, 0 -> {dist[-1]:.1f} km, all on the great circle")


def test_transect_west_of_payerne_matches_the_notebook_construction():
    """clc_section_frames starts the section 65 km back along the reversed bearing."""
    back = initial_bearing(PAYERNE, ST_GALLEN) + 180.0
    west = destination(PAYERNE, back, 65.0)
    d = great_circle_km(PAYERNE[0], PAYERNE[1], west[0], west[1])
    assert np.isclose(d, 65.0, rtol=1e-6), d
    assert west[1] < PAYERNE[1], "the western end must be west of Payerne"
    print(f"  section start {d:.1f} km west-southwest of Payerne at lon {west[1]:.3f}")


def test_nearest_cells_on_a_known_grid():
    """A target sitting exactly on a cell must return that cell."""
    lon_g, lat_g = np.meshgrid(np.linspace(5.0, 11.0, 25), np.linspace(45.0, 48.0, 13))
    lon_g, lat_g = lon_g.ravel(), lat_g.ravel()
    pick = [0, 7, 100, len(lon_g) - 1]
    idx = nearest_cells(lon_g, lat_g, lon_g[pick], lat_g[pick])
    assert list(idx) == pick, (list(idx), pick)
    # and a point nudged slightly off a cell still resolves to it
    idx2 = nearest_cells(lon_g, lat_g, lon_g[pick] + 0.01, lat_g[pick] + 0.01)
    assert list(idx2) == pick
    print(f"  nearest_cells: exact hits on {len(pick)} cells, and on small perturbations")


def test_nearest_cells_argument_order_is_lon_lat():
    """Guard the convention: targets are (lon, lat). Swapping them must not go unnoticed."""
    lon_g = np.array([6.0, 9.0])
    lat_g = np.array([47.0, 47.0])
    # target near the first cell, given correctly as (lon, lat)
    assert nearest_cells(lon_g, lat_g, np.array([6.1]), np.array([47.0]))[0] == 0
    assert nearest_cells(lon_g, lat_g, np.array([8.9]), np.array([47.0]))[0] == 1
    print("  argument order confirmed: nearest_cells(lon, lat, lon_t, lat_t)")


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
