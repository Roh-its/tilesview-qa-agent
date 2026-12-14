# Tilesview AI Technical QA Agent

**Automating product validation, image inspection and visualizer testing through AI.**

An internal QA platform for the Tilesview support and implementation team. Instead of
manually opening hundreds of product records, swatches and visualizer URLs, this agent
runs four automated checks, scores the catalogue, and writes the technical report a
support engineer would otherwise write by hand.

```
CSV ──► Module 1  SKU / data audit   ──┐
        Module 2  image inspection   ──┼──► scoring ──► Module 4  AI report
        Module 3  visualizer tests   ──┘                      │
                                                              JSON / MD / HTML / CSV
                                                              + retest after a fix
```

Runs **fully offline** with no API key. A ready-made demo catalogue with seeded defects
is included, so the whole thing is presentable on a fresh laptop.

---

## Quick start

```bash
# 1. dependencies
pip install -r requirements.txt
python -m playwright install chromium      # only needed for Module 3

# 2. demo data (already committed, regenerate any time)
python scripts/make_sample_data.py

# 3. run
streamlit run app.py
```

Windows shortcut: double-click **`run.bat`** (or `bash run.sh` on macOS/Linux).

Then press **Run the demo audit** on the landing page.

> Presenting it? **`DEMO_CASES.md`** is the answer key: every seeded defect with its CSV
> line number, the exact score/finding it produces, and a one-line explanation to say out
> loud. `PRESENTATION.md` is the 15-minute session script.
>
> **New to the project? Start with `SYSTEM_GUIDE.md`** — the plain-language explanation of
> the problem, the workflow, the scoring, and how it qualifies as an autonomous support
> system (with diagrams). Deployment has its own guide: `DEPLOY.md`.

### Optional: enable the LLM narrative

```bash
copy .env.example .env      # Windows  (cp on macOS/Linux)
# put your key in .env
OPENAI_API_KEY=sk-...
OPENAI_MODEL=gpt-4o-mini
```

Without a key, Module 4 falls back to a deterministic analyst that produces the same
JSON schema, so the dashboard, report and exports are identical in shape.

---

## What it looks like

| Dashboard | Visualizer testing |
|---|---|
| ![Dashboard](docs/screenshot-dashboard.jpeg) | ![Visualizers](docs/screenshot-visualizers.jpeg) |

| Image inspection | Exported HTML report |
|---|---|
| ![Images](docs/screenshot-images.jpeg) | ![Report](docs/screenshot-report-top.jpeg) |

---

## The four modules

### 1 · AI SKU Auditor — `qaagent/sku_auditor.py`

Validates the product CSV against the catalogue contract. Column headers are matched
through an alias map, so exports from different internal tools still validate.

| Check | Severity | Example |
|---|---|---|
| Required column missing | Critical | no `sku` column at all |
| Blank SKU | Critical | orphan row |
| Duplicate SKU | Critical | two rows claim `TV-STN-4002` |
| Duplicate product (name + size) | Medium | re-created product |
| Fully duplicated row | High | export ran twice |
| Required field empty | High / Medium | no image URL / no finish |
| Placeholder leaked to production | Medium | `TBD`, `lorem`, `xxx` |
| HTML markup inside a field | Medium | `<b>Premium</b>` |
| Character-encoding damage | Low | `CafÃ©` |
| Unparseable price | High | `TBD`, `1,299 AED` |
| Zero / negative price | Medium | `-25.00` |
| Price outlier (IQR) | Low | `99999.00` in a ₹900 catalogue |
| Non-ISO currency | Low | `DHS` |
| Size not `WxH unit` | Medium | `Large` |
| Malformed image / visualizer URL | High / Medium | `tilesview/room/5004` |
| SKU convention drift | Low | doesn't match `TV-XXX-0000` |

Output: a findings list **plus** a row-level issue table (`CSV line`, `column`, `issue`)
that maps back to the spreadsheet for whoever has to fix it.

### 2 · Computer Vision Image Inspector — `qaagent/image_inspector.py`

Pure Pillow + NumPy, no OpenCV and no cloud vision API.

| Metric | Method | Why it matters |
|---|---|---|
| Missing / corrupt | file exists, `Image.load()` succeeds | broken swatch on the storefront |
| Resolution | short side ≥ 800 px, long side ≤ 8000 px | zoom quality vs. delivery budget |
| File weight | 3 KB ≤ size ≤ 2.5 MB | page weight / Core Web Vitals |
| Blur | **variance of the Laplacian** on a scale-normalised copy | soft renders look cheap |
| Blank / solid colour | luminance spread + white/black pixel ratio | empty artboard was exported |
| Duplicate | **dHash** (perceptual hash) + **high-pass NCC** confirmation | two SKUs showing one photo |
| Exact duplicate | MD5 of file bytes | same file uploaded twice |
| Square-ness | \|1 − w/h\| ≤ 12 % | square swatch slot crops non-square art |
| Format | JPEG / PNG / WebP only | AVIF/SVG silently fail on some devices |

The duplicate check is two-stage on purpose. A perceptual hash alone produces false
positives on similar textures (every beige marble tile hashes alike). Each candidate pair
is confirmed with normalised cross-correlation on a **high-pass filtered 128×128
signature**, which removes the studio-lighting gradient that all product photos share.

### 3 · Automated Visualizer Tester — `qaagent/visualizer_tester.py`

Opens each `visualizer_url` in headless Chromium via Playwright and records:

- HTTP status and DOM-ready timing
- uncaught JavaScript exceptions (`pageerror`)
- console errors
- failed network requests, including HTTP ≥ 400 responses
- broken `<img>` elements (`naturalWidth === 0`)
- whether a `<canvas>` mounted and whether WebGL is available
- a screenshot for the report

Browser work runs in a worker thread, so Streamlit's event loop is never blocked. If
Playwright or its browser binary is missing, the module degrades to an HTTP-only check
and says so in the report instead of crashing the run.

### 4 · AI Technical Report Generator — `qaagent/ai_reporter.py`

Two engines, one output schema.

| Engine | When | What it does |
|---|---|---|
| `openai:<model>` | `OPENAI_API_KEY` present | Clusters findings, infers root causes, writes the narrative |
| `heuristic` | no key / API failure | Deterministic analyst over a 35-entry issue knowledge base |

Both produce: executive summary, risk level, release recommendation, top risks with
customer impact, root-cause hypotheses with supporting evidence, a prioritised
remediation plan with owners, and the next automation steps.

The prompt only receives aggregated evidence (codes, counts, up to three example
entities, truncated detail) — never the full CSV — and the model output is validated and
coerced back into the schema before it is used.

---

## Scoring model

Every artefact (a row, an image, a URL) is only as bad as **its worst defect**, and the
run score is the average defect pressure across all artefacts:

```
pressure  = Σ (worst severity weight per artefact)
score     = 100 − 100 × pressure / (12 × artefacts)
```

Then hard caps apply, so a broken catalogue can't hide behind clean rows:

| Condition | Cap |
|---|---|
| ≥ 1 critical finding | 79 − 6 × (criticals − 1) |
| ≥ 1 high, no critical | 89 − 3 × (highs − 1), floor 65 |

Weights: critical 12, high 6, medium 2.5, low 1.

Grades: **A** ≥ 95 ship it · **B** ≥ 85 minor fixes · **C** ≥ 70 fix before delivery ·
**D** ≥ 55 high risk · **F** < 55 do not deliver.

---

## Output artefacts

Each run writes to `runs/<run_id>/`:

| File | Use |
|---|---|
| `qa-report-<id>.html` | self-contained, email-ready, thumbnails + screenshots embedded |
| `qa-report-<id>.json` | machine readable — feeds CI, dashboards, retesting |
| `qa-report-<id>.md` | paste into Jira / Confluence |
| `qa-report-<id>.csv` | one row per finding, for a triage sheet |

---

## Project layout

```
tilesview-qa-agent/
├── app.py                     Streamlit dashboard
├── config.py                  thresholds, schema, aliases
├── qaagent/
│   ├── models.py              Finding, ImageRecord, UrlCheck, AuditRun, scoring
│   ├── sku_auditor.py         Module 1
│   ├── image_inspector.py     Module 2
│   ├── visualizer_tester.py   Module 3
│   ├── ai_reporter.py         Module 4
│   ├── report.py              JSON / MD / HTML / CSV
│   └── pipeline.py            orchestration + retest
├── scripts/
│   └── make_sample_data.py    procedural catalogue + broken fixtures
├── sample_data/
│   ├── products.csv           35 rows, 20+ seeded defects
│   ├── products_clean.csv     20 valid rows (baseline: 100/100)
│   ├── images/                sharp, blurry, tiny, blank, corrupt, huge, GIF
│   └── visualizers/           good.html + broken.html
├── tests/test_smoke.py
├── SYSTEM_GUIDE.md            plain-language guide: workflow, autonomy, deployment
├── DEMO_CASES.md              demo answer key: case -> line -> expected result
├── DEPLOY.md                  GitHub -> Streamlit Cloud walkthrough
└── PRESENTATION.md            15-minute session script + slide outline
```

---

## Tuning

All thresholds live in `QASettings` (`config.py`) and are exposed in the sidebar:
minimum dimension, max file weight, blur threshold, duplicate distance, square
requirement, URL cap, headless mode, render settle time, model name.

Typical adjustments:

- **Logos / lifestyle imagery** → set `require_square = False`
- **4K campaign assets** → raise `min_dim` to 2000 and `max_file_mb` to 6
- **Strict delivery** → raise `blur_threshold` to 150
- **Fewer duplicate false positives** → lower `dup_hamming` to 4 (the NCC gate still applies)

---

## Using it in code / CI

```python
from qaagent.pipeline import run_audit
from qaagent.models import Severity

run = run_audit("exports/catalogue.csv", run_images=True, run_urls=False)

if run.score < 85 or any(f.severity is Severity.CRITICAL for f in run.findings):
    raise SystemExit(f"QA gate failed: {run.score}/100 ({run.grade})")
```

Exit codes + the JSON artefact are enough to gate a release pipeline. No Streamlit, no UI.

---

## Deliberate limitations

Worth stating out loud in the session, because they're the honest boundaries of the tool:

- **Blur is a heuristic.** A deliberately soft-focus lifestyle shot will be flagged. Use
  the per-image score to tune the threshold for your asset classes.
- **Duplicate detection is perceptual, not semantic.** It catches the same photo reused;
  it does not know that two photos are the same *tile* in different lighting.
- **Visualizer testing is a health check, not a rendering diff.** It proves the page
  loads without errors; it does not yet prove the tile looks correct in the room. That is
  the next milestone (golden-image comparison).
- **The heuristic report is deterministic, so it can repeat itself.** The LLM narrative is
  better at connecting unrelated findings; the heuristic is better at being reproducible.
- **No PII handling.** Keep customer identifiers out of the CSV; the auditor validates
  product data, not tickets.

---

## Next milestones

1. Golden-image comparison of the rendered room (expected vs actual) per SKU.
2. Drive the visualizer UI: select room → select product → screenshot → compare.
3. Scheduled health monitoring with Slack/email alerting on new console errors.
4. History table: track whether a defect was fixed or reopened between runs.
5. Zendesk/Freshdesk hook: attach the HTML report to the ticket automatically.
6. WebP/AVIF conversion step before the file-weight check, so the check measures what ships.

---

*Built for the Tilesview technical support and implementation team. Python 3.10+.*
