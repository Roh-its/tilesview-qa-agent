"""
Pipeline orchestration - CSV in, complete QA report out.

    run = run_audit("catalogue.csv", settings, run_images=True, run_urls=True)

Each stage is isolated: a failing visualizer test never prevents the SKU audit
from reporting, and every stage records a warning instead of raising.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from config import DEFAULT_SETTINGS, QASettings
from . import ai_reporter, image_inspector, report, sku_auditor, visualizer_tester
from .models import AuditRun, utcnow

Progress = Callable[[str, float], None]


def _noop(_msg: str, _pct: float) -> None:  # pragma: no cover
    return None


def run_audit(
    csv_path: str | Path,
    settings: QASettings = DEFAULT_SETTINGS,
    run_images: bool = True,
    run_urls: bool = True,
    run_ai: bool = True,
    use_llm: bool = True,
    save: bool = True,
    progress: Progress | None = None,
) -> AuditRun:
    say = progress or _noop
    csv_path = Path(csv_path)
    base_dir = csv_path.parent

    run = AuditRun(csv_name=csv_path.name, settings=settings.to_dict())
    run.started_at = utcnow()
    run.workdir = str(base_dir)

    # ------------------------------------------------------------------ #
    # 1. SKU / data audit
    # ------------------------------------------------------------------ #
    say("Validating product data (Module 1)", 0.08)
    try:
        run.sku = sku_auditor.audit_csv(csv_path)
    except Exception as exc:  # noqa: BLE001
        run.warnings.append(f"SKU audit failed: {type(exc).__name__}: {exc}")
        run.sku = None

    refs: list[str] = []
    vis_urls: list[str] = []
    if run.sku is not None and run.sku.frame is not None and not run.sku.frame.empty:
        frame = run.sku.frame
        refs = [r for r in frame["image_url"].astype(str).tolist() if r.strip()]
        for value in frame["visualizer_url"].astype(str).tolist():
            value = value.strip()
            if value and value not in vis_urls:
                vis_urls.append(value)

    # ------------------------------------------------------------------ #
    # 2. Image inspection
    # ------------------------------------------------------------------ #
    if run_images and refs:
        say(f"Inspecting {len(refs)} product images (Module 2)", 0.22)
        try:
            inspection = image_inspector.inspect_images(refs, base_dir, settings)
            run.images = inspection.records
            run.duplicate_groups = inspection.duplicate_groups
            run.image_stats = inspection.stats
        except Exception as exc:  # noqa: BLE001
            run.warnings.append(f"Image inspection failed: {type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------ #
    # 3. Visualizer health checks
    # ------------------------------------------------------------------ #
    if run_urls and vis_urls:
        say(f"Testing {min(len(vis_urls), settings.max_urls)} visualizer URLs (Module 3)", 0.55)
        try:
            checks = visualizer_tester.check_urls(vis_urls, settings, base_dir)
            run.url_checks = checks
            run.url_stats = visualizer_tester.summarise(checks)
        except Exception as exc:  # noqa: BLE001
            run.warnings.append(f"Visualizer testing failed: {type(exc).__name__}: {exc}")

    # ------------------------------------------------------------------ #
    # 4. Score
    # ------------------------------------------------------------------ #
    say("Scoring the delivery", 0.78)
    rows = run.sku.stats.get("rows", 0) if run.sku else 0
    run.entities = max(1, rows) + len(run.images) + len(run.url_checks)
    run.recompute()

    # ------------------------------------------------------------------ #
    # 5. AI analysis
    # ------------------------------------------------------------------ #
    if run_ai:
        say("Generating technical analysis (Module 4)", 0.88)
        try:
            run.ai = ai_reporter.analyze(run, settings, use_ai=use_llm)
        except Exception as exc:  # noqa: BLE001
            run.warnings.append(f"AI analysis failed: {type(exc).__name__}: {exc}")
            run.ai = {
                "engine": "none",
                "executive_summary": "AI analysis unavailable for this run.",
                "risk_level": "Unknown",
                "top_risks": [],
                "root_causes": [],
                "remediation_plan": [],
                "checks_to_automate_next": [],
                "confidence": 0.0,
            }

    # ------------------------------------------------------------------ #
    # 6. Reports
    # ------------------------------------------------------------------ #
    run.finished_at = utcnow()
    if save:
        say("Writing JSON / Markdown / HTML / CSV reports", 0.96)
        try:
            report.save_reports(run)
        except Exception as exc:  # noqa: BLE001
            run.warnings.append(f"Report export failed: {type(exc).__name__}: {exc}")

    say("Done", 1.0)
    return run


def retest_urls(run: AuditRun, settings: QASettings = DEFAULT_SETTINGS) -> AuditRun:
    """Re-run only the visualizer stage - used after a fix is deployed."""
    checks = visualizer_tester.check_urls(
        [c.url for c in run.url_checks], settings, run.workdir or None
    )
    run.url_checks = checks
    run.url_stats = visualizer_tester.summarise(checks)
    run.entities = max(1, (run.sku.stats.get("rows", 0) if run.sku else 0)) + len(
        run.images
    ) + len(checks)
    run.recompute()
    if run.ai:
        run.ai = ai_reporter.analyze(run, settings, use_ai=True)
    run.artifacts = report.save_reports(run) or run.artifacts
    return run
