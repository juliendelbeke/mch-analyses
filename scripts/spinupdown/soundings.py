"""Payerne radiosonde files, and the inversion definition used across the project.

The DWH export is pipe-delimited: a blank first line, the column names on line 2, a units row,
then the data. Columns are numeric DWH codes -- 742 is height, 745 is temperature -- and
10000000 is the per-field missing sentinel, so a temperature can be present where the humidity
is absent.

`find_inversion_layers` had drifted into four variants across five notebooks before this module
existed. They differed only in how the profile was passed in (a DataFrame or two arrays) and in
which keys the returned dicts carried; the scan loop was the same in all four, verified against
640 real Payerne profiles (`test/test_soundings.py`). The form kept here is the array form --
it takes a sounding or a model column equally -- returning the full set of keys, so a caller
that wants only `deltaT` ignores the rest.

Keeping one definition is the point: the model regimes and the sounding regimes have to mean
the same thing or the figures that place them side by side cannot be read.
"""

import numpy as np
import pandas as pd

# DWH conventions
MISSING_VALUE = 10_000_000
TERMIN_FMT = "%Y%m%d%H%M%S"
HEIGHT_COL = "742"
TEMPERATURE_COL = "745"

# Inversion definition. An inversion is a layer where temperature increases with height;
# surface-based means it starts at the lowest reported level. Following the standard
# radiosonde-climatology approach (Kahl 1990; Zhang et al. 2011).
MAX_HEIGHT_M = 500.0        # only the lowest 500 m is scanned
EMBED_TOLERANCE_M = 10.0    # a thin cooler sub-layer does not end the inversion
MIN_LAYER_DEPTH_M = 10.0    # layers thinner than this are noise


def parse_termin(x, fmt=TERMIN_FMT):
    """DWH `termin` stamp -> Timestamp."""
    return pd.to_datetime(str(x), format=fmt)


def read_sounding(file):
    """One DWH sounding file, raw: column names off line 2, data from line 4."""
    with open(file) as f:
        header = f.readlines()[1].split()
    return pd.read_csv(file, sep=r"\s*\|\s*", engine="python",
                       skiprows=3, header=None, names=header)


def load_profiles(file):
    """{termin: DataFrame[height, temperature]} for one file.

    Heights are made ground-relative (the lowest reported level becomes 0) and duplicate
    levels are averaged, so the profile is strictly increasing in height.
    """
    df = read_sounding(file)
    df["termin"] = df["termin"].astype(str).apply(parse_termin)
    profiles = {}
    for termin, sounding in df.groupby("termin"):
        profile = (
            sounding[[HEIGHT_COL, TEMPERATURE_COL]]
            .replace(MISSING_VALUE, np.nan)
            .dropna()
            .rename(columns={HEIGHT_COL: "height", TEMPERATURE_COL: "temperature"})
            .sort_values("height")
        )
        if profile.empty:
            continue
        profile["height"] -= profile["height"].iloc[0]
        profile = (profile.groupby("height", as_index=False)["temperature"]
                          .mean().sort_values("height"))
        profiles[termin] = profile
    return profiles


def find_inversion_layers(z, temp, max_height=MAX_HEIGHT_M,
                          embed_tolerance_m=EMBED_TOLERANCE_M,
                          min_depth_m=MIN_LAYER_DEPTH_M):
    """Inversion layers in a profile. `z` ascending and starting at 0, `temp` alongside it.

    Tracks a running top: while temperature keeps rising the layer extends, and a dip that
    recovers within `embed_tolerance_m` does not end it -- that tolerance is what stops
    instrument noise from shattering one deep inversion into a dozen thin ones.

    Returns a list of dicts with base_height, top_height, depth, deltaT, mean_gradient and
    surface_based. `mean_gradient` is safe to divide: `depth >= min_depth_m > 0` is already
    required before a layer is recorded.
    """
    z, temp = np.asarray(z), np.asarray(temp)
    sel = z <= max_height
    z, temp = z[sel], temp[sel]
    n = len(z)
    if n < 3:
        return []

    layers, i = [], 0
    while i < n - 1:
        base = top = i
        j = i + 1
        while j < n:
            if temp[j] >= temp[top]:
                top = j
                j += 1
            elif z[j] - z[top] <= embed_tolerance_m:
                j += 1          # shallow dip within tolerance - keep scanning for recovery
            else:
                break           # dip too deep or too persistent - the layer ends at `top`
        depth = z[top] - z[base]
        if top > base and depth >= min_depth_m:
            layers.append({
                "base_height": z[base], "top_height": z[top],
                "depth": depth, "deltaT": temp[top] - temp[base],
                "mean_gradient": (temp[top] - temp[base]) / depth,
                "surface_based": z[base] == 0,
            })
            i = top + 1
        else:
            i += 1
    return layers


def surface_inversion_dt(z, temp, **kwargs):
    """Surface-based inversion strength [K], or NaN if there is no surface-based layer.

    The number rather than a label, because the classes are nested: anything selecting on
    "strong" selects on this same value, so it cannot drift away from "inversion".
    """
    z, temp = np.asarray(z, float), np.asarray(temp, float)
    ok = np.isfinite(z) & np.isfinite(temp)
    if ok.sum() < 3:
        return np.nan
    z, temp = z[ok] - z[ok].min(), temp[ok]
    sb = next((l for l in find_inversion_layers(z, temp, **kwargs) if l["surface_based"]), None)
    return float(sb["deltaT"]) if sb is not None else np.nan


def regime_mask(dt, regime, inv_dt_min=0.0, strong_dt_min=1.0):
    """Which launches belong to a curve, from `surface_inversion_dt`. Nested by construction."""
    dt = np.asarray(dt, float)
    if regime == "all":
        return np.ones(dt.shape, bool)
    if regime == "inversion":
        return np.isfinite(dt) & (dt > inv_dt_min)
    if regime == "strong":
        return np.isfinite(dt) & (dt > strong_dt_min)
    return ~(np.isfinite(dt) & (dt > inv_dt_min))
