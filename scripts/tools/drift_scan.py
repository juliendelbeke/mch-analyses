#!/usr/bin/env python3
"""Report functions defined in more than one notebook, and whether the copies agree.

The notebooks grew by copy-paste, so the same helper exists in up to seven of them. Copies
drift: a bug gets fixed in one and not the others, a parameter is added here and dropped
there. This finds every such function and groups the copies by what they actually compute,
so a merge can be made with the divergence known rather than discovered afterwards.

    python3 scripts/tools/drift_scan.py                 # all notebooks under scripts/
    python3 scripts/tools/drift_scan.py --path scripts/legacy
    python3 scripts/tools/drift_scan.py --only remap parallax_correct
    python3 scripts/tools/drift_scan.py --diff find_inversion_layers

Comparison ignores comments, docstrings and formatting: each function is parsed and compared
as an AST dump, so a reworded docstring reads as IDENTICAL while a changed default or an
extra condition reads as DRIFT. That is the distinction that matters when deciding whether
two copies can collapse into one.

Cells that do not parse are skipped rather than failing the run -- a notebook can hold a cell
mid-edit, and the other twenty functions are still worth reporting.

Stdlib only, so the plain login-node python3 runs it - no uenv or notebook kernel needed.
"""

import argparse
import ast
import difflib
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path


def functions(nb_path):
    """{name: source} for every top-level def in a notebook's code cells."""
    out = {}
    try:
        nb = json.loads(Path(nb_path).read_text())
    except (OSError, json.JSONDecodeError) as e:
        print(f"  skipped {nb_path}: {e}", file=sys.stderr)
        return out
    for cell in nb.get("cells", []):
        if cell.get("cell_type") != "code":
            continue
        src = "".join(cell.get("source", []))
        try:
            tree = ast.parse(src)
        except SyntaxError:
            continue                      # a cell mid-edit; the rest of the notebook still counts
        lines = src.split("\n")
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out[node.name] = "\n".join(lines[node.lineno - 1:node.end_lineno])
    return out


def behaviour_key(src):
    """A hash of what the function computes, blind to comments, docstrings and layout."""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            body = getattr(node, "body", [])
            if (body and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                body.pop(0)               # drop the docstring
    return hashlib.md5(ast.dump(tree).encode()).hexdigest()[:8]


def collect(paths):
    """{function name: {notebook: source}} across every notebook given."""
    reg = defaultdict(dict)
    for p in paths:
        for name, src in functions(p).items():
            reg[name][p] = src
    return reg


def group(reg):
    """Split duplicated functions into (drifted, identical), each as (ncopies, variants, name)."""
    drifted, identical = [], []
    for name, copies in sorted(reg.items()):
        if len(copies) < 2:
            continue
        variants = defaultdict(list)
        for path, src in copies.items():
            try:
                variants[behaviour_key(src)].append(path)
            except SyntaxError:
                variants[f"unparsed:{path}"].append(path)
        entry = (len(copies), dict(variants), name)
        (identical if len(variants) == 1 else drifted).append(entry)
    return drifted, identical


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--path", default="scripts", help="directory to scan (default: scripts)")
    ap.add_argument("--recursive", action="store_true", help="include subdirectories, e.g. legacy/")
    ap.add_argument("--only", nargs="+", metavar="FN", help="report just these functions")
    ap.add_argument("--diff", metavar="FN", help="show a unified diff between variants of FN")
    args = ap.parse_args()

    root = Path(args.path)
    pattern = "**/*.ipynb" if args.recursive else "*.ipynb"
    paths = sorted(p for p in root.glob(pattern) if ".ipynb_checkpoints" not in p.parts)
    if not paths:
        sys.exit(f"no notebooks under {root}")

    reg = collect(paths)
    if args.only:
        reg = {k: v for k, v in reg.items() if k in set(args.only)}

    if args.diff:
        copies = reg.get(args.diff)
        if not copies:
            sys.exit(f"{args.diff} is not defined in any notebook under {root}")
        seen = {}
        for path, src in sorted(copies.items()):
            key = behaviour_key(src)
            if key in seen:
                base_path, base_src = seen[key]
                print(f"--- {path.name}: same behaviour as {base_path.name}")
                continue
            if seen:
                base_path, base_src = next(iter(seen.values()))
                print(f"\n{'=' * 78}")
                for line in difflib.unified_diff(base_src.split("\n"), src.split("\n"),
                                                 str(base_path), str(path), lineterm="", n=2):
                    print(line)
            seen[key] = (path, src)
        return

    drifted, identical = group(reg)

    print(f"{len(paths)} notebooks under {root}\n")
    print(f"{'function':<28} {'copies':>6} {'variants':>9}")
    print("-" * 78)
    for ncopies, variants, name in sorted(drifted, key=lambda e: (-len(e[1]), -e[0], e[2])):
        print(f"{name:<28} {ncopies:>6} {len(variants):>9}   DRIFT")
        for key, group_paths in sorted(variants.items(), key=lambda kv: -len(kv[1])):
            names = ", ".join(sorted(p.stem for p in group_paths))
            print(f"{'':<30}  [{key}] {names}")

    if identical:
        print(f"\nidentical across all copies ({len(identical)}):")
        for ncopies, _, name in sorted(identical, key=lambda e: (-e[0], e[2])):
            print(f"   {name:<28} x{ncopies}")

    total = sum(e[0] for e in drifted) + sum(e[0] for e in identical)
    print(f"\n{len(drifted)} functions with drift, {len(identical)} identical, "
          f"{total} duplicate definitions in total")
    print("Not all of these are targets. Roughly half are the one-line wrappers each notebook")
    print("keeps to bind its own config to a shared function -- they are identical across")
    print("notebooks by design. See decision 20 in docs/refactor_plan.md for what is left")
    print("duplicated on purpose and why.")


if __name__ == "__main__":
    main()
