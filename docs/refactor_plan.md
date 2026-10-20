# Restructuring `scripts/`

Working document for the consolidation of the notebooks into a shared package plus a smaller
set of parameterised entry points. Written so the work can be picked up cold after a gap:
the state of play is the branch, plus the decisions log at the bottom of this file.

## Why

`scripts/` holds 21 notebooks that grew by copy-paste. `scripts/tools/drift_scan.py` measures
the result:

```
38 functions with drift, 46 identical, 240 duplicate definitions in total   <- at the baseline
25 functions with drift, 18 identical, 130 duplicate definitions in total   <- after step 4
```

Steps 0-4 are done; what remains is concentrated in the NWCSAF/CLCT family. Run the scanner
for the current figure rather than trusting these.

Two separate problems come out of that:

1. **Maintenance.** Changing how a cloud mask is parallax-corrected means editing five
   notebooks, and in practice that has not happened.
2. **Silent divergence.** The copies no longer agree, and the differences are not all
   cosmetic. `CT_SEMITRANSP` is `(10, 11, 12, 13, 14)` in `CLCT_contingency_frames` but
   `(11, 12, 13, 14, 15)` in `CLCT_continuous_comparison` and `CLCT_threshold_corrected` --
   a different set of NWCSAF cloud types screened, in notebooks that are read side by side.
   The three `Grib` classes had grown incompatible method signatures. `ensemble_correlation`
   had a form that mis-normalises under partial coverage. And `nearest_cell` takes its
   arguments in the opposite order from the plural `nearest_cells` beside it.

   *Correction, for anyone who read an earlier draft of this file:* it previously claimed
   `parallax_correct` in `CLCT_continuous_comparison` carried a fix that
   `CLCT_threshold_corrected` lacked. That was a misreading of the diff direction. All five
   copies carry the corrected `out[(n_lost > 0) & (n_cloud == 0)] = np.nan`; the comment
   explaining it lives in `CLCT_threshold_corrected`, which is the notebook that was said to
   be missing it. The same claim appears in commit `ca43011`'s message, which cannot be
   edited.

Problem 2 is the reason this is worth doing. The copies are *already* diverging silently, and
a shared module is what makes that impossible in future.

## Goal

- One place per concept: `scripts/spinupdown/` holds the shared helpers, notebooks import them.
- Experiments, dates, fields and domains become parameters rather than forked notebooks, so
  `_801_802` / `_801_805` / `_809` variants collapse.
- `scripts/tools/drift_scan.py` reports zero **real** duplicated bodies when the work is done.
  It will not reach zero outright: the config-binding wrappers each notebook keeps -- one line,
  delegating to the module so call sites stay unchanged -- are themselves identical across
  notebooks and count as duplicates. After step 5 the split is 27 wrappers to 80 real bodies.

`field_compare_frames.ipynb` is the template to copy: it already takes `EXP_IDS` / `FIELDS` /
`STAGES` / `DIFF_MODE`, writes to a per-run output folder, and records `run_config.json`
beside the frames.

## What "verified" means here

Not byte-identical output. Pixel and seed noise is irrelevant; what must not happen is a
notebook quietly changing *what it computes*. Three levels, cheapest first:

1. **Golden fixtures** — the shared helpers are deterministic pure functions. Pin a small real
   input per function under `tests/fixtures/`, assert the output. Runs in seconds, no `/store`
   access, so it can run after every edit. Most of the protection lives here.
2. **Fingerprints** — each notebook writes `runs/<tag>/fingerprint.json`: 10-30 summary scalars
   (`tau_star`, POD/POFD on the eval set, domain-mean bias, `n_valid_cells`, `n_scenes_used`,
   frame count, the cache `SIG` string). Compare those, not figures. JSON is small and
   committable, unlike the figures — `.gitignore` excludes `*.png` and `*.csv`, so git history
   becomes the record of which commit moved which number.
3. **Figures** — eyeballed at the end of a family, never the primary check.

Tolerances: exact for counts, shapes, indices, file lists and `SIG` strings; `rtol=1e-12` for
deterministic float paths; for bootstrap quantities compare CI *width* to a few percent rather
than values.

**Relative tolerance is the wrong metric for a bounded quantity that crosses zero.** A
correlation lives in [-1, 1], and a correlation curve passes through near-zero at the levels
where the 2 m value carries no information. An absolute difference of 4e-17 at a point where
the value is 1.8e-06 reads as a relative difference of 2.4e-11 and fails an `rtol=1e-12` gate,
while being a fraction of an ULP on the scale the number actually lives on. Pass
`--atol 1e-12` for correlations and similar bounded quantities; keep `rtol` for quantities
whose magnitude is unbounded (pressures, counts, fluxes). `nb_verify` accepts a value if
*either* bound is met.

Cache note: the `.npz` caches are keyed by a `SIG` string built from config. Asserting `SIG` is
unchanged is itself a cheap test, and protects against an accidental invalidation —
`CLCT_tau_conditions` re-reads ~4.9 TB off `/store` if its cache misses. Point refactored code
at a *copy* of `regrid_weights_icon_nwcsaf.npz`; six notebooks depend on the original.

## Rules

- **Never change behaviour and structure in the same commit.** Extract verbatim, verify, commit.
  Then resolve drift, verify, commit. Then merge notebooks, verify, commit.
- **One notebook at a time** when swapping a cell for an import, even within a family.
- **Every drift resolution gets a line in the decisions log below** before it is merged.
- **Behavioural decisions are Julien's**, not the refactorer's. Which value of
  `CT_SEMITRANSP` is correct is a question about published results, not about code.
- **Read the constant out of the notebook you are measuring.** The decision 14 impact was
  first reported at `CIRRUS_FRAC = 0.50`, which is `CLCT_continuous_comparison`'s threshold;
  `CLCT_contingency_frames`, the notebook the decision actually changes, uses 0.35. The real
  effect is twice as large: 7 of 36 hours reclassify, not 3. Third instance of the same habit
  -- asserting a number from the wrong copy -- after `parallax_correct` and `decode_flags`.
- **Verify the claim before building on it.** The `parallax_correct` story in the section
  above was asserted from a diff read in the wrong direction and then repeated for four
  steps. Diffs are directional; check which side is `---`.
- Never point a new run at an existing output directory: `savefig` truncates in place, so a
  hardlink snapshot is no protection. New runs get a new `OUT_DIR` under `$SCRATCH`.
- **The same applies to result caches, and they bite twice.** A verification run of
  `CLCT_continuous_comparison` overwrote `clct_continuous_series.npz` with its 36-hour subset.
  Recoverable, because the stored `SIG` records the narrowed settings and the next real run
  rebuilds -- but it costs that rebuild. Worse, these caches are keyed by `SIG`, which is
  identical between HEAD and the working tree: **the second run reads the first run's cache and
  computes nothing**, so the comparison passes without having compared anything. Override the
  cache path, or set it to `None`, in any `nb_verify` run. Affected: `SERIES_CACHE`
  (`CLCT_continuous_comparison`, `CLCT_contingency_frames`), `HIST_CACHE`
  (`CLCT_threshold_corrected`, `CLCT_tau_conditions`), `FIELD_CACHE` (`CLCT_tau_seasonal`).
- **When a notebook offers no numeric aggregate to compare** -- `CLCT_continuous_comparison`'s
  `SER` carries a string column, so it cannot be dumped -- verify the changed surface directly
  instead: run the old and new functions side by side on real scenes. That is stronger evidence
  than a downstream array anyway, because it isolates what actually changed.

## Verification record

Reproductions run so far, for the record. Each is "run the surviving code, compare its numbers
against the superseded code's outputs".

**Step 7, leftovers** (2026-10-20). Five functions extracted across eight notebooks; the rest
left duplicated on purpose (decision 20). Verified: `read_target` identical with and without a
domain box on two scenes, `fit_tau` identical across 9 seed/mask combinations including the
small-sample NaN path, `read_single_field` bitwise identical to the old `read_clct` on four
real GRIB files, and `ICON_to_NWCSAF` bit-identical end to end.

Where this stops. After step 7 the scanner reads 99 duplicate definitions: roughly 50 are the
config-binding wrappers the pattern deliberately creates, and the rest are bodies that are
identical but too entangled with notebook state to move -- the figure builders needing `SER`,
`EXPS` and the y-limits, the readers needing three other notebook functions. Extracting those
means either passing eight arguments at every call site or moving the notebook's state into the
module, and neither is an improvement. The duplication that mattered -- the regrid, the
parallax correction, the GRIB index, the inversion definition, the ensemble statistics -- is
gone.

**Step 6, shared series helpers** (2026-10-20). Only the provably identical helpers were
extracted; `CLCT_contingency_frames` and `CLCT_continuous_comparison` have diverged in *method*
and were left that way (decision 17). The four moved functions were checked numerically against
the notebook copies -- the movero table (144 x 76) compares equal, `read_grid` agrees with and
without a domain box, `block_mean` and `block_coord` agree on a 341x482 field with 20% NaN --
and `CLCT_contingency_frames` then reproduced bit-identically end to end.

There is a limit to the wrapper pattern, found here: `load_clct`, `observed_fraction`,
`draw_sat_bias` and `draw_movero_bias` are identical across the two notebooks but each depends
on 6-10 notebook globals, several of them functions. Wrapping them would mean a binding as long
as the function itself, which buys nothing. They are left duplicated on purpose.

**Step 5, NWCSAF / CLCT** (2026-10-20). Seven notebooks. Two verification routes were used,
because several of these notebooks have no numeric aggregate that can be dumped -- `SER` carries
a string flag column -- and because their caches are keyed by `SIG`, which is identical between
the two revisions, so a full-notebook run would have loaded its own cache and compared nothing.

| notebook | route | result |
|---|---|---|
| `ICON_to_NWCSAF` | nb_verify, 6 arrays | all bit-identical |
| `CLCT_binary_verification` | nb_verify, 3 arrays | all bit-identical |
| `CLCT_threshold_corrected` | nb_verify, 70 arrays incl. every `scan+ct+plx` histogram | all bit-identical |
| `CLCT_continuous_comparison` | 6 real slots, functions compared directly | `cma`/`ct`/`alti`/flags/corrected mask identical |
| `CLCT_contingency_frames` | nb_verify (3 arrays) + 6 real slots | identical; `CT_SEMITRANSP` changes by design, see decision 14 |
| `CLCT_tau_conditions` | 5 real slots from the year archive | flags, corrected mask and `remap` identical |
| `CLCT_tau_seasonal` | 5 real slots from the year archive | flags, corrected mask and `remap` identical |

`parallax_correct` became `ParallaxGrid.correct`, which is the one structural change in this
step: the displacement rates depend only on the target grid and the satellite longitude, so
they belong on an object built once rather than in globals a function reaches into -- which is
how all five copies worked, and why none of them could be tested.

**Step 4, GRIB index layer and section frames** (2026-10-16). Every notebook in the family
verified with `nb_verify` on the polytope kernel, frames/figures off so two runs never contend
for one output folder:

| notebook | arrays | bit-identical | within tolerance | outside |
|---|---|---|---|---|
| `field_compare_frames` | 71 | 71 | 0 | 0 |
| `clc_section_frames` | 94 | 94 | 0 | 0 |
| `clc_section_frames_801_805` | 84 | 84 | 0 | 0 |
| `CLCT_spindown_decomposition` | 408 | 400 | 8 | 0 |
| `FG_ensemble_correlation_allhours` (retrofit) | 14 | 14 | 0 | 0 |
| `FG_ensemble_correlation` (retrofit) | 268 | 268 | 0 | 0 |
| `section_frames` vs `clc_section_frames_801_805` | 101 | 101 | 0 | 0 |
| `section_frames` vs `clc_section_frames` | 91 | 91 | 0 | 0 |

Almost everything here is bit-identical, and that is the expected result: moving where bytes
are read from changes no arithmetic. Contrast step 3, where 160 of `FG_ensemble_correlation`'s
268 arrays sat *within tolerance* rather than exactly equal, because that change altered how
correlations were summed. The only inexact arrays in step 4 are the 8
`sat_frac|{801,802}|{lff,lff1,iaf,laf}` in the spindown notebook -- the only ones routed
through `saturation_qv` -- at 5.6e-17 absolute, a quarter of an ULP, from the module's explicit
`np.asarray(..., float)` letting numpy take a different path through the expression. Far too
small to flip a cell across the saturation threshold, which would have moved the fraction by
1/N = 5e-5.

`gribindex` was additionally checked against real data rather than only against itself: on
`lff2025100401` it reproduces the notebook's own index exactly -- 103 variables, 1241 messages,
identical levels and byte offsets -- with CLCT, CLCL and HSURF bit-identical over all 1 147 980
cells, and `profile[:, cells] == columns(cells)` as the invariant tying the two access paths
together.

Known issue found while verifying, not caused by the refactor: `CLCT_spindown_decomposition`
raises `IndexError` on a window containing no Payerne launch, because `obs_counts` comes back
empty and is then indexed two-dimensionally. A verification window for it has to span 00 or
12 UTC.

**Step 3, ensemble correlation** (2026-10-16). All three notebooks verified with
`scripts/tools/nb_verify.py` on the polytope kernel, windows cut to keep each round trip to
minutes:

| notebook | arrays | bit-identical | within tolerance | outside |
|---|---|---|---|---|
| `FG_ensemble_correlation_TEMP` | 48 | 42 | 6 (<=0.5 ULP) | 0 |
| `FG_ensemble_correlation_allhours` | 14 | 8 | 6 (<=2.5 ULP) | 0 |
| `FG_ensemble_correlation` | 268 | 108 | 160 (atol 1e-12) | 0 |

In every case the arrays that differ are exactly those routed through `ensemble_correlation`;
`SB_DT`, `P_AXIS`, `HOURS`, `LOC_W`, `P_SFC` and the obs/det curves come through bit-identical.
`LOC_W` being exact confirms `localisation_weight` reproduces the expression the notebooks
spelled out by hand. The differences are summation-order reassociation from taking means over
a masked subset.

**Step 2, soundings** (2026-10-16). Both notebooks extracted to flat scripts and run headless
on the login-node python3, before and after the rewiring, comparing the table each builds:

| notebook | table | rows | result |
|---|---|---|---|
| `inversion_timeseries` | `ts` | 185 | CSV byte-identical; all 5 numeric columns `max abs diff 0`, NaN patterns match |
| `inversion_finder` | `results` | 640 | CSV byte-identical; all 6 numeric columns `max abs diff 0`; full stdout report (top-25 tables, best-window search) identical |

Separately, all four `find_inversion_layers` variants were run over 640 real Payerne profiles
and agreed on `(deltaT, surface_based)` for every one.

Two notes for whoever runs the next step:

- `drift_scan.py` reporting DRIFT means *the AST differs*, which over-reports stylistic forms.
  `inversion_finder` and `inversion_timeseries` were flagged as separate variants only because
  one writes `layers = []; i = 0` and the other `layers, i = [], 0`. Always settle it with a
  behavioural comparison before concluding anything has actually diverged.
- A flattened notebook needs `display` and `get_ipython` shims, or it dies on the first cell
  that calls them -- after the expensive part has already run. Inject the table dump directly
  after the table is built, not at the end of the script.

**Step 1, movero tables** (2026-10-16). `movero_score_deviation_tables.ipynb` with
`WD = /scratch/mch/jdelbeke/movero/wd/2025_kenda_801_802_803_804_805`, extracted to a flat
script and run headless on the login-node python3 (this family needs only pandas/numpy/
matplotlib — no uenv), compared against the outputs `_801_ref` left in `scripts/figures/`:

| output | domain | result |
|---|---|---|
| `movero_deviation` | ch, sp | max abs diff `0.000e+00` |
| `movero_bias_me` | ch, sp | max abs diff `0.000e+00` |
| `movero_significant` | ch, sp | identical (string table, bootstrap seeded `20251004`) |

`movero_relative_bias_{ch,sp}.csv` exists in `scripts/figures/` but is written by **neither**
notebook — grep finds zero hits in both, and the files predate the others. Orphaned output from
a code path that no longer exists; safe to delete with the rest of the stale figures.

## Order of work

Steps 0-7 are complete. What remains duplicated is listed in decision 20 and is there on
purpose.

Smallest blast radius first, so the workflow is learned on a cheap case.

| # | family | notebooks | why this position |
|---|---|---|---|
| 0 ✅ | determinism fix | `field_compare_frames` | pre-existing bug, 2 lines, must not be confused with refactor fallout |
| 1 ✅ | movero tables | `movero_score_deviation_tables` + `_801_ref` | reads small `.dat` files, runs in seconds, no `/store`; 10 of 12 shared functions already identical |
| 2 ✅ | soundings | `inversion_finder` + `inversion_timeseries` | small, pure, drift is cosmetic |
| 3 ✅ | ensemble correlation | `FG_ensemble_correlation` + `_TEMP` + `_allhours` | moderate; `/store` reads, but a cheap station/date subset exists |
| 4 ✅ | sections and frames | `CLCT_spindown_decomposition`, `clc_section_frames` + `_801_805`, `field_compare_frames` | shared GRIB index layer; `field_compare_frames` is already the target shape |
| 5 ✅ | NWCSAF / CLCT | `CLCT_binary_verification`, `_threshold_corrected`, `_continuous_comparison`, `_contingency_frames`, `_tau_seasonal`, `_tau_conditions`, `ICON_to_NWCSAF` | last by a wide margin: most copies, worst drift, the `parallax_correct` fix, the `CT_SEMITRANSP` discrepancy, and the expensive cache |

Target module layout:

```
scripts/spinupdown/
    regrid.py      build_weights, remap, read_icon_cells, triangle_polygons, check_partition_of_unity
    nwcsaf.py      nwcsaf_file, read_nwcsaf, match_slot, parallax_correct, geos_y_angle, decode_flags
    gribindex.py   build_index, load_index, grid_lonlat, field/profile readers, nearest_cells, transect_points
    movero.py      read_total_scores, read_time_scores, read_movero_time_scores, bootstrap_ci, significance
    soundings.py   read_sounding, parse_termin, load_profiles, find_inversion_layers, surface_inversion_dt
    thermo.py      saturation_qv, temperature_from_native, relative_humidity, gaspari_cohn, localisation_*
    plotting.py    sym_limit, draw_bias_panel, add_borders, colour conventions
scripts/tools/
    drift_scan.py  duplicate/divergence report (committed)
    verify.py      fixture + fingerprint comparison (to be written at step 1)
```

## Deletions (separate from the refactor, do not mix into the same commits)

Safe now: `__pycache__/`, the four `.ipynb_checkpoints/` directories.

Candidates, each needing a yes/no:

- `legacy/depr_NWCSAF.ipynb` — 23 MB of stored output, 17 unlabelled cells. **But `CLAUDE.md`
  cites it as the derivation of the conservative regrid.** Move that derivation into
  `docs/data_treatment.md` first, then strip or delete.
- `legacy/NWCSAF_ICON.ipynb` (3.3 MB), `legacy/SatICONKENDA.ipynb` — earlier versions of the same.
- `legacy/CLCT_spindown_decomposition_20260817.ipynb` — dated snapshot of a live notebook.
- `legacy/HPBL_801_802.ipynb` — 907 kB, 114 lines, no markdown; subsumed by `legacy/CLCT_HPBL.ipynb`.
- `legacy/test_ekg_regrid.ipynb`, `legacy/depr_Inv_from_soundings.ipynb` — conclusions recorded elsewhere.
- `CLCT_tau_seasonal.ipynb` — superseded by `_tau_conditions` on its own argument; keep only if
  the "tau barely buys J" figure is still wanted.

Running `nbstripout` across the tree would cut notebook bytes by roughly 90% (the 5.5 MB, 2.0 MB
and 1.2 MB files are almost entirely stored output).

## Session protocol

Per step: propose the change and show the diff → Julien approves → run the verify → report any
number that moved → commit with the drift decision in the message. Each step is its own commit
on `refactor/scripts-package`, individually revertable. If a verify comes back dirty, stop and
classify before continuing.

Baseline: tag `refactor-baseline` on `fa3ff23`, branch `refactor/scripts-package`.

### A note on decisions 15 and the `parallax_correct` claim

Two findings in this log were originally written up as pre-existing divergence between the
notebooks, and both were wrong in the same direction -- asserted from reading one diff rather
than checking every copy.

- `parallax_correct`: claimed one notebook carried a fix another lacked. All five carry it.
- `decode_flags`: claimed four notebooks cast NaN directly. All five guard against it; the
  unguarded version was introduced by this refactor and then "discovered" as a divergence.

The working rule that comes out of it: **when the module disagrees with a notebook, assume the
module is wrong until shown otherwise.** The notebooks have been run against real data for
months; the module was written last week. And check all N copies with the scanner before
calling anything drift -- `drift_scan.py --diff` shows one pair at a time, which is how both
of these got through.

## Decisions log

One entry per resolved drift. `PROPOSED` means awaiting Julien; `AGREED` means merged.

| # | function / item | variants | resolution | numeric impact | status |
|---|---|---|---|---|---|
| 1 | `version_dir` (movero) | hardcoded `FG-det_ch` vs discovered `MODEL_STEM` | adopt discovered | none — `MODEL_STEM` resolves to `FG-det_ch` for these runs | AGREED |
| 2 | `check_sample_sizes` (movero) | verbose print + `return n` vs compact print | adopt compact; return value is unused at both call sites | none — print formatting only | AGREED |
| 3 | `movero_score_deviation_tables_801_ref.ipynb` | whole notebook | deleted; the auto-discovering notebook is a strict superset. `PARAMS_WANTED` is character-identical to the old hardcoded `PARAMS`, and `discover()` filters it to what is on disk. Reproduce with `WD = .../2025_kenda_801_802_803_804_805` | **none, verified**: all six CSVs reproduce at `max abs diff = 0`, including the bootstrap significance tables | AGREED |
| 5 | `find_inversion_layers` | 4 variants over 5 notebooks: DataFrame vs array input, and three different sets of returned keys | unify on the array form returning the union of keys (`mean_gradient` is load-bearing — `inversion_finder` writes `surface_gradient`/`elevated_gradient` from it). Thresholds stay in each notebook and are passed explicitly; `MISSING_VALUE`/`TERMIN_FMT` move into the module as DWH facts | **none, verified**: all four agree on 640 real profiles; both notebooks' tables reproduce byte-identically | AGREED |
| 6 | GRIB index layer: `build_index`, `load_index`, `file_path`, `grid_lonlat`, `Grib` | 6 copies | consolidated into `spinupdown.gribindex`; `cache_dir` becomes an explicit argument rather than a module global, since the index is keyed by (name, size, mtime) and silently rebuilds if pointed elsewhere | **none, verified**: bit-identical across all six notebooks | AGREED |
| 7 | `load_index` explicit `os.path.exists` check | present in one copy, absent in another | kept, though redundant — `os.stat` raises the same `FileNotFoundError`. Naming the path is worth a line when a worker fails on one cycle in a hundred | none | AGREED |
| 8 | great-circle helpers (`destination`, `initial_bearing`, `_unit_xyz`, `nearest_cells`, `transect_points`) | identical ×3 | moved to `spinupdown.geometry` | none | AGREED |
| 9 | singular `nearest_cell` (FG_ensemble_correlation) | argument order `(lon, lat, lat0, lon0)` — target latitude first — and returns `(index, distance_km)` | **deliberately NOT moved.** A same-named function with the opposite argument order would silently swap lat/lon at that call site and pick the wrong cell | none yet | **DEFERRED** — reconcile when FG's file-reading layer moves |
| 10 | `Grib` class API | genuinely diverged: `profile()`/`field()` vs FG's `columns(name, levels, cells)` vs `_allhours`' single-cell `column()` | widened to the union — `columns()` added, `field()` gains an optional level, both backwards compatible | **none, verified** against verbatim copies of all three notebook classes | AGREED |
| 11 | `localisation_weight` in `CLCT_spindown_decomposition` | module form takes pressures and holds `lv` at the observation; this one takes height above station, converts through `SCALE_HEIGHT`, and carries the `LV_AT_EACH_LEVEL` switch | **kept in the notebook**, rebuilt on the module's `gaspari_cohn`/`localisation_lv`. At the configured `False` the two agree, but importing the pressure form would have dropped the switch and with it the alternative curve the markdown discusses | none | AGREED |
| 12 | RH unit at the section-notebook call sites | module returns a fraction (see decision on `thermo.relative_humidity`); this family labels RH in percent | `100.0 * QV / saturation_qv(...)` stays at the call site, where the unit is visible | none | AGREED |
| 13 | `clc_section_frames` + `_801_805` | two forks generalised in opposite directions | merged into `section_frames.ipynb`; the `_801_805` copy is a structural superset so it becomes the base. Panel-title styling was *not* a generalisation — it would have restyled the 801/809 frames — so it is now `PANEL_TITLE_KW`/`STATE_PANEL_TITLE_KW` and either look is reproducible from config | **none, verified** against both originals before deleting them (101/101 and 91/91 bit-identical) | AGREED |
| 14 | `CT_SEMITRANSP` | `(10,11,12,13,14)` in `CLCT_contingency_frames` vs `(11,12,13,14,15)` in `CLCT_continuous_comparison` and `CLCT_threshold_corrected` | **`(11,12,13,14,15)`.** Confirmed against the product's own `flag_meanings`: classes 11-15 are exactly those named `High_semitransparent_*`, 10 is `Fractional_clouds`. `CLCT_contingency_frames` was wrong | **measured over 36 scenes**: `ct_semitransp` falls from a mean of 0.328 to 0.230. Class 10 is 9.8% of cloudy pixels and is the whole shift; class 15 occurs in 0.00%. At `CLCT_contingency_frames`' own `CIRRUS_FRAC = 0.35` the CIRRUS flag fires on **7 scenes instead of 14 — 7 of 36 hours reclassify (19%)**. Frames from that notebook change | AGREED |
| 15 | `decode_flags` NaN handling | **none — there was no drift.** All five notebook copies zero non-finite values before the int64 cast | no change. The unguarded form was introduced *by this refactor* when the module was written from a partial reading of the diff, and reverted once the `invalid value encountered in cast` warning exposed it | **CORRECTED** — see the note below |
| 16 | `read_nwcsaf` `domain` argument | `CLCT_contingency_frames`' copy accepts `domain` and never uses it, always reading the full grid | take `CLCT_threshold_corrected`'s, which honours it, along with its extra `qual`/`stat`/timestamps | none in practice — `CLCT_contingency_frames` passes `DOMAIN = None`, so it never exercised the ignored path | AGREED |
| 17 | `trust_flag` (`contingency` vs `continuous`) | `continuous_comparison`'s STRATUS test uses `f_dark_px` and `ct_low` — NWCSAF's own low-cloud classification; `contingency_frames`' uses `obs_mean` and `alti_mean`, i.e. how *much* cloud there was | **left diverged, deliberately.** The newer form avoids contaminating the flag with the quantity it is meant to validate against, but adopting it would change `contingency_frames`' STRATUS flags on top of the CIRRUS change from decision 14 | none — neither notebook touched | **OPEN** — revisit if the two notebooks are ever merged |
| 18 | `contingency` / `continuous` shared helpers | 8 functions identical, 6 genuinely diverged | extract only the identical ones: `read_movero_time_scores` (→`movero.py`), `read_grid` (→`nwcsaf.py`), `block_mean`/`block_coord` (→`regrid.py`). `load_clct`, `observed_fraction`, `draw_sat_bias` and `draw_movero_bias` are identical too but stay put: each needs 6-10 notebook globals, so a wrapper would be as long as the function | **none, verified** numerically against the notebook copies, plus `CLCT_contingency_frames` bit-identical end to end | AGREED |
| 19 | the leftovers | 58 real duplicated bodies remained after step 6 | extracted the five that are cleanly separable: `chars` (0 globals) → `feedback.py`, `read_target` (0) → `nwcsaf.py`, `finish` (3 config scalars) → `plotting.py`, `fit_tau` (5 scalars) → a new `verification.py`, `read_clct` → `gribindex.read_single_field`. `finish` had two variants -- the FG trio only show, the spindown one also saves -- and the module's `save`/`show` arguments cover both | **none, verified**: `read_target` identical with and without a domain box, `fit_tau` identical across 9 cases including the small-sample NaN path, `read_single_field` bitwise identical to `read_clct` on 4 real GRIB files, `ICON_to_NWCSAF` bit-identical end to end | AGREED |
| 20 | the rest of the leftovers | `draw_bias_panel` ×3, `read_obs` ×2, `member_profile` ×2, `clc_field` ×2, `draw_frame` ×3, `hour_stats` ×2 and the 2-3 line path builders (`icon_file` ×4, `frame_path` ×3, `kenda_file`, `member_path`, `det_path`) | **left duplicated, deliberately.** Each of the large ones needs 7-9 notebook globals, several of them functions, so the wrapper would be as long as the body. The path builders are 2-3 lines of notebook-specific template where a module plus a wrapper costs more than it saves | none — nothing touched | AGREED |
| 4 | `field_compare_frames` RNG seed | `hash((stage, field))` is salted per process by `PYTHONHASHSEED` | replaced with `zlib.crc32`, commit `ca43011`..`HEAD` | the notebook could not reproduce its own output before; now it can. Subsample draws change once, on the next run, and the panel colour limits with them — the underlying fields do not | AGREED |
