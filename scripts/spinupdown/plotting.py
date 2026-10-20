"""Shared plotting helpers.

Only what is genuinely identical across notebooks lives here. The figure builders themselves
(`clc_section_figure`, `state_section_figure`, `draw_bias_panel`, `frame_figure`) have really
diverged between notebooks -- they draw different panel grids -- and are not consolidated by
moving code; they need the notebooks merged, which is a separate step.
"""

from pathlib import Path

import numpy as np


def sym_limit(arrays, pct=99.0):
    """One symmetric colour limit shared across panels, so magnitudes stay comparable."""
    vals = np.concatenate([np.abs(a[np.isfinite(a)]).ravel() for a in arrays])
    v = np.nanpercentile(vals, pct) if vals.size else 1.0
    return v if v > 0 else 1.0


def finish(fig, name, output_dir=None, save=False, show=True, dpi=150):
    """Save a figure and/or draw it inline, then close it.

    Closing when not showing matters in the frame notebooks: a few hundred open figures is
    enough to exhaust memory part-way through a run.
    """
    import matplotlib.pyplot as plt

    if save:
        if output_dir is None:
            raise ValueError("save=True needs an output_dir")
        fig.savefig(Path(output_dir) / name, dpi=dpi, bbox_inches="tight")
    if show:
        plt.show()
    else:
        plt.close(fig)
