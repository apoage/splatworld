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
