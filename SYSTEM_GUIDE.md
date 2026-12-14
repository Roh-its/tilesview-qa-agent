# System guide — what this is, how it works, and why it counts as an autonomous support system

This document is the plain-language explanation. Read it top to bottom once and you can
explain the whole project without opening the code. Technical details live in `README.md`;
the demo script lives in `PRESENTATION.md`; the case-by-case answer key is `DEMO_CASES.md`.

---

## 0 · The one-paragraph version

Tilesview delivers product catalogues to customers. Before a delivery, someone has to open
every product row, look at every image and click every "view in room" link. That work is
slow, inconsistent, and it always misses something. This project replaces that manual pass
with an **agent**: give it a catalogue file and it audits the data, inspects the images,
tests the visualizer pages in a real browser, scores the delivery, and writes the technical
report — with root causes, owners and a fix order. It runs with one click, offline, and the
same input always produces the same findings. A human still approves the release; the agent
does the checking, the measuring and the writing.

**The sentence that answers "what does it do for me?"**
> It turns a 40-minute manual QA pass into a 45-second automated one, and it gives me
> evidence I can paste into the ticket instead of an opinion.

---

## 1 · The problem this solves (in support language)

Support tickets about a catalogue almost always come from five defect families. Each one
is a *check* that nobody had time to run before delivery:

| What the customer reports | What actually happened | Which module catches it |
|---|---|---|
| "The price is missing / wrong" | CSV had `TBD`, `1,299 AED`, a negative number | 1 · SKU Auditor |
| "The product image is broken / tiny / blurry" | 0-byte file, 300 px swatch, soft render | 2 · Image Inspector |
| "Two products show the same photo" | Copy-paste or a bad export | 2 · Image Inspector |
| "The room view is blank" | JavaScript error, missing asset, dead route | 3 · Visualizer Tester |
| "I can't tell what to fix first" | Findings exist but nobody triaged them | 4 · AI Report |

The query the project answers is therefore:

> **Can a support engineer guarantee delivery quality — data, images and the visualizer —
> without manually opening every artefact, and produce the technical report automatically?**

The answer is this agent. It is not a chatbot and it is not a replacement for the engineer;
it is the checklist that never gets tired.

---

## 2 · The workflow, end to end

![Workflow](docs/workflow.svg)

### What happens when you press "Run the demo audit"

| Step | What the agent does | Where in the code | Time |
|---|---|---|---|
| **0 · Ingest** | Reads the CSV, matches column names through an alias map (so different exports all validate), resolves relative image/URL paths | `qaagent/pipeline.py`, `config.py` | < 0.1 s |
| **1 · Data audit** | Applies ~15 rules: required fields, duplicate/blank SKUs, placeholders, price parsing, size format, currency, encoding damage, URL shape | `qaagent/sku_auditor.py` | ~1 s |
| **2 · Image inspection** | For each unique image: dimensions, weight, format, blank check, blur score, duplicate hash; then clusters duplicates and confirms each candidate pair | `qaagent/image_inspector.py` | ~1.5 s per image |
| **3 · Visualizer test** | Opens each unique URL in headless Chromium, records status, JS exceptions, console errors, failed requests, broken images, canvas/WebGL, screenshot | `qaagent/visualizer_tester.py` | ~1–3 s per URL |
| **4 · Score** | Converts findings into defect pressure, applies severity caps, produces 0–100 and a grade | `qaagent/models.py` (`AuditRun.recompute`) | instant |
| **5 · Report** | Feeds *aggregated evidence* (not the raw CSV) to an analyst engine; produces summary, risks, root causes, remediation plan with owners | `qaagent/ai_reporter.py` | ~10 s (LLM) / instant (heuristic) |
| **6 · Package** | Renders HTML, JSON, Markdown, CSV into `runs/<id>/` and exposes them in the Downloads tab | `qaagent/report.py` | < 1 s |
| **7 · Re-test** | After a fix, run the same catalogue again; the new score proves the fix | UI / `pipeline.run_audit` | same as above |

Steps 1–3 are **independent** — the app runs images and browsers in the background while
you read the product-data tab. That is why the demo feels fast even though the browser
work takes a minute.

### The fix loop (the part that makes it a system, not a script)

```text
deliver ──► run audit ──► 31 findings, score 49/F ──► fix list by owner
                    ▲                                        │
                    │                                        ▼
              score 100/A  ◄── run audit again ◄── content/design + frontend fix
```

`Show a clean baseline (100/100)` demonstrates the loop without editing anything.

---

## 3 · How the score works (so you can defend it)

Every artefact — a row, an image, a URL — is **only as bad as its worst defect**. The run
score is the average pressure across all artefacts:

```text
score = 100 − 100 × Σ(worst severity per artefact) / (12 × number of artefacts)
weights: critical 12 · high 6 · medium 2.5 · low 1
```

Then hard caps stop a broken catalogue from hiding behind clean rows:

| Condition | Cap |
|---|---|
| Any critical finding | 79, minus 6 for each additional critical |
| Any high, no critical | 89, minus 3 for each additional high (floor 65) |

Grades: **A** ≥ 95 ship · **B** ≥ 85 minor fixes · **C** ≥ 70 fix before delivery ·
**D** ≥ 55 high risk · **F** < 55 do not deliver.

Why this matters in the session: the score is arithmetic, not a model's mood. You can
explain every point. Adding 500 clean rows does **not** rescue a catalogue with a corrupt
image — that is the cap doing its job.

---

## 4 · Is this really an "autonomous support system"?

Yes for the checking, scoring and reporting; deliberately no for changing production data.
That distinction is the design, not a shortcoming.

![Autonomy](docs/autonomy.svg)

### The autonomy matrix

| Capability | Autonomous? | Human role | Evidence |
|---|---|---|---|
| Detect defects across data, images and pages | **Yes** | none | modules 1–3 |
| Handle unavailable dependencies (no browser, no API key) | **Yes** | none | HTTP fallback, heuristic analyst |
| Prioritise by severity and cap the score | **Yes** | none | `models.py` |
| Explain likely root cause | **Assisted** | validates the hypothesis | `ai_reporter.py` |
| Recommend a release decision | **Yes (recommendation)** | approves the gate | report verdict |
| Fix product data / images | **No, by design** | engineer or content team | — |
| Verify the fix | **Yes** | triggers the re-run | retest loop |
| Learn from tickets and past runs | **Not yet** | tuning + roadmap | phase 3 |

### The five criteria of an autonomous support system, and where each is met

1. **Single trigger, no manual steps.** One button (or one CLI call) runs ingest → checks →
   score → report. No spreadsheet macros, no opening images by hand.
2. **Deterministic, auditable decisions.** Rules and thresholds live in `config.py`; every
   finding carries a code, severity, entity and evidence (`blur score 0.8`, `HTTP 200 but
   canvas 0`). The AI writes the narrative *about* evidence, it does not invent the evidence.
3. **Graceful degradation.** No Playwright → HTTP-only checks, stated in the report. No
   OpenAI key → deterministic analyst, same JSON schema. No internet → everything still
   works. A QA tool that crashes when a dependency is missing is a QA tool nobody runs.
4. **Actionable output with ownership.** The report assigns each fix to a team (Frontend,
   Content/Design, Merchandising, Backend/Data, Technical Support), with effort and order.
5. **Measurable outcome.** Score, grade, counts per severity, defect distribution, duplicate
   groups, per-image numbers. You can prove improvement between two runs.

### The autonomy ladder (where this sits)

| Level | Description | This project |
|---|---|---|
| L0 | Manual checklist | before |
| L1 | Assisted — tool suggests, human does everything | — |
| L2 | **Supervised autonomy** — agent performs checks, human approves the decision | **← here** |
| L3 | Conditional autonomy — agent gates releases automatically, human handles exceptions | next phase (CI gate) |
| L4 | Full autonomy — agent detects, fixes and deploys | deliberately out of scope |

Saying "L2, moving to L3" out loud is stronger than claiming full autonomy. It tells the
room you understand the risk: **auto-editing product data is how a QA tool becomes an
incident.**

---

## 5 · Where it sits in the support workflow

```text
BEFORE
  content team exports CSV ──► support engineer opens rows/images/links ──► writes notes
                             ──► delivery ──► customer finds the rest ──► ticket

AFTER
  export ──► agent (45 s) ──► score + findings + report ──► gate at 85 / no critical
                                   │
                                   ├─ pass ──► delivery
                                   └─ fail ──► fix list by owner ──► re-run ──► pass
```

For a live customer ticket, the same agent is a diagnostic tool: run the catalogue (or a
single-SKU export), attach the HTML report to the ticket, and the ticket now contains
measurements instead of "please check".

---

## 6 · Deployment: local → GitHub → Streamlit Cloud

This is the part that produced the error you hit. There are three separate places, and
confusing them is normal:

| Place | What it is | Why it exists |
|---|---|---|
| **Your laptop** | the folder `tilesview-qa-agent\` | where the app runs during the session |
| **GitHub** | a repository holding a copy of that folder | Streamlit Cloud can only deploy from GitHub |
| **Streamlit Cloud** | a server that runs `app.py` from the repo | a shareable URL for attendees |

The error *"code is not connected to a remote GitHub repository"* means: the app exists
locally, but step 2 has not happened.

### The exact sequence

```text
1. create an EMPTY repo on github.com        (no README, no .gitignore)
2. git remote add origin <repo-url>
3. git push -u origin main                   ← copies the folder to GitHub
4. share.streamlit.io → Create app → pick repo, branch main, file app.py → Deploy
```

The local repository is already initialised and committed, so only steps 1, 3 and 4 remain.
Full instructions with the permission fix are in `DEPLOY.md`.

### The permission problem you hit

`Roh-its` is signed in to Git, but the repo belongs to `TIlesview-support`, and that account
has no write access → GitHub returns **403**. Two valid fixes:

- create the repo under `Roh-its` (fastest; the cached login can push immediately), or
- sign in to Git as an account that owns the org repo (or get invited as a collaborator).

Nothing about this affects the app itself. **The demo does not need the Cloud at all** —
`run.bat` runs everything locally.

### What changes on Cloud

| | Local | Cloud |
|---|---|---|
| Modules 1, 2, 4 | full | full |
| Module 3 browser test | Playwright + screenshots | HTTP fallback (no Chromium install step) |
| `runs/` files | persist | ephemeral |
| OpenAI | `.env` | optional Cloud secret |

---

## 7 · What to do on session day (10-minute path)

1. **Start local:** double-click `run.bat` → http://localhost:8501.
2. **Run the demo audit** → 49/100, F, 31 findings.
3. **Product data tab:** show line numbers and columns (duplicate SKU on lines 22 and 34).
4. **Images tab:** corrupt 0 KB file, missing master, two blurry assets, 300 px swatch,
   blank export, 12.76 MB file, GIF — and two duplicate groups.
5. **Visualizers tab:** `broken.html` returns HTTP 200 and still fails with
   `VisualizerEngine is not defined`; screenshot attached.
6. **AI report tab:** read one root cause and one owner from the plan.
7. **Clean baseline** → 100/100, A → "find, fix, re-run, prove it".
8. **Downloads** → open the HTML report; this is what goes in the ticket.

Detailed click script: `PRESENTATION.md`. Every seeded defect with its line number:
`DEMO_CASES.md`.

---

## 8 · Glossary (so no acronym derails you)

| Term | Meaning in this project |
|---|---|
| **SKU** | stock-keeping unit — one product variant; the primary key of the catalogue |
| **PIM / CMS** | product information manager / content management system — where the CSV lands |
| **Finding** | one defect: code + severity + entity + evidence |
| **Severity** | critical / high / medium / low; drives the score cap |
| **Artefact** | one thing being checked: a row, an image, or a URL |
| **Blur score** | variance of the Laplacian — higher is sharper; ~1 means soft |
| **dHash** | perceptual hash — a small fingerprint of how an image looks |
| **NCC** | normalised cross-correlation — confirms two fingerprints really match |
| **Headless browser** | Chrome with no visible window, driven by code (Playwright) |
| **WebGL / canvas** | the 3D layer the visualizer draws into |
| **Gate** | an automatic pass/fail threshold in a release pipeline |
| **Heuristic engine** | the deterministic report writer used when no OpenAI key exists |
| **Human-in-the-loop** | the agent recommends, a person approves |

---

## 9 · Honest limits (say these before someone else does)

1. Blur is a heuristic — a deliberately soft lifestyle shot will be flagged; the threshold
   is tunable per asset class.
2. Duplicate detection is perceptual, not semantic — it finds a reused photo, not two
   photos of the same tile in different light.
3. Module 3 proves the page loads without errors. It does **not** yet prove the tile renders
   correctly in the room — golden-image comparison is the next milestone.
4. No PII handling — this validates product data, not customer tickets.
5. The agent does not edit data; it detects, explains and verifies. Fixing stays human.

---

## 10 · One-line answers for the session

- **What is it?** An autonomous QA agent for catalogue deliveries: data, images,
  visualizer, report.
- **What does it replace?** The manual pass — not the engineer.
- **Why AI?** The checks are deterministic; the AI turns 31 findings into a prioritised,
  owner-assigned narrative.
- **What proves it works?** 49/F on the broken catalogue, 100/A on the clean one, and two
  duplicate groups that a human would have missed.
- **What is the next step?** Run it on the next five real deliveries, tune thresholds, then
  gate at 85 with CI.
