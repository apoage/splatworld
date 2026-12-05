"""Docs-truth gates (T19a / AUDIT-A1 A1-02): the documented `--stages all` expansion must
equal run.STAGE_ORDER, so the docs cannot silently drift from the driver again."""
import os
import re

from precompute import run

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# matches: `--stages all` = `a,b,c`
_PAT = re.compile(r"`--stages all`\s*=\s*`([^`]+)`")


def _claims(rel):
    text = open(os.path.join(REPO, rel), encoding="utf-8").read()
    return [m.group(1).replace(" ", "").split(",") for m in _PAT.finditer(text)]


def test_pipeline_md_stages_all_matches_stage_order():
    claims = _claims("docs/pipeline.md")
    assert claims, "docs/pipeline.md must state `--stages all` = `<list>`"
    for c in claims:
        assert c == run.STAGE_ORDER, f"docs say {c}, run.STAGE_ORDER is {run.STAGE_ORDER}"


def test_readme_stages_all_claims_match_stage_order():
    # FUTURE-CLAIM GUARD: README has no `--stages all` = `<list>` claim today (vacuous by design);
    # it fires only if one is added with a wrong list. Real README checks: the two tests below.
    for c in _claims("README.md"):
        assert c == run.STAGE_ORDER, f"README says {c}, run.STAGE_ORDER is {run.STAGE_ORDER}"


def test_pipeline_md_does_not_claim_label_unimplemented():
    text = open(os.path.join(REPO, "docs/pipeline.md"), encoding="utf-8").read()
    assert "`label` and `bake_basis` are not implemented" not in text
    assert "| `label` |" in text, "stage table must have a label row"


def _read(rel):
    return open(os.path.join(REPO, rel), encoding="utf-8").read()


def test_readme_has_no_stale_relightply_name():
    assert ".relightply" not in _read("README.md"), "README mentions the retired .relightply extension"


def test_readme_stage_list_is_real():
    # every stage named in README's `--stages a,b,c` command lines must exist in STAGE_ORDER
    for m in re.finditer(r"--stages\s+([a-z_,]+)", _read("README.md")):
        names = m.group(1).split(",")
        if names == ["all"]:
            continue
        assert all(n in run.STAGE_ORDER for n in names), f"README stage list {names} not in {run.STAGE_ORDER}"


def test_docs_disclose_run_py_cannot_reproduce_heroes():
    for rel in ("README.md", "docs/pipeline.md"):
        t = _read(rel)
        assert "does **not** reproduce" in t or "do NOT reproduce" in t, rel
    # the disclosure SECTION itself (README + callout point at it) must exist
    assert re.search(r"^###\s+Disclosure\b", _read("docs/pipeline.md"), re.M), \
        "docs/pipeline.md lost its '### Disclosure' section"
    # tripwire: run.py gained a passthrough (any spelling/alias) -> update the A1-05 disclosure
    src = open(os.path.join(REPO, "precompute/run.py")).read()
    assert not re.search(r"max[-_]sign[-_]opp", src), \
        "run.py gained a --max-sign-opposition passthrough: update the A1-05 disclosure"


def test_pipeline_md_fresh_clone_claim_is_not_false():
    # any phrasing of "a fresh clone runs/does SfM/ingest" is false: datasets/ is gitignored
    t = re.sub(r"\s+", " ", _read("docs/pipeline.md"))
    assert not re.search(r"fresh[- ]clone\b[^.]{0,40}\b(runs?|does|performs?)\b[^.]{0,20}\b(sfm|ingest)",
                         t, re.I), "docs claim a fresh clone can run SfM/ingest (datasets/ is gitignored)"


def test_pipeline_md_manual_recipe_is_current():
    t = re.sub(r"[\s>]+", " ", _read("docs/pipeline.md"))
    assert "--stages label,export,transmission" in t
    assert "refresh_baseline" in t and "metrics_train_base_clean.json" in t
    assert "tasks/DECISIONS.md" in t
    # citations are DERIVED from run.py source so any run.py edit turns this RED until re-cited
    lines = open(os.path.join(REPO, "precompute/run.py"), encoding="utf-8").read().split("\n")
    start = next(i for i, l in enumerate(lines, 1) if l.strip() == 'if stage == "decompose":')
    label = next(i for i, l in enumerate(lines, 1) if l.strip() == 'if stage == "label":')
    inl = next(i for i in range(start, label)
               if 'os.path.join(built, "train_base.ply")' in lines[i - 1])
    assert f"run.py:{start}-{label - 1}" in t, f"pipeline.md must cite run.py:{start}-{label - 1}"
    assert f"run.py:{inl}`" in t, f"pipeline.md must cite the --in line run.py:{inl}"
    # refusal mechanism sentence must name the real marker (T27)
    m = re.search(r"refuses a lone `export`.*?harmless\.\)", t)
    assert m and "asset_env_sh.json" in m.group(0), "refusal sentence must mention asset_env_sh.json"


# ---- T47 docs truth round 2 (A2-06/07/10/12/14/15/18, R43) ----
def _flat(rel):
    return re.sub(r"[\s>]+", " ", _read(rel))


def test_pipeline_fresh_clip_recipe_does_not_neutral_a_real_hero():
    # A2-07: the recipe ran `--neutral` on pxl_131945 (a tracked relightable hero) with no --out-root.
    t = _flat("docs/pipeline.md")
    i = t.index("Fresh clip (no raw workspace yet)")
    block = t[i:t.index("### The full relightable asset", i)]
    assert "--asset pxl_" not in block, "Fresh-clip recipe commands must use a placeholder name, not a real hero"
    cmd = next(m.group(0) for m in re.finditer(r"python precompute/run\.py[^`]*", block) if "--neutral" in m.group(0))
    assert "--out-root" in cmd, "Fresh-clip run.py --neutral example must use --out-root"
    assert re.search(r"--neutral. on a real built asset REPLACES its .asset\.vply. .{0,40}and deletes", block), \
        "must say plainly that --neutral on a real built asset REPLACES it and deletes the sidecar"


def test_pipeline_train_base_gate_does_not_claim_nan_checks():
    # A2-06: train_base gates count cap / test views / PSNR finite + floor (check_gates), not "NaN checks".
    row = next(l for l in _read("docs/pipeline.md").splitlines() if l.startswith("| `train_base` |"))
    assert "NaN checks" not in row
    assert "finite" in row and "--max-gaussians" in row
    src = _read("precompute/stages/train_base.py")
    assert "math.isfinite(psnr)" in src and "def check_gates" in src


def test_run_gates_header_matches_empty_gates_behaviour():
    # A2-10: header says no gate named = FAIL, so GATES="" must be a FAIL (unset still runs six).
    src = _read("godot/relight/tools/run_gates.sh")
    assert "${GATES-" in src and "${GATES:-" not in src


def test_precompute_claude_names_second_ply_header_scanner():
    # A2-12: gaussian_twinkle._ply_header_markers is a second (marker-only) header scan.
    t = _read("precompute/CLAUDE.md")
    assert "ONE PLY *header* parser" not in t
    assert "_ply_header_markers" in t and "gaussian_twinkle" in t
    assert "def _ply_header_markers" in _read("precompute/tools/gaussian_twinkle.py")


def test_godot_claude_lists_ply_loader_gate_and_run_gates():
    # A2-14
    t = _read("godot/CLAUDE.md")
    for need in ("ply_loader_gate.gd", "run_gates.sh"):
        assert need in t, f"godot/CLAUDE.md must list {need}"
    assert os.path.exists(os.path.join(REPO, "godot/relight/tools/ply_loader_gate.gd"))
    assert os.path.exists(os.path.join(REPO, "godot/relight/tools/run_gates.sh"))
    assert "res://relight/tools/<gate>.gd" in t and "--headless --script" in re.sub(r"\s+", " ", t)


def test_run_py_refusal_docstring_does_not_claim_fresh_clone_unaffected():
    # A2-15: asset_env_sh.json is tracked, so a fresh clone IS refused.
    doc = run._export_overwrite_refusal.__doc__
    assert not re.search(r"fresh-clone state\s+\(tracked metrics, no asset\.vply, no sidecar\) are\s+unaffected", doc)
    assert "fresh clone IS refused" in re.sub(r"\s+", " ", doc)


def test_stage_lists_without_label_transmission_are_flagged():
    # A2-18: `train_base,decompose,export` / `decompose,export` skip label+transmission.
    r = _flat("README.md")
    assert re.search(r"skips? `label` and `transmission`", r), "README Quickstart must flag skipped label/transmission"
    p = _flat("docs/pipeline.md")
    m = re.search(r"`decompose,export`.{0,600}", p[p.index("The full relightable asset"):])
    assert m and "skips `label` and `transmission`" in m.group(0) and "drops" in m.group(0), \
        "pipeline.md M2 `decompose,export` must say label/transmission are skipped and labels are dropped"


def test_pipeline_md_has_no_stale_decompose_line_cites():
    # R43: decompose.py line cites rot on every edit; cite function names (verified present) instead.
    t = _read("docs/pipeline.md")
    assert not re.search(r"decompose\.py:\d", t), "decompose.py:<line> cites are stale-prone; use function names"
    src = _read("precompute/stages/decompose.py")
    for fn in ("enforce_rerender_budget", "read_verified_baseline_psnr"):
        assert f"`{fn}`" in t and f"def {fn}(" in src
    assert '"--max-sign-opposition"' in src and "default=0.05" in src
