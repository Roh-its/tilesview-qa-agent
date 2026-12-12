# Demo case book — what to point at, and what it proves

Every row number below is a **spreadsheet line** in `sample_data/products.csv`
(line 1 = header, so "line 22" is the 21st product). Every expected value is what the
agent actually produces on this machine — quote them as facts, not estimates.

**The demo run:** 35 rows · 25 images · 3 URLs → **31 findings** (6 critical, 6 high,
12 medium, 7 low) → **49/100, grade F, do not deliver**, in about 45 seconds.

**The control run:** clean catalogue → 20 rows · 20 images · 1 URL → **0 findings** →
**100/100, grade A, ship it**.

---

## 1 · The eight cases worth showing live

If you only show eight things, show these. They are the ones a support engineer recognises
instantly, and each one has a different *cause* — that is the story: the tool is not
repeating one check eight times.

| # | Case | Point at | What appears | Say this |
|---|---|---|---|---|
| 1 | **Duplicate SKU** | Product data → `SKU_DUPLICATE` | `TV-STN-4002` on **lines 22 and 34** | "Two rows claim the same SKU. In the CMS the second import overwrites the first — the customer gets the wrong image for the right product." |
| 2 | **Orphan row** | `SKU_BLANK` | **Line 35**: no SKU, no name | "A row that exists in the export but not in the catalogue. This is what a bad merge does." |
| 3 | **Unparseable price** | `SKU_PRICE_INVALID` | **Line 30**, `TV-WOD-3006`, price `TBD` | "It's not just missing — 'TBD' is unparseable. The storefront shows a blank price and the customer bounces." |
| 4 | **Corrupt image** | Images → `IMG_CORRUPT` | `images/TV-WOD-3005.jpg`, 0 KB | "The file exists, has a name, has a URL. It just isn't an image. No checker that trusts HTTP 200 catches this." |
| 5 | **Missing master** | `IMG_MISSING` | `images/TV-STN-4001-MASTER.jpg` | "The row points at the master asset; only the thumbnail was uploaded. Classic pipeline mix-up." |
| 6 | **Blurry render** | `IMG_BLURRY` | `TV-MAR-1007.jpg` score **0.8**, `TV-MAR-1008.jpg` score **0.6** | "Sharp assets in the same set score 174–3797. These score under 1. That's not an opinion, it's a measured number." |
| 7 | **Duplicate photo** | duplicate group | `TV-STN-4003.jpg` + `TV-CON-5002.jpg` (identical bytes), and `TV-MAR-1001.jpg` + `TV-CON-5003.jpg` (re-encoded, 228 KB vs 216 KB) | "One is a byte copy, one is the same photo re-saved. Different files, same picture. Two SKUs are selling the same tile." |
| 8 | **Visualizer fails at 200** | Visualizers → `broken.html` | Status **200** · canvas **0** · `VisualizerEngine is not defined` · 2 console errors · 2 failed requests · 1 broken image | "HTTP says fine. The browser says the room view is blank. This is the ticket that reaches support as 'the visualizer doesn't work'." |

---

## 2 · Product-data cases, line by line

Use this as the answer key when someone asks "show me a `<something>` defect".

| CSV line | SKU | Seeded defect | Finding code | Severity |
|---|---|---|---|---|
| 2 + 26 | `TV-MAR-1001` / `TV-CON-5003` | same photo, re-encoded (228 KB vs 216 KB) | `IMG_DUPLICATE` | medium |
| 16 | `TV-MAR-1007` | blurred render (score 0.8) | `IMG_BLURRY` | high |
| 17 | `TV-MAR-1008` | blurred render (score 0.6) | `IMG_BLURRY` | high |
| 18 | `TV-TRZ-2005` | 300 × 300 swatch | `IMG_TOO_SMALL` | high |
| 19 | `TV-TRZ-2006` | blank white export | `IMG_BLANK` | high |
| 21 | `TV-STN-4001` | points at missing `-MASTER` file | `IMG_MISSING` | critical |
| 22 | `TV-STN-4002` | 2600 px / 12.76 MB | `IMG_OVERSIZED_FILE` | medium |
| 22 | `TV-STN-4002` | visualizer throws on load | `URL_UNHEALTHY` | critical |
| 20 + 23 | `TV-WOD-3005` / `TV-STN-4003` | 0 KB corrupt file / 4:3 aspect | `IMG_CORRUPT` / `IMG_ASPECT` | critical / low |
| 23 + 25 | `TV-STN-4003` / `TV-CON-5002` | identical bytes, two SKUs | `IMG_DUPLICATE` | medium |
| 24 | `TV-CON-5001` | GIF in a JPEG pipeline | `IMG_UNSUPPORTED_FORMAT` | medium |
| 27 | `TV-MAR-1009` | raw `<b>`/`<br/>` in description | `SKU_HTML` | medium |
| 28 | `TV-MAR-1010` | empty `collection` field | `SKU_MISSING_FIELD` | medium |
| 29 | `TV-TRZ-2007` | mojibake "Café" → `CafÃ©` | `SKU_ENCODING` | low |
| 30 | `TV-WOD-3006` | price `TBD` | `SKU_PRICE_INVALID` + `SKU_PLACEHOLDER` | high + medium |
| 31 | `TV-WOD-3007` | size `Large` instead of `60x60 cm` | `SKU_SIZE_FORMAT` | medium |
| 32 | `TV-CON-5004` | currency `DHS` | `SKU_CURRENCY` | low |
| 32 | `TV-CON-5004` | visualizer `tilesview/room/5004` | `SKU_VIS_URL` + `URL_UNHEALTHY` | medium + critical |
| 33 | `TV-STN-4008` | price `-25.00` | `SKU_PRICE_RANGE` + `SKU_PRICE_OUTLIER` | medium + low |
| 34 | `TV-STN-4002` | price `99999.00` in a $900–$1500 catalogue | `SKU_PRICE_OUTLIER` + `SKU_DUPLICATE` | low + critical |
| 35 | *(none)* | no SKU, no product name | `SKU_BLANK` + `SKU_MISSING_FIELD` | critical + high |

**Timing note:** the product-data tab is instant. Use it as the "show, don't wait" section
while images and the browser are still running.

---

## 3 · Image cases — the numbers behind each verdict

Open **Images → All inspected images** and sort by *Blur score*. These are the real values:

| Image | Size | Weight | Blur score | Flags | The point |
|---|---|---|---|---|---|
| `TV-MAR-1001.jpg` | 1000² | 228 KB | 174.2 | duplicate | a healthy asset for comparison |
| `TV-MAR-1007.jpg` | 1000² | 21 KB | **0.8** | blurry | soft render, suspiciously light file |
| `TV-MAR-1008.jpg` | 1000² | 20 KB | **0.6** | blurry | same failure, two assets — systemic, not one mistake |
| `TV-TRZ-2005.jpg` | 300² | 8 KB | 161.6 | too_small | sharp but useless for zoom |
| `TV-TRZ-2006.jpg` | 1000² | 16 KB | 0.0 | blank | empty artboard exported |
| `TV-STN-4002.jpg` | 2600² | **12.76 MB** | 3796.9 | oversized_file | sharp, beautiful, and a mobile data plan killer |
| `TV-CON-5001.gif` | 900² | 935 KB | 1290.0 | unsupported_format | sharp, wrong format for the pipeline |
| `TV-STN-4003.jpg` | 1600×1200 | 831 KB | 708.2 | aspect + duplicate | non-square art in a square slot |
| `TV-WOD-3005.jpg` | — | 0 KB | — | corrupt + undersized_file | the file that isn't a file |

**The one-liner for the table:** "Every thumbnail has four numbers under it — dimensions,
weight, blur, verdict. The engineer can disagree with the threshold, but they can't
disagree with the measurement."

**Live tuning proof (30 seconds):** raise *Blur threshold* in the sidebar to 1200 and
re-run — the sharp 174-score assets now flag too. Say: "This is why it's configurable and
why the first two weeks are a pilot, not a gate."

---

## 4 · Visualizer cases — all three outcomes

| URL | HTTP | Browser result | Findings |
|---|---|---|---|
| `visualizers/good.html` | 200 | canvas **1**, WebGL **yes**, 0 console errors, 95 ms | healthy |
| `visualizers/broken.html` | **200** | canvas **0**, `VisualizerEngine is not defined`, 2 console errors, 1 page error, 2 failed requests, 1 broken image | `URL_UNHEALTHY` critical |
| `tilesview/room/5004` | — | `ERR_FILE_NOT_FOUND`, page never loaded | `URL_UNHEALTHY` critical |

**Say for the third one:** "This isn't a broken page — it's not a page at all. The URL is a
route fragment, not an absolute address. In production that's a 404 the customer finds."

**The screenshot beat:** scroll to the captured screenshot under `broken.html`. "The
ticket arrives with evidence attached."

---

## 5 · Cases you can create live, in front of the room

Do one of these only if someone asks "what if I give it my own file?" — it takes 60 s and
proves there is no canned-answer trick.

**Option A — upload three bad rows** (sidebar → *Upload CSV* → *Image inspection: off*,
so the missing local images don't dominate):

```csv
sku,product_name,collection,material,size,price,currency,finish,description,image_url,visualizer_url
TV-TST-0001,Test Marble,Stone,Marble,60x60 cm,TBD,USD,Polished,A test tile,https://example.com/a.jpg,https://tilesview.ai/room/1
TV-TST-0001,Test Marble,Stone,Marble,60x60 cm,1200.00,USD,Polished,A test tile,https://example.com/a.jpg,https://tilesview.ai/room/1
,Floating Row,Stone,Marble,60x60 cm,900.00,USD,Matt,A test tile,https://example.com/b.jpg,https://tilesview.ai/room/2
```

Expected: exactly **5 findings in about 2 seconds** — duplicate SKU (critical), duplicate
product (medium), placeholder price (medium), unparseable price (high), blank SKU
(critical). Keep all 11 columns in the header; if you omit `collection` / `material` the
auditor also (correctly) reports the blank optional columns, which adds noise to the demo.

**Option B — point at a file that isn't there:** make a copy of `products.csv`, change
line 32's `visualizer_url` from `tilesview/room/5004` to `visualizers/typo.html`, and
upload it (URL cap 1, images off). Expected: `ERR_FILE_NOT_FOUND`, reported as an
unreachable URL rather than crashing the run. No network needed.

**Option C — break the browser test:** open `sample_data/visualizers/good.html` in an
editor, delete the line that defines `window.VisualizerEngine`, save, re-run. Expected:
the healthy row flips to failing with a real console error. "Same agent, same rules — the
verdict follows the evidence." Restore the file afterwards (or regenerate it with
`python scripts/make_sample_data.py --force`).

---

## 6 · The contrast case (end the demo with it)

Click **Show a clean baseline (100/100)**.

| | Demo catalogue | Clean baseline |
|---|---|---|
| Rows / images / URLs | 35 / 25 / 3 | 20 / 20 / 1 |
| Findings | 31 | **0** |
| Score / grade | 49 · F | **100 · A** |
| Recommendation | Hold delivery | Ship it |

Say: "The score isn't a vibe — it's arithmetic over the same rules. Remove the defects and
it goes to 100. That's the loop: find, fix, re-run, prove it."

---

## 7 · Questions the audience will test you with

| They ask | Point at |
|---|---|
| "Does it catch a *re-encoded* duplicate, not just an identical copy?" | `TV-MAR-1001` vs `TV-CON-5003` — same phash, different bytes, 228 KB vs 216 KB |
| "Does it false-positive on similar tiles?" | The other 23 images — every marble/terrazzo is visually similar, only two pairs cluster |
| "What if the visualizer returns 200 but is blank?" | `broken.html` — 200, canvas 0, JS exception |
| "What if the image URL is just wrong?" | Line 21 `-MASTER.jpg` → `IMG_MISSING`, critical, not a crash |
| "What about 0-byte files?" | `TV-WOD-3005.jpg` → corrupt + undersized, the run continues |
| "Is the score gameable by adding clean rows?" | No — critical findings cap the score at 79 regardless of catalogue size (show the scoring section of the report) |
| "Does it need the internet?" | Run the whole demo in airplane mode; only the *optional* OpenAI call needs a network |
| "Would it catch *our* mistakes?" | Upload Option A above, or name a real defect class and show the matching rule in the Product data drill-down |
