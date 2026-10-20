"""Helpers for the KENDA feedback files (ekf*.nc)."""


def chars(var, i):
    """One fixed-width character row of a netCDF char array, as a stripped str.

    The rows are NUL-padded and occasionally carry trailing junk, so the NULs are removed
    rather than merely stripped from the ends.
    """
    return b"".join(var[i].tobytes().split(b"\x00")).decode("utf8", "ignore").strip()
