"""Shared data model for every QA module."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"

    @property
    def weight(self) -> float:
        """How many QA score points one finding of this class costs."""
        return {"critical": 12.0, "high": 6.0, "medium": 2.5, "low": 1.0, "info": 0.0}[
            self.value
        ]

    @property
    def rank(self) -> int:
        return {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}[self.value]

    @property
    def label(self) -> str:
        return {
            "critical": "Critical",
            "high": "High",
            "medium": "Medium",
            "low": "Low",
            "info": "Info",
        }[self.value]


@dataclass
class Finding:
    """One atomic quality defect, traceable back to a SKU / file / URL."""

    module: str
    code: str
    severity: Severity
    title: str
    detail: str
    entity: str = ""
    suggestion: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["severity"] = self.severity.value
        return d


@dataclass
class SkuAudit:
    findings: list[Finding] = field(default_factory=list)
    issues: list[dict] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)
    frame: Any = None  # pandas.DataFrame, normalised to canonical column names


@dataclass
class ImageRecord:
    """Everything we measured about a single product image."""

    ref: str                     # what the CSV pointed at
    source: str                  # resolved absolute path or URL
    ok: bool = False
    width: int = 0
    height: int = 0
    mode: str = ""
    format: str = ""
    size_bytes: int = 0
    blur_score: float = 0.0
    is_blank: bool = False
    phash: str = ""
    sig: str = ""      # base64 of a 32x32 luminance signature (dup verification)
    md5: str = ""
    local_path: str = ""
    error: str = ""
    flags: list[str] = field(default_factory=list)

    @property
    def size_human(self) -> str:
        if self.size_bytes <= 0:
            return "-"
        if self.size_bytes < 1024 * 1024:
            return f"{self.size_bytes / 1024:.0f} KB"
        return f"{self.size_bytes / (1024 * 1024):.2f} MB"

    @property
    def dimensions(self) -> str:
        return f"{self.width}x{self.height}" if self.width else "-"

    def to_dict(self) -> dict:
        d = asdict(self)
        d["size_human"] = self.size_human
        d["dimensions"] = self.dimensions
        return d


@dataclass
class DuplicateGroup:
    hash: str
    refs: list[str]
    distance: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class UrlCheck:
    """Result of exercising one visualizer URL in a real browser."""

    url: str
    ok: bool = False
    status: int | None = None
    load_ms: int = 0
    mode: str = "http"           # "playwright" | "http"
    title: str = ""
    console_errors: list[str] = field(default_factory=list)
    page_errors: list[str] = field(default_factory=list)
    failed_requests: list[dict] = field(default_factory=list)
    broken_images: list[str] = field(default_factory=list)
    canvas_count: int = 0
    webgl: bool = False
    screenshot: str = ""
    notes: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class AuditRun:
    """The complete artefact of one QA run."""

    run_id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    started_at: str = field(default_factory=utcnow)
    finished_at: str = ""
    csv_name: str = ""
    workdir: str = ""
    settings: dict[str, Any] = field(default_factory=dict)

    sku: SkuAudit | None = None
    images: list[ImageRecord] = field(default_factory=list)
    image_stats: dict[str, Any] = field(default_factory=dict)
    duplicate_groups: list[DuplicateGroup] = field(default_factory=list)
    url_checks: list[UrlCheck] = field(default_factory=list)
    url_stats: dict[str, Any] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)
    ai: dict[str, Any] = field(default_factory=dict)

    entities: int = 0          # rows + images + urls, used to normalise the score
    score: float = 0.0
    grade: str = "-"
    counts: dict[str, int] = field(default_factory=dict)
    artifacts: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    # ------------------------------------------------------------------ #
    def all_findings(self) -> list[Finding]:
        """Derived from the module results - never from ``self.findings``, so a
        repeated call cannot double-count."""
        out: list[Finding] = []
        if self.sku:
            out.extend(self.sku.findings)
        for rec in self.images:
            out.extend(image_score_to_findings(rec))
        out.extend(url_score_to_findings(c) for c in self.url_checks if not c.ok)
        return sorted(out, key=lambda f: (f.severity.rank, f.module, f.code))

    def recompute(self) -> None:
        """
        Score model: an artefact (row / image / URL) is only as bad as its worst
        defect, and the score is the average defect pressure across the run.
        A single critical defect also caps the score, so a broken image can
        never be hidden behind 500 clean rows.
        """
        findings = self.all_findings()
        groups: dict[tuple, list[Finding]] = {}
        for f in findings:
            key = (f.module, f.entity) if f.entity else (f.module, f.code)
            groups.setdefault(key, []).append(f)

        pressure = sum(max(f.severity.weight for f in g) for g in groups.values())
        entities = max(self.entities, len(groups), 1)
        score = 100.0 - 100.0 * pressure / (12.0 * entities)

        # A single critical defect must never look like a pass, and every extra
        # critical defect has to move the grade - otherwise a broken catalogue
        # with 500 clean rows still scores in the eighties.
        criticals = sum(1 for f in findings if f.severity is Severity.CRITICAL)
        highs = sum(1 for f in findings if f.severity is Severity.HIGH)
        if criticals:
            score = min(score, max(0.0, 79.0 - 6.0 * (criticals - 1)))
        elif highs:
            score = min(score, max(65.0, 89.0 - 3.0 * (highs - 1)))

        self.score = max(0.0, round(score, 1))
        self.grade = grade_for(self.score)
        counts = {s.value: 0 for s in Severity}
        for f in findings:
            counts[f.severity.value] += 1
        self.counts = counts
        self.findings = findings

    def summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "csv_name": self.csv_name,
            "score": self.score,
            "grade": self.grade,
            "counts": self.counts,
            "total_findings": len(self.findings),
            "rows_checked": (self.sku.stats.get("rows", 0) if self.sku else 0),
            "images_checked": len(self.images),
            "urls_checked": len(self.url_checks),
            "duplicate_groups": len(self.duplicate_groups),
        }


def grade_for(score: float) -> str:
    if score >= 95:
        return "A - ship it"
    if score >= 85:
        return "B - minor fixes"
    if score >= 70:
        return "C - fix before delivery"
    if score >= 55:
        return "D - high risk"
    return "F - do not deliver"


def image_score_to_findings(rec: ImageRecord) -> list[Finding]:
    """Translate per-image flags into report findings."""
    mapping = {
        "missing": (Severity.CRITICAL, "Image file not found"),
        "corrupt": (Severity.CRITICAL, "Image file is corrupt"),
        "blank": (Severity.HIGH, "Image is blank or a solid colour"),
        "blurry": (Severity.HIGH, "Image is out of focus"),
        "too_small": (Severity.HIGH, "Image resolution below delivery standard"),
        "too_large": (Severity.MEDIUM, "Image resolution far above delivery standard"),
        "oversized_file": (Severity.MEDIUM, "Image file weight exceeds budget"),
        "undersized_file": (Severity.LOW, "Image file weight is suspiciously small"),
        "aspect": (Severity.LOW, "Tile swatch is not square"),
        "duplicate": (Severity.MEDIUM, "Image duplicates another product image"),
        "unsupported_format": (Severity.MEDIUM, "Unsupported image format"),
    }
    out: list[Finding] = []
    for flag in rec.flags:
        sev, title = mapping.get(flag, (Severity.LOW, flag.replace("_", " ").title()))
        out.append(
            Finding(
                module="image_inspector",
                code=f"IMG_{flag.upper()}",
                severity=sev,
                title=title,
                detail=f"{rec.ref} -> {rec.dimensions}, {rec.size_human}"
                + (f", blur score {rec.blur_score:.1f}" if rec.blur_score else ""),
                entity=rec.ref,
                evidence={
                    "path": rec.local_path or rec.source,
                    "dimensions": rec.dimensions,
                    "blur_score": round(rec.blur_score, 2),
                    "size_bytes": rec.size_bytes,
                },
            )
        )
    return out


def url_score_to_findings(check: UrlCheck) -> Finding:
    if check.error:
        detail = check.error
    elif check.console_errors:
        detail = f"{len(check.console_errors)} console error(s), first: {check.console_errors[0]}"
    elif check.failed_requests:
        detail = f"{len(check.failed_requests)} failed network request(s)"
    elif check.broken_images:
        detail = f"{len(check.broken_images)} broken image(s) in the page"
    else:
        detail = "Visualizer did not pass automated health checks"
    return Finding(
        module="visualizer_tester",
        code="URL_UNHEALTHY",
        severity=Severity.CRITICAL,
        title="Visualizer failed automated health check",
        detail=f"{check.url} -> {detail}",
        entity=check.url,
        evidence=check.to_dict(),
    )
