# NWCSAF as a second ground truth, next to MOVERO

**Why a second truth at all.** MOVERO verifies ICON/KENDA CLCT against the Swiss surface network —
point observers, looking up, reporting in octa. It is the operational reference and the series this
project's spin-up/spin-down signal was first seen in. But it is one instrument with one set of error
modes, and a bias that is partly an *observation* artefact would be invisible in it. NWCSAF on MSG is
genuinely independent: a geostationary imager looking down, 3 km pixels, continuous areal coverage,
completely different failure modes. Where the two agree, the bias is in the model. Where they diverge,
the divergence is itself informative — and locating those situations is the fifth section below.

Getting a satellite cloud mask onto the same footing as a station-based octa bias is not free. The five
sections below are the work that makes the comparison legitimate, each one fixing one specific way the
two instruments do not line up.

---

## 1. Parallax correction

MSG sees Switzerland at a viewing zenith angle of ~54°, so `tan(vza) ≈ 1.4`: a cloud top at height `z`
is reported about `1.38 z` away from the ground point it actually sits over — **3–4 grid cells** for
high cloud, essentially due south with a small westward component. Uncorrected, this is a systematic
spatial displacement of the observation, not noise, and it inflates disagreement everywhere a cloud
edge crosses the domain.

**What is done** (`CLCT_threshold_corrected.ipynb` §2, §4): each pixel is displaced per-pixel, from its
own geometry, back onto the ground point it belongs to — and the mask is then *rebuilt by scattering*
pixels into the cells they land in, rather than shifting the field wholesale.

| pixel class | treatment |
|---|---|
| cloudy, usable `ctth_alti` | move `tan(vza) · z` toward the sub-satellite point |
| clear | move `tan(vza) · HSURF` — at 2.5 km Alpine terrain that is ~3.5 km, a **full grid cell**, and systematic |
| cloudy, no reliable height (~9%) | **not placed at all** → NaN |

Two consequences a field-shift implementation hides, both reported per timestep:

- **Gaps.** A ground cell can receive no pixel — it was hidden behind displaced cloud. It is genuinely
  *unobserved* and stays NaN; it is never filled with a neighbour. In the frame figures these cells are
  drawn in amber, so the reader sees which part of the domain the satellite could not resolve instead of
  being handed a complete-looking field.
- **Collisions.** A cell can receive both a displaced cloudy and a displaced clear pixel. **Cloud wins**
  — if any line of sight over that ground point held cloud, the column is cloudy.

**Deliberate conservatism.** Guessing a height for the ~9% without a retrieval would manufacture exactly
the signal being measured. `ctth_quality` gates the *correction*, not the mask — a bad height would
displace real cloud to the wrong place, which is worse than not moving it. Strict gating is expensive:
28% of pixels carry a `bad` height flag and strict gating leaves about a third of the domain unobserved,
so the correction ladder (§9 of that notebook) carries both variants and the choice stays visible.

**Sign trap.** The NWCSAF target grid's latitude axis **descends**. Absolute values are used for cell
sizes, the signed value for index arithmetic — getting that backwards flips the displacement north/south,
i.e. doubles the very error the correction exists to remove.

---

## 2. Other quality screening — snow, and what the files do *not* carry

The intended approach — screen the mask by its own confidence — **is not possible with these files.**
The satpy-resampled exports carry `cma`, `ct`, `ctth_alti/pres/tempe` and the CTTH flag variables, but
**no `cma_quality` and no `cma_conditions`**. The cloud mask arrives as a bare 0/1 field with no
confidence attached. The `ctth_*` flags qualify the *height* retrieval, so they gate the parallax
correction (§1), not the mask.

Screening of the mask therefore goes through the **`ct` cloud-type** product instead, and the rule is
narrow on purpose:

- **Dropped: snow/ice cloud types only.** There the mask may be genuinely *wrong* — snow-covered Alpine
  terrain and low cloud are hard to separate, especially without visible channels. The `class:snow_ice`
  stratum is almost entirely clear in the mask, which is the symptom.
- **Kept: fractional cloud and thin/high semi-transparent cirrus.** These are real detections of real
  partial cloud. Discarding them would be discarding signal, not noise.

What this costs, stated plainly: the screened `tau*` answers *"what threshold best separates cloud MSG
can see confidently?"* — a slightly different question from the unscreened one. The correction ladder
refits under each screening state so the shift is attributable, and the excluded cells are measurably
**1.4× as cloudy** as the ones kept, so screening changes sample composition and not only sample size.

A **detectability** limit runs the other way and is handled separately: MSG cannot see optically thin
cloud, and NWCSAF says so itself (`Fractional_clouds`, `High_semitransparent_thin`,
`Too_thin_clouds_no_reliable_method`). ICON's CLCT counts that cloud regardless. The model-side
complement — CLCT recomputed with optically undetectable layers removed — is computed as a separate
configuration, **not** as another rung on the observation ladder: it changes the forecast variable, so
its optimum is a threshold on a different field and is not commensurate with the others. Only its **J**
is comparable.

Illumination (`day` / `twilight` / `night`) also comes from `ctth_conditions`, replacing a hand-rolled
solar zenith angle — the satellite's own flag, which is what actually governs which test sequence ran.

Flag layouts are decoded from each file's own `flag_values`/`flag_mask` attributes, never hard-coded.

**If the mask's own confidence ever matters,** it must be re-extracted from NWC SAF with the CMA
ancillary variables retained — the same re-extraction that would recover the dropped global metadata
(`nominal_product_time`, `time_coverage_*`) noted in `conventions.md`.

---

## 3. Regridding

ICON lives on a native triangular mesh; NWCSAF arrives on a regular 341×482 lat/lon box at
0.0388° × 0.0270° (~2.97 × 3.00 km), 1.08 W–17.58 E, 41.91 N–51.09 N, latitude **descending**.

**CLCT is a fraction, so the remap must conserve cloud area — this is not interpolation.** Every ICON
triangle is clipped against every NWCSAF cell it overlaps and weighted by the exact overlap area;
`remap()` then reduces to two `bincount` calls. The weight cache is shared across all the CLCT
notebooks and is never rebuilt per-notebook. `check_partition_of_unity()` re-validates on every run,
cache or not — a silently corrupt weight set would bias every number downstream.

Nearest-neighbour / linear cases elsewhere in the repo use `earthkit.geo.grids.regrid`; the
conservative area-weighted path is hand-rolled, with the derivation in
`scripts/legacy/depr_NWCSAF.ipynb`.

**Coarsening, where it appears, is symmetric.** In `CLCT_continuous_comparison.ipynb` both fields are
block-averaged with the *same* operator from the *same* validity mask: `COARSEN = 5`, i.e. **5×5 blocks,
~15 km** (`MIN_BLOCK_FRAC = 0.5`). A coarse cell can take 26 distinct observed values — the quantisation
floor of the method. (The notebook prose still says 3×3 in places; the code is 5.) Coarsening only the
observation would compare a smoothed field against a point forecast and bias every variance-sensitive
score — it would make ICON look spuriously too extreme.

**No time averaging.** Averaging the satellite over ±15 min was considered and rejected: ICON writes
hourly and CLCT is instantaneous, so the model cannot be coarsened to match, which breaks the symmetry
above. The effective smoothing would also be `wind × 30 min` along the flow — flow-dependent and
anisotropic, so different days would get silently different smoothing.

(Time matching — satellite slot `T−15min` ↔ model hour `T`, verified, derived at runtime — is
documented in full in [conventions.md](conventions.md) and not repeated here.)

---

## 4. `tau`: day/night, seasonal, conditional, and the scene-wise benchmark

Binarising a continuous CLCT field against a binary mask requires a threshold `tau`. The question this
strand answers is **how much does `tau` move, and does moving it with it actually buy anything?**

### The progression

| notebook | axis | finding |
|---|---|---|
| `CLCT_threshold_corrected.ipynb` | day vs night, one week | day **66%**, night **77%**; pooled 71% fits neither |
| `CLCT_tau_seasonal.ipynb` | synoptic hour × date, one year | `tau` swings with season — but 06/18 UTC sweep three illumination regimes, manufacturing a false arc |
| `CLCT_tau_conditions.ipynb` | retrieval condition × calendar month, 2 years, all hours | **condition is the right axis**; month is not worth deploying |

The key realisation between the second and third: **synoptic hour was the wrong axis.** NWCSAF applies a
different sequence of spectral tests by day (solar elev. > 10°), twilight (−3…10°) and night (< −3°).
00 and 12 UTC stay in one regime all year and are directly interpretable; 06 and 18 UTC sweep through
all three, so their "seasonal" curve is partly just the algorithm changing underneath. The thing that
actually governs `tau` is the **retrieval condition, which the files label per pixel** — so key on that,
applied per *pixel* by its own flag, not per scene by the clock.

### Deployed values

Operational KENDA-CH1 det first guess vs NWCSAF `cma` at slot T−15, 2 Sep 2024 – 17 Sep 2026, hourly,
16 795 scenes:

| condition | tau | scenes |
|---|---|---|
| day | **62.0 %** | 7 913 |
| twilight | **74.5 %** | 3 638 |
| night | **74.0 %** | 8 620 |
| single global | 68.0 % | 16 795 |

Day sits ~12 points lower because the satellite detects thin cloud far better in daylight — M0 (median
model CLCT where the satellite says *clear*) is 8.3% by day but 22.9% at night. Twilight and night
differ by 0.5 points and 0.007 J; collapse them to 74% if convenient.

### The scene-wise oracle as benchmark, and what it rules out

Fitting `tau` per scene is the **upper bound of the whole exercise** — it cannot be deployed (it needs
the answer for the scene being predicted), which is exactly what makes it the right benchmark. Against
one global number it is worth **+0.053 J**. Everything deployable has to be read against that ceiling:

- **condition × month lookup: +0.0037 J** held out across years. **Do not build it.** The seasonal swing
  in `tau` is *large* — Feb 75/87/85%, Jul–Aug 50/64/64% — and nearly **free in skill terms**, because
  the J plateau is 20–25 points wide. Big `tau` moves, tiny J moves.
- **day/night split: +0.0022 J under both cross-validation schemes**, and the two years independently
  agree. **This is the one refinement that survives.**

**Cross-validation design matters here and is easy to get wrong.** Scoring on the histograms the
thresholds were fitted to is optimistic. Two honest splits are run: alternating **5-day blocks** (different
weather, same season in both folds) and **contiguous halves** (~1 year each, nothing shared). Block CV
*leaks season* into any month-specific threshold; the half split does not. **Use the half split for
anything seasonal** — the difference between the two is the whole point.

### What `tau` actually is, and why the project mostly stopped using it

Three facts from one figure in `CLCT_tau_seasonal.ipynb` §6:

- `tau` is the crossover between two piles — ICON's CLCT where the satellite says cloudy, and where it
  says clear. They barely overlap, which is why the comparison works at all; the *width* of that overlap
  is exactly why `tau` cannot be pinned down better than ~19 points.
- Over two years both piles slide up and down **together**, and `tau` rides along. That is the entire
  seasonal signal.
- The *distance* between the piles, and the skill J, barely move. **The model does not get better or
  worse at telling cloud from clear through the year — its cloud field just sits at a different level.**

So **`tau` is a location statistic, not a skill one**, and `M0`/`M1` say everything `tau` says with no
threshold at all. `M0` — how much cloud ICON puts where the satellite sees none — is a direct statement
about the bias this project is chasing, which `tau` never was.

**The methodological warning, which is the reason this matters for the project at all:** `tau*` swings
58% (midday) to 84% (03–05 UTC) across the day. This project is chasing a **diurnally varying** spin-up
bias. Part of a diurnal error pattern seen through *one fixed threshold* may therefore be a thresholding
artefact rather than model behaviour. This is why `CLCT_continuous_comparison.ipynb` exists and uses no
threshold anywhere.

Quote `tau` to the nearest 5%. It is a range, not a number.

---

## 5. Bias comparison: NWCSAF vs MOVERO, and where each is less trustworthy

### The two series, made commensurate

- **MOVERO**: `FG-det` first-guess CLCT bias against the Swiss surface network, in **octa**, subset `ch`
  (also `ch-sp`, `ch-am` Alps, `ch-av` Alpine valleys), read straight from the ATAB tables. Reference:
  **801 +0.56 octa, 802 +0.33 octa** — both over-forecasting cloud, 802 (T_2M/RH_2M excluded) less so.
- **NWCSAF**: `cma` averaged over all Swiss cells → one continuous number per hour. Binary per pixel,
  but *averaged over many pixels* it is a cloud fraction — exactly what CLCT already is. **No threshold
  anywhere.** ICON is averaged over the same cells, and a cell the satellite could not see is excluded
  from both.

The unit link is exact and worth stating in any presentation: **the DWD threshold of 12.5% is 1/8 —
one okta.** So a MOVERO first-guess bias of +0.56 octa is **over half the entire margin by which that
threshold decides cloud/no-cloud.** That is the connection between the threshold question and the bias
being chased.

These are genuinely independent instruments — geostationary imager vs surface stations — so **agreement
between the two panels is meaningful in a way that agreement between two model diagnostics never would
be.** That independence is the whole reason for adding NWCSAF.

### Where each source is less sure to be exact

**NWCSAF is least trustworthy when:**

| situation | why | how it shows up / what is done |
|---|---|---|
| **Broken / partial cloud** | a pixel 20% cloudy still reads `cma = 1`, so satellite cloud amount is structurally **higher** than a true areal fraction | makes the *absolute* bias hard to read; also why `tau*` lands at 62–77% rather than 50% |
| **Night** | no visible channels; IR contrast misses low cloud against warm ground | J 0.47 night vs 0.57 day — night is a genuinely harder problem that a pooled number hid. M0 22.9% vs 8.3% |
| **Twilight** | a third, different test sequence, and the least reliable one | **excluded entirely** from the evaluation pool rather than forced to one side of a cut |
| **Snow/ice over Alpine terrain** | mask may be genuinely wrong | those cloud types screened out (§2) |
| **Optically thin cloud** | below detection; ICON counts it anyway | flagged by NWCSAF's own classes; model-side detectability filter computed as a separate configuration |
| **High cloud / complex terrain** | parallax displacement largest, and ~9% of cloudy pixels have no height at all | left unobserved, drawn in amber, never filled |
| **No mask confidence at all** | `cma_quality`/`cma_conditions` absent from these exports | screening is via `ct`, a **weaker instrument** than a real CMA confidence field |

**MOVERO is less sure where:** it is a **point** network reporting in coarse **octa** quanta, with Swiss
station density that under-samples the Alps and Alpine valleys (hence the `ch-am`/`ch-av` subsets), and
human/automatic sky-cover estimation has its own geometry — an observer's "sky cover" is a hemispheric
projection, not an areal fraction over a grid cell.

**And the structural difference between them:** the continuous NWCSAF comparison **measures cloud
amount, not placement** — a forecast with the right total cloud in the wrong place scores perfectly.
That is also true of MOVERO. The threshold notebook answers the placement half; the two are
complementary, not redundant.

### Why the comparison still works despite all of that

The satellite's known biases — the 20%-reads-as-1 inflation, the day/night detection shift — are
**near-constant offsets**, not time-varying ones. So they **cancel in the two things this project
actually cares about**:

1. the **variation with lead time** (the spin-up/spin-down signal), and
2. the **801 − 802 difference**.

`CLCT_continuous_comparison.ipynb` §5b makes this explicit: the *level* of the satellite-derived bias
jumps between illumination regimes for instrument reasons, while the **801 − 802 difference does not**
— the detection bias is **common-mode and cancels**. Comparisons are made *within* a regime.

The same logic governs thresholds: **`tau*` is fitted on 801 and applied unchanged to 802**, and the
condition thresholds are shared between experiments deliberately — they describe the *satellite
retrieval*, not the experiment, so sharing them keeps the 801−802 difference free of any threshold
artefact. Giving each experiment its own threshold would make the rows incomparable, defeating the
purpose.

---

## Honest limits to carry into any write-up

- **The threshold is a range, not a number.** The J plateau is 20–25 points wide; quote to the nearest 5%.
- **Hourly steps are not independent.** The domain-mean bias decorrelates over ~5 h. The one-week sample
  has effective N ≈ 5 (day) and ≈ 9 (night) — enough to separate 66/77% from 12.5%, **not** enough to
  rank 801 against 802. Intervals come from a **moving-block bootstrap in time** (resampling pixels
  would be meaningless and give absurdly narrow intervals).
- **The time-matching convention buys ~+0.004 J, which is ~1.4 standard errors — not distinguishable
  from zero.** Adopt it because it is physically correct and documentable; **never cite it downstream as
  a skill improvement.** The `ct` screening and parallax correction are each an order of magnitude larger.
- **Screening and parallax both remove pixels.** A threshold fitted on a smaller, cleaner sample is not
  automatically better — the correction ladder shows the cost next to the benefit for exactly that reason.
- **Cloud-class strata cannot be refit.** A stratum defined by observed cloud type *determines* the
  observation (`class:opaque` ≈ 99.5% cloudy), so POD and POFD cannot both be formed and a threshold
  there is circular by construction. The non-circular question is instead: at the global `tau*`, how
  often does ICON put cloud where NWCSAF sees each class? That is a detection rate, fitted nowhere — and
  it is the more useful number anyway, since it says which cloud types the model misses.

---

## Where things live

| | |
|---|---|
| time-matching convention (verified) | [docs/conventions.md](conventions.md) |
| one-page method summary | [docs/data_treatment.md](data_treatment.md) |
| regrid / parallax / screening / threshold ladder | `scripts/CLCT_threshold_corrected.ipynb` |
| threshold-free continuous comparison | `scripts/CLCT_continuous_comparison.ipynb` |
| `tau` seasonality, synoptic hours | `scripts/CLCT_tau_seasonal.ipynb` |
| `tau` by retrieval condition (deployed values) | `scripts/CLCT_tau_conditions.ipynb` |
| conservative-remap derivation | `scripts/legacy/depr_NWCSAF.ipynb` |
| cached histograms, 2-year run | `/scratch/mch/jdelbeke/tau_conditions_hists.npz` (163 MB, `hc`/`hk` = (16795, 3, 201)) |

The GRIB pass behind that cache took **173 min on 8 workers** — do not repeat it unless the period or
the regridding changes.
