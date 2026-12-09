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

    # A2-06: train_base gates count cap / test views / PSNR finite + floor + (T55) finite params in check_gates; docs must not say loosely "NaN checks".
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


# ---- T53 docs truth round 3 (A3-03/04/05/08/09) ----
def _lineno(rel, needle):
    for i, l in enumerate(_read(rel).split("\n"), 1):
        if needle in l:
            return i
    raise AssertionError(f"{needle!r} not found in {rel}")


def test_godot_citations_are_derived_from_source():
    # A3-08: line cites into relight.glsl / relight_pass.gd are DERIVED, so any edit turns this RED.
    si = _lineno("godot/relight/relight.glsl", "uvec2 si = splat_instance_data[id];")
    assert "Material m = materials[si.y];" in _read("godot/relight/relight.glsl").split("\n")[si]
    mdl = _lineno("godot/relight/relight.glsl", "mat4 model = instance_model_matrices[si.x];")
    n_end = _lineno("godot/relight/relight.glsl", "vec3 N = normalize(model3 * normal_obj);")
    for rel, cite in (("godot/relight/relight_pass.gd", f"relight.glsl:{si}-{si + 1}"),
                      ("godot/relight/carpet_loader.gd", f"relight.glsl:{si}-{si + 1}"),
                      ("godot/relight/carpet_loader.gd", f"relight.glsl:{mdl}-{n_end}"),
                      ("godot/relight/scatter_core.gd", f"relight.glsl:{mdl}-{n_end}")):
        assert cite in _read(rel), f"{rel} must cite {cite}"
    uniq = _lineno("godot/relight/relight_pass.gd", "materials are per UNIQUE resource")
    multi = _lineno("godot/relight/relight_pass.gd", "static func set_materials_multi(")
    t = _flat("godot/CLAUDE.md")
    assert f"`relight_pass.gd:{uniq}`" in t and f"`set_materials_multi` at `:{multi}`" in t


def test_gaussian_count_claim_matches_tracked_train_base_metrics():
    # A3-09: README / pipeline.md quote the tracked pxl_144634 train_base n_gaussians (read-only).
    import json
    m = json.load(open(os.path.join(REPO, "assets/built/pxl_144634/metrics_train_base.json")))
    n = f"{m['n_gaussians'] / 1e6:.2f} M"
    assert n == "2.41 M", n
    for rel in ("README.md", "docs/pipeline.md"):
        t = _flat(rel)
        assert n in t and "2.39 M" not in t, f"{rel} must quote {n}"
    assert f"{m['psnr_heldout_db']:.1f} dB" in _flat("README.md")


def test_gate_matrix_documents_t18b_refusals():
    # A3-04
    g = _flat("docs/gate-matrix.md")
    assert "ingest_refused.json" in g
    assert "write_refusal_marker" in g
    assert "test_ingest_refusal_marker.py" in g
    assert re.search(r"train_base. entry refusal.{0,200}rc 1.{0,120}no refused", g, re.I), \
        "gate-matrix must document the train_base entry refusal (string exit rc 1, no refused file)"
    assert "**rc 3** (`GATE_REFUSED_EXIT`) after writing" in g and "check_gates" in g
    src = _read("precompute/stages/train_base.py")
    assert "from precompute.stages.ingest import refusal_reason" in src and "sys.exit(f\"[train_base] FAIL:" in src
    assert "def write_refusal_marker" in _read("precompute/stages/ingest.py")
    c = _flat("CLAUDE.md")
    assert "ingest_refused.json" in c and "train_base" in c.split("ingest_refused.json")[1][:600]
    assert "SKIPS" in c.split("ingest_refused.json")[1][:700] or "skip" in c.split("ingest_refused.json")[1][:700]


def test_train_base_validation_claim_is_widened_to_the_t55_finite_gate():
    # A3-03 -> T53-rework-1: T55 added a finite/zero-norm parameter gate to train_base.check_gates.
    # The docs must state it (unconditionally), and the claim must be backed by the code.
    src = _read("precompute/stages/train_base.py")
    assert "finite_geometry_problems(geometry[" in src and "refusing to publish" in src, \
        "train_base.check_gates lost its T55 parameter gate: the widened doc claim is false"
    assert 'for key in ("opacity", "sh0", "shN")' in src  # T60: sh0/shN gated directly
    t = _flat("CLAUDE.md")
    p = _flat("precompute/CLAUDE.md")
    pl = next(l for l in _read("docs/pipeline.md").splitlines() if l.startswith("| `train_base` |"))
    gm = next(l for l in _read("docs/gate-matrix.md").splitlines() if l.startswith("| `train_base` |"))
    for txt in (t, p):
        assert "no NaN/Inf check on the trained parameters" not in txt
        assert "count / NaN / re-render PSNR" not in txt
        assert "non-finite xyz/scale/rot/opacity/sh" in txt and "zero-norm quaternions" in txt and "rc 3" in txt
    assert "Every stage asserts into `metrics.json`: Gaussian count, attribute range/NaN checks" not in t
    assert "`train_base` gates count, cap, test views, held-out PSNR (finite + floor) and the trained parameters" in t
    assert "metrics_train_base_refused.json" in p and "nothing published" in p
    assert "finite xyz/scale/rot/opacity/sh" in pl and "rc 3" in pl and "metrics_train_base_refused.json" in pl
    assert "finite xyz/scale/rot/opacity/sh" in gm and "zero-norm quaternion" in gm


def test_ply_io_and_carpet_comments_are_not_overclaims():
    # A3-05
    ply = _read("precompute/core/ply_io.py")
    assert "Every artifact writer goes through here" not in ply
    assert "metrics_ingest.json" in ply and "metrics_clean.json" in ply
    cx = _read("precompute/tools/carpet_export_core.py")
    assert "exactly ONE header implementation" not in cx
    assert "_ply_header_markers" in cx
    # the comment claims about the exceptions are true:
    assert 'open(' in _read("precompute/stages/ingest.py")
    assert "metrics_clean.json" in _read("precompute/tools/clean_relight.py")


def _tracked_text_files():
    import subprocess
    files = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True, check=True).stdout.split("\n")
    return sorted(f for f in files if f)


# R64 MINOR-1: an absolute/relative prefix (`/home/x/orch/GOALS.md`, `./orch/x.md`) still dangles, so only a
# WORD char or '-' before `orch/` (torch/, my-orch/) exempts a hit; every tracked text file is scanned
# (any extension, e.g. .yml/.glsl/.tscn), binary files skipped on UnicodeDecodeError.
_ORCH_PAT = re.compile(r"(?<![\w-])orch/[\w.-]+")


def _orch_cites(txt):
    out = []
    for m in _ORCH_PAT.finditer(txt):
        # historical prose in CHANGELOG/decisions/lore/tasks may name the orchestration dir; a
        # cited FILE path (orch/<dir>/<file>) is what dangles.
        if txt[m.end():m.end() + 1] == "/" or "." in m.group(0).split("/")[-1]:
            out.append(m.group(0))
    return out


def test_orch_cite_pattern_catches_the_r64_holes():
    for probe in ("see /home/lukas/splatworld/orch/GOALS.md", "see ./orch/GOALS.md", "# see orch/handbacks/T5.md",
                  "x: orch/handbacks/T5", "../orch/GOALS.md", "(orch/GOALS.md)"):
        assert _orch_cites(probe), probe
    for ok in ("torch/utils.py", "the orch/ dir", "branches orch/T58", "my-orch/x.md"):
        assert not _orch_cites(ok), ok


def test_no_tracked_doc_cites_untracked_orch_paths():
    # A4-03: orch/ is untracked, so a tracked doc/source citing orch/<path> is a dead pointer.
    tracked = set(_tracked_text_files())
    assert not any(f.startswith("orch/") for f in tracked), "orch/ must stay untracked"
    bad = []
    for rel in sorted(tracked):
        if rel == "precompute/tests/test_docs_truth.py":
            continue
        p = os.path.join(REPO, rel)
        if not os.path.isfile(p) or os.path.islink(p):
            continue
        try:
            txt = open(p, encoding="utf-8").read()
        except UnicodeDecodeError:
            continue
        bad += [f"{rel}: {c}" for c in _orch_cites(txt)]
    assert not bad, f"tracked files cite untracked orch/ paths: {bad}"


def test_gate_matrix_inlines_the_t38_mutation_evidence():
    g = _flat("docs/gate-matrix.md")
    assert "orch/handbacks" not in g
    for needle in ("test_decompose_frozen_albedo_finalize_gate_fires", "test_label_min_classes_alone_fires",
                   "test_label_max_class_frac_alone_fires", "test_ingest_main_wiring_calls_finalize_unconditionally"):
        assert needle in g, needle
    for name in ("test_decompose_frozen_albedo_finalize_gate_fires", "test_label_min_classes_alone_fires",
                 "test_label_max_class_frac_alone_fires"):
        assert f"def {name}" in _read("precompute/tests/test_gate_closure.py")


def _bare_script_capable_modules():
    """Behaviour: run `python <module>.py --help` bare from a FOREIGN cwd (PYTHONPATH unset); a module
    works as a bare script iff it exits 0 printing usage. Any other failure must be the
    `No module named 'precompute'` import error, else the probe itself is broken."""
    import subprocess
    import sys
    import tempfile
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    mods = ["run.py"] + [f"{d}/{f}" for d in ("stages", "tools")
                         for f in sorted(os.listdir(os.path.join(REPO, "precompute", d)))
                         if f.endswith(".py") and f != "__init__.py"]
    works = set()
    with tempfile.TemporaryDirectory() as foreign:
        for m in mods:
            r = subprocess.run([sys.executable, os.path.join(REPO, "precompute", m), "--help"], cwd=foreign,
                               env=env, capture_output=True, text=True, timeout=120)
            if r.returncode == 0 and "usage:" in r.stdout:
                works.add(m)
            else:
                assert "No module named 'precompute'" in r.stderr, (m, r.returncode, r.stderr[-300:])
    return works


def test_precompute_claude_says_modules_run_with_dash_m():
    # A4-02 doc half, as a BEHAVIOUR pin (R64 MINOR-3): the modules the sentence names as also working
    # as bare scripts must be exactly the ones that do, probed in a subprocess from a foreign cwd.
    p = _flat("precompute/CLAUDE.md")
    assert "python -m precompute.stages.X" in p and "python -m precompute.tools.X" in p
    assert "repo root" in p and "No module named 'precompute'" in p
    m = re.search(r"only (.+?) also work as bare scripts", p)
    assert m, "sentence 'only <modules> also work as bare scripts' missing"
    named = set(re.findall(r"`([\w/]+\.py)`", m.group(1)))
    assert named == _bare_script_capable_modules(), (named, "update precompute/CLAUDE.md")


def test_relative_path_semantics_documented_in_help_and_pipeline_md(monkeypatch, capsys):
    # R63: relative --out-root/--video resolve against the CALLER's cwd (0.34.0); help + pipeline.md say so.
    import sys
    import pytest
    monkeypatch.setattr(sys, "argv", ["run.py", "--help"])
    with pytest.raises(SystemExit) as ei:
        run.main()
    assert ei.value.code == 0
    h = " ".join(capsys.readouterr().out.split())
    for flag in ("--out-root OUT_ROOT", "--video VIDEO"):
        seg = h.split(flag)[-1].split(" --")[0]
        assert "CALLER's cwd" in seg, (flag, seg)
    assert "resolve against the CALLER's cwd" in _flat("docs/pipeline.md")
    assert "CALLER's cwd" in _read("CHANGELOG.md").split("## [0.33.0]")[0]


def test_version_and_changelog_agree_and_unreleased_is_empty():
    v = _read("VERSION").strip()
    c = _read("CHANGELOG.md")
    heads = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", c, re.M)
    assert heads and heads[0] == v, (v, heads[:2])
    unrel = c.split("## [Unreleased]")[1].split("\n## [")[0]
    # T63+T64 union: [Unreleased] holds only ticket bullets ("- T<n>" or "- **T<n>") landed AFTER the VERSION
    # bump, plus wrapped continuation lines directly after a bullet (indented) and blank lines. A release bump
    # MUST empty it (the ticket then lives in the new release section): a bullet id already leading a bullet in a
    # released section is a copy, not a move, and is refused (R71 MINOR-4).
    bullet = re.compile(r"^- (?:\*\*)?(T\d+[a-z]?)\b")
    prev_bullet = False
    ids = []
    for ln in unrel.splitlines():
        if not ln.strip():
            continue
        m = bullet.match(ln)
        if m:
            ids.append(m.group(1))
            prev_bullet = True
        else:
            assert prev_bullet and re.match(r"^  \S", ln), f"[Unreleased] holds only ticket bullets: {ln[:60]!r}"
    released = c.split("## [Unreleased]")[1]
    released = released[released.index("\n## ["):]
    done = set(re.findall(r"^- (?:\*\*)?(T\d+[a-z]?)\b", released, re.M))
    assert not (set(ids) & done), f"ticket(s) in [Unreleased] already in a released section: {set(ids) & done}"
    assert tuple(int(x) for x in v.split(".")) >= (0, 34, 0), "T57 release bump to 0.34.0 missing"
    # R64 MINOR-2: pinned to the 0.34.0 SECTION whatever VERSION is now; every ticket + its sha.
    sec = c.split("## [0.34.0]")[1].split("\n## [")[0]
    for t in ("T45", "T45b", "T45c", "T45d", "T46", "T46b", "T47", "T53", "T49", "T50", "T20", "T55", "T18b",
              "T23", "T51", "T56", "T57", "T58", "T59", "T60"):
        assert re.search(rf"^- \*\*[^*]*\b{t}\b", sec, re.M), t  # a bullet, not a header mention
    shas = re.findall(r"\b(T\d+[a-z]?) `([0-9a-f]{7})`", sec)
    assert len(shas) >= 15, shas
    if os.path.exists(os.path.join(REPO, ".git")):
        import subprocess
        for t, sha in shas:
            r = subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=REPO, capture_output=True)
            assert r.returncode == 0, f"{t} cites unknown commit {sha}"


# ---- T64 record truth (A5-07, A5-09) ----
def test_changelog_atomic_claim_is_not_universal_and_plain_writers_are_allow_listed():
    import ast
    sec = _read("CHANGELOG.md").split("## [0.34.0]")[1].split("\n## [")[0]
    assert "atomic publish for every PLY/metrics writer" not in sec
    assert "NOT atomic" in sec and "metrics_ingest.json" in sec and "metrics_clean.json" in sec
    dec = _read("docs/decisions.md")
    assert "T64 corrections to the 0.34.0 entry" in dec and "Atomic publish is NOT universal" in dec
    # allow-list AST scan: plain open(..., "w"/"wb") calls under precompute/ (non-test), per file.
    allow = {"synthetic/make_plant.py": 3, "stages/ingest.py": 3, "stages/train_base.py": 2,
             "tools/clean_relight.py": 1, "tools/gaussian_twinkle.py": 1, "tools/refresh_baseline.py": 2,
             "core/ply_io.py": 1, "tools/carpet_export_core.py": 1}
    got = {}
    root = os.path.join(REPO, "precompute")
    for dp, dn, fn in os.walk(root):
        if "tests" in dp.split(os.sep) or "__pycache__" in dp:
            continue
        for f in fn:
            if not f.endswith(".py"):
                continue
            path = os.path.join(dp, f)
            for node in ast.walk(ast.parse(open(path).read())):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "open"
                        and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)
                        and isinstance(node.args[1].value, str) and node.args[1].value[:1] in "wax"):
                    k = os.path.relpath(path, root).replace(os.sep, "/")
                    got[k] = got.get(k, 0) + 1
    assert got == allow, f"plain open(w) writers changed: review atomicity then update allow-list: {got}"


def test_changelog_relight_pass_cite_is_derived():
    n = _lineno("godot/relight/relight_pass.gd", "ab.size() != pc * 64")
    c = _read("CHANGELOG.md")
    cites = re.findall(r"`relight_pass\.gd:(\d+)` `pc \* 64` stride assert", c)
    assert cites and all(int(x) == n for x in cites), (cites, n)
