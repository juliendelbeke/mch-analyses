"""The LETKF's vertical localisation, as the notebooks need to draw it.

The constants are the operational ones: `LV_SURF`/`LV_TOP` are `&ENKF` in `letkf_c` (identical
in 801 and 802), `P_MIN_LOC`/`P_MAX_LOC` are the code defaults echoed in the LETKF log.
"""

import numpy as np

LV_SURF, LV_TOP = 0.075, 0.5            # localisation length scale [ln p] at surface and top
P_MIN_LOC, P_MAX_LOC = 4000.0, 105000.0  # [Pa]
GC_SCALE = np.sqrt(10.0 / 3.0)           # namelist length scale -> Gaspari-Cohn length scale


def gaspari_cohn(dis, f_l):
    """Compact 5th-order polynomial: 1 at zero distance, exactly 0 beyond 2*f_l."""
    r = np.abs(np.asarray(dis, float)) / f_l
    r_safe = np.where(r > 0, r, 1.0)
    near = 1.0 + r**2 * (-5.0 / 3.0 + r * (5.0 / 8.0 + r * (0.5 - 0.25 * r)))
    far = (4.0 - 2.0 / (3.0 * r_safe) - 5.0 * r + (5.0 / 3.0) * r**2
           + (5.0 / 8.0) * r**3 - 0.5 * r**4 + (1.0 / 12.0) * r**5)
    return np.where(r <= 1.0, near, np.where(r <= 2.0, np.maximum(far, 0.0), 0.0))


def localisation_lv(p_pa):
    """Vertical localisation length scale [ln p] at pressure p_pa [Pa]."""
    return (LV_SURF + (LV_TOP - LV_SURF)
            * np.log(P_MAX_LOC / np.asarray(p_pa, float)) / np.log(P_MAX_LOC / P_MIN_LOC))


def localisation_weight(p_pa, p_obs):
    """Weight a 2 m observation at p_obs [Pa] still carries at pressure p_pa [Pa].

    `lv` is taken at the observation and held fixed up the column, which is what the LETKF
    does. CLCT_spindown_decomposition wraps this with a height-to-pressure conversion and an
    option to re-evaluate `lv` at each level; that wrapper moves here in step 4.
    """
    return gaspari_cohn(np.log(np.asarray(p_obs, float) / np.asarray(p_pa, float)),
                        localisation_lv(p_obs) * GC_SCALE)
