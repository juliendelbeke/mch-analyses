"""Shared helpers for the Spin-Up-Down notebooks.

The notebooks in `scripts/` grew by copy-paste and the copies drifted; this package is where
each helper comes to live exactly once. Import from a notebook sitting in `scripts/`:

    from spinupdown.soundings import load_profiles, find_inversion_layers

See `docs/refactor_plan.md` for which families have moved and which have not, and
`scripts/tools/drift_scan.py` for what is still duplicated.
"""
