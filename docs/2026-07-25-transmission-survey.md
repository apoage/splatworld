# Transmission survey — how to estimate per-Gaussian `trans` at author time

Planner-run web survey, 2026-07-25 (verified against each repo's README/LICENSE + the
source papers; requester cutoff Jan 2026, so 2026 arXiv IDs were checked live). Supports
CLAUDE.md stage 5 (`transmission`) and the `trans ∈ [0,1]` schema field. Companion to
`docs/d1-survey-2026-07-12.md` (which chose GI-GS for `decompose`).

---

## Problem statement

`decompose` (stage 3, the GI-GS port in `precompute/stages/decompose.py`) already recovers
per-Gaussian **albedo (SH-0)**, a refined **normal**, and **roughness**, plus a scene-global
degree-2 SH environment — fit from **fixed-illumination multi-view photogrammetry** (Pixel-4
clips, no controlled lighting; COLMAP poses). The one missing material channel is
**transmission / translucency**: the thin-foliage backlit term where light passes *through* a
leaf/grass blade. We need a per-Gaussian scalar `trans ∈ [0,1]`, estimated **offline** at
author time. The runtime already consumes it with a cheap wrap/phase term
(`back = trans·pow(max(dot(−N,L),0)·0.5+0.5, wrap_power)`); **no runtime model is needed** — only
author-time per-Gaussian estimation.

Current state (`precompute/stages/transmission.py`): **constant per label** (leaf/grass get a
configurable constant, bark/ground/opaque pinned to 0). CLAUDE.md explicitly blesses this as the
acceptable v1 and flags per-splat estimation as the known-hard stretch. This survey asks whether
anything published 2024–2026 lets us do better than a per-label constant, and at what cost.

Two tracks were surveyed:
1. **Extend the inverse rendering** — add a per-Gaussian translucency/two-sided/subsurface
   parameter to a GI-GS / relightable-3DGS optimizer and fit it from the (back-lit) multi-view
   images we already have.
2. **A learned / off-the-shelf model** that outputs translucency/subsurface/transmission
   (per-Gaussian, or a 2D map projectable to Gaussians via our known COLMAP poses).

Constraints (unchanged from D1): Apache-2.0-compatible license for a **public** repo (no
GPL/copyleft, no non-commercial, no missing-license code); single **RTX 3090 sm_86 / cu124 /
gsplat** backend, pure-PyTorch preferred; **no vendoring** the Inria diff-gaussian-rasterization
fork, nvdiffrast, or nvdiffrec into the tree.

---

## Judge recommendation

**Track 1 — extend our own gsplat `decompose` with a per-Gaussian two-sided/wrap `trans`
parameter, fit differentiably from the images we already have; keep constant-per-label as the
fail-closed fallback. Do NOT adopt any off-the-shelf subsurface-GS method wholesale.**

The single hard finding of this survey: **every published subsurface/translucent Gaussian method
requires OLAT (one-light-at-a-time) light-stage capture** — SSS-GS (37k OLAT images, 100+ light
positions), BiGS (OLAT datasets), SSD-GS (OLAT dataset), OLAT-GS (by name). splatworld captures
fixed-illumination outdoor photogrammetry with **no controlled lighting**, so none of these
methods can *consume our data* regardless of license or backend. They are reference designs for
the *math*, not drop-in stages. Track 2 is a dead end: every SVBRDF / PBR-material estimator
surveyed (DualMat, diffusion-SVBRDF, ControlMat/MatFusion-class, Material-Palette-class) is
**opaque-only** — albedo/normal/roughness/metallic, no transmission or subsurface output; the
literature explicitly lists non-opaque/translucent materials as an open limitation. The only
"leaf transmittance" estimation that exists is **remote-sensing canopy radiative transfer**
(PROSPECT-family), which recovers a spectral leaf transmittance at canopy scale from multi-angular
reflectance — not a per-Gaussian or projectable 2D map, and not usable here.

That leaves the DIY path, which is also the *cheapest and most controllable*: our `decompose` is
already a from-scratch gsplat/PyTorch deferred optimizer with a learnable material set
(`_albedo`, `_normal`, `_rough`) and an SH env, fit by Adam under fixed illumination. Adding
`_trans = nn.Parameter(N,1)`, rasterizing it as one extra G-buffer channel (the `colors` tensor
goes 7→8 ch in `render_gbuffer`), and adding the **differentiable twin of the runtime wrap term**
to `pbr_shading_sh` is a small, well-scoped change on code we own — no new dependency, no license
question, sm_86/cu124-native, and it reuses the existing fail-closed gate machinery
(`finalize_decompose`). This directly matches CLAUDE.md's "port losses onto gsplat, don't fix
legacy kernels" stance.

**The honest catch (the biggest risk):** identifiability. Under a *single fixed* daylight
environment with no OLAT, the backlit cue that reveals transmission is only present in views
where a bright source sits *behind* the foliage relative to the camera. If our clips don't
contain strong backlit geometry, `trans` is under-constrained and will trade off against
albedo/normal/env — the classic ill-posed thin-leaf case CLAUDE.md already names. So the
recommendation is explicitly **staged**: implement the term, fit it, and **gate it hard**
(re-render budget + a trans-plausibility metric); if the fit does not improve held-out
re-render on backlit views over the per-label constant, **ship the constant** (v1 stays the
floor, never regressed). This is a bounded experiment, not a bet.

**Strongest reference per track:** Track 1 — **SSD-GS** (arXiv 2604.13333) for the
learnable-dipole subsurface-transport formulation and the diffuse/specular/shadow/**SSS**
four-way split, borrowed as clean-room math (its code is **GPL-3.0**, so read the paper, do not
copy the repo). Track 2 — **none viable**; the nearest is PROSPECT-style leaf transmittance, which
does not map to per-Gaussian estimation.

**Rough effort:** one focused implementation slice inside `decompose.py` (parameter + G-buffer
channel + wrap-shading term + regularizer + gate + golden-style test), comparable in size to a
single dark-factory task, *plus* one GPU re-decompose to see whether the backlit signal is real
on our assets. No new vendored code, no schema change (the `trans` column already exists).

---

## Track 1 — extend the inverse rendering with a transmission term

### What "adding transmission" means concretely in our stack

`decompose.py` already:
- freezes geometry (means/scale/rot/opacity) and SH radiance from `train_base`;
- carries learnable `_albedo (N,3)`, `_normal (N,3)`, `_rough (N,1)` and an `SHEnvLight`;
- rasterizes `colors = cat([albedo, normal, rough]) → [N,7]` in `render_gbuffer` via gsplat
  `render_mode="RGB+ED"`, then does deferred SH shading in `pbr_shading_sh`
  (`diffuse = albedo·irradiance(N)/π` + analytic env-BRDF specular);
- fits by Adam against L1+SSIM to the input photos, with a hard held-out re-render-PSNR gate.

The minimal transmission extension is mechanical and stays entirely on code we own:
1. `_trans = nn.Parameter(torch.zeros(N,1))` (sigmoid-activated → `trans ∈ (0,1)`), its own Adam
   group with an LR ramp like the material params.
2. `render_gbuffer`: `colors = cat([albedo, normal, rough, trans]) → [N,8]`; slice a `trans_map`
   out of the G-buffer (gsplat already rasterizes arbitrary N-D channels — proven in
   `tests/test_gbuffer_smoke.py`).
3. `pbr_shading_sh`: add the **differentiable author-time twin of the runtime wrap term**. The
   runtime does `back = trans·pow(max(dot(−N,L),0)·0.5+0.5, wrap_power)·light`; at author time
   the "light" is our SH env, so the backlit contribution becomes
   `back = trans · wrap(N, env) · albedo`, where `wrap(N,env)` integrates the env against the
   *back* hemisphere (a cheap SH evaluation in the −N direction, reusing `SHEnvLight`). Adding
   this term lets a Gaussian explain "brighter-than-Lambert-from-behind" pixels with `trans`
   instead of corrupting albedo.
4. A regularizer (label-prior + smoothness/TV) so `trans` stays 0 on bark/ground/opaque and only
   lifts where the data demands it; plus a fail-closed plausibility gate mirroring
   `transmission.py`'s (range, NaN, opaque-stays-0) and the existing re-render budget.

This is the correct home for it: the runtime wrap term is the design contract, and author-time
should fit *that same term's* parameter, not a different physical model the runtime can't honor.

### Relightable-3DGS methods that model translucency/two-sided/subsurface (reference math)

- **SSD-GS — Scattering and Shadow Decomposition for Relightable 3DGS** (arXiv 2604.13333;
  https://arxiv.org/abs/2604.13333; code https://github.com/irisfreesiri/SSD-GS). Decomposes
  reflectance into **diffuse + specular + shadow + subsurface scattering**, with a **learnable
  dipole-based scattering module** for subsurface transport. This is the closest published
  formulation to what we want (an explicit, learnable SSS term added to a relightable-GS
  decomposition). **Blockers for adoption:** (a) **GPL-3.0** — copyleft, incompatible with
  redistribution in our Apache-2.0 public repo; the code cannot be vendored or copied. (b)
  Validated on the **OLAT dataset** (multi-illumination) — the dipole fit expects varied
  lighting we don't have. **Use:** read the paper for the dipole/scattering math and the
  four-way split; reimplement conceptually (clean-room) if a dipole term ever beats the wrap
  term. As a full stage it is out.
- **SSS-GS — Subsurface Scattering for 3D Gaussian Splatting** (NeurIPS 2024; arXiv 2408.12282;
  https://arxiv.org/abs/2408.12282; code https://github.com/cgtuebingen/SSS-GS, 168★, pushed
  Mar 2026). Jointly reconstructs shape + spatially-varying BRDF + an **implicit volumetric
  scattering component**; real-time relight. The most mature subsurface-GS method. **Blockers:**
  (a) requires **multi-view OLAT** — its own dataset is 37k images, 25 objects, 100+ camera
  views × 100+ light positions; the scattering field is learned *from* the light variation we
  can't provide. (b) **Object-centric** (light-stage single objects), not scenes/foliage. (c)
  Backend is a **custom `gs_sss_rasterization` CUDA extension + nvdiffrast + KNN-CUDA**, pinned to
  torch 1.12.1 / CUDA 11.6 — not gsplat, and nvdiffrast is on the no-vendor list. (d) **No LICENSE
  file in the repo** (404) — absent license = all rights reserved; not safe to vendor or copy
  even ignoring the other blockers. Reference-only, and a weaker reference than SSD-GS because
  the scattering is an implicit neural field rather than a per-primitive scalar.
- **BiGS — Bidirectional Gaussian Primitives for Relightable 3DGS** (arXiv 2408.13370;
  https://arxiv.org/abs/2408.13370; code https://github.com/desmondlzy/bigs, **BSD-3-Clause** —
  permissive!). Integrates light-intrinsic decomposition into GS with a **bidirectional
  (two-sided) primitive** that handles translucent volumes (Dragon), fuzzy materials (fur/hair),
  and glossy surfaces. **The only permissively-licensed candidate here.** **Blockers:** (a)
  trains on **OLAT** data. (b) It is a **different representation** — bidirectional volumetric
  primitives with a learned phase function, *not* the standard 3DGS albedo/normal/rough schema
  and *not* gsplat; there is no per-Gaussian `trans` scalar to lift out, and porting the
  representation would replace `decompose` wholesale, not extend it. **Use:** the two-sided phase
  formulation is a good conceptual reference for the wrap term; the license means we *could* copy
  small math snippets with attribution, but the representation mismatch makes wholesale use
  wrong. Reference-only.
- **IRGS — Inter-Reflective Gaussian Splatting** (CVPR 2025; https://github.com/fudan-zvg/IRGS;
  license NOASSERTION). Reflective/inter-reflection focus via 2D-Gaussian ray tracing — **opaque,
  no transmission**, custom ray tracer that can't port to gsplat. Not applicable (listed only so
  it isn't re-surveyed).
- **GS-IR / GaussianShader / R3DG / GI-GS** (the D1 cohort). All assume **opaque microfacet**
  surfaces; **none has a transmission or two-sided term** (confirmed in `d1-survey-2026-07-12.md`
  per-candidate "Output attributes" — each explicitly notes "no transmission"). GI-GS is our
  chosen `decompose` base precisely because it's opaque; transmission is our own additive term.

### Difficulty of adding a `trans` param to our gsplat GI-GS-style optimizer

**Mechanically: low.** gsplat rasterizes arbitrary N-D per-Gaussian channels, so the extra
G-buffer channel and the extra Adam parameter are trivial; the wrap shading term is a few lines
reusing `SHEnvLight`; the gate reuses `finalize_decompose`/`transmission.py` patterns. No new
dependency, no CUDA, no license question, sm_86/cu124-native.

**Statistically: hard, and honestly so.** This is the identifiability wall, not a coding problem:
- Under a **single fixed environment**, transmission is only observable where the environment is
  bright *behind* the surface relative to the camera. OLAT methods succeed because they *move the
  light behind the object on purpose*; we cannot. If our clips lack strong backlit geometry, the
  backlit residual `trans` should explain is near-zero, and Adam will happily leave `trans`
  wherever its prior puts it (or trade it against albedo/env) with no gradient signal to correct
  it.
- Transmission ↔ albedo ↔ env are entangled: a leaf that looks bright from behind can be
  explained by high `trans`, high albedo, or a brighter env in that direction. Without a lighting
  variation to break the tie, the split is under-determined — exactly the "thin individual leaf"
  case CLAUDE.md flags as expected-messy and *not a bug to chase*.
- **Mitigations that keep it honest:** (a) freeze albedo/normal/rough/env from the opaque
  `decompose` solve and fit **only** `trans` in a short second pass, so it can only absorb the
  *unexplained backlit residual*, not repaint albedo; (b) strong label-prior regularization
  (opaque labels pinned 0, leaf/grass shrink toward the per-label constant); (c) a hard gate:
  accept the per-splat `trans` only if it improves held-out re-render **on the backlit view
  subset** over the constant, else ship the constant. This makes the constant-per-label v1 the
  guaranteed floor.

---

## Track 2 — a learned / off-the-shelf model

**Verdict: no viable candidate.** Every learned material estimator that could plausibly output a
transmission/translucency map is **opaque-only**, and the one line of work that does estimate leaf
transmittance is at the wrong scale/representation.

- **SVBRDF / PBR-material estimators are opaque-only.** DualMat (arXiv 2508.05060, dual-path
  diffusion PBR: albedo/normal/roughness/metallic), Diffusion-Guided single-image SVBRDF
  (SIGGRAPH Asia 2025), and the ControlMat/MatFusion/Material-Palette class all output the
  standard opaque SVBRDF set — **no transmission or subsurface channel**. The 2024 survey "Deep
  SVBRDF Acquisition and Modelling" (Computer Graphics Forum, doi 10.1111/cgf.15199) and the
  2025 estimation literature explicitly name **non-opaque / translucent / subsurface materials as
  an open, unsolved limitation** of these networks. Even if one produced a per-view map, there is
  no translucency output to project. Dead end.
  Sources: https://arxiv.org/pdf/2508.05060 ,
  https://dl.acm.org/doi/10.1145/3757377.3763809 ,
  https://onlinelibrary.wiley.com/doi/10.1111/cgf.15199 .
- **Leaf transmittance via radiative transfer (PROSPECT / canopy inversion).** Remote-sensing
  work does estimate leaf directional-hemispherical **transmittance** (e.g., Wang et al., *Remote
  Sensing of Environment* 2024, simultaneous leaf reflectance+transmittance from multi-angular
  canopy reflectance; https://www.sciencedirect.com/science/article/abs/pii/S0034425724000361).
  **But** it recovers a *spectral, canopy-/leaf-population-level* transmittance from calibrated
  multi-angular radiometry — not a per-Gaussian scalar, not from RGB photogrammetry, and with no
  projection path to individual splats. It could at most inform a *better per-label constant*
  (a physically-grounded default `trans` for "leaf") — which is a nice-to-have refinement of v1,
  not a per-splat estimator. Not a track-2 solution.
- **"Reflection–transmission" GS papers are about glass/refraction, not foliage.** RT-Splatting
  (arXiv 2605.18263) and similar model specular reflection + refractive transmission for
  transparent/glass novel-view synthesis — a different physical regime (sharp refraction, which
  CLAUDE.md lists as an explicit non-goal), no per-Gaussian translucency material for diffuse
  foliage wrap-lighting. Not applicable.

There is no off-the-shelf model — learned or classical — that ingests fixed-illumination RGB
multi-view and emits a per-Gaussian (or projectable) foliage transmission channel.

---

## Candidates table

| Candidate | Per-Gaussian `trans`? | License | HW / backend fit | Capture needed | Effort to use | Verdict |
|---|---|---|---|---|---|---|
| **DIY: `trans` param in our gsplat decompose** | **Yes — native `_trans` param + wrap term** | **N/A (our code, Apache-2.0)** | **Native: sm_86/cu124, gsplat, pure-torch** | **Our fixed-illum multi-view (need backlit views)** | **Low code / bounded GPU experiment** | **RECOMMENDED (Track 1)** |
| SSD-GS (2604.13333) | Learnable dipole SSS, not a clean per-Gaussian scalar | **GPL-3.0 (copyleft — cannot vendor/copy)** | Not gsplat; unclear CUDA | **OLAT** | Ref-math only (clean-room) | Reference only |
| SSS-GS (2408.12282, NeurIPS'24) | Implicit volumetric scattering field (not a scalar) | **No LICENSE file (all rights reserved)** | Custom CUDA raster + nvdiffrast + KNN-CUDA; torch 1.12/cu11.6; object-centric | **OLAT (37k imgs, 100+ lights)** | Not adoptable | Reference only |
| BiGS (2408.13370) | Two-sided *primitive*, no `trans` scalar | **BSD-3-Clause (permissive)** | Different representation, **not gsplat/3DGS schema** | **OLAT** | Would replace decompose wholesale | Reference only (best-licensed) |
| IRGS (CVPR'25) | No (opaque, reflective) | NOASSERTION | 2D-Gaussian ray tracer, non-portable | fixed-illum | — | Not applicable |
| GS-IR / GaussianShader / R3DG / GI-GS | No (opaque microfacet) | mixed (see D1) | — | fixed-illum | — | Base for albedo/normal/rough only |
| DualMat / diffusion-SVBRDF / ControlMat-class | **No — opaque SVBRDF only** | varies | 2D nets | single/multi RGB | — | Doesn't solve this |
| PROSPECT / canopy leaf-transmittance inversion | No (spectral canopy-scale) | varies | remote-sensing | multi-angular radiometry | — | At most a better per-label constant |

---

## Honest maturity assessment

- **Per-Gaussian transmission from fixed-illumination photogrammetry is unproven anywhere.** No
  published method does this. Every method that *recovers* subsurface/transmission on Gaussians
  relies on OLAT/light-stage capture to break the ambiguity. Our fixed-illumination setting is
  strictly harder, and success is genuinely uncertain — the backlit signal may simply not be in
  our data. This is a research-grade problem; treat any per-splat result as experimental until a
  held-out backlit re-render gate says otherwise.
- **The DIY wrap-term extension is low-risk *as code* but medium-risk *as science*.** It cannot
  make things worse than v1 if gated correctly (the constant is the floor), but it may simply not
  beat the constant. That is an acceptable, bounded outcome — we learn whether our captures carry
  a usable backlit cue.
- **The off-the-shelf/learned track is genuinely empty**, not merely "we didn't find the best
  one." The material-estimation field openly acknowledges translucency as out of scope. Don't
  spend effort chasing a track-2 model; it doesn't exist.
- **Do not oversell.** Consistent with the project's honest-framing stance: thin-leaf
  translucency is the known-hard case; the `trans` channel is a *mitigation*, and a
  per-label constant is a legitimate, shippable answer. A per-splat estimate is upside, not a
  requirement.

---

## Recommendation

1. **Ship/keep the constant-per-label `trans` (v1) as the guaranteed floor.** It is already
   implemented, gated, and correct. Nothing below is allowed to regress it.
2. **Track 1, DIY.** Add a per-Gaussian `_trans` parameter and a **differentiable two-sided wrap
   term** (the author-time twin of the runtime wrap) to `decompose.py`, fit as a short **second
   pass with albedo/normal/rough/env frozen**, so `trans` can only absorb the unexplained backlit
   residual. Regularize with the label prior (opaque→0, leaf/grass shrink toward the constant).
   Borrow the *math* (not code) from SSD-GS's dipole/four-way split and BiGS's two-sided phase as
   references only.
3. **Gate hard.** Accept per-splat `trans` only if it improves held-out re-render on the
   **backlit view subset** over the constant; otherwise fall back to the constant. Reuse the
   `finalize_decompose` / `transmission.py` fail-closed pattern; add a trans-plausibility metric
   (range, opaque-stays-0, monotonic-with-backlit-residual sanity).
4. **Optional cheap refinement, independent of the above:** use PROSPECT-style published leaf
   reflectance/transmittance ratios to pick a *better physically-grounded default constant* for
   leaf vs grass, improving v1 without any optimization risk.

**Why Track 1, not adopting a method:** no off-the-shelf method can ingest our data (all need
OLAT); the DIY term is on code we own, adds no dependency/license/hardware risk, honors the
runtime contract exactly, and is cheaply gated against its own fallback. **Rough integration
effort:** one focused `decompose.py` slice (param + G-buffer channel + wrap term + regularizer +
gate + golden-style recovery test on a synthetic backlit fixture) ≈ one dark-factory task, plus
one GPU re-decompose to measure whether the backlit cue is real on our assets.

---

## Open risks

1. **Identifiability under fixed illumination (the dominant risk).** Without OLAT, transmission is
   only observable in genuinely backlit views. If our Pixel-4 clips lack sun-behind-foliage
   geometry, `trans` is unconstrained and the fit degenerates to (or below) the constant. The
   frozen-material second pass + backlit-subset gate contain the damage but do not create signal
   that isn't there.
2. **trans↔albedo↔env entanglement.** Even with backlit views, the split can leak (bright-from-
   behind → high trans *or* high albedo *or* brighter env). Freezing the opaque solve mitigates;
   residual leak must be watched via the re-render gate and an albedo-drift check.
3. **"Backlit view subset" may be empty or tiny**, making the gate statistically weak. Need a
   principled way to identify backlit views (env-radiance-behind-normal per view) and a minimum-
   support floor, else the gate fails-closed to the constant (acceptable).
4. **Reference-math license hygiene.** SSD-GS is GPL-3.0 and SSS-GS has no license — their code
   must **not** be copied or vendored; only clean-room reimplementation from the papers is
   permitted. BiGS (BSD-3) is the only copy-safe reference, but its representation doesn't match
   our schema. Record any borrowed formulation's provenance in `docs/decisions.md`.
5. **Wrap-term physical fidelity.** Our runtime wrap term is a cheap phenomenological
   approximation, not true subsurface transport; fitting *its* parameter is self-consistent with
   the runtime but will not capture real dipole scattering. That is the intended trade
   (author-time intelligence, cheap runtime), but don't claim physical accuracy.

### Sources
- SSD-GS: https://arxiv.org/abs/2604.13333 , https://github.com/irisfreesiri/SSD-GS (GPL-3.0),
  https://openreview.net/forum?id=7m2Dqz9g05
- SSS-GS: https://arxiv.org/abs/2408.12282 , https://github.com/cgtuebingen/SSS-GS (no LICENSE),
  https://proceedings.neurips.cc/paper_files/paper/2024/file/dc72529d604962a86b7730806b6113fa-Paper-Conference.pdf
- BiGS: https://arxiv.org/abs/2408.13370 , https://github.com/desmondlzy/bigs (BSD-3-Clause)
- GTSR (translucent-object SSS, NeuralTO synthetic): https://arxiv.org/abs/2603.22036
- IRGS: https://github.com/fudan-zvg/IRGS
- DualMat (opaque PBR): https://arxiv.org/pdf/2508.05060
- Diffusion-Guided SVBRDF (opaque, SIGGRAPH Asia 2025): https://dl.acm.org/doi/10.1145/3757377.3763809
- Deep SVBRDF survey (opaque-only limitation): https://onlinelibrary.wiley.com/doi/10.1111/cgf.15199
- Leaf reflectance+transmittance canopy inversion: https://www.sciencedirect.com/science/article/abs/pii/S0034425724000361
- RT-Splatting (glass reflection/transmission, non-goal): https://arxiv.org/html/2605.18263
- D1 companion (opaque decompose choice): docs/d1-survey-2026-07-12.md

---

## Addendum 2026-07-25 — owner reframe: the signal is SSS-like; two-level split; DEFERRED

**Owner observation:** the captures *do* contain some backlit leaves, but the phenomenon reads
**closer to subsurface scattering (SSS) than a cosine wrap**. That is exactly this survey's risk
#5: the runtime wrap term is phenomenological, so fitting *its* parameter under-represents real
scattering. Refined plan (folded, not yet built):

**Two-level split (honors "intelligence at author time, cheap blend at runtime"):**
- **Author-time:** fit a genuinely SSS-ish forward model (a simple dipole / two-term diffusion —
  clean-room from SSD-GS's dipole math, NOT its GPL code) to the **backlit residual** the opaque
  `decompose` cannot explain. That residual is the transmission/SSS cue and the owner confirms it
  exists in the data.
- **Runtime:** distill the author-time fit down to what the cheap blend can carry. Two honest
  levers: (1) distill to the existing `trans` scalar (loses angular richness → looks wrap-y), or
  (2) **enrich the runtime term slightly** — a two-term wrap or a cheap analytic dipole approx is
  still NN-free, still "cheap blend," so it does not break the no-runtime-NN thesis. The SSS
  observation argues for lever 2. This is the "new trick": author-time SSS intelligence → a
  marginally richer but still-cheap runtime term.

**The cue to build around (no classifier needed):** the opaque decompose's **per-Gaussian residual
across backlit-vs-frontlit views**. A translucent leaf is the Gaussian the opaque model fits *well
frontlit but wrong backlit*; that multi-view inconsistency **localizes AND quantifies** translucency
for free. Fit the dipole term to it; distill to the (possibly enriched) runtime term.

**Owner ratings of the other ideas:**
- **Specialized classifier** — narrow help at most (flag SSS-candidate Gaussians); doesn't quantify
  translucency; survey already showed classification-for-labels is statistically weak. Not the lead.
- **LLM as knowledge base** — good only as a *physically-grounded prior* (species → leaf
  transmittance ballpark, PROSPECT-style) to seed/regularize the fit. It is a prior about the
  *species*, NOT a measurement of *this* leaf — hallucination risk means it may regularize but must
  never override the pixels.

**Status: DEFERRED.** Per owner, the per-Gaussian transmission/SSS fit + the eventual value
assignment wait on a **data-labeling / group-assignment path** ("manually label data or filter out
and assign value to group"). The constant-per-label `transmission` v1 (v0.28.0) stays the shipped
floor. What we DO now is **provision the format** — keep `trans`, add an `emission` channel, and
keep both render-supported — so that when a labeling/assignment path exists, the values just flow in
(see `docs/decisions.md` 2026-07-25 schema-v2 entry).

### Parked frontier — video / world models (owner note 2026-07-25)
Owner's intuition: large video / world models very likely *encode* the material understanding we
want (translucency, SSS, how light transports through foliage) — but they are **generative, not
analytic**, and **not wired for extraction**. There is no clean interface to read out per-Gaussian
(or even reliable per-pixel) material attributes; you would be probing a pixel-generator for a
decomposition it never exposes. Honest state of the art: rich implicit priors, no structured
material read-out. Two speculative angles if this is ever revisited (both carry the ArtiFixer
"hallucinated, not measured" caveat — see `reference-splat-cleanup-tools` memory):
1. **Synthetic backlit-view generation** — a video/world model relights the plant with the sun
   *behind* it, manufacturing the backlit views our capture lacks; then fit `trans`/SSS to those.
   Fills the identifiability gap, but the signal would be *invented*, so it must be gated against
   any real backlit frames we do have and never presented as measured.
2. **Feature/attention distillation** — use the model's internal features as a material prior to
   regularize the inverse-rendering fit (again: prior, not measurement).
Not actionable now (no extraction interface); recorded so the idea isn't re-derived from scratch.
