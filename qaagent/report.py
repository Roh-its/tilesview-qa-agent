"""
Report generation - one AuditRun in, four artefacts out.

* JSON      -> machine readable, feeds CI / dashboards / retesting
* Markdown  -> pastes into Jira, Confluence or Slack
* HTML      -> self-contained, email-ready, with image thumbnails and screenshots
* CSV       -> one row per finding, for a support triage sheet
"""

from __future__ import annotations

import base64
import csv
import html
import io
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from config import APP_NAME, APP_VERSION, RUNS_DIR
from .image_inspector import thumbnail_bytes
from .models import AuditRun, Severity

SEVERITY_COLOR = {
    "critical": "#b3261e",
    "high": "#d9480f",
    "medium": "#b8860b",
    "low": "#3d6b99",
    "info": "#6b7280",
}


# --------------------------------------------------------------------------- #
# Serialisation
# --------------------------------------------------------------------------- #
def to_dict(run: AuditRun) -> dict:
    return {
        "app": {"name": APP_NAME, "version": APP_VERSION},
        "meta": {
            "run_id": run.run_id,
            "started_at": run.started_at,
            "finished_at": run.finished_at,
            "csv": run.csv_name,
            "workdir": run.workdir,
            "settings": run.settings,
            "entities_scored": run.entities,
            "warnings": run.warnings,
        },
        "summary": run.summary(),
        "sku": {
            "stats": run.sku.stats if run.sku else {},
            "issues": run.sku.issues if run.sku else [],
        },
        "images": {
            "stats": run.image_stats,
            "records": [
                {k: v for k, v in r.to_dict().items() if k not in ("local_path", "sig")}
                for r in run.images
            ],
            "duplicate_groups": [g.to_dict() for g in run.duplicate_groups],
        },
        "visualizers": {
            "stats": run.url_stats,
            "checks": [c.to_dict() for c in run.url_checks],
        },
        "findings": [f.to_dict() for f in run.findings],
        "ai": run.ai,
    }


def findings_dataframe(run: AuditRun) -> pd.DataFrame:
    rows = [
        {
            "Severity": f.severity.label,
            "Module": f.module,
            "Code": f.code,
            "Issue": f.title,
            "Entity": f.entity,
            "Detail": f.detail,
            "Suggested fix": f.suggestion,
        }
        for f in run.findings
    ]
    df = pd.DataFrame(rows)
    if not df.empty:
        df["_rank"] = [f.severity.rank for f in run.findings]
        df = df.sort_values("_rank").drop(columns="_rank").reset_index(drop=True)
    return df


# --------------------------------------------------------------------------- #
# Markdown
# --------------------------------------------------------------------------- #
def render_markdown(run: AuditRun) -> str:
    s = run.summary()
    ai = run.ai or {}
    lines: list[str] = []
    add = lines.append

    add(f"# {APP_NAME} - QA Report")
    add("")
    add(f"**Run** `{s['run_id']}` | **File** `{s['csv_name']}` | **Generated** {s['finished_at']}")
    add("")
    add(f"## Verdict: {run.grade} ({run.score:g}/100)")
    add("")
    add(
        f"| Critical | High | Medium | Low | Rows | Images | URLs | Duplicate groups |\n"
        f"|---|---|---|---|---|---|---|---|\n"
        f"| {s['counts'].get('critical',0)} | {s['counts'].get('high',0)} | "
        f"{s['counts'].get('medium',0)} | {s['counts'].get('low',0)} | "
        f"{s['rows_checked']} | {s['images_checked']} | {s['urls_checked']} | "
        f"{s['duplicate_groups']} |"
    )
    add("")
    if ai.get("executive_summary"):
        add("## Executive summary")
        add("")
        add(ai["executive_summary"])
        add("")
        add(f"**Risk level:** {ai.get('risk_level','-')}  ")
        add(f"**Recommendation:** {ai.get('release_recommendation','-')}  ")
        add(f"**Engine:** `{ai.get('engine','-')}` | confidence {ai.get('confidence',0):.0%}")
        add("")

    if ai.get("top_risks"):
        add("## Top risks")
        add("")
        for i, risk in enumerate(ai["top_risks"], 1):
            add(f"### {i}. {risk.get('title')} ({risk.get('severity','').title()}, x{risk.get('occurrences',0)})")
            add(f"- **Why it matters:** {risk.get('why_it_matters','')}")
            add(f"- **Customer impact:** {risk.get('customer_impact','')}")
            add(f"- **Fix:** {risk.get('fix','')}")
            add(f"- **Owner:** {risk.get('owner','')}")
            if risk.get("examples"):
                add(f"- **Examples:** {', '.join(risk['examples'])}")
            add("")

    if ai.get("root_causes"):
        add("## Root-cause hypotheses")
        add("")
        for cause in ai["root_causes"]:
            add(f"- **{cause.get('hypothesis')}** ({cause.get('confidence')} confidence)  ")
            add(f"  {cause.get('evidence','')}")
        add("")

    if ai.get("remediation_plan"):
        add("## Remediation plan")
        add("")
        add("| # | Step | Priority | Effort | Owner | Items |")
        add("|---|---|---|---|---|---|")
        for i, step in enumerate(ai["remediation_plan"], 1):
            add(
                f"| {i} | {step.get('step')} | {step.get('priority')} | "
                f"{step.get('effort')} | {step.get('owner_role')} | {step.get('affected_items')} |"
            )
        add("")

    # ---- findings ------------------------------------------------------- #
    add(f"## Findings ({len(run.findings)})")
    add("")
    add("| Severity | Module | Code | Entity | Detail |")
    add("|---|---|---|---|---|")
    for f in run.findings[:400]:
        add(
            f"| {f.severity.label} | {f.module} | `{f.code}` | "
            f"{_md(f.entity)} | {_md(f.detail)} |"
        )
    if len(run.findings) > 400:
        add(f"\n_... {len(run.findings) - 400} more findings in the JSON export._")
    add("")

    if run.duplicate_groups:
        add("## Duplicate image groups")
        add("")
        for i, group in enumerate(run.duplicate_groups, 1):
            add(f"{i}. distance {group.distance}: " + ", ".join(f"`{r}`" for r in group.refs))
        add("")

    if run.url_checks:
        add("## Visualizer checks")
        add("")
        add("| URL | Status | Load | Console errors | Failed requests | Canvas |")
        add("|---|---|---|---|---|---|")
        for c in run.url_checks:
            add(
                f"| {_md(c.url)} | {'healthy' if c.ok else 'FAILED'} | {c.load_ms} ms | "
                f"{len(c.console_errors)} | {len(c.failed_requests)} | {c.canvas_count} |"
            )
        add("")

    if ai.get("checks_to_automate_next"):
        add("## Next automation steps")
        add("")
        for idea in ai["checks_to_automate_next"]:
            add(f"- {idea}")
        add("")

    add("---")
    add(f"_Generated by {APP_NAME} v{APP_VERSION} on {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}_")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# HTML (self-contained, email-ready)
# --------------------------------------------------------------------------- #
def render_html(run: AuditRun, max_thumbnails: int = 12) -> str:
    s = run.summary()
    ai = run.ai or {}
    e = html.escape

    def severity_chip(sev: str) -> str:
        color = SEVERITY_COLOR.get(sev, "#6b7280")
        return (
            f'<span class="chip" style="background:{color}">{e(sev.title())}</span>'
        )

    cards = [
        ("QA score", f"{run.score:g}<small>/100</small>", SEVERITY_COLOR["info"]),
        ("Critical", str(s["counts"].get("critical", 0)), SEVERITY_COLOR["critical"]),
        ("High", str(s["counts"].get("high", 0)), SEVERITY_COLOR["high"]),
        ("Medium", str(s["counts"].get("medium", 0)), SEVERITY_COLOR["medium"]),
        ("Rows", str(s["rows_checked"]), "#334155"),
        ("Images", str(s["images_checked"]), "#334155"),
        ("URLs", str(s["urls_checked"]), "#334155"),
    ]
    card_html = "".join(
        f'<div class="card"><div class="card-label">{e(label)}</div>'
        f'<div class="card-value" style="color:{color}">{value}</div></div>'
        for label, value, color in cards
    )

    risk_rows = "".join(
        f"""<div class="risk">
              <div class="risk-head">{severity_chip(r.get('severity','medium'))}
                <strong>{e(r.get('title',''))}</strong>
                <span class="muted">x{r.get('occurrences',0)}</span></div>
              <p><b>Why it matters:</b> {e(r.get('why_it_matters',''))}</p>
              <p><b>Customer impact:</b> {e(r.get('customer_impact',''))}</p>
              <p><b>Fix:</b> {e(r.get('fix',''))} <span class="muted">({e(r.get('owner',''))})</span></p>
              {('<p class="muted">Examples: ' + e(', '.join(r.get('examples', []))) + '</p>') if r.get('examples') else ''}
            </div>"""
        for r in ai.get("top_risks", [])
    )

    cause_rows = "".join(
        f"<li><b>{e(c.get('hypothesis',''))}</b> "
        f'<span class="muted">({e(str(c.get("confidence","")))})</span><br>'
        f'<span class="muted">{e(c.get("evidence",""))}</span></li>'
        for c in ai.get("root_causes", [])
    )

    plan_rows = "".join(
        f"<tr><td>{i}</td><td>{e(p.get('step',''))}<br>"
        f'<span class="muted">{e(p.get("detail",""))}</span></td>'
        f"<td>{e(str(p.get('priority','')))}</td><td>{e(str(p.get('effort','')))}</td>"
        f"<td>{e(str(p.get('owner_role','')))}</td><td>{p.get('affected_items',0)}</td></tr>"
        for i, p in enumerate(ai.get("remediation_plan", []), 1)
    )

    finding_rows = "".join(
        f"<tr><td>{severity_chip(f.severity.value)}</td><td>{e(f.module)}</td>"
        f"<td><code>{e(f.code)}</code></td><td>{e(f.entity)}</td>"
        f"<td>{e(f.detail)}</td></tr>"
        for f in run.findings[:500]
    )

    # thumbnails of the worst flagged images
    flagged = [r for r in run.images if r.flags][:max_thumbnails]
    thumbs = []
    for rec in flagged:
        b64 = thumbnail_bytes(rec, 180)
        if not b64:
            continue
        badges = " ".join(
            f'<span class="mini" style="background:{SEVERITY_COLOR.get("high","#d9480f")}">{e(x)}</span>'
            for x in rec.flags
        )
        thumbs.append(
            f'<figure><img src="data:image/jpeg;base64,{base64.b64encode(b64).decode()}">'
            f"<figcaption>{e(rec.ref)}<br>{e(rec.dimensions)} · {e(rec.size_human)}<br>{badges}"
            "</figcaption></figure>"
        )
    thumbs_html = (
        f'<h2>Flagged images</h2><div class="grid">{"".join(thumbs)}</div>'
        if thumbs
        else ""
    )

    url_rows = "".join(
        f"<tr><td>{e(c.url)}</td>"
        f'<td>{"<b style=color:#2f7d32>healthy</b>" if c.ok else "<b style=color:#b3261e>FAILED</b>"}</td>'
        f"<td>{c.load_ms} ms</td><td>{len(c.console_errors)}</td>"
        f"<td>{len(c.failed_requests)}</td><td>{len(c.broken_images)}</td>"
        f"<td>{c.canvas_count}</td>"
        f"<td><small>{e((c.console_errors or c.page_errors or [c.error or ''])[0])[:160]}</small></td></tr>"
        for c in run.url_checks
    )

    dup_html = ""
    if run.duplicate_groups:
        items = "".join(
            f"<li>distance {g.distance}: " + ", ".join(f"<code>{e(r)}</code>" for r in g.refs) + "</li>"
            for g in run.duplicate_groups
        )
        dup_html = f"<h2>Duplicate image groups</h2><ul>{items}</ul>"

    next_html = ""
    if ai.get("checks_to_automate_next"):
        next_html = (
            "<h2>Next automation steps</h2><ul>"
            + "".join(f"<li>{e(x)}</li>" for x in ai["checks_to_automate_next"])
            + "</ul>"
        )

    score_color = (
        "#2f7d32" if run.score >= 85 else "#b8860b" if run.score >= 70 else "#b3261e"
    )

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(APP_NAME)} - {e(run.run_id)}</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:32px; background:#f4f6f8; font:15px/1.55 -apple-system,"Segoe UI",Roboto,sans-serif; color:#1f2937; }}
  .wrap {{ max-width:1080px; margin:0 auto; }}
  header {{ background:linear-gradient(135deg,#0f2e4d,#155e75); color:#fff; padding:28px 32px; border-radius:14px; }}
  header h1 {{ margin:0 0 6px; font-size:23px; letter-spacing:-.2px; }}
  header .meta {{ opacity:.85; font-size:13px; }}
  .verdict {{ display:inline-block; margin-top:14px; padding:8px 16px; border-radius:999px;
              background:{score_color}; color:#fff; font-weight:600; }}
  .cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(120px,1fr)); gap:12px; margin:20px 0; }}
  .card {{ background:#fff; border:1px solid #e5e7eb; border-radius:12px; padding:14px 16px; }}
  .card-label {{ font-size:11px; text-transform:uppercase; letter-spacing:.06em; color:#6b7280; }}
  .card-value {{ font-size:26px; font-weight:700; margin-top:2px; }}
  .card-value small {{ font-size:13px; color:#9ca3af; font-weight:500; }}
  section, .panel {{ background:#fff; border:1px solid #e5e7eb; border-radius:14px; padding:22px 26px; margin:18px 0; }}
  h2 {{ font-size:16px; margin:0 0 14px; text-transform:uppercase; letter-spacing:.05em; color:#374151; }}
  h2:not(:first-child) {{ margin-top:28px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13.5px; }}
  th {{ text-align:left; background:#f9fafb; color:#4b5563; font-size:11px; text-transform:uppercase;
        letter-spacing:.05em; padding:9px 10px; border-bottom:1px solid #e5e7eb; }}
  td {{ padding:9px 10px; border-bottom:1px solid #f1f5f9; vertical-align:top; }}
  code {{ background:#f1f5f9; padding:1px 5px; border-radius:4px; font-size:12px; }}
  .chip {{ display:inline-block; padding:2px 9px; border-radius:999px; color:#fff; font-size:11px;
           font-weight:600; letter-spacing:.02em; }}
  .mini {{ display:inline-block; padding:1px 6px; border-radius:4px; color:#fff; font-size:10px; margin:2px 2px 0 0; }}
  .muted {{ color:#6b7280; font-size:12.5px; }}
  .risk {{ border-left:3px solid #d1d5db; padding:2px 0 2px 14px; margin-bottom:18px; }}
  .risk-head {{ display:flex; align-items:center; gap:8px; margin-bottom:6px; }}
  .risk p {{ margin:3px 0; font-size:13.5px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(160px,1fr)); gap:14px; }}
  figure {{ margin:0; background:#f9fafb; border:1px solid #e5e7eb; border-radius:10px; padding:8px; }}
  figure img {{ width:100%; height:130px; object-fit:cover; border-radius:6px; display:block; }}
  figcaption {{ font-size:11px; color:#4b5563; margin-top:6px; word-break:break-all; }}
  footer {{ text-align:center; color:#9ca3af; font-size:12px; margin:28px 0 8px; }}
</style></head>
<body><div class="wrap">
<header>
  <h1>{e(APP_NAME)}</h1>
  <div class="meta">Run <b>{e(run.run_id)}</b> · {e(run.csv_name)} · {e(_nice_time(run.finished_at))}</div>
  <div class="verdict">Verdict: {e(run.grade)} · {run.score:g}/100</div>
</header>

<div class="cards">{card_html}</div>

<section>
  <h2>Executive summary</h2>
  <p>{e(ai.get('executive_summary','No summary generated.'))}</p>
  <p><b>Risk level:</b> {e(str(ai.get('risk_level','-')))}
     &nbsp;·&nbsp; <b>Recommendation:</b> {e(str(ai.get('release_recommendation','-')))}
     &nbsp;·&nbsp; <b>Engine:</b> <code>{e(str(ai.get('engine','-')))}</code>
     &nbsp;·&nbsp; confidence {float(ai.get('confidence') or 0):.0%}</p>
</section>

{('<section><h2>Top risks</h2>' + risk_rows + '</section>') if risk_rows else ''}
{('<section><h2>Root-cause hypotheses</h2><ul>' + cause_rows + '</ul></section>') if cause_rows else ''}
{('<section><h2>Remediation plan</h2><table><tr><th>#</th><th>Step</th><th>Priority</th><th>Effort</th><th>Owner</th><th>Items</th></tr>' + plan_rows + '</table></section>') if plan_rows else ''}
{thumbs_html}
{dup_html}

<section>
  <h2>Findings ({len(run.findings)})</h2>
  <table><tr><th>Severity</th><th>Module</th><th>Code</th><th>Entity</th><th>Detail</th></tr>
  {finding_rows}</table>
</section>

{('<section><h2>Visualizer checks</h2><table><tr><th>URL</th><th>Result</th><th>Load</th><th>Console</th><th>Net</th><th>Broken</th><th>Canvas</th><th>First error</th></tr>' + url_rows + '</table></section>') if url_rows else ''}
{next_html}

<footer>Generated by {e(APP_NAME)} v{e(APP_VERSION)} · {datetime.now(timezone.utc):%Y-%m-%d %H:%M UTC}</footer>
</div></body></html>"""


# --------------------------------------------------------------------------- #
# Persistence
# --------------------------------------------------------------------------- #
def save_reports(run: AuditRun, outdir: str | Path | None = None) -> dict[str, str]:
    target = Path(outdir) if outdir else RUNS_DIR / f"{run.run_id}"
    target.mkdir(parents=True, exist_ok=True)
    stem = f"qa-report-{run.run_id}"

    json_path = target / f"{stem}.json"
    md_path = target / f"{stem}.md"
    html_path = target / f"{stem}.html"
    csv_path = target / f"{stem}.csv"

    json_path.write_text(
        json.dumps(to_dict(run), indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    md_path.write_text(render_markdown(run), encoding="utf-8")
    html_path.write_text(render_html(run), encoding="utf-8")

    df = findings_dataframe(run)
    with csv_path.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=["Severity", "Module", "Code", "Issue", "Entity", "Detail", "Suggested fix"],
        )
        writer.writeheader()
        writer.writerows(df.to_dict("records") if not df.empty else [])

    run.artifacts = {
        "json": str(json_path),
        "markdown": str(md_path),
        "html": str(html_path),
        "csv": str(csv_path),
    }
    return run.artifacts


def _md(text: str) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def _nice_time(iso: str) -> str:
    """ISO-8601 -> '12 Dec 2026, 13:20 UTC' for humans."""
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %Y, %H:%M UTC")
    except (TypeError, ValueError):
        return iso or "-"
