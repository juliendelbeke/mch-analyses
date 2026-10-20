"""Fast selective reading of ICON GRIB output.

A cycle's file holds 1200-1500 messages and a notebook typically wants ~170 of them. These
helpers index the file by header only -- recording where each message sits without decoding
any values, about 1.3 s per file against ~14 s for a full earthkit scan -- then read the
wanted messages by byte offset, so the cost tracks what is asked for rather than the file
size. The index is cached on disk, keyed by (name, size, mtime), so a regenerated file
invalidates its own entry.

`cache_dir` is an explicit argument rather than a module global: each notebook keeps its own
cache directory, and pointing one of them at a different directory would silently force a full
rebuild.

    from spinupdown.gribindex import Grib, file_path

    p = file_path("801", "lff", t, "/store_new/.../ICON_TST/{exp}", "25")
    g = Grib(p, CACHE_DIR)
    clct = g.field("CLCT")
    levels, t_prof = g.profile("T", levels=range(40, 81))

`eccodes` must be imported before `earthkit.data` for the native libraries to resolve, which
is why this module imports it at the top rather than inside the functions that use it.
"""

import os
import pickle
from pathlib import Path

import eccodes            # before earthkit.data: fixes native library resolution
import earthkit.data as ekd
import numpy as np

# grid_lonlat memoises per cache directory; all files of one experiment share a grid.
_GRID_CACHE = {}


def file_path(exp_id, stage, time, base_dir_tmpl, year_suffix):
    """Path to one cycle's file.

    stage: "lff"/"iff" (first-guess archive) or "inc"/"iaf"/"laf" (analysis archive).
    """
    base = base_dir_tmpl.format(exp=exp_id)
    sub = ("FG" if stage in ("lff", "iff") else "ANA") + year_suffix
    return os.path.join(base, sub, "det", f"{stage}{time:%Y%m%d%H}")


def build_index(path):
    """shortName -> [(level, byte offset, byte length), ...], sorted by level.

    Headers-only pass: records where each message sits without decoding any values.
    """
    index = {}
    with open(path, "rb") as f:
        while True:
            h = eccodes.codes_grib_new_from_file(f, headers_only=True)
            if h is None:
                break
            index.setdefault(eccodes.codes_get(h, "shortName"), []).append(
                (eccodes.codes_get_long(h, "level"),
                 eccodes.codes_get_message_offset(h),
                 eccodes.codes_get_long(h, "totalLength")))
            eccodes.codes_release(h)
    for entries in index.values():
        entries.sort()          # index 0 = highest level requested, last = nearest the ground
    return index


def load_index(path, cache_dir):
    """build_index, cached on disk under cache_dir.

    The explicit existence check is kept from the notebook copies: os.stat would raise
    FileNotFoundError on its own, but naming the path in the message is worth the line when a
    worker fails on one cycle out of a hundred.
    """
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    cache_dir = Path(cache_dir)
    stat = os.stat(path)
    cached = cache_dir / f"{Path(path).name}_{stat.st_size}_{stat.st_mtime_ns}.pkl"
    if cached.exists():
        with open(cached, "rb") as fh:
            return pickle.load(fh)
    index = build_index(path)
    tmp = cached.with_suffix(f".tmp{os.getpid()}")   # unique + atomic: workers run in parallel
    with open(tmp, "wb") as fh:
        pickle.dump(index, fh, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, cached)
    return index


def grid_lonlat(path, cache_dir):
    """Cell longitudes and latitudes, cached in an .npz under cache_dir.

    ecCodes cannot expand this unstructured grid's coordinates (the "latitudes" key raises),
    so one field goes through earthkit. All files share the same grid.
    """
    key = str(cache_dir)
    if key in _GRID_CACHE:
        return _GRID_CACHE[key]
    npz = Path(cache_dir) / "icon_grid_lonlat.npz"
    if npz.exists():
        z = np.load(npz)
        grid = (z["lon"], z["lat"])
    else:
        xa = ekd.from_source("file", path).to_fieldlist()[0].to_xarray()
        grid = (xa["longitude"].values, xa["latitude"].values)
        np.savez(npz, lon=grid[0], lat=grid[1])
    _GRID_CACHE[key] = grid
    return grid


class Grib:
    """One GRIB file, indexed by variable name, decoding only the messages asked for."""

    def __init__(self, path, cache_dir):
        self.path = path
        self.cache_dir = cache_dir
        self.index = load_index(path, cache_dir)

    def _read(self, entries):
        values = []
        with open(self.path, "rb") as f:
            for _, offset, length in entries:
                f.seek(offset)
                h = eccodes.codes_new_from_message(f.read(length))
                values.append(eccodes.codes_get_values(h))
                eccodes.codes_release(h)
        return np.array([e[0] for e in entries]), np.stack(values)

    def profile(self, short_name, levels=None):
        """Multi-level field -> (levels, array of shape (n_levels, n_cells)).

        `levels` filters before anything is decoded, halving the read and the memory.
        """
        entries = self.index[short_name]
        if levels is not None:
            want = {int(lev) for lev in levels}
            entries = [e for e in entries if e[0] in want]
        return self._read(entries)

    def columns(self, short_name, levels, cells):
        """Selected grid cells over selected levels -> (levels, array (n_levels, n_cells)).

        A message holds a whole field, so extra cells cost nothing beyond the indexing: the
        decode has already happened. This is why four stations are no dearer than one.

        `cells` may be a scalar; the result keeps its cell axis either way, so a single-cell
        read is `columns(name, levels, cell)[1][:, 0]`.
        """
        cells = np.atleast_1d(cells)
        want = {int(lev) for lev in levels}
        entries = [e for e in self.index[short_name] if e[0] in want]
        out = np.empty((len(entries), cells.size))
        with open(self.path, "rb") as f:
            for i, (_, offset, length) in enumerate(entries):
                f.seek(offset)
                h = eccodes.codes_new_from_message(f.read(length))
                out[i] = eccodes.codes_get_values(h)[cells]
                eccodes.codes_release(h)
        return np.array([e[0] for e in entries]), out

    def field(self, short_name, level=None):
        """Whole field at one level -> values over all cells.

        `level` selects which message; without it the first indexed level is taken, which for
        a genuinely single-level field is the only one.
        """
        entries = self.index[short_name]
        if level is not None:
            entries = [e for e in entries if e[0] == level]
        return self._read(entries[:1])[1][0]

    @property
    def lonlat(self):
        return grid_lonlat(self.path, self.cache_dir)


def read_single_field(path, short_name, n_expected=None):
    """One GRIB message by shortName, as float64 with missing values as NaN.

    Searching by shortName rather than by message index is deliberate: the index is not stable
    across a year of files -- CLCT sits at 1381 of 1419 in January and 1375 of 1417 in July --
    so a hardcoded offset would be a silent seasonal corruption. More than one matching
    message, or none, is an error rather than a quietly taken first hit.

    Verified bitwise identical to earthkit's to_xarray path.
    """
    import eccodes

    found = None
    with open(path, "rb") as f:
        while True:
            gid = eccodes.codes_grib_new_from_file(f)
            if gid is None:
                break
            if eccodes.codes_get(gid, "shortName") == short_name:
                if found is not None:
                    eccodes.codes_release(gid)
                    raise RuntimeError(f"more than one {short_name} message in {path}")
                eccodes.codes_set(gid, "missingValue", np.nan)
                found = eccodes.codes_get_values(gid).astype("float64")
            eccodes.codes_release(gid)
    if found is None:
        raise RuntimeError(f"no {short_name} message in {path}")
    if n_expected is not None and found.size != n_expected:
        raise RuntimeError(f"{path}: {found.size} values, expected {n_expected}")
    return found
