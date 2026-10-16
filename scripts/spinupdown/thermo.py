"""Thermodynamics shared by the notebooks. ICON's constants, so derived fields match the model."""

import numpy as np

R_D, CP_D, P0 = 287.06, 1004.709, 100000.0   # ICON's values
KAPPA = R_D / CP_D                           # ~0.2857, so kappa/(1-kappa) = 0.4


def saturation_qv(t_k, p_pa):
    """Saturation specific humidity from temperature [K] and pressure [Pa] (Tetens, over water)."""
    t_c = np.asarray(t_k, float) - 273.15
    e_s = 611.2 * np.exp(17.62 * t_c / (243.12 + t_c))
    return 0.622 * e_s / np.clip(np.asarray(p_pa, float) - 0.378 * e_s, 1.0, None)


def relative_humidity(t_k, p_pa, qv):
    """RH [%] from temperature [K], pressure [Pa] and specific humidity [kg/kg]."""
    return 100.0 * np.asarray(qv, float) / saturation_qv(t_k, p_pa)


def temperature_from_native(theta_v, den, qv):
    """T [K] and p [Pa] from THETA_V, DEN and QV.

    The condensate term of the virtual temperature (q_c + q_i + q_r + q_s + q_g) is dropped:
    it is order 1e-5 against 0.608*q_v ~ 5e-3, three orders of magnitude below the moisture
    term beside it.
    """
    exner = (den * R_D * theta_v / P0) ** (KAPPA / (1.0 - KAPPA))
    t_v = theta_v * exner
    p = P0 * exner ** (1.0 / KAPPA)
    return t_v / (1.0 + 0.608 * qv), p
