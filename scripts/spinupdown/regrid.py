"""Conservative regridding from ICON's native triangular mesh onto a regular lat/lon grid.

Every ICON triangle is clipped against every target cell it overlaps and weighted by the exact
overlap area:

    F(c) = sum_t A(t & c) * F(t) / sum_t A(t & c)

The weights depend only on the two static grids, so `build_weights` runs once and is cached to
disk, after which `remap` is two `bincount` calls and is reused for every field and timestep.

`check_partition_of_unity` re-validates the weights on every run, cache or not: each interior
triangle's area must be exactly partitioned among the cells it overlaps. It is restricted to
triangles fully inside the target grid, because edge triangles legitimately lose area and
triangles selected only by their bounding box contribute none -- both would pass trivially.

The weights cache at /scratch/mch/<user>/regrid_weights_icon_nwcsaf.npz is shared by several
notebooks. Point refactored code at a copy before changing anything here.
"""

import numpy as np
import shapely
import xarray as xr


def read_icon_cells(grid_file, n_expected, lon_c, lat_c, tol=1e-3, verbose=False):
    """ICON triangle vertices in degrees, validated against the field they will regrid.

    Two things are checked rather than trusted. The `*_vertices` variables carry no units
    attribute in these grid files, so radians are detected by magnitude. And the mean of each
    triangle's three vertices must land on that cell's centre, which catches both a wrong
    conversion and a vertex-to-cell mispairing.
    """
    with xr.open_dataset(grid_file) as g:
        vlon = np.asarray(g["clon_vertices"].values, dtype="float64")
        vlat = np.asarray(g["clat_vertices"].values, dtype="float64")

    if vlon.shape[0] != n_expected:
        raise ValueError(f"grid file has {vlon.shape[0]} cells, field has {n_expected}")

    if np.abs(vlat).max() <= np.pi + 1e-6:
        vlon, vlat = np.rad2deg(vlon), np.rad2deg(vlat)

    dv = max(np.abs(vlon.mean(axis=1) - lon_c).max(),
             np.abs(vlat.mean(axis=1) - lat_c).max())
    if verbose:
        print(f"vertex mean vs cell centre: max {dv:.2e} deg")
    if dv > tol:
        raise ValueError("vertices do not match the field's cell centres")
    return vlon, vlat


def triangle_polygons(vlon, vlat, sub):
    """Closed shapely polygons for the selected ICON triangles."""
    rings = np.stack([vlon[sub], vlat[sub]], axis=-1)
    rings = np.concatenate([rings, rings[:, :1, :]], axis=1)
    return shapely.polygons(rings)


def build_weights(lon, lat, dlon, dlat, vlon, vlat, min_coverage=None, verbose=True):
    """Overlap area of every ICON triangle with every target cell it touches.

    Returns (sub, ti, ci, w, coverage): the selected triangle indices, the triangle and cell
    indices of each overlap, its area, and the fraction of each target cell covered.

    `min_coverage` only affects the printed summary; it is `remap` that applies it.
    """
    ny, nx = lat.size, lon.size
    ncell = ny * nx
    hx, hy = abs(dlon) / 2, abs(dlat) / 2

    # keep only triangles whose bounding box meets the target domain
    near = ((vlon.max(axis=1) >= lon.min() - hx)
            & (vlon.min(axis=1) <= lon.max() + hx)
            & (vlat.max(axis=1) >= lat.min() - hy)
            & (vlat.min(axis=1) <= lat.max() + hy))
    sub = np.where(near)[0]

    tri = triangle_polygons(vlon, vlat, sub)

    lon2, lat2 = np.meshgrid(lon, lat)
    cells = shapely.box((lon2 - hx).ravel(), (lat2 - hy).ravel(),
                        (lon2 + hx).ravel(), (lat2 + hy).ravel())

    ti, ci = shapely.STRtree(cells).query(tri, predicate="intersects")
    w = np.empty(ti.size)
    for k in range(ti.size):
        w[k] = shapely.area(shapely.intersection(tri[ti[k]], cells[ci[k]]))
    keep = w > 0
    ti, ci, w = ti[keep], ci[keep], w[keep]

    coverage = np.bincount(ci, weights=w, minlength=ncell) / (abs(dlon) * abs(dlat))
    if verbose and min_coverage is not None:
        print(f"target cells >= {min_coverage} covered: "
              f"{(coverage >= min_coverage).sum()}/{ncell}")
    return sub, ti, ci, w, coverage.reshape(ny, nx)


def check_partition_of_unity(sub, ti, w, vlon, vlat, lon, lat, dlon, dlat,
                             tol=1e-9, verbose=True):
    """Each interior triangle's area must be exactly partitioned among its cells."""
    hx, hy = abs(dlon) / 2, abs(dlat) / 2
    want = shapely.area(triangle_polygons(vlon, vlat, sub))
    got = np.bincount(ti, weights=w, minlength=sub.size)
    interior = ((vlon[sub].min(axis=1) > lon.min() - hx)
                & (vlon[sub].max(axis=1) < lon.max() + hx)
                & (vlat[sub].min(axis=1) > lat.min() - hy)
                & (vlat[sub].max(axis=1) < lat.max() + hy))
    err = float(np.abs(got[interior] / want[interior] - 1).max())
    if verbose:
        print(f"partition of unity ({int(interior.sum())} interior triangles of {sub.size} "
              f"selected): max |sum(overlap)/area - 1| = {err:.2e}")
    if err > tol:
        raise RuntimeError("regridding weights do not partition triangle area")
    return err


def remap(values, sub, ti, ci, w, coverage, shape, min_coverage):
    """Conservative average of a native ICON field onto the target grid.

    Target cells covered by less than `min_coverage` of ICON, or reached by no finite value,
    come back NaN rather than as a partial average over whatever happened to be there.
    """
    v = np.asarray(values, dtype="float64").ravel()[sub]
    ok = np.isfinite(v[ti])
    ncell = shape[0] * shape[1]
    num = np.bincount(ci[ok], weights=w[ok] * v[ti][ok], minlength=ncell)
    den = np.bincount(ci[ok], weights=w[ok], minlength=ncell)
    out = np.full(ncell, np.nan)
    good = (coverage.ravel() >= min_coverage) & (den > 0)
    out[good] = num[good] / den[good]
    return out.reshape(shape)


def block_mean(a, k, min_frac=0.5):
    """Non-overlapping k x k block average, NaN where too few fine cells are valid.

    Used to compare model and satellite at a coarser scale than either grid: averaging many
    binary satellite pixels turns the mask into a cloud fraction, which can be compared with a
    continuous CLCT without thresholding either side.
    """
    ny, nx = a.shape
    ny2, nx2 = (ny // k) * k, (nx // k) * k
    b = np.asarray(a, dtype="float64")[:ny2, :nx2].reshape(ny2 // k, k, nx2 // k, k)
    v = np.isfinite(b)
    n = v.sum(axis=(1, 3))
    s = np.where(v, b, 0.0).sum(axis=(1, 3))
    out = np.full(n.shape, np.nan)
    ok = n >= max(1, int(np.ceil(min_frac * k * k)))
    out[ok] = s[ok] / n[ok]
    return out


def block_coord(c, k):
    """The coordinate axis that goes with `block_mean`: centre of each k-cell block."""
    n = (c.size // k) * k
    return c[:n].reshape(-1, k).mean(axis=1)
