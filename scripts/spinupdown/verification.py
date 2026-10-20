"""Scores for comparing a continuous forecast against a binary observation.

`fit_tau` sweeps a CLCT threshold and picks the one maximising Youden's J = POD - POFD. It
reports the plateau as well as the maximum, because J is typically flat near its peak: a tau
quoted without the range of near-equal values overstates how well determined it is.
"""

import numpy as np


def fit_tau(clct, obs_i8, in_domain, taus, bin_per_pct, plateau_tol=0.01,
            mask=None, min_valid=1000):
    """tau maximising J = POD - POFD, plus the plateau of near-equal values.

    `obs_i8` is the binary observation as small integers, with negatives meaning "not
    observed"; `clct` is the continuous forecast in percent. Returns a dict with tau, J, POD,
    POFD, the plateau bounds (lo, hi), the observed cloudy fraction and the sample size.

    Fewer than `min_valid` usable cells returns NaNs rather than a number computed from too
    little: a threshold fitted on a few hundred cells is noise.
    """
    nbin = len(taus)
    base = in_domain if mask is None else (in_domain & mask)
    valid = base & (obs_i8 >= 0) & np.isfinite(clct)
    if valid.sum() < min_valid:
        return dict(tau=np.nan, J=np.nan, pod=np.nan, pofd=np.nan,
                    lo=np.nan, hi=np.nan, obs_frac=np.nan, n=int(valid.sum()))

    b = np.clip(np.floor(np.where(np.isfinite(clct), clct, 0.0) * bin_per_pct),
                0, nbin - 1).astype(int)[valid]
    o = obs_i8[valid] == 1
    hc = np.bincount(b[o], minlength=nbin).astype(np.int64)
    hk = np.bincount(b[~o], minlength=nbin).astype(np.int64)

    # POD/POFD at threshold tau are the fractions at or above it, so the cumulative sums run
    # from the top bin down.
    pod = np.cumsum(hc[::-1])[::-1] / max(hc.sum(), 1)
    pofd = np.cumsum(hk[::-1])[::-1] / max(hk.sum(), 1)
    j = pod - pofd
    k = int(np.argmax(j))
    plateau = taus[j >= j[k] - plateau_tol]
    return dict(tau=float(taus[k]), J=float(j[k]), pod=float(pod[k]),
                pofd=float(pofd[k]), lo=float(plateau.min()), hi=float(plateau.max()),
                obs_frac=float(o.mean()), n=int(valid.sum()))
