# Session pack — Tilesview AI Technical QA Agent

Everything you need to present this in the AI session: the narrative, the slide
outline, a click-by-click demo script, the numbers to quote, and answers to the
questions you will get.

**Session title**
> Design and Development of an AI-Powered Technical Quality Assurance and Automation Agent for Tilesview.ai

**Tagline**
> Automating product validation, image inspection and visualizer testing through artificial intelligence.

**Promise to the room (say this in the first 20 seconds)**
> "Today I'm not showing a chatbot. I'm showing the thing that checks the catalogue
> **before** a customer sees it — and writes the support ticket before the customer
> opens one."

---

## 1. The session at a glance

| | |
|---|---|
| **Audience** | Support, implementation, product, engineering leads |
| **Duration** | 15 minutes + 5 minutes Q&A (fits a 20-minute slot) |
| **Format** | 6 minutes story → 7 minutes live demo → 2 minutes ask |
| **One-line problem** | Quality checks are manual, repetitive and only happen when a customer complains |
| **One-line solution** | Four automated checks, one score, one report, repeatable on every delivery |

### The 3-sentence version (if you only get 3 minutes)

1. Every catalogue delivery today needs a human to open rows, images and visualizer
   links one by one — slow, inconsistent, and it misses the boring defects that become
   tickets.
2. I built an agent that automates those four checks — data rules, computer-vision image
   checks, headless-browser visualizer tests — and generates a technical report with
   root causes and a fix plan.
3. On a deliberately broken demo catalogue it finds 31 defects, including a corrupt
   image, a missing master, a duplicated SKU and a visualizer that throws a JavaScript
   error — in under a minute, and it scores 100/100 on the corrected version.

---

## 2. Slide outline (10 slides)

### Slide 1 — Title
**On screen:** project title, tagline, your name, role, date.
**Say:** "This is a working prototype, not a concept. Everything you'll see runs on my
laptop, offline."

---

### Slide 2 — The problem, in one picture

**On screen:** a simple before/after flow.

```
TODAY                                WITH THE AGENT
PIM export ─► engineer opens CSV     PIM export ─► 4 automated checks ─► score + report
            ─► opens 200 images                    ─► fix list by owner
            ─► clicks 50 visualizer links           ─► re-run in 60 seconds
            ─► writes notes in a sheet
            ─► customer finds the rest
```

**Say:** "Three failure modes today: it's slow, it's inconsistent between engineers, and
it only covers what someone remembered to check. The defects that reach customers are
almost never exotic — they're a duplicated SKU, a 300-pixel image, or a visualizer that
throws on load."

**Landing line:** "We are doing quality assurance with attention. Attention doesn't
scale."

---

### Slide 3 — What I built (the four modules)

**On screen:** the four-module table with one line each.

| Module | Question it answers |
|---|---|
| 1 · AI SKU Auditor | Is the product data internally correct and complete? |
| 2 · CV Image Inspector | Will the product *look* right on the storefront? |
| 3 · Automated Visualizer Tester | Does the 'view in room' experience actually work? |
| 4 · AI Technical Report Generator | What do I fix first, and who owns it? |

**Say:** "Modules 1–3 produce evidence. Module 4 turns evidence into a decision. That
split matters: the checks are deterministic and auditable, the AI only writes the
narrative."

---

### Slide 4 — Module 1 & 2: the deterministic core

**On screen:** the rule tables (from the README) + the scoring formula.

**Say:**
- "Data rules: duplicate SKUs, blank fields, placeholders like TBD leaking to production,
  unparseable prices, size formats, malformed URLs, encoding damage."
- "Image rules: missing, corrupt, blank, blurry, under-resolution, over-weight, wrong
  aspect ratio, and duplicates."
- "Blur is the variance of the Laplacian. Duplicates are a perceptual hash **confirmed by
  structural correlation** — that second step is what stops the tool crying wolf on
  similar textures."
- "The score is deliberately harsh: one artefact is only as bad as its worst defect, and
  a single critical finding caps the score at 79. A broken image cannot hide behind 500
  clean rows."

**This is the credibility slide.** Engineers in the room will trust the tool if the
scoring is explainable. Don't rush it.

---

### Slide 5 — Module 3: testing the thing the customer actually clicks

**On screen:** a screenshot of the broken visualizer + the console error list.

**Say:** "I don't just check that the URL returns 200. I open it in a real headless
Chromium, wait for the 3D layer, and record JavaScript exceptions, console errors, failed
network requests, broken images, whether a WebGL canvas mounted, and a screenshot."

**Killer detail:** "A visualizer can return HTTP 200 and still show a black screen. That
is exactly the ticket we get, and it's exactly what this catches."

---

### Slide 6 — Module 4: the report is the product

**On screen:** the HTML report, top risks section.

**Say:** "The output isn't a list of 31 findings. It's an executive summary, a risk
level, root-cause hypotheses with evidence, and a remediation plan with owners and
effort. It exports to HTML for email, JSON for CI, Markdown for Jira and CSV for a
triage sheet."

**Important honesty beat:** "If no API key is configured, a deterministic analyst
produces the same structure. The AI is an enhancement, not a dependency — which matters
for an internal tool that has to work in a locked-down environment."

---

### Slide 7 — Live demo (see section 3)

---

### Slide 8 — The numbers

**On screen:** your measured baseline, not invented ones.

Use this template and fill it in with **your** timings:

| Step | Manual | With the agent |
|---|---|---|
| Validate 200 rows | ___ min | ~2 s |
| Inspect 200 images | ___ min | ~40 s |
| Test 20 visualizers | ___ min | ~1 min |
| Write the report | ___ min | ~10 s |
| **Per delivery** | **___ min** | **___ min** |

**Say:** "I'm not going to invent a percentage. Here's the measured manual time on a real
delivery, here's the measured agent time, and here's what that comes to per month at our
current delivery volume."

> Do this measurement once before the session. Even a rough stopwatch number is far more
> persuasive than a made-up "90% faster".

---

### Slide 9 — Limits and guardrails

**Say all four out loud.** Credibility comes from naming what the tool can't do.

1. "Blur is a heuristic — a deliberately soft lifestyle shot will be flagged. The
   threshold is tunable per asset class."
2. "Duplicate detection is perceptual, not semantic. It catches a reused photo, not two
   photos of the same tile in different light."
3. "The visualizer check proves the page loads without errors. It does **not** yet prove
   the tile renders correctly in the room. That's the next milestone: golden-image
   comparison."
4. "There is no PII handling. This validates product data, not customer tickets."

Also mention: runs locally, only outbound calls are the optional OpenAI request and the
URLs you choose to test; no product data is stored outside `runs/`.

---

### Slide 10 — Ask + next steps

**On screen:** a 3-phase roadmap.

| Phase | Scope | Outcome |
|---|---|---|
| **Pilot (2 weeks)** | Run on the next 5 deliveries, no gate | Baseline: how many defects reach staging today |
| **Gate (1 month)** | Block delivery below 85 / any critical | Defects caught before customer delivery |
| **Monitor (quarter)** | Scheduled visualizer checks + history | Time-to-detect for visualizer regressions |

**The ask (pick one, be specific):**
> "I need two things: permission to run this on the next five deliveries in parallel with
> the manual check, and 30 minutes with whoever owns the visualizer routes so the retest
> loop can be automated."

---

## 3. Live demo script (7 minutes, click by click)

**Before you start:** open the app, keep the browser at 100% zoom, close notifications,
and have `sample_data/products.csv` open in a second tab so you can point at a real row.

### Step 1 — Landing (30 s)

Press **Run the demo audit**.

> "35 products, 25 unique images, and three visualizer links — with defects I seeded on
> purpose so you can see all four modules fire."

### Step 2 — The verdict (45 s)

When the run finishes, point at the hero banner: **F · 49/100 · do not deliver**.

> "Six critical findings. This catalogue would have gone to a customer."

Point at the KPI row. Note that **Critical** and **High** are separate counts — severity
is not decoration, it drives the score cap.

### Step 3 — Product data tab (60 s)

Show the row-level issue table, then the "Drill into a rule" selector.

> "Notice it tells you the **CSV line number and the column**. The person who fixes it
> doesn't need me in the room."

Pick `SKU_PRICE_INVALID` or `SKU_DUPLICATE` and read the "why it matters / customer
impact" block.

### Step 4 — Images tab (90 s)

Scroll the flagged grid.

> "Corrupt file, missing master, 300-pixel swatch, a blank white export, a 2.6-megapixel
> noise file that would wreck mobile load time, a GIF in a JPEG pipeline — and two
> duplicate clusters."

Point at the duplicate group, then at the "All inspected images" table with the blur score
column.

> "Every verdict has a number behind it. It's not 'looks bad', it's 'blur score 1.2'."

### Step 5 — Visualizers tab (90 s)

Open the failing expander.

> "HTTP 200... and it still fails. `VisualizerEngine is not defined`, two 404s, a broken
> texture, and no canvas ever mounted. This is the ticket that reaches support as 'the
> room view is blank'."

Show the screenshot captured by Chromium.

> "And it captured a screenshot, so the ticket comes with evidence."

### Step 6 — AI report tab (60 s)

> "Now the part that makes it usable by a non-engineer. Top risks, root-cause hypotheses,
> and a plan with owners — Frontend, Content/Design, Merchandising."

Read **one** root cause out loud. Pick the strongest:

> "Thumbnail assets are being delivered where master assets are expected — that's a
> pipeline problem, not seven separate mistakes."

### Step 7 — The payoff (90 s)

Press **Clear results**, choose **Clean catalogue (baseline)**, run again.

> "Same agent, corrected catalogue: 100 out of 100, grade A. That's the loop — find, fix,
> re-run, prove it."

Then go to **Downloads** and download the HTML report.

> "This is what lands in the delivery ticket. One file, opens in any browser, 57 KB."

### Fallbacks

| If this fails | Do this |
|---|---|
| Chromium won't launch | Turn off **Visualizer testing** in the sidebar; say "module 3 is browser-based, it's disabled on this machine — the live demo for it is on the other laptop / I'll show the screenshot" |
| Run is slow | Say the honest number: "about 45 seconds, and most of that is waiting for the 3D layer" |
| No internet | Nothing breaks. Everything is local. If someone asks about OpenAI: "no key configured, so the deterministic analyst wrote this — same schema" |
| App crashed | You have `runs/<id>/qa-report-*.html` committed from a previous run — open that instead |

---

## 4. Q&A bank

**"Is this just ChatGPT?"**
> No. Modules 1–3 are deterministic code — rules, Pillow/NumPy, Playwright. The LLM only
> writes the summary over evidence it's given. You can delete the AI layer and the audit
> still works; that's a design choice, so the findings are reproducible and auditable.

**"How accurate is the blur detection?"**
> It's variance of the Laplacian, a standard focus metric. On the demo set it cleanly
> separates sharp assets (score 160–3800) from blurred ones (score ~1). The threshold is
> configurable per asset class because a deliberately soft lifestyle shot is a valid
> creative choice.

**"Will it produce false duplicates?"**
> Perceptual hashing alone does — that's why every candidate pair is confirmed with
> structural correlation on a high-pass filtered signature. On the demo, distinct tiles
> score below 0.81 similarity while a re-encoded copy scores 0.99. The gate is
> configurable.

**"What about 10,000 SKUs?"**
> Image checks are the cost. Inspecting 400 images takes about a minute on this laptop and
> parallelises trivially. Browser checks are capped per run and meant to be sampled, not
> exhaustive. For 10k SKUs you'd run the data audit on everything and sample images and
> visualizers by risk.

**"Does the AI see our product data?"**
> Only an aggregated payload: finding codes, counts, up to three example filenames and a
> truncated detail. Never the whole CSV. And you can run with no key at all.

**"What does it cost to run?"**
> Modules 1–3 cost nothing — local CPU. The report costs one LLM call: roughly 2–4k
> tokens. At `gpt-4o-mini` pricing that's a fraction of a cent per delivery. I can switch
> to the deterministic analyst for zero cost.

**"Can it fix the problems automatically?"**
> Deliberately not. It proposes the fix and the owner. Auto-editing product data is how
> you turn a QA tool into an incident. The safe automation is the *retest* loop.

**"How does this fit with the tickets we already get?"**
> Phase 3: attach the HTML report to the ticket automatically, and tag the ticket with the
> finding code. That gives us a feedback loop — which defect classes actually generate
> tickets, and which checks are worth tightening.

**"Why not just use an existing QA tool?"**
> Existing tools check *generic* image and page quality. They don't know our SKU
> convention, our 60×60 cm sizing, our swatch squareness requirement, or what a Tilesview
> visualizer is supposed to mount. The domain rules are the value; the plumbing is
> boring on purpose.

**"What's the biggest risk?"**
> Alert fatigue. If the tool shouts about things that don't matter, the team ignores it.
> That's why severity maps to a capped score, and why the first two weeks are a pilot with
> no gate — we tune thresholds against real deliveries before we block anything.

**"Who owns it after you?"**
> It's one Python package with 8 smoke tests and no server. `python tests/test_smoke.py`
> proves it still works. The only external dependency is Playwright's Chromium, which is a
> one-line install. I'd hand it to whoever owns release tooling.

---

## 5. Numbers to quote (measure these once, before the session)

Run a stopwatch on a **real** delivery and fill this in:

| Metric | Manual | Agent | How to measure |
|---|---|---|---|
| Rows validated | ___ min / ___ rows | ~2 s | time yourself opening + scanning the CSV |
| Images inspected | ___ min / ___ images | ~1.5 s per image | time yourself opening each image |
| Visualizers tested | ___ min / ___ links | ~3 s per link | time yourself clicking each link |
| Report written | ___ min | ~10 s | time yourself writing the notes |
| Defects found | ___ | ___ | count |

Then compute:

```
hours saved per delivery = (manual minutes − agent minutes) / 60
hours saved per month    = hours saved per delivery × deliveries per month
```

Quote the **measured** number. "About 40 minutes per delivery" beats "90% faster" every
time, because the second one invites someone to argue.

---

## 6. After the session

- [ ] Send the HTML report from the demo to the attendees (one file, no install).
- [ ] Ask for the next 5 real deliveries to run in parallel.
- [ ] Log every false positive in a sheet for two weeks — that list is the tuning backlog.
- [ ] Book 30 minutes with the visualizer owner for the retest loop.
- [ ] Add the golden-image comparison spike to the next sprint.

---

## 7. If you get asked to share the code

The repository is self-contained:

```bash
pip install -r requirements.txt
python -m playwright install chromium
python scripts/make_sample_data.py
streamlit run app.py
```

`python tests/test_smoke.py` → 8/8 passing, no network required.
