"""
Smoke tests for the Tilesview AI Technical QA Agent.

    python tests/test_smoke.py          # no pytest needed
    pytest tests/test_smoke.py -q       # if you prefer pytest

These are deliberately fast: they use the synthetic fixtures and skip the
browser stage. The Playwright module is exercised separately (it needs the
Chromium binary).
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from qaagent import report as report_mod  # noqa: E402
from qaagent.image_inspector import inspect_images  # noqa: E402
from qaagent.models import AuditRun, Finding, Severity  # noqa: E402
from qaagent.pipeline import run_audit  # noqa: E402
from qaagent.sku_auditor import audit_csv  # noqa: E402


# --------------------------------------------------------------------------- #
# Module 1
# --------------------------------------------------------------------------- #
def test_sku_auditor_finds_seeded_defects():
    result = audit_csv(ROOT / "sample_data" / "products.csv")
    codes = {f.code for f in result.findings}

    assert "SKU_DUPLICATE" in codes, "duplicate SKU was not detected"
    assert "SKU_BLANK" in codes, "blank SKU was not detected"
    assert "SKU_PRICE_INVALID" in codes, "unparseable price was not detected"
    assert "SKU_PLACEHOLDER" in codes, "placeholder value was not detected"
    assert result.stats["rows"] == 35
    assert result.stats["columns_found"] == 11


def test_clean_catalogue_has_no_findings():
    result = audit_csv(ROOT / "sample_data" / "products_clean.csv")
    assert result.findings == [], [f.code for f in result.findings]
    assert result.stats["rows"] == 20


def test_auditor_survives_missing_columns():
    tmp = Path(tempfile.mkdtemp())
    csv = tmp / "broken.csv"
    csv.write_text("name,price\nNo SKU here,10\n", encoding="utf-8")
    result = audit_csv(csv)
    codes = {f.code for f in result.findings}
    assert "SKU_MISSING_COLUMN" in codes
    assert any(f.severity is Severity.CRITICAL for f in result.findings)


# --------------------------------------------------------------------------- #
# Module 2
# --------------------------------------------------------------------------- #
def _write_image(
    path: Path,
    size: int = 1000,
    blur: float = 0.0,
    solid: bool = False,
    seed: int = 7,
    soft: bool = False,
) -> None:
    if solid:
        img = Image.new("RGB", (size, size), (240, 240, 238))
    else:
        rng = np.random.default_rng(seed)
        arr = rng.integers(0, 256, (size, size, 3), dtype=np.uint8)
        img = Image.fromarray(arr)
    if soft:
        # simulate a low-resolution asset stretched to delivery size: large
        # smooth blobs (high contrast, almost no fine detail)
        blocks = rng.integers(0, 256, (8, 8, 3), dtype=np.uint8)
        img = Image.fromarray(blocks).resize((size, size), Image.BICUBIC)
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(radius=blur))
    img.save(path, format="JPEG", quality=90)


def test_image_inspector_flags_the_expected_defects():
    tmp = Path(tempfile.mkdtemp())
    _write_image(tmp / "clean.jpg", seed=11)
    _write_image(tmp / "sharp.jpg")
    _write_image(tmp / "unrelated.jpg", seed=99, size=900)
    _write_image(tmp / "soft.jpg", soft=True)
    _write_image(tmp / "tiny.jpg", size=300)
    _write_image(tmp / "blank.jpg", solid=True)
    (tmp / "corrupt.jpg").write_bytes(b"\xff\xd8\xff\xe0 not really a jpeg file")
    (tmp / "copy.jpg").write_bytes((tmp / "sharp.jpg").read_bytes())

    refs = ["clean.jpg", "sharp.jpg", "unrelated.jpg", "soft.jpg", "tiny.jpg",
            "blank.jpg", "corrupt.jpg", "copy.jpg", "does-not-exist.jpg"]
    result = inspect_images(refs, tmp)
    by_ref = {r.ref: r for r in result.records}

    assert "blurry" in by_ref["soft.jpg"].flags
    assert "too_small" in by_ref["tiny.jpg"].flags
    assert "blank" in by_ref["blank.jpg"].flags
    assert "corrupt" in by_ref["corrupt.jpg"].flags
    assert "missing" in by_ref["does-not-exist.jpg"].flags
    assert not by_ref["clean.jpg"].flags, by_ref["clean.jpg"].flags

    # the byte-for-byte copy must be grouped with the original
    assert result.duplicate_groups, "exact duplicate was not clustered"
    grouped = {ref for group in result.duplicate_groups for ref in group.refs}
    assert {"sharp.jpg", "copy.jpg"} <= grouped

    # an unrelated photo must never be pulled into a duplicate cluster
    assert "unrelated.jpg" not in grouped, result.duplicate_groups


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #
def test_critical_finding_caps_the_score():
    run = AuditRun(entities=100)
    run.findings = [
        Finding(
            module="image_inspector",
            code="IMG_MISSING",
            severity=Severity.CRITICAL,
            title="Image file not found",
            detail="x",
            entity="a.jpg",
        )
    ]
    # recompute derives findings from module results, so inject through a fake
    # module result instead
    run.findings = []
    run.images = []
    from qaagent.models import ImageRecord

    rec = ImageRecord(ref="a.jpg", source="a.jpg", ok=False, flags=["missing"])
    run.images = [rec]
    run.recompute()

    assert run.score <= 79.0
    assert run.grade.startswith(("C", "D", "F"))


def test_score_decreases_with_more_criticals():
    from qaagent.models import ImageRecord

    scores = []
    for count in (1, 3):
        run = AuditRun(entities=50)
        run.images = [
            ImageRecord(ref=f"{i}.jpg", source="x", ok=False, flags=["missing"])
            for i in range(count)
        ]
        run.recompute()
        scores.append(run.score)
    assert scores[0] > scores[1], scores


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def test_reports_render():
    run = run_audit(
        ROOT / "sample_data" / "products.csv",
        run_urls=False,
        save=False,
        use_llm=False,
    )
    md = report_mod.render_markdown(run)
    html = report_mod.render_html(run)
    payload = report_mod.to_dict(run)

    assert "# Tilesview AI Technical QA Agent" in md
    assert "Findings (" in md
    assert "<!doctype html>" in html
    assert payload["summary"]["total_findings"] == len(run.findings)
    assert payload["ai"]["engine"] in ("heuristic", "none")
    assert len(report_mod.findings_dataframe(run)) == len(run.findings)


def test_pipeline_end_to_end_without_browser():
    run = run_audit(
        ROOT / "sample_data" / "products.csv",
        run_urls=False,
        save=False,
        use_llm=False,
    )
    assert run.sku is not None
    assert len(run.images) > 0
    assert len(run.findings) > 5
    assert 0 <= run.score <= 100
    assert run.ai["executive_summary"]
    assert run.ai["remediation_plan"]


# --------------------------------------------------------------------------- #
# Runner (so the file works without pytest)
# --------------------------------------------------------------------------- #
def _run() -> int:
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failures = 0
    for test in tests:
        try:
            test()
            print(f"PASS  {test.__name__}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL  {test.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"ERROR {test.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failures}/{len(tests)} passed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_run())
