"""
Module 4 - AI Technical Report Generator
========================================

Turns a pile of findings into something a delivery lead can act on:

* executive summary in plain language
* risk level and a release recommendation
* top risks with customer impact and a concrete fix
* root-cause hypotheses with the evidence that supports them
* a prioritised remediation plan with owners
* which checks should be automated next

Two engines share one output schema:

1. ``openai``    - GPT model, used when OPENAI_API_KEY is configured.
2. ``heuristic`` - a deterministic analyst written in code. It is not a toy
   fallback: it groups findings, infers patterns and produces the same JSON
   shape, so the report never breaks when there is no key or no internet.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

from config import DEFAULT_SETTINGS, QASettings, openai_api_key
from .models import AuditRun, Finding, Severity

# --------------------------------------------------------------------------- #
# Domain knowledge used by the deterministic analyst
# --------------------------------------------------------------------------- #
ISSUE_LIBRARY: dict[str, dict[str, str]] = {
    "SKU_MISSING_COLUMN": {
        "why": "The file cannot be validated against the catalogue contract.",
        "impact": "Products may import with blank critical fields on the live site.",
        "fix": "Re-export from the PIM including all required columns.",
        "owner": "PIM / Merchandising",
        "effort": "Low",
    },
    "SKU_DUPLICATE": {
        "why": "No uniqueness constraint is enforced at catalogue ingest.",
        "impact": "Two rows fight over the same route; the visualizer can open the wrong product.",
        "fix": "De-duplicate on SKU and add a uniqueness check to the import job.",
        "owner": "Backend / Data",
        "effort": "Low",
    },
    "SKU_DUPLICATE_ROW": {
        "why": "The export ran twice or rows were pasted from a working sheet.",
        "impact": "Inflated catalogue counts and duplicate listing pages.",
        "fix": "Delete the duplicated lines and re-export from source.",
        "owner": "Merchandising",
        "effort": "Low",
    },
    "SKU_DUPLICATE_PRODUCT": {
        "why": "The same product was created twice under different SKUs.",
        "impact": "Customers see duplicate products and support gets 'which one is correct' tickets.",
        "fix": "Confirm variants, then retire the duplicate SKU.",
        "owner": "Merchandising",
        "effort": "Low",
    },
    "SKU_BLANK": {
        "why": "Rows were added manually without an ID from the PIM.",
        "impact": "The record cannot be indexed, linked or referenced by support.",
        "fix": "Assign a SKU through the PIM before import.",
        "owner": "Merchandising",
        "effort": "Low",
    },
    "SKU_FORMAT": {
        "why": "Legacy or hand-typed SKUs mixed with the current convention.",
        "impact": "Downstream parsers that read the collection from the SKU will mis-route.",
        "fix": "Normalise to TV-<COLLECTION>-<4 digits> or document the exception.",
        "owner": "Merchandising",
        "effort": "Low",
    },
    "SKU_MISSING_FIELD": {
        "why": "The PIM record is incomplete, or the export drops empty values.",
        "impact": "Filters, swatch cards and the visualizer spec panel render empty.",
        "fix": "Fill the field in the PIM and add it to the pre-delivery checklist.",
        "owner": "Merchandising / Content",
        "effort": "Medium",
    },
    "SKU_PLACEHOLDER": {
        "why": "Draft content was promoted to the delivery export.",
        "impact": "Customers see TBD/placeholder text, which reads as an unfinished product.",
        "fix": "Replace placeholder strings before release; block the token list in CI.",
        "owner": "Content",
        "effort": "Low",
    },
    "SKU_HTML": {
        "why": "Data was pasted from a web page or rich-text editor.",
        "impact": "Tags leak into meta descriptions and search snippets.",
        "fix": "Strip tags on export; sanitise on ingest.",
        "owner": "Content / Backend",
        "effort": "Low",
    },
    "SKU_ENCODING": {
        "why": "The CSV was re-saved with the wrong code page (cp1252 vs UTF-8).",
        "impact": "Product names and finishes show mojibake on the storefront.",
        "fix": "Re-export as UTF-8 without BOM.",
        "owner": "Content",
        "effort": "Low",
    },
    "SKU_PRICE_INVALID": {
        "why": "Currency symbols or thousand separators were left in a numeric column.",
        "impact": "Price parsing fails and the product may show as unavailable.",
        "fix": "Store a plain decimal; format for display at render time.",
        "owner": "Backend / Data",
        "effort": "Low",
    },
    "SKU_PRICE_RANGE": {
        "why": "Placeholder zero pricing used for samples.",
        "impact": "Checkout rejects or gives away the product for free.",
        "fix": "Set a real price or explicitly mark the item as quote-only.",
        "owner": "Merchandising",
        "effort": "Low",
    },
    "SKU_PRICE_OUTLIER": {
        "why": "Likely a decimal or currency-conversion mistake.",
        "impact": "Large price errors are the fastest route to a refund ticket.",
        "fix": "Spot-check the outlier against the price list.",
        "owner": "Merchandising",
        "effort": "Low",
    },
    "SKU_CURRENCY": {
        "why": "Free-text currency instead of an ISO code.",
        "impact": "Multi-currency display and tax rules silently fall back to the default.",
        "fix": "Use ISO-4217 codes only.",
        "owner": "Backend",
        "effort": "Low",
    },
    "SKU_SIZE_FORMAT": {
        "why": "Sizes typed by hand in inconsistent formats.",
        "impact": "The visualizer cannot scale the tile, so the render is dimensionally wrong.",
        "fix": "Normalise to 'WxH cm' in the PIM.",
        "owner": "Merchandising",
        "effort": "Medium",
    },
    "SKU_IMAGE_URL": {
        "why": "Relative or mistyped asset paths in the export.",
        "impact": "The product tile renders as an empty placeholder in the catalogue.",
        "fix": "Use absolute CDN URLs and validate them on export.",
        "owner": "Backend / Content",
        "effort": "Low",
    },
    "SKU_VIS_URL": {
        "why": "Visualizer links were built by hand instead of from the route template.",
        "impact": "The 'View in room' button 404s - a high-visibility customer failure.",
        "fix": "Generate visualizer URLs from a single route builder.",
        "owner": "Frontend",
        "effort": "Medium",
    },
    "SKU_EMPTY_COLUMN": {
        "why": "The field exists in the template but nothing was ever populated.",
        "impact": "Filtering and the product spec panel are empty across the whole catalogue.",
        "fix": "Populate the field or remove it from the template.",
        "owner": "Merchandising",
        "effort": "Medium",
    },
    "SKU_EMPTY_FILE": {
        "why": "Wrong file selected, or the export produced no rows.",
        "impact": "Nothing to validate - the run is meaningless.",
        "fix": "Check the export filters and re-generate the file.",
        "owner": "Merchandising",
        "effort": "Low",
    },
    "IMG_MISSING": {
        "why": "The CSV references a file that was never uploaded to the CDN.",
        "impact": "Blank swatch on the listing page; the most visible defect in a tile catalogue.",
        "fix": "Upload the missing masters and re-run the image check.",
        "owner": "Content / Design",
        "effort": "Medium",
    },
    "IMG_CORRUPT": {
        "why": "Interrupted upload, wrong extension, or a 0-byte placeholder file.",
        "impact": "Broken image icon on the storefront and in the visualizer texture slot.",
        "fix": "Re-export the asset from the design master.",
        "owner": "Content / Design",
        "effort": "Low",
    },
    "IMG_BLANK": {
        "why": "An empty artboard or a failed render was exported.",
        "impact": "Customer sees a solid colour where the tile should be.",
        "fix": "Replace with the real swatch.",
        "owner": "Content / Design",
        "effort": "Low",
    },
    "IMG_BLURRY": {
        "why": "Low-resolution thumbnails were used instead of master assets.",
        "impact": "The tile looks soft on retina screens and in zoomed room renders.",
        "fix": "Re-export from the RAW/high-res master at 2000px+.",
        "owner": "Content / Design",
        "effort": "Medium",
    },
    "IMG_TOO_SMALL": {
        "why": "Thumbnail-size exports delivered as product masters.",
        "impact": "Blurry when zoomed; the visualizer stretches the texture and loses detail.",
        "fix": "Enforce a minimum of 800px on the short side at export.",
        "owner": "Content / Design",
        "effort": "Medium",
    },
    "IMG_TOO_LARGE": {
        "why": "Camera-ready files shipped without a resize step.",
        "impact": "Slow catalogue pages and wasted CDN bandwidth.",
        "fix": "Resize masters to the delivery standard before upload.",
        "owner": "Design",
        "effort": "Low",
    },
    "IMG_OVERSIZED_FILE": {
        "why": "No compression step in the delivery pipeline.",
        "impact": "Page weight blows past budget; mobile load time and Core Web Vitals suffer.",
        "fix": "Convert to WebP/AVIF at a 2.5 MB budget.",
        "owner": "Design / DevOps",
        "effort": "Low",
    },
    "IMG_UNDERSIZED_FILE": {
        "why": "File is suspiciously small - often a placeholder or a failed export.",
        "impact": "Likely broken or low quality even if it opens.",
        "fix": "Verify the source asset.",
        "owner": "Content",
        "effort": "Low",
    },
    "IMG_ASPECT": {
        "why": "Banner or lifestyle crops used in a square swatch slot.",
        "impact": "The swatch gets letterboxed or cropped in the grid.",
        "fix": "Export a 1:1 crop for the swatch and keep the lifestyle crop separately.",
        "owner": "Design",
        "effort": "Low",
    },
    "IMG_DUPLICATE": {
        "why": "The same photo was reused for multiple SKUs, or a file was uploaded twice.",
        "impact": "Two different products look identical - a direct source of 'wrong tile' complaints.",
        "fix": "Confirm each SKU's real swatch; replace the copies.",
        "owner": "Content / Merchandising",
        "effort": "Medium",
    },
    "IMG_UNSUPPORTED_FORMAT": {
        "why": "Asset delivered in a format the CDN/browser pipeline does not accept.",
        "impact": "Some browsers show nothing at all - silent failure only on certain devices.",
        "fix": "Deliver JPEG/PNG/WebP.",
        "owner": "Design / DevOps",
        "effort": "Low",
    },
    "URL_UNHEALTHY": {
        "why": "Frontend error, missing asset, expired token, or a staging-only route.",
        "impact": "The customer-facing 'View in room' experience is broken end to end.",
        "fix": "Fix the first console error, then re-run the visualizer check.",
        "owner": "Frontend",
        "effort": "High",
    },
}

DEFAULT_KNOWLEDGE = {
    "why": "A quality rule outside the expected envelope was triggered.",
    "impact": "Inconsistent customer experience if left unaddressed.",
    "fix": "Review the finding and correct the source data.",
    "owner": "Technical Support",
    "effort": "Medium",
}


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def analyze(run: AuditRun, settings: QASettings = DEFAULT_SETTINGS, use_ai: bool = True) -> dict[str, Any]:
    key = openai_api_key() if use_ai else None
    if key:
        try:
            result = _analyze_with_openai(run, settings, key)
            result["engine"] = f"openai:{settings.model}"
            return result
        except Exception as exc:  # noqa: BLE001 - always degrade gracefully
            fallback = _analyze_heuristic(run)
            fallback["engine"] = "heuristic"
            fallback["note"] = (
                f"OpenAI call failed ({type(exc).__name__}: {str(exc)[:140]}). "
                "Report generated by the deterministic analyst instead."
            )
            return fallback
    result = _analyze_heuristic(run)
    result["engine"] = "heuristic"
    result["note"] = (
        "No OPENAI_API_KEY configured - the deterministic analyst produced this "
        "report. Add a key in .env to enable the LLM narrative."
    )
    return result


def explain(code: str, settings: QASettings = DEFAULT_SETTINGS) -> dict[str, str]:
    """Per-finding knowledge lookup used by the dashboard drill-down."""
    return ISSUE_LIBRARY.get(code, DEFAULT_KNOWLEDGE)


# --------------------------------------------------------------------------- #
# Deterministic analyst
# --------------------------------------------------------------------------- #
def _analyze_heuristic(run: AuditRun) -> dict[str, Any]:
    findings = run.all_findings()
    by_code: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        by_code[f.code].append(f)

    counts = run.counts or {}
    worst = _worst_severity(findings)
    risk = _risk_level(run.score, worst, counts)

    top_codes = sorted(
        by_code.items(),
        key=lambda kv: (kv[1][0].severity.rank, -len(kv[1])),
    )[:5]

    top_risks = []
    for code, items in top_codes:
        knowledge = ISSUE_LIBRARY.get(code, DEFAULT_KNOWLEDGE)
        samples = [f.entity for f in items if f.entity][:3]
        top_risks.append(
            {
                "title": items[0].title,
                "code": code,
                "severity": items[0].severity.value,
                "occurrences": len(items),
                "why_it_matters": knowledge["why"],
                "customer_impact": knowledge["impact"],
                "fix": knowledge["fix"],
                "owner": knowledge["owner"],
                "examples": samples,
            }
        )

    stats = run.sku.stats if run.sku else {}
    summary = _summary_text(run, stats, worst)
    root_causes = _root_causes(run, by_code)
    plan = _remediation_plan(top_codes, worst)

    return {
        "engine": "heuristic",
        "generated_at": _now(),
        "risk_level": risk,
        "executive_summary": summary,
        "release_recommendation": _recommendation(run.score, worst),
        "top_risks": top_risks,
        "root_causes": root_causes,
        "remediation_plan": plan,
        "checks_to_automate_next": _next_automation(run, by_code),
        "confidence": _confidence(run),
    }


def _summary_text(run: AuditRun, stats: dict, worst: Severity) -> str:
    rows = stats.get("rows", 0)
    imgs = len(run.images)
    urls = len(run.url_checks)

    if not run.findings:
        return (
            f"This run checked {rows} product rows, {imgs} product images and {urls} "
            f"visualizer URL(s) from {run.csv_name or 'the uploaded file'} and found "
            f"no defects. Delivery readiness scores {run.score:g}/100 - {run.grade}. "
            "Every configured rule passed: identity and completeness, image quality and "
            "duplicate detection, and the visualizer loaded without browser errors. "
            "This catalogue is ready for delivery."
        )

    counts = run.counts
    parts = [
        f"This run checked {rows} product rows, {imgs} product images and {urls} "
        f"visualizer URLs from {run.csv_name or 'the uploaded file'}, producing "
        f"{len(run.findings)} findings "
        f"({counts.get('critical', 0)} critical, {counts.get('high', 0)} high, "
        f"{counts.get('medium', 0)} medium).",
        f"Delivery readiness scores {run.score:g}/100 - {run.grade}.",
    ]

    dominant = _dominant_theme(run)
    if dominant:
        parts.append(dominant)

    if worst is Severity.CRITICAL:
        parts.append(
            "At least one defect would be visible to a customer on first load, so "
            "this catalogue should not be promoted to production as-is."
        )
    elif worst is Severity.HIGH:
        parts.append(
            "No show-stopper was detected, but the high-severity items will generate "
            "support tickets if they ship unreviewed."
        )
    else:
        parts.append(
            "Only cosmetic and consistency issues remain - safe to ship once the "
            "medium items are triaged."
        )
    return " ".join(parts)


def _dominant_theme(run: AuditRun) -> str:
    modules = Counter(f.module for f in run.findings)
    if not modules:
        return ""
    module, count = modules.most_common(1)[0]
    label = {
        "sku_auditor": "product data",
        "image_inspector": "image quality",
        "visualizer_tester": "visualizer runtime",
    }.get(module, module)
    return (
        f"The concentration of issues is in {label} ({count} of {len(run.findings)} "
        "findings), which points at the export step rather than the frontend."
    )


def _root_causes(run: AuditRun, by_code: dict[str, list[Finding]]) -> list[dict]:
    causes: list[dict] = []

    def add(hypothesis: str, confidence: str, evidence: str) -> None:
        causes.append({"hypothesis": hypothesis, "confidence": confidence, "evidence": evidence})

    if {"IMG_BLURRY", "IMG_TOO_SMALL"} & by_code.keys():
        add(
            "Thumbnail assets are being delivered where master assets are expected.",
            "High" if len(by_code.get("IMG_TOO_SMALL", [])) >= 2 else "Medium",
            f"{len(by_code.get('IMG_BLURRY', []))} blurry and "
            f"{len(by_code.get('IMG_TOO_SMALL', []))} under-resolution images found; "
            "both are symptoms of a resize step happening too early in the pipeline.",
        )

    if "IMG_MISSING" in by_code or "SKU_MISSING_FIELD" in by_code:
        add(
            "The PIM record and the CDN are out of sync - the export is ahead of the upload.",
            "Medium",
            f"{len(by_code.get('IMG_MISSING', []))} missing image reference(s) and "
            f"{len(by_code.get('SKU_MISSING_FIELD', []))} blank required field(s).",
        )

    if "IMG_DUPLICATE" in by_code:
        add(
            "Swatches are being copied between SKUs to save time, so distinct products share one photo.",
            "High",
            f"{len(by_code['IMG_DUPLICATE'])} image(s) matched another product's asset at the "
            "perceptual-hash level.",
        )

    if "SKU_DUPLICATE" in by_code or "SKU_DUPLICATE_ROW" in by_code:
        add(
            "No uniqueness constraint on SKU at import time.",
            "High",
            f"{len(by_code.get('SKU_DUPLICATE', []))} duplicate SKU group(s) and "
            f"{len(by_code.get('SKU_DUPLICATE_ROW', []))} fully duplicated row(s).",
        )

    if "URL_UNHEALTHY" in by_code:
        add(
            "The visualizer build or its asset paths differ between environments.",
            "Medium",
            f"{len(by_code['URL_UNHEALTHY'])} URL(s) failed automated health checks - "
            "check the first console error for the shared root cause.",
        )

    if "SKU_HTML" in by_code or "SKU_ENCODING" in by_code:
        add(
            "Records are being hand-edited in a spreadsheet instead of the PIM.",
            "Medium",
            "HTML markup and encoding artefacts both indicate copy/paste or a "
            "non-UTF-8 save from Excel.",
        )

    if not causes:
        add(
            "No systemic pattern found - the remaining findings look like isolated data-entry slips.",
            "Medium",
            "Findings are spread evenly with no repeated code cluster.",
        )
    return causes[:5]


def _remediation_plan(top_codes: list[tuple[str, list[Finding]]], worst: Severity) -> list[dict]:
    plan: list[dict] = []
    seen_owners: Counter = Counter()
    for rank, (code, items) in enumerate(top_codes, start=1):
        knowledge = ISSUE_LIBRARY.get(code, DEFAULT_KNOWLEDGE)
        plan.append(
            {
                "step": f"{rank}. {items[0].title}",
                "detail": knowledge["fix"],
                "priority": items[0].severity.label,
                "effort": knowledge["effort"],
                "owner_role": knowledge["owner"],
                "affected_items": len(items),
            }
        )
        seen_owners[knowledge["owner"]] += 1

    if worst in (Severity.CRITICAL, Severity.HIGH):
        plan.append(
            {
                "step": f"{len(plan) + 1}. Re-run the audit on the corrected export",
                "detail": "Treat the QA score as a release gate: block delivery below 85.",
                "priority": "High",
                "effort": "Low",
                "owner_role": "Technical Support",
                "affected_items": 0,
            }
        )
    return plan


def _next_automation(run: AuditRun, by_code: dict[str, list[Finding]]) -> list[str]:
    ideas = [
        "Run this audit automatically on every PIM export, before the file reaches the delivery folder.",
        "Post the JSON result into the ticket/CI run so failures are attached to the release, not to a person.",
    ]
    if "URL_UNHEALTHY" in by_code or run.url_checks:
        ideas.append(
            "Add a scheduled visualizer smoke test (every 30 min) with alerting on console errors."
        )
    if any(code.startswith("IMG_") for code in by_code):
        ideas.append(
            "Generate a side-by-side visual diff of expected vs actual tile render per SKU."
        )
    ideas.append(
        "Drive the visualizer UI: select a room, pick the product, screenshot the result, and compare against a golden image."
    )
    return ideas


def _confidence(run: AuditRun) -> float:
    evidence = len(run.images) + len(run.url_checks) + (run.sku.stats.get("rows", 0) if run.sku else 0)
    if evidence >= 60:
        return 0.86
    if evidence >= 20:
        return 0.74
    if evidence >= 5:
        return 0.62
    return 0.5


def _risk_level(score: float, worst: Severity, counts: dict) -> str:
    if counts.get("critical"):
        return "Critical"
    if counts.get("high") or score < 70:
        return "High"
    if counts.get("medium") or score < 85:
        return "Medium"
    return "Low"


def _recommendation(score: float, worst: Severity) -> str:
    if worst is Severity.CRITICAL:
        return "Hold delivery - fix the critical findings first."
    if score < 70:
        return "Do not deliver yet - remediation required."
    if score < 85:
        return "Deliver only after the high-severity items are cleared."
    if score < 95:
        return "Ship after a quick cleanup pass."
    return "Ready to deliver."


def _worst_severity(findings: list[Finding]) -> Severity:
    if not findings:
        return Severity.INFO
    return min((f.severity for f in findings), key=lambda s: s.rank)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# --------------------------------------------------------------------------- #
# LLM analyst
# --------------------------------------------------------------------------- #
SYSTEM_PROMPT = """You are the senior technical QA lead at Tilesview.ai, a tile and \
surface visualisation platform. You review automated QA output for product catalogue \
deliveries and write short, blunt, technically credible reports for the support and \
implementation team.

Rules:
- Only use the evidence provided. Never invent SKUs, URLs or file names.
- Write for a technical support engineer who must act today.
- Be specific about customer impact.
- No marketing language, no filler.

Return ONLY a JSON object with exactly these keys:
{
  "risk_level": "Critical|High|Medium|Low",
  "executive_summary": "3-5 sentences",
  "release_recommendation": "one sentence",
  "top_risks": [{"title","severity","occurrences","why_it_matters","customer_impact","fix","owner","examples":[]}],
  "root_causes": [{"hypothesis","confidence","evidence"}],
  "remediation_plan": [{"step","detail","priority","effort","owner_role","affected_items"}],
  "checks_to_automate_next": ["..."],
  "confidence": 0.0
}"""


def _build_payload(run: AuditRun, settings: QASettings) -> dict:
    findings = run.all_findings()
    grouped = defaultdict(list)
    for f in findings:
        grouped[f.code].append(f)

    compact = []
    for code, items in sorted(grouped.items(), key=lambda kv: -len(kv[1]))[
        : settings.max_top_risks_in_prompt
    ]:
        compact.append(
            {
                "code": code,
                "title": items[0].title,
                "severity": items[0].severity.value,
                "occurrences": len(items),
                "examples": [f.entity for f in items if f.entity][:3],
                "sample_detail": items[0].detail[:220],
            }
        )

    stats = dict(run.sku.stats) if run.sku else {}
    stats.pop("mapped", None)
    return {
        "summary": run.summary(),
        "dataset": stats,
        "image_stats": getattr(run, "image_stats", {}) or {},
        "url_stats": getattr(run, "url_stats", {}) or {},
        "findings": compact,
        "duplicate_groups": [g.refs for g in run.duplicate_groups][:5],
    }


def _analyze_with_openai(run: AuditRun, settings: QASettings, key: str) -> dict:
    import json

    from openai import OpenAI

    client = OpenAI(api_key=key)
    payload = _build_payload(run, settings)
    user = "QA run evidence (JSON):\n" + json.dumps(payload, ensure_ascii=False)[:12000]

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]
    try:
        resp = client.chat.completions.create(
            model=settings.model,
            messages=messages,
            temperature=0.2,
            response_format={"type": "json_object"},
        )
    except Exception:
        # older/newer SDKs may reject response_format - retry without it
        resp = client.chat.completions.create(
            model=settings.model, messages=messages, temperature=0.2
        )

    raw = (resp.choices[0].message.content or "").strip()
    data = json.loads(_strip_fence(raw))
    result = _normalise_llm(data, run)
    result["generated_at"] = _now()
    return result


def _strip_fence(text: str) -> str:
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    return text.strip().strip("`")


def _normalise_llm(data: dict, run: AuditRun) -> dict:
    """Trust but verify: coerce the model output into our schema."""
    result = {
        "risk_level": str(data.get("risk_level") or _risk_level(run.score, Severity.INFO, run.counts)),
        "executive_summary": str(data.get("executive_summary") or "").strip(),
        "release_recommendation": str(data.get("release_recommendation") or "").strip(),
        "top_risks": [],
        "root_causes": [],
        "remediation_plan": [],
        "checks_to_automate_next": [],
        "confidence": 0.0,
    }
    for item in data.get("top_risks") or []:
        if isinstance(item, dict) and item.get("title"):
            result["top_risks"].append(
                {
                    "title": str(item.get("title")),
                    "code": str(item.get("code", "")),
                    "severity": str(item.get("severity", "medium")).lower(),
                    "occurrences": int(item.get("occurrences") or 0),
                    "why_it_matters": str(item.get("why_it_matters", "")),
                    "customer_impact": str(item.get("customer_impact", "")),
                    "fix": str(item.get("fix", "")),
                    "owner": str(item.get("owner", "")),
                    "examples": [str(x) for x in (item.get("examples") or [])][:4],
                }
            )
    for item in data.get("root_causes") or []:
        if isinstance(item, dict) and item.get("hypothesis"):
            result["root_causes"].append(
                {
                    "hypothesis": str(item["hypothesis"]),
                    "confidence": str(item.get("confidence", "Medium")),
                    "evidence": str(item.get("evidence", "")),
                }
            )
    for item in data.get("remediation_plan") or []:
        if isinstance(item, dict) and item.get("step"):
            result["remediation_plan"].append(
                {
                    "step": str(item["step"]),
                    "detail": str(item.get("detail", "")),
                    "priority": str(item.get("priority", "")),
                    "effort": str(item.get("effort", "")),
                    "owner_role": str(item.get("owner_role", "")),
                    "affected_items": int(item.get("affected_items") or 0),
                }
            )
    result["checks_to_automate_next"] = [
        str(x) for x in (data.get("checks_to_automate_next") or [])
    ][:8]
    try:
        result["confidence"] = max(0.0, min(1.0, float(data.get("confidence") or 0.7)))
    except (TypeError, ValueError):
        result["confidence"] = 0.7
    return result
