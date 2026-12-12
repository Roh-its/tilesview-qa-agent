"""
Tilesview AI Technical QA Agent - Streamlit dashboard
=====================================================

    streamlit run app.py

Four modules, one workspace:

1. AI SKU Auditor          - product CSV / SKU validation
2. Computer Vision Inspector - duplicate, blurry, blank, corrupt images
3. Automated Visualizer Tester - headless Chromium health checks
4. AI Technical Report Generator - findings -> actionable technical report
"""

from __future__ import annotations

import html
import os
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

# Streamlit Community Cloud exposes secrets as st.secrets, while the pipeline
# reads environment variables. Bridge the two once at import time so the LLM
# narrative can be enabled from the Cloud dashboard without a .env file.
try:
    for _key in ("OPENAI_API_KEY", "OPENAI_MODEL"):
        if not os.environ.get(_key) and _key in st.secrets:
            os.environ[_key] = str(st.secrets[_key])
except Exception:  # no secrets.toml (normal local run)
    pass

from config import (  # noqa: E402
    APP_NAME,
    APP_VERSION,
    CACHE_DIR,
    DEFAULT_SETTINGS,
    QASettings,
    SAMPLE_DIR,
    openai_api_key,
)
from qaagent import ai_reporter, pipeline, report as report_mod  # noqa: E402
from qaagent.image_inspector import (  # noqa: E402
    blur_grade,
    focus_heat,
    human_file_size,
    thumbnail_bytes,
)
from qaagent.models import AuditRun  # noqa: E402

SEVERITY_COLOR = {
    "critical": "#b3261e",
    "high": "#d9480f",
    "medium": "#b8860b",
    "low": "#3d6b99",
    "info": "#6b7280",
}

SAMPLE_MAIN = SAMPLE_DIR / "products.csv"
SAMPLE_CLEAN = SAMPLE_DIR / "products_clean.csv"
DEFAULT_MODEL = "gpt-4o-mini"


# --------------------------------------------------------------------------- #
# Page setup
# --------------------------------------------------------------------------- #
def _init_state() -> None:
    st.session_state.setdefault("run", None)
    st.session_state.setdefault("source_label", "")


def _inject_css() -> None:
    st.markdown(
        """
        <style>
          .block-container { padding-top: 2.2rem; max-width: 1400px; }
          .tv-hero {
            background: linear-gradient(120deg, #0b2540 0%, #12506b 55%, #0e7490 100%);
            color: #fff; border-radius: 16px; padding: 26px 30px; margin-bottom: 18px;
            box-shadow: 0 12px 30px -18px rgba(2,32,52,.7);
          }
          .tv-hero h1 { margin: 0 0 6px; font-size: 26px; letter-spacing: -.4px; }
          .tv-hero p { margin: 0; opacity: .85; font-size: 14px; }
          .tv-verdict {
            display: inline-block; margin-top: 14px; padding: 7px 16px; border-radius: 999px;
            background: rgba(255,255,255,.14); border: 1px solid rgba(255,255,255,.28);
            font-weight: 600; font-size: 13px; letter-spacing: .02em;
          }
          .tv-card {
            border: 1px solid #e2e8f0; border-radius: 12px; padding: 16px 18px;
            background: #fff; height: 100%;
          }
          .tv-card h4 { margin: 0 0 8px; font-size: 14px; color: #0f172a; }
          .tv-card p { margin: 4px 0; font-size: 13px; color: #475569; }
          .tv-chip {
            display: inline-block; padding: 2px 9px; border-radius: 999px; color: #fff;
            font-size: 11px; font-weight: 600; margin-right: 6px;
          }
          .tv-muted { color: #64748b; font-size: 12.5px; }
          .tv-kpi { border: 1px solid #e2e8f0; border-radius: 12px; padding: 14px 16px; background:#fff; }
          .tv-kpi .label { font-size: 10.5px; text-transform: uppercase; letter-spacing: .05em;
                           color: #64748b; white-space: nowrap; overflow: hidden;
                           text-overflow: ellipsis; }
          .tv-kpi .value { font-size: 23px; font-weight: 700; margin-top: 2px; }
          .stTabs [data-baseweb="tab-list"] { gap: 6px; }
          .stTabs [data-baseweb="tab"] { padding: 8px 14px; }
        </style>
        """,
        unsafe_allow_html=True,
    )


# --------------------------------------------------------------------------- #
# Sidebar
# --------------------------------------------------------------------------- #
def _sidebar() -> tuple[str, QASettings, dict, bool]:
    settings = QASettings()
    opts = {"images": True, "urls": True, "ai": True, "llm": True, "upload": None}

    with st.sidebar:
        st.markdown(f"### {APP_NAME}")
        st.caption(f"v{APP_VERSION} · technical support QA")

        # a landing-page button can pre-select the source for the next run
        if "pending_source" in st.session_state:
            st.session_state["source"] = st.session_state.pop("pending_source")

        source = st.radio(
            "Catalogue source",
            [
                "Demo catalogue (seeded defects)",
                "Clean catalogue (baseline)",
                "Upload CSV",
            ],
            key="source",
            help="The demo catalogue contains deliberately broken records, images "
            "and visualizers so every module has something to report.",
        )

        if source == "Upload CSV":
            opts["upload"] = st.file_uploader("Product CSV", type=["csv"])

        st.divider()
        st.markdown("**Modules**")
        opts["images"] = st.toggle("Image inspection (CV)", True)
        opts["urls"] = st.toggle("Visualizer testing (Playwright)", True)
        opts["ai"] = st.toggle("AI technical report", True)

        with st.expander("Image & visualizer rules", expanded=False):
            settings.min_dim = st.slider("Min. dimension (px)", 200, 2000, 800, 50)
            settings.max_file_mb = st.number_input(
                "Max. file size (MB)", 0.5, 20.0, 2.5, 0.5
            )
            settings.blur_threshold = st.slider("Blur threshold", 10, 300, 90, 5)
            settings.dup_hamming = st.slider("Duplicate hash distance", 0, 16, 6, 1)
            settings.require_square = st.toggle("Tile swatches must be square", True)
            settings.max_urls = st.slider("Visualizer URLs per run", 1, 20, 8)
            settings.headless = st.toggle("Headless browser", True)
            settings.settle_ms = st.slider(
                "Render settle time (ms)", 500, 8000, 2500, 500
            )

        with st.expander("AI report", expanded=False):
            key = openai_api_key()
            opts["llm"] = st.toggle("Use OpenAI when a key is present", True)
            settings.model = st.text_input(
                "Model", value=DEFAULT_MODEL
            )
            if key:
                st.success(f"OpenAI key detected · model `{settings.model}`")
            else:
                st.info(
                    "No `OPENAI_API_KEY` found - the deterministic analyst will "
                    "write the report. Training still works fully offline."
                )

        run_clicked = st.button("Run QA audit", type="primary", width="stretch")
        if st.session_state.get("run"):
            if st.button("Clear results", width="stretch"):
                st.session_state["run"] = None
                st.rerun()

        st.divider()
        st.caption(
            "All checks run locally. The only outbound calls are the optional "
            "OpenAI request and any image/visualizer URLs you provide."
        )

    return source, settings, opts, run_clicked


# --------------------------------------------------------------------------- #
# Execution
# --------------------------------------------------------------------------- #
def _resolve_csv(source: str, upload) -> Path | None:
    if source == "Demo catalogue (seeded defects)":
        if not SAMPLE_MAIN.exists():
            return None
        return SAMPLE_MAIN
    if source == "Clean catalogue (baseline)":
        if not SAMPLE_CLEAN.exists():
            return None
        return SAMPLE_CLEAN
    if upload is not None:
        target = CACHE_DIR / f"upload_{upload.name}"
        target.write_bytes(upload.getbuffer())
        return target
    return None


def _execute(source: str, settings: QASettings, opts: dict) -> None:
    csv_path = _resolve_csv(source, opts.get("upload"))
    if csv_path is None:
        if source == "Upload CSV":
            st.sidebar.error("Choose a CSV file first.")
        else:
            st.sidebar.error(
                "Demo data is missing. Run `python scripts/make_sample_data.py`."
            )
        return

    bar = st.progress(0.0, text="Preparing QA run ...")

    def progress(message: str, pct: float) -> None:
        bar.progress(min(1.0, max(0.0, pct)), text=message)

    try:
        run = pipeline.run_audit(
            csv_path,
            settings=settings,
            run_images=opts["images"],
            run_urls=opts["urls"],
            run_ai=opts["ai"],
            use_llm=opts["llm"],
            save=True,
            progress=progress,
        )
    except Exception as exc:  # noqa: BLE001
        bar.empty()
        st.error(f"Audit failed: {type(exc).__name__}: {exc}")
        st.exception(exc)
        return

    bar.empty()
    st.session_state["run"] = run
    st.session_state["source_label"] = csv_path.name
    st.rerun()


# --------------------------------------------------------------------------- #
# Landing
# --------------------------------------------------------------------------- #
def _landing() -> None:
    st.markdown(
        f"""
        <div class="tv-hero">
          <h1>{APP_NAME}</h1>
          <p>Automated product validation, computer-vision image inspection and
             browser-level visualizer testing - with an AI report at the end.</p>
          <span class="tv-verdict">Ready · no internet or API key required for the demo</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    left, right = st.columns([1.35, 1], gap="large")

    with left:
        st.markdown("#### What a run produces")
        st.markdown(
            """
| Module | Checks | Output |
|---|---|---|
| **1 · AI SKU Auditor** | required fields, duplicate SKUs, price/size/currency formats, placeholders, HTML, encoding, outliers | row-level findings + data score |
| **2 · CV Image Inspector** | missing, corrupt, blank, blurry, under/over-resolution, file-weight budget, aspect ratio, near-duplicates | per-image measurements + duplicate clusters |
| **3 · Visualizer Tester** | HTTP status, JS exceptions, console errors, failed requests, broken `<img>`, WebGL canvas, load time | per-URL verdict + screenshot |
| **4 · AI Report** | clustering, root-cause hypotheses, remediation plan, release recommendation | JSON · Markdown · HTML · CSV |
            """
        )
        st.markdown(
            '<p class="tv-muted">Scoring model: an artefact is only as bad as its worst '
            "defect, the run score is the average defect pressure across all artefacts, "
            "and any critical finding caps the score at 79.</p>",
            unsafe_allow_html=True,
        )

    with right:
        st.markdown("#### Start here")
        st.markdown(
            '<div class="tv-card"><h4>Demo catalogue</h4>'
            "<p>35 rows with 20+ seeded defects: duplicate SKUs, a corrupt asset, a "
            "300 px swatch, a blank image, a 2.6 MP noise file, a GIF, a missing "
            "master, duplicated photos and a visualizer that throws.</p></div>",
            unsafe_allow_html=True,
        )
        st.write("")
        if st.button("Run the demo audit", type="primary", width="stretch"):
            st.session_state["pending_source"] = "Demo catalogue (seeded defects)"
            _execute(
                "Demo catalogue (seeded defects)",
                DEFAULT_SETTINGS,
                {"images": True, "urls": True, "ai": True, "llm": True, "upload": None},
            )
        if st.button("Show a clean baseline (100/100)", width="stretch"):
            st.session_state["pending_source"] = "Clean catalogue (baseline)"
            _execute(
                "Clean catalogue (baseline)",
                DEFAULT_SETTINGS,
                {"images": True, "urls": True, "ai": True, "llm": True, "upload": None},
            )
        st.caption(
            "Use the sidebar to change thresholds, disable modules or upload your own CSV."
        )

    st.divider()
    st.markdown("#### How the pieces fit")
    st.code(
        """CSV  ──►  Module 1  SKU / data audit  ──┐
                   Module 2  image inspection  ──┼──►  scoring  ──►  Module 4  AI report
                   Module 3  visualizer tests  ──┘                        │
                                                                  JSON / MD / HTML / CSV
                                                                  + retest after fix""",
        language="text",
    )


# --------------------------------------------------------------------------- #
# Results
# --------------------------------------------------------------------------- #
def _render(run: AuditRun, settings: QASettings) -> None:
    s = run.summary()
    engine = run.ai.get("engine", "-")
    st.markdown(
        f"""
        <div class="tv-hero">
          <h1>{html.escape(run.grade)} · {run.score:g}/100</h1>
          <p>Run <b>{run.run_id}</b> · {html.escape(run.csv_name)} ·
             {s['rows_checked']} rows · {s['images_checked']} images ·
             {s['urls_checked']} visualizers · engine <b>{html.escape(str(engine))}</b></p>
          <span class="tv-verdict">{html.escape(str(run.ai.get('release_recommendation', 'No recommendation')))}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )

    kpis = [
        ("Critical", s["counts"].get("critical", 0), SEVERITY_COLOR["critical"]),
        ("High", s["counts"].get("high", 0), SEVERITY_COLOR["high"]),
        ("Medium", s["counts"].get("medium", 0), SEVERITY_COLOR["medium"]),
        ("Low", s["counts"].get("low", 0), SEVERITY_COLOR["low"]),
        ("Images", sum(1 for r in run.images if r.flags), "#334155"),
        ("URLs", sum(1 for c in run.url_checks if not c.ok), "#334155"),
        ("Dups", s["duplicate_groups"], "#334155"),
    ]
    cols = st.columns(len(kpis))
    for col, (label, value, color) in zip(cols, kpis):
        col.markdown(
            f'<div class="tv-kpi"><div class="label">{label}</div>'
            f'<div class="value" style="color:{color}">{value}</div></div>',
            unsafe_allow_html=True,
        )

    if run.warnings:
        with st.expander(f"Run warnings ({len(run.warnings)})", expanded=False):
            for warning in run.warnings:
                st.warning(warning)

    tabs = st.tabs(
        [
            "Overview",
            "1 · Product data",
            "2 · Images",
            "3 · Visualizers",
            "4 · AI report",
            "Downloads",
        ]
    )

    with tabs[0]:
        _tab_overview(run)
    with tabs[1]:
        _tab_sku(run)
    with tabs[2]:
        _tab_images(run, settings)
    with tabs[3]:
        _tab_visualizers(run, settings)
    with tabs[4]:
        _tab_ai(run)
    with tabs[5]:
        _tab_downloads(run)


def _tab_overview(run: AuditRun) -> None:
    left, right = st.columns([1.4, 1], gap="large")

    with left:
        st.markdown("#### Executive summary")
        st.write(run.ai.get("executive_summary", "No summary generated."))
        st.caption(
            f"Risk level: **{run.ai.get('risk_level', '-')}** · "
            f"confidence **{float(run.ai.get('confidence') or 0):.0%}** · "
            f"engine `{run.ai.get('engine', '-')}`"
        )
        if run.ai.get("note"):
            st.info(run.ai["note"])

    with right:
        st.markdown("#### Defect distribution")
        order = ["critical", "high", "medium", "low", "info"]
        dist = (
            pd.DataFrame(
                [
                    {"Severity": k.title(), "Count": v}
                    for k, v in sorted(
                        run.counts.items(), key=lambda kv: order.index(kv[0])
                    )
                    if v
                ]
            )
            if run.counts
            else pd.DataFrame()
        )
        if not dist.empty:
            dist["Severity"] = pd.Categorical(
                dist["Severity"], categories=[s.title() for s in order], ordered=True
            )
            st.bar_chart(
                dist.set_index("Severity"), color="#0e7490", height=230
            )
        else:
            st.success("No findings - clean run.")

    st.markdown("#### What to fix first")
    risks = run.ai.get("top_risks", [])
    if not risks:
        st.success("Nothing to prioritise.")
    for risk in risks:
        sev = str(risk.get("severity", "medium")).lower()
        st.markdown(
            f"""<div class="tv-card" style="margin-bottom:10px">
              <h4><span class="tv-chip" style="background:{SEVERITY_COLOR.get(sev, '#6b7280')}">
                {html.escape(sev.title())}</span>{html.escape(str(risk.get('title', '')))}
                <span class="tv-muted">×{risk.get('occurrences', 0)}</span></h4>
              <p><b>Impact:</b> {html.escape(str(risk.get('customer_impact', '')))}</p>
              <p><b>Fix:</b> {html.escape(str(risk.get('fix', '')))} ·
                 <span class="tv-muted">{html.escape(str(risk.get('owner', '')))}</span></p>
            </div>""",
            unsafe_allow_html=True,
        )

    st.markdown("#### Coverage")
    coverage = pd.DataFrame(
        [
            {
                "Stage": "Product data",
                "Checked": run.sku.stats.get("rows", 0) if run.sku else 0,
                "Unit": "rows",
                "Findings": sum(1 for f in run.findings if f.module == "sku_auditor"),
            },
            {
                "Stage": "Images",
                "Checked": len(run.images),
                "Unit": "assets",
                "Findings": sum(1 for f in run.findings if f.module == "image_inspector"),
            },
            {
                "Stage": "Visualizers",
                "Checked": len(run.url_checks),
                "Unit": "URLs",
                "Findings": sum(1 for f in run.findings if f.module == "visualizer_tester"),
            },
        ]
    )
    st.dataframe(coverage, width="stretch", hide_index=True)


def _tab_sku(run: AuditRun) -> None:
    stats = run.sku.stats if run.sku else {}
    if not stats:
        st.warning("The product-data audit did not run for this file.")
        return

    cols = st.columns(5)
    cols[0].metric("Rows", stats.get("rows", 0))
    cols[1].metric("Unique SKUs", stats.get("unique_skus", 0))
    cols[2].metric("Missing SKUs", stats.get("missing_skus", 0))
    cols[3].metric("Blank image URLs", stats.get("missing_images", 0))
    cols[4].metric("Columns mapped", f"{stats.get('columns_found', 0)}/{stats.get('columns_expected', 0)}")

    findings = [f for f in run.findings if f.module == "sku_auditor"]
    if not findings:
        st.success("Product data passed every rule.")
        return

    st.markdown("#### Row-level issues")
    issues = pd.DataFrame(run.sku.issues)
    if not issues.empty:
        issues = issues.rename(
            columns={"row": "CSV line", "sku": "SKU", "column": "Column",
                     "issue": "Issue", "severity": "Severity"}
        )
        st.dataframe(issues, width="stretch", hide_index=True, height=300)

    st.markdown("#### Findings by rule")
    rows = [
        {
            "Severity": f.severity.label,
            "Code": f.code,
            "Issue": f.title,
            "Entity": f.entity,
            "Detail": f.detail,
            "Suggested fix": f.suggestion,
        }
        for f in findings
    ]
    df = pd.DataFrame(rows)
    with st.expander(f"All {len(df)} product-data findings", expanded=True):
        st.dataframe(df, width="stretch", hide_index=True, height=420)

    st.markdown("#### Drill into a rule")
    codes = sorted({f.code for f in findings})
    chosen = st.selectbox("Rule", codes, key="sku_rule")
    if chosen:
        sample = next(f for f in findings if f.code == chosen)
        knowledge = ai_reporter.explain(chosen)
        c1, c2 = st.columns([1, 1])
        with c1:
            st.markdown(f"**{sample.title}**")
            st.write(sample.detail)
            st.caption(f"Suggested fix: {sample.suggestion}")
        with c2:
            st.markdown(
                f"- **Why it matters:** {knowledge['why']}\n"
                f"- **Customer impact:** {knowledge['impact']}\n"
                f"- **Fix:** {knowledge['fix']}\n"
                f"- **Owner:** {knowledge['owner']} · **Effort:** {knowledge['effort']}"
            )

    with st.expander("Normalised dataset preview", expanded=False):
        st.dataframe(run.sku.frame.head(50), width="stretch", hide_index=True)


def _tab_images(run: AuditRun, settings: QASettings) -> None:
    stats = run.image_stats or {}
    if not stats:
        st.warning("Image inspection did not run for this file.")
        return

    cols = st.columns(6)
    cols[0].metric("Checked", stats.get("checked", 0))
    cols[1].metric("Flagged", stats.get("flagged", 0))
    cols[2].metric("Missing", stats.get("missing", 0))
    cols[3].metric("Unreadable", stats.get("unreadable", 0))
    cols[4].metric("Duplicate groups", stats.get("duplicate_groups", 0))
    cols[5].metric("Avg KB", f"{stats.get('avg_kb', 0):.0f}")

    flagged = [r for r in run.images if r.flags]
    if flagged:
        st.markdown("#### Flagged assets")
        st.caption("Blur score is the variance of the Laplacian - higher is sharper.")
        per_row = 4
        for start in range(0, min(len(flagged), 24), per_row):
            row = flagged[start:start + per_row]
            columns = st.columns(per_row)
            for col, rec in zip(columns, row):
                with col:
                    thumb = thumbnail_bytes(rec, 320)
                    if thumb:
                        st.image(thumb, width="stretch")
                    else:
                        st.markdown(
                            '<div style="height:120px;border-radius:8px;background:#fee2e2;'
                            'color:#991b1b;display:flex;align-items:center;'
                            'justify-content:center;font-size:12px">no preview</div>',
                            unsafe_allow_html=True,
                        )
                    badges = " ".join(
                        f'<span class="tv-chip" style="background:'
                        f'{SEVERITY_COLOR.get("high", "#d9480f")}">{html.escape(f)}</span>'
                        for f in rec.flags
                    )
                    st.markdown(
                        f"**{html.escape(Path(rec.ref).name)}**  \n"
                        f'<span class="tv-muted">{rec.dimensions} · {rec.size_human} · '
                        f"blur {rec.blur_score:.0f} ({blur_grade(rec.blur_score)})</span>  \n{badges}",
                        unsafe_allow_html=True,
                    )

    if run.duplicate_groups:
        st.markdown("#### Duplicate / near-duplicate clusters")
        for i, group in enumerate(run.duplicate_groups, 1):
            st.markdown(
                f"**Group {i}** - hash distance {group.distance} · "
                + ", ".join(f"`{r}`" for r in group.refs)
            )

    st.markdown("#### All inspected images")
    table = pd.DataFrame(
        [
            {
                "Ref": r.ref,
                "Dimensions": r.dimensions,
                "Weight": r.size_human,
                "Format": r.format or "-",
                "Blur score": round(r.blur_score, 1) if r.ok else "-",
                "Focus": focus_heat(r.blur_score) if r.ok else 0,
                "Flags": ", ".join(r.flags) or "ok",
            }
            for r in run.images
        ]
    )
    st.dataframe(table, width="stretch", hide_index=True, height=420)


def _tab_visualizers(run: AuditRun, settings: QASettings) -> None:
    if not run.url_checks:
        st.warning(
            "No visualizer URLs were tested. Add a `visualizer_url` column or enable "
            "the module in the sidebar."
        )
        return

    stats = run.url_stats or {}
    cols = st.columns(5)
    cols[0].metric("Tested", stats.get("tested", 0))
    cols[1].metric("Healthy", stats.get("healthy", 0))
    cols[2].metric("Failing", stats.get("failed", 0))
    cols[3].metric("Console errors", stats.get("console_errors", 0))
    cols[4].metric("Avg. load", f"{stats.get('avg_load_ms', 0)} ms")
    st.caption(f"Engine: `{stats.get('engine', '-')}`")

    for check in run.url_checks:
        icon = "✅" if check.ok else "❌"
        with st.expander(f"{icon}  {check.url}  ·  {check.load_ms} ms", expanded=not check.ok):
            c1, c2 = st.columns([1.3, 1], gap="large")
            with c1:
                st.markdown(
                    f"**Status:** {check.status} &nbsp;·&nbsp; "
                    f"**Canvas:** {check.canvas_count} &nbsp;·&nbsp; "
                    f"**WebGL available:** {'yes' if check.webgl else 'no'}  \n"
                    f"**Title:** {html.escape(check.title or '-')}"
                )
                if check.error:
                    st.error(check.error)
                if check.console_errors:
                    st.markdown("**Console errors**")
                    for message in check.console_errors[:8]:
                        st.code(message, language="text")
                if check.page_errors:
                    st.markdown("**Uncaught exceptions**")
                    for message in check.page_errors[:5]:
                        st.code(message, language="text")
                if check.failed_requests:
                    st.markdown("**Failed requests**")
                    st.dataframe(
                        pd.DataFrame(check.failed_requests), width="stretch", hide_index=True
                    )
                if check.broken_images:
                    st.markdown("**Broken images**")
                    for src in check.broken_images[:8]:
                        st.code(src, language="text")
                for note in check.notes:
                    st.info(note)
            with c2:
                if check.screenshot and Path(check.screenshot).exists():
                    st.image(check.screenshot, caption="Captured by headless Chromium",
                             width="stretch")
                else:
                    st.caption("No screenshot captured.")

    if st.button("Re-test these visualizers", width="stretch"):
        with st.spinner("Re-running browser checks ..."):
            pipeline.retest_urls(run, settings)
        st.session_state["run"] = run
        st.rerun()


def _tab_ai(run: AuditRun) -> None:
    ai = run.ai or {}
    cols = st.columns(4)
    cols[0].metric("Engine", str(ai.get("engine", "-")))
    cols[1].metric("Risk level", str(ai.get("risk_level", "-")))
    cols[2].metric("Confidence", f"{float(ai.get('confidence') or 0):.0%}")
    cols[3].metric("Findings analysed", len(run.findings))

    st.markdown("#### Executive summary")
    st.write(ai.get("executive_summary", "-"))
    if ai.get("note"):
        st.info(ai["note"])

    if ai.get("root_causes"):
        st.markdown("#### Root-cause hypotheses")
        for cause in ai["root_causes"]:
            st.markdown(
                f"**{cause.get('hypothesis')}** "
                f'<span class="tv-muted">({cause.get("confidence")} confidence)</span>  \n'
                f"{cause.get('evidence', '')}",
                unsafe_allow_html=True,
            )

    if ai.get("remediation_plan"):
        st.markdown("#### Remediation plan")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "#": i,
                        "Step": p.get("step"),
                        "Detail": p.get("detail"),
                        "Priority": p.get("priority"),
                        "Effort": p.get("effort"),
                        "Owner": p.get("owner_role"),
                        "Items": p.get("affected_items"),
                    }
                    for i, p in enumerate(ai["remediation_plan"], 1)
                ]
            ),
            width="stretch",
            hide_index=True,
        )

    if ai.get("checks_to_automate_next"):
        st.markdown("#### Next automation steps")
        for idea in ai["checks_to_automate_next"]:
            st.markdown(f"- {idea}")

    st.divider()
    st.markdown("#### Finding explainer (knowledge base)")
    codes = sorted({f.code for f in run.findings})
    if codes:
        chosen = st.selectbox("Explain a finding code", codes, key="ai_rule")
        knowledge = ai_reporter.explain(chosen)
        st.markdown(
            f"- **Why it matters:** {knowledge['why']}\n"
            f"- **Customer impact:** {knowledge['impact']}\n"
            f"- **Fix:** {knowledge['fix']}\n"
            f"- **Owner:** {knowledge['owner']} · **Effort:** {knowledge['effort']}"
        )


def _tab_downloads(run: AuditRun) -> None:
    st.markdown("#### Export the technical quality report")
    artifacts = run.artifacts or {}
    if not artifacts:
        st.warning("No artefacts were written for this run.")
        return

    readme = {
        "html": ("Email-ready", "text/html"),
        "json": ("CI / retesting", "application/json"),
        "markdown": ("Jira / Confluence", "text/markdown"),
        "csv": ("Triage sheet", "text/csv"),
    }

    cols = st.columns(4)
    for col, (kind, (label, mime)) in zip(cols, readme.items()):
        path = artifacts.get(kind)
        with col:
            st.markdown(f"**{kind.upper()}**")
            st.caption(label)
            if path and Path(path).exists():
                col.download_button(
                    f"Download {kind}",
                    data=Path(path).read_bytes(),
                    file_name=Path(path).name,
                    mime=mime,
                    key=f"dl_{kind}",
                    width="stretch",
                )
            else:
                st.caption("missing")

    st.markdown("#### All findings")
    df = report_mod.findings_dataframe(run)
    st.dataframe(df, width="stretch", hide_index=True, height=460)

    with st.expander("Run metadata", expanded=False):
        st.json(
            {
                "run_id": run.run_id,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "csv": run.csv_name,
                "entities_scored": run.entities,
                "score": run.score,
                "grade": run.grade,
                "settings": run.settings,
                "artifacts": run.artifacts,
            }
        )


# --------------------------------------------------------------------------- #
def main() -> None:
    st.set_page_config(
        page_title=APP_NAME,
        page_icon="🧱",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _init_state()
    _inject_css()

    source, settings, opts, run_clicked = _sidebar()
    if run_clicked:
        _execute(source, settings, opts)

    run = st.session_state.get("run")
    if run is None:
        _landing()
    else:
        _render(run, settings)


if __name__ == "__main__":
    main()
