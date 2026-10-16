"""Shared plotting helpers.

Only what is genuinely identical across notebooks lives here. The figure builders themselves
(`clc_section_figure`, `state_section_figure`, `draw_bias_panel`, `frame_figure`) have really
diverged between notebooks -- they draw different panel grids -- and are not consolidated by
moving code; they need the notebooks merged, which is a separate step.
"""

import numpy as np


def sym_limit(arrays, pct=99.0):
    """One symmetric colour limit shared across panels, so magnitudes stay comparable."""
    vals = np.concatenate([np.abs(a[np.isfinite(a)]).ravel() for a in arrays])
    v = np.nanpercentile(vals, pct) if vals.size else 1.0
    return v if v > 0 else 1.0
