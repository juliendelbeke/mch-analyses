"""Great-circle geometry on the ICON mesh: transects, bearings, nearest cells."""

import numpy as np
from scipy.spatial import cKDTree

EARTH_RADIUS_KM = 6371.0


def initial_bearing(p0, p1):
    """Initial great-circle bearing from p0 to p1 [degrees from north]. Points are (lat, lon)."""
    la1, lo1, la2, lo2 = map(np.deg2rad, [p0[0], p0[1], p1[0], p1[1]])
    dlo = lo2 - lo1
    return np.rad2deg(np.arctan2(np.sin(dlo) * np.cos(la2),
                                 np.cos(la1) * np.sin(la2) -
                                 np.sin(la1) * np.cos(la2) * np.cos(dlo)))


def destination(p, bearing_deg, dist_km, R=EARTH_RADIUS_KM):
    """Point reached from p by travelling dist_km along a great circle on the given bearing."""
    la1, lo1 = np.deg2rad(p[0]), np.deg2rad(p[1])
    br, d = np.deg2rad(bearing_deg), dist_km / R
    la2 = np.arcsin(np.sin(la1) * np.cos(d) + np.cos(la1) * np.sin(d) * np.cos(br))
    lo2 = lo1 + np.arctan2(np.sin(br) * np.sin(d) * np.cos(la1),
                           np.cos(d) - np.sin(la1) * np.sin(la2))
    return (float(np.rad2deg(la2)), float(np.rad2deg(lo2)))


def transect_points(p0, p1, n):
    """n points along the great circle from p0 to p1; returns lat, lon, distance [km]."""
    la0, lo0, la1, lo1 = map(np.deg2rad, [p0[0], p0[1], p1[0], p1[1]])
    d = np.arccos(np.clip(np.sin(la0) * np.sin(la1) +
                          np.cos(la0) * np.cos(la1) * np.cos(lo1 - lo0), -1, 1))
    f = np.linspace(0, 1, n)
    A, B = np.sin((1 - f) * d) / np.sin(d), np.sin(f * d) / np.sin(d)
    x = A * np.cos(la0) * np.cos(lo0) + B * np.cos(la1) * np.cos(lo1)
    y = A * np.cos(la0) * np.sin(lo0) + B * np.cos(la1) * np.sin(lo1)
    z = A * np.sin(la0) + B * np.sin(la1)
    return (np.rad2deg(np.arctan2(z, np.sqrt(x ** 2 + y ** 2))),
            np.rad2deg(np.arctan2(y, x)), d * EARTH_RADIUS_KM * f)


def great_circle_km(lat0, lon0, lat1, lon1, R=EARTH_RADIUS_KM):
    """Great-circle distance [km] between two points, broadcasting over arrays."""
    la0, lo0, la1, lo1 = map(np.deg2rad, [lat0, lon0, lat1, lon1])
    return R * np.arccos(np.clip(np.sin(la0) * np.sin(la1) +
                                 np.cos(la0) * np.cos(la1) * np.cos(lo1 - lo0), -1, 1))


def _unit_xyz(lat, lon):
    la, lo = np.deg2rad(lat), np.deg2rad(lon)
    return np.column_stack([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])


def nearest_cells(lon, lat, lon_t, lat_t):
    """Nearest model cell to each requested point, on the sphere. Targets are (lon, lat).

    Deliberately no singular `nearest_cell` here yet. FG_ensemble_correlation has one, but it
    takes its target the other way round -- `nearest_cell(lon, lat, lat0, lon0)` -- and returns
    `(index, distance_km)` rather than an index, finding the cell by brute-force argmax instead
    of a KD-tree. Adding a same-named function with the opposite argument order would swap lat
    and lon at that call site silently and pick the wrong cell. The two get reconciled when
    FG_ensemble_correlation's file-reading layer moves; see docs/refactor_plan.md.
    """
    return cKDTree(_unit_xyz(lat, lon)).query(_unit_xyz(lat_t, lon_t))[1]
