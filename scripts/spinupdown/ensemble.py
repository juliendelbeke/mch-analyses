"""Correlation statistics across ensemble members, and their effective sample size."""

import numpy as np


def ensemble_correlation(x, y):
    """Correlation between a per-member scalar `x` and each column of `y` (members, levels).

    Pairwise-complete: for each column, members where either side is non-finite are dropped
    from *both* sides before the correlation is formed, and a column left with fewer than
    three members returns NaN.

    The three notebook copies this replaces did it two other ways. Two used plain `mean`/`sum`,
    which returns NaN for a whole column if any single member is missing there. One used
    `np.nanmean`/`np.nansum`, which drops NaN members from the covariance and from
    `sum(ya**2)` but leaves `sum(xa**2)` summing over every member -- a denominator that no
    longer matches its numerator, so the correlation comes out too low. With half the members
    missing it reported 0.54 where the pairwise-complete value is 0.73.

    Neither mattered in practice: `to_grid` interpolates all members onto the pressure grid
    through one shared observation-pressure axis, so a level is missing for every member or
    for none. Measured over 121 launches x 2 variables -- 15 972 columns of 40 members --
    15 958 were fully covered, 14 were entirely NaN, and none were partially covered. All
    three forms therefore agree on the data as it exists; this one also stays correct if a
    member ever does drop out at a single level.
    """
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    out = np.full(y.shape[1], np.nan)
    finite_x = np.isfinite(x)
    for k in range(y.shape[1]):
        m = finite_x & np.isfinite(y[:, k])
        if m.sum() < 3:
            continue
        a = x[m] - x[m].mean()
        b = y[m, k] - y[m, k].mean()
        denom = np.sqrt((a ** 2).sum() * (b ** 2).sum())
        if denom > 0:
            out[k] = (a * b).sum() / denom
    return out


def mean_r(c_arr):
    """Mean correlation over cycles, in z space - averaging r understates strong values.

    Levels NaN at every cycle (QC where no member has cloud) stay NaN, quietly.
    """
    z = np.arctanh(np.clip(c_arr, -1 + 1e-9, 1 - 1e-9))
    allnan = np.all(np.isnan(z), axis=1)
    out = np.full(z.shape[0], np.nan)
    out[~allnan] = np.tanh(np.nanmean(z[~allnan], axis=1))
    return out


def effective_n(series):
    """Independent-sample count of an autocorrelated series, from its lag-1 correlation."""
    x = np.asarray(series, float)
    x = x[np.isfinite(x)]
    n = x.size
    if n < 4:
        return float(max(n, 1))
    a, b = x[:-1] - x[:-1].mean(), x[1:] - x[1:].mean()
    denom = np.sqrt((a ** 2).sum() * (b ** 2).sum())
    rho = float((a * b).sum() / denom) if denom > 0 else 0.0
    rho = min(max(rho, 0.0), 0.99)          # negative rho would inflate N; do not let it
    return float(n * (1.0 - rho) / (1.0 + rho))
