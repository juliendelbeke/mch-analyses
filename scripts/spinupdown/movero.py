"""Reading movero's ATAB score files.

`time_scores<lt>_<PARAM>.dat` is a free-text header, then one column-name line beginning
`YYYY`, then one row per verification time. The first columns are time labels
(`YYYY MM DD hh mm ...`), the rest are scores. Missing values are coded around -0.9999E+09 and
become NaN, so they propagate visibly rather than being plotted as huge negative numbers.

The header length is not fixed, so the `YYYY` line is located rather than assumed.
"""

from pathlib import Path

import pandas as pd

MISSING_BELOW = -1e8


def read_movero_time_scores(exp_dir, param, leadtime="01"):
    """Per-hour scores for one experiment directory, indexed by verification time."""
    path = Path(exp_dir) / f"time_scores{leadtime}_{param}.dat"
    with open(path) as fh:
        lines = fh.readlines()
    i_hdr = next(i for i, line in enumerate(lines) if line.split()[:1] == ["YYYY"])
    names = lines[i_hdr].split()
    df = pd.read_csv(path, sep=r"\s+", skiprows=i_hdr + 1, names=names, header=None)
    df = df.mask(df < MISSING_BELOW)
    df["time"] = pd.to_datetime(dict(year=df["YYYY"], month=df["MM"], day=df["DD"],
                                     hour=df["hh"], minute=df["mm"]))
    return df.set_index("time").sort_index()
