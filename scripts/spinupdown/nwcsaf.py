"""Reading the NWCSAF exports, and correcting the cloud mask for parallax.

The satellite sees a cloud displaced towards the sub-satellite point by an amount proportional
to its height. Correcting that is not optional at ICON-CH1 resolution: at the domain centre the
shift is about 1.4 times the cloud-top height, so an 8 km top lands roughly 11 km north of
where it is.

`ParallaxGrid` holds the geometry, which depends only on the target grid and the satellite
longitude, so it is built once per grid and reused for every scene.
"""

import os

import numpy as np

R_E, R_S = 6371.0, 42164.0   # km: Earth radius, geostationary orbit radius
Y_DISC = 0.1518              # rad: half the north-south angular extent of the disc
DEG_PER_KM = 1.0 / 111.32

# NWCSAF cloud-type classes. 10 is Fractional_clouds -- sub-pixel, and deliberately NOT part of
# CT_SEMITRANSP: see decision 14 in docs/refactor_plan.md, where CLCT_contingency_frames'
# (10, 11, 12, 13, 14) was resolved in favour of the form two other notebooks already used.
CT_SNOW_ICE = (3, 4)                      # Snow_over_land, Sea_ice
CT_FRACTIONAL = (10,)                     # Fractional_clouds -- sub-pixel
CT_THIN = (11,)                           # High_semitransparent_thin_clouds
CT_SEMITRANSP = (11, 12, 13, 14, 15)      # genuinely semi-transparent; all 9-10.5 km
CT_LOW = (5, 6)                           # Very_low + Low; tops ~1.4 and ~3.1 km


def nwcsaf_file(nwcsaf_dir, t):
    return f"{nwcsaf_dir}/MSG_nwcsaf_cosmo1eqc3km_{t:%Y%m%d%H%M}.nc"


def match_slot(t, nwcsaf_dir, slot_lag):
    """The NWCSAF slot paired with model valid time `t`, or None if it is missing.

    Strict by design: the slot is always `t - slot_lag`, and if that file is missing the hour
    is dropped. Searching neighbouring slots would keep more hours at the cost of scoring some
    of them against an observation 11 min on the other side of the model time, which is the
    convention-mixing the verification explicitly warned against.
    """
    slot = t - slot_lag
    return slot if os.path.exists(nwcsaf_file(nwcsaf_dir, slot)) else None


def decode_flags(da):
    """Named boolean layers from a CF *bitmask* variable.

    Uses the file's own flag_values/flag_mask attributes rather than a hard-coded bit layout,
    and disambiguates repeated meanings by suffixing `__2`, `__3`, ...

    **Only for variables that carry `flag_mask`.** In these exports that is `ctth_method` and
    `ctth_quality`, whose flag_values are powers of two, and the bitwise test is the right one.

    `ct` and `cma` do *not* carry a mask: they are enumerated classes, where flag_values are
    1, 2, 3, ... and 0, 1. Passed here they fall back to using the values as masks, and the
    bitwise test then silently means something else -- `(ct & 1) == 1` is true for every odd
    class, not for class 1 -- while a zero-valued flag matches every pixel, since
    `(ai & 0) == 0` always holds. Select on those with `np.isin(ct, CT_...)` instead. The
    fallback is kept because it is what the notebooks did, and nothing calls it on an
    enumerated variable.
    """
    # Non-finite values are zeroed before the cast. ctth_quality is about half NaN in these
    # exports, and casting NaN to int64 is undefined -- numpy happens to give INT64_MIN, whose
    # only set bit is the sign bit, so `& mask` is 0 for every mask in these files and the
    # decoded layers come out the same either way. Measured: 0 pixels differ. The guard is
    # kept because it makes that a fact rather than a coincidence, and silences the
    # "invalid value encountered in cast" warning.
    a = np.asarray(da.values)
    ai = np.where(np.isfinite(a), a, 0).astype("int64")
    meanings = da.attrs["flag_meanings"].split()
    values = np.asarray(da.attrs["flag_values"]).astype("int64")
    masks = np.asarray(da.attrs.get("flag_mask",
                                    da.attrs.get("flag_masks", values))).astype("int64")
    out, seen = {}, {}
    for m, v, mk in zip(meanings, values, masks):
        seen[m] = seen.get(m, 0) + 1
        out[m if seen[m] == 1 else f"{m}__{seen[m]}"] = (ai & int(mk)) == int(v)
    return out


def read_grid(path, domain=None):
    """The regular lat/lon grid of an NWCSAF export: (lon, lat, dlon, dlat).

    Both the regularity and the uniform spacing are checked rather than assumed, because
    everything downstream -- the regrid weights, the parallax displacement in cells -- treats
    the grid as uniform. `dlat` is negative in these files: latitude descends.
    """
    import xarray as xr

    with xr.open_dataset(path) as ds:
        lon2 = np.asarray(ds["longitude"].values)
        lat2 = np.asarray(ds["latitude"].values)
    if lon2.ndim == 2:
        if (np.abs(lon2 - lon2[0, :]).max() > 1e-9
                or np.abs(lat2 - lat2[:, [0]]).max() > 1e-9):
            raise ValueError("2-D coordinates are not a regular lat/lon grid")
        lon, lat = lon2[0, :], lat2[:, 0]
    else:
        lon, lat = lon2, lat2
    dlon = float(np.median(np.diff(lon)))
    dlat = float(np.median(np.diff(lat)))     # negative: latitude descends
    if (np.abs(np.diff(lon) - dlon).max() > 1e-9
            or np.abs(np.diff(lat) - dlat).max() > 1e-9):
        raise ValueError("grid spacing is not uniform")
    if domain is not None:
        jx = np.where((lon >= domain[0]) & (lon <= domain[1]))[0]
        iy = np.where((lat >= domain[2]) & (lat <= domain[3]))[0]
        lon, lat = lon[jx], lat[iy]
    return lon, lat, dlon, dlat


def read_nwcsaf(path, domain=None):
    """Cloud mask plus everything needed to correct and screen it.

    `domain` is [lonW, lonE, latS, latN]; None reads the whole grid. One of the notebook
    copies accepted this argument and then ignored it, always reading the full grid. That was
    harmless there only because it passed None; honouring it is the behaviour of the other
    copy and the one the name implies.
    """
    import xarray as xr

    with xr.open_dataset(path) as ds:
        if domain is not None:
            lo1 = np.asarray(ds["longitude"].values)
            la1 = np.asarray(ds["latitude"].values)
            lo1 = lo1[0, :] if lo1.ndim == 2 else lo1
            la1 = la1[:, 0] if la1.ndim == 2 else la1
            jx = np.where((lo1 >= domain[0]) & (lo1 <= domain[1]))[0]
            iy = np.where((la1 >= domain[2]) & (la1 <= domain[3]))[0]
            sl = np.ix_(iy, jx)
        else:
            sl = (slice(None), slice(None))

        cma = np.asarray(ds["cma"].squeeze().values, dtype="float64")[sl]
        cma[cma == 255] = np.nan                       # no-op in these exports; kept defensively
        ct = np.asarray(ds["ct"].squeeze().values, dtype="float64")[sl]
        alti = np.asarray(ds["ctth_alti"].squeeze().values, dtype="float64")[sl]
        lo, hi = ds["ctth_alti"].attrs.get("valid_range", (-2000.0, 25000.0))
        alti[(alti < lo) | (alti > hi)] = np.nan

        qual = {k: v[sl] for k, v in decode_flags(ds["ctth_quality"]).items()}
        cond = {k: v[sl] for k, v in decode_flags(ds["ctth_conditions"]).items()}
        meth = {k: v[sl] for k, v in decode_flags(ds["ctth_method"]).items()}
        stat = {k: v[sl] for k, v in decode_flags(ds["ctth_status_flag"]).items()}

        t0 = str(ds["cma"].attrs.get("start_time", ""))
        t1 = str(ds["cma"].attrs.get("end_time", ""))

    return dict(cma=cma, ct=ct, alti=alti, qual=qual, cond=cond, meth=meth,
                stat=stat, start_time=t0, end_time=t1)


def geos_y_angle(lat_deg, lon_deg, sat_lon=0.0):
    """North-south geostationary viewing angle. Positive south, negative north."""
    c_lat = np.arctan(0.993243 * np.tan(np.deg2rad(lat_deg)))
    r_l = 6356.5838 / np.sqrt(1 - 0.00669438 * np.cos(c_lat) ** 2)
    dl = np.deg2rad(lon_deg - sat_lon)
    r1 = 42164.0 - r_l * np.cos(c_lat) * np.cos(dl)
    r2 = -r_l * np.cos(c_lat) * np.sin(dl)
    r3 = r_l * np.sin(c_lat)
    rn = np.sqrt(r1 ** 2 + r2 ** 2 + r3 ** 2)
    return np.arcsin(-r3 / rn)


class ParallaxGrid:
    """Per-pixel displacement rates for one target grid and satellite position.

    The displacement is towards the sub-satellite point and proportional to feature height:
    `DLAT_PER_KM` and `DLON_PER_KM` are degrees per km of height. They depend only on the grid
    and `sat_lon`, so this is built once and reused for every scene.
    """

    def __init__(self, lon, lat, dlon, dlat, sat_lon=0.0):
        self.lon, self.lat = np.asarray(lon, float), np.asarray(lat, float)
        self.dlon, self.dlat, self.sat_lon = dlon, dlat, sat_lon
        self.shape = (self.lat.size, self.lon.size)

        self.LON2, self.LAT2 = np.meshgrid(self.lon, self.lat)
        la, dlo = np.deg2rad(self.LAT2), np.deg2rad(self.LON2 - sat_lon)

        psi = np.arccos(np.cos(la) * np.cos(dlo))            # angular distance to sub-sat point
        self.VZA = np.arctan2(R_S * np.sin(psi), R_S * np.cos(psi) - R_E)
        # initial great-circle bearing from each pixel towards the sub-satellite point
        brg = np.arctan2(np.sin(-dlo), -np.sin(la) * np.cos(-dlo))

        self.DLAT_PER_KM = np.tan(self.VZA) * np.cos(brg) * DEG_PER_KM
        self.DLON_PER_KM = np.tan(self.VZA) * np.sin(brg) * DEG_PER_KM / np.cos(la)

    def scan_fraction(self, lat_deg, lon_deg):
        """Where a point sits in the north-south scan, 0 at the south edge of the disc, 1 north."""
        return float((Y_DISC - geos_y_angle(lat_deg, lon_deg, self.sat_lon)) / (2 * Y_DISC))

    def _scatter(self, mask, z_km):
        ny, nx = self.shape
        i0, j0 = np.nonzero(mask)
        lat_t = self.LAT2[i0, j0] + self.DLAT_PER_KM[i0, j0] * z_km[i0, j0]
        lon_t = self.LON2[i0, j0] + self.DLON_PER_KM[i0, j0] * z_km[i0, j0]
        i1 = np.rint((lat_t - self.lat[0]) / self.dlat).astype(int)
        j1 = np.rint((lon_t - self.lon[0]) / self.dlon).astype(int)
        keep = (i1 >= 0) & (i1 < ny) & (j1 >= 0) & (j1 < nx)
        cnt = np.zeros((ny, nx), dtype=np.int32)
        np.add.at(cnt, (i1[keep], j1[keep]), 1)
        return cnt, int((~keep).sum())

    def correct(self, sat, hsurf_km, strict_quality=False, in_domain=None):
        """Displace the mask onto true ground positions. Returns (mask, diagnostics).

        Cells that only an uncorrectable cloudy pixel could occupy become NaN -- unobserved,
        not clear.

        `strict_quality` also discards heights flagged `bad` by ctth_quality. It is off by
        default, and the reason is worth stating: not displacing a cloudy pixel is not a
        neutral act, it is equivalent to asserting the cloud top is at height zero. For a pixel
        the mask calls cloudy that is the one height it certainly is not. A `bad` retrieval is
        a poor estimate; no retrieval is a guaranteed-wrong one. In these files `bad` covers
        28% of pixels, so strict gating leaves about a third of the domain unobserved.

        `in_domain` only scopes the diagnostics; pass the ICON-coverage mask to make them
        comparable with the notebooks that reported them.
        """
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

        n_cloud, off_c = self._scatter(movable, np.where(ok_h, h_km, 0.0))
        n_clear, off_k = self._scatter(clear, hsurf_km)

        out = np.full((ny, nx), np.nan)
        out[n_clear > 0] = 0.0
        out[n_cloud > 0] = 1.0                       # cloud wins a collision

        # A cell that an uncorrectable cloudy pixel could belong to, and where no confirmed
        # cloud landed, is unknown -- even if a displaced clear pixel also landed there,
        # because nothing rules cloud out.
        n_lost, _ = self._scatter(lost, hsurf_km)
        out[(n_lost > 0) & (n_cloud == 0)] = np.nan

        if in_domain is None:
            in_domain = np.ones((ny, nx), bool)
        valid_before = np.isfinite(cma) & in_domain
        valid_after = np.isfinite(out) & in_domain
        diag = dict(
            n_movable=int(movable.sum()), n_lost=int(lost.sum()),
            gap_frac=float(1 - valid_after.sum() / max(valid_before.sum(), 1)),
            collision=int(((n_cloud > 0) & (n_clear > 0) & in_domain).sum()),
            off_grid=off_c + off_k,
            changed=float(np.nanmean((out != cma)[valid_before & valid_after])),
        )
        return out, diag


def read_target(path, domain=None):
    """`read_grid` plus the cloud mask itself: (lon, lat, dlon, dlat, cma).

    The prototype form, used where the mask is wanted alongside the grid in one read.
    """
    import xarray as xr

    with xr.open_dataset(path) as ds:
        cma = np.asarray(ds["cma"].squeeze().values, dtype="float64")
    cma[cma == 255] = np.nan
    lon, lat, dlon, dlat = read_grid(path)
    if domain is not None:
        jx = np.where((lon >= domain[0]) & (lon <= domain[1]))[0]
        iy = np.where((lat >= domain[2]) & (lat <= domain[3]))[0]
        lon, lat = lon[jx], lat[iy]
        cma = cma[np.ix_(iy, jx)]
    return lon, lat, dlon, dlat, cma
