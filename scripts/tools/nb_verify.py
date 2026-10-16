#!/usr/bin/env python3
"""Run a notebook twice -- before and after a change -- and compare what it computed.

The restructuring has to leave each notebook computing the same thing. This executes a
notebook at two git revisions, with the same configuration overrides applied to both, dumps a
named set of variables from each run, and reports the difference per array.

    # typical: HEAD (as committed) against the working tree (as edited)
    python3 scripts/tools/nb_verify.py scripts/inversion_finder.ipynb \\
        --dump results --out $SCRATCH/verify/finder

    # a heavy notebook, cut down so the round trip is minutes rather than hours
    python3 scripts/tools/nb_verify.py scripts/FG_ensemble_correlation_allhours.ipynb \\
        --dump CORR R SB_DT P_AXIS \\
        --set 'DATE_END=datetime(2025, 10, 3, 0)' \\
        --kernel polytope-demo-1007 --out $SCRATCH/verify/allhours

    # compare two existing dumps without re-running anything
    python3 scripts/tools/nb_verify.py --compare-only --out $SCRATCH/verify/allhours

Notebooks are executed through `jupyter nbconvert --execute`, as notebooks, on a real kernel.
That matters: flattening the cells into a script loses `display` and `get_ipython`, and the
failure shows up only after the expensive part has already run.

`--set NAME=EXPR` rewrites an assignment to NAME wherever it appears at the start of a line,
in any cell. Use it to shrink date ranges, station lists or member counts for the comparison;
whatever you pass is applied identically to both revisions, so the comparison stays fair.

Dumped variables may be arrays, scalars, or dicts of either (a dict is flattened to one entry
per key). Anything else is skipped with a note.

Exit status is 0 when every array matches within tolerance, 1 otherwise, so this can gate a
commit.
"""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

DUMP_CELL = '''
# ---- appended by nb_verify.py ----
import numpy as _np
_out = {}


def _store(_name, _v):
    try:
        _a = _np.asarray(_v, dtype=float)
    except (TypeError, ValueError):
        print("nb_verify: skipped", _name, "(not numeric)")
        return
    if _a.dtype.kind not in "fiub":
        print("nb_verify: skipped", _name, "(dtype", _a.dtype, ")")
        return
    _out[_name] = _a


def _walk(_name, _v, _depth=0):
    """Dicts nest: means[(stage, field, time)][experiment] -> float. Flatten all the way."""
    if isinstance(_v, dict) and _depth < 4:
        for _k, _vv in _v.items():
            _key = "|".join(map(str, _k if isinstance(_k, tuple) else (_k,)))
            _walk(_name + "|" + _key, _vv, _depth + 1)
    else:
        _store(_name, _v)


for _n in __NAMES__:
    if _n not in dir():
        print("nb_verify: MISSING", _n)
        continue
    _walk(_n, eval(_n))

_np.savez(r"__OUT__", **_out)
print("nb_verify: dumped", len(_out), "arrays to", r"__OUT__")
'''


def load_source(nb_path, ref):
    """The notebook as JSON, from a git revision or from the working tree."""
    if ref == "WORKTREE":
        return json.loads(Path(nb_path).read_text())
    out = subprocess.run(["git", "show", f"{ref}:{nb_path}"],
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def apply_overrides(nb, overrides):
    """Rewrite `NAME = ...` to `NAME = EXPR` wherever it starts a line."""
    applied = {name: 0 for name, _ in overrides}
    for cell in nb["cells"]:
        if cell.get("cell_type") != "code":
            continue
        lines = "".join(cell["source"]).split("\n")
        for i, line in enumerate(lines):
            for name, expr in overrides:
                if line.startswith(f"{name} ") or line.startswith(f"{name}="):
                    head, sep, _ = line.partition("=")
                    if sep and head.strip() == name:
                        lines[i] = f"{name} = {expr}"
                        applied[name] += 1
        text = "\n".join(lines)
        cell["source"] = [x + "\n" for x in text.split("\n")[:-1]] + [text.split("\n")[-1]]
    for name, n in applied.items():
        if n == 0:
            sys.exit(f"--set {name}: no assignment to {name} found; nothing would change")
        print(f"  override {name} applied {n}x")
    return nb


def _source(text):
    """nbformat wants one string per line, each keeping its newline.

    Splitting without keepends concatenates the lines into one, and since the first is a
    comment the whole cell silently becomes a no-op: nbconvert reports success and writes
    nothing. Keep the newlines.
    """
    return text.splitlines(keepends=True)


def prepare(nb_path, ref, names, out_npz, kernel, overrides, work):
    nb = load_source(nb_path, ref)
    if overrides:
        nb = apply_overrides(nb, overrides)
    nb["cells"].append({
        "cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
        "id": "nbverifydump",
        "source": _source(DUMP_CELL.replace("__NAMES__", repr(list(names)))
                                   .replace("__OUT__", str(out_npz))),
    })
    # The notebook normally runs with its own directory as cwd, which is what makes
    # `from spinupdown... import ...` resolve. It executes from a scratch directory here, so
    # put that directory on the path explicitly rather than relying on where we launched it.
    nb_dir = str(Path(nb_path).resolve().parent)
    nb["cells"].insert(0, {
        "cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [],
        "id": "nbverifysetup",
        "source": _source("import sys\n"
                          f"sys.path.insert(0, {nb_dir!r})\n"
                          "import matplotlib\n"
                          'matplotlib.use("Agg")\n'),
    })
    if kernel:
        nb.setdefault("metadata", {})["kernelspec"] = {
            "display_name": kernel, "language": "python", "name": kernel}
    for cell in nb["cells"]:
        cell.setdefault("id", f"c{id(cell):x}")
    path = work / f"{ref.replace('/', '_')}.ipynb"
    path.write_text(json.dumps(nb))
    return path


def execute(path, timeout):
    cmd = ["jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace",
           f"--ExecutePreprocessor.timeout={timeout}", str(path)]
    print(f"  executing {path.name} ...", flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip().split("\n")
        print("\n".join(f"    {x}" for x in tail[-25:]))
        sys.exit(f"nbconvert failed for {path.name}")
    return r


def compare(a_path, b_path, rtol, atol):
    a, b = np.load(a_path), np.load(b_path)
    ka, kb = sorted(a.files), sorted(b.files)
    ok = True
    if ka != kb:
        ok = False
        print(f"  KEYS DIFFER: only before={sorted(set(ka)-set(kb))[:8]} "
              f"only after={sorted(set(kb)-set(ka))[:8]}")
    shared = [k for k in ka if k in set(kb)]
    identical, within, outside = [], [], []
    for k in shared:
        x, y = a[k], b[k]
        if x.shape != y.shape:
            outside.append((k, "shape", x.shape, y.shape))
            ok = False
            continue
        if not (np.isnan(x) == np.isnan(y)).all():
            outside.append((k, "nan-pattern", "", ""))
            ok = False
            continue
        m = np.isfinite(x) & np.isfinite(y)
        if not m.any():
            identical.append(k)
            continue
        d = np.abs(x[m] - y[m])
        if d.max() == 0:
            identical.append(k)
            continue
        rel = (d / np.maximum(np.abs(x[m]), np.finfo(float).tiny)).max()
        (within if (d.max() <= atol or rel <= rtol) else outside).append(
            (k, "diff", d.max(), rel))
        if not (d.max() <= atol or rel <= rtol):
            ok = False

    print(f"\n  {len(shared)} arrays compared")
    print(f"    bit-identical      : {len(identical)}")
    print(f"    within tolerance   : {len(within)}   (rtol={rtol:g}, atol={atol:g})")
    print(f"    OUTSIDE tolerance  : {len(outside)}")
    for k, kind, x, y in within[:12]:
        print(f"      ~ {k:44} max abs {x:.3e}  max rel {y:.3e}")
    if len(within) > 12:
        print(f"      ... and {len(within)-12} more within tolerance")
    for k, kind, x, y in outside[:20]:
        print(f"      ! {k:44} {kind} {x} {y}")
    print(f"\n  VERDICT: {'MATCH' if ok else 'MISMATCH'}")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("notebook", nargs="?", help="path to the notebook, relative to the repo root")
    ap.add_argument("--before", default="HEAD", help="git revision for the 'before' run")
    ap.add_argument("--after", default="WORKTREE", help="revision, or WORKTREE, for 'after'")
    ap.add_argument("--dump", nargs="+", default=[], metavar="VAR",
                    help="variable names to capture from each run")
    ap.add_argument("--set", action="append", default=[], metavar="NAME=EXPR",
                    help="override an assignment in both runs, e.g. 'DATE_END=datetime(2025,10,3)'")
    ap.add_argument("--kernel", default=None,
                    help="kernelspec name, e.g. polytope-demo-1007 for the GRIB notebooks")
    ap.add_argument("--out", required=True, help="directory for the two .npz dumps")
    ap.add_argument("--timeout", type=int, default=7200, help="per-cell timeout [s]")
    ap.add_argument("--rtol", type=float, default=1e-12)
    ap.add_argument("--atol", type=float, default=0.0)
    ap.add_argument("--reuse", action="store_true",
                    help="skip a run whose dump already exists; /store reads are not free")
    ap.add_argument("--compare-only", action="store_true",
                    help="compare dumps already in --out, running nothing")
    args = ap.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    before_npz, after_npz = out / "before.npz", out / "after.npz"

    if not args.compare_only:
        if not args.notebook or not args.dump:
            sys.exit("notebook and --dump are required unless --compare-only")
        overrides = []
        for s in args.set:
            name, sep, expr = s.partition("=")
            if not sep:
                sys.exit(f"--set needs NAME=EXPR, got {s!r}")
            overrides.append((name.strip(), expr.strip()))
        # Run from the notebook's own directory: Jupyter sets the kernel's cwd there, so
        # `from spinupdown... import ...` resolves exactly as it does for a human running the
        # notebook. Executing from anywhere else would fail on the import, and would not be
        # testing what actually runs.
        nb_dir = Path(args.notebook).resolve().parent
        with tempfile.TemporaryDirectory(dir=nb_dir, prefix=".nb_verify_") as tmp:
            work = Path(tmp)
            for ref, npz in ((args.before, before_npz), (args.after, after_npz)):
                print(f"\n=== {ref} ===")
                if args.reuse and npz.exists():
                    print(f"  reusing existing {npz.name}")
                    continue
                path = prepare(args.notebook, ref, args.dump, npz, args.kernel, overrides, work)
                execute(path, args.timeout)

    if not (before_npz.exists() and after_npz.exists()):
        sys.exit(f"missing dumps in {out}")
    return 0 if compare(before_npz, after_npz, args.rtol, args.atol) else 1


if __name__ == "__main__":
    sys.exit(main())
