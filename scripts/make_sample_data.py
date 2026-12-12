"""
Generates a realistic Tilesview-style demo catalogue with *deliberate* defects,
so the QA agent has something meaningful to find on a laptop with no internet.

    python scripts/make_sample_data.py

Outputs
-------
sample_data/products.csv          - 35 rows with 20+ seeded defects
sample_data/products_clean.csv    - the same catalogue, fixed (expects ~100/100)
sample_data/images/*.jpg|png|gif  - sharp, blurry, tiny, blank, corrupt, huge ...
sample_data/visualizers/*.html    - one healthy visualizer, one broken one
"""

from __future__ import annotations

import argparse
import csv
import shutil
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = ROOT / "sample_data"
IMG = SAMPLE / "images"
VIS = SAMPLE / "visualizers"

COLUMNS = [
    "sku", "product_name", "collection", "size", "material",
    "finish", "price", "currency", "image_url", "visualizer_url", "description",
]

PALETTES = {
    "marble": [(238, 234, 226), (226, 222, 214), (207, 203, 197), (243, 241, 236)],
    "terrazzo": [(214, 205, 194), (198, 190, 180), (232, 226, 216)],
    "wood": [(158, 116, 78), (186, 143, 100), (128, 90, 58), (203, 166, 122)],
    "stone": [(128, 126, 122), (152, 149, 143), (105, 103, 100)],
    "concrete": [(178, 176, 170), (196, 194, 189), (158, 156, 150)],
}

GOOD_VIS = "visualizers/good.html"
BAD_VIS = "visualizers/broken.html"


# --------------------------------------------------------------------------- #
# Procedural tile textures
# --------------------------------------------------------------------------- #
def tile(seed: int, base: tuple[int, int, int], style: str, size: int = 1000) -> Image.Image:
    """
    Procedural tile swatch. Every seed produces a genuinely different surface:
    pattern frequency, angle, plank layout and lighting are all randomised, so
    two catalogue images never look like accidental duplicates.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float32)
    arr = np.ones((size, size, 3), np.float32) * np.array(base, np.float32)

    # smooth studio-lighting blobs - unique per image, and realistic
    for _ in range(int(rng.integers(2, 5))):
        cx, cy = rng.uniform(0, size, 2)
        sigma = rng.uniform(0.15, 0.5) * size
        amp = rng.uniform(-16, 16)
        arr += (np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * sigma * sigma)) * amp)[..., None]

    if style == "marble":
        angle = rng.uniform(0, np.pi)
        fx, fy = np.cos(angle), np.sin(angle)
        for _ in range(int(rng.integers(3, 6))):
            freq = rng.uniform(0.003, 0.011)
            phase = rng.uniform(0, 6.283)
            amp = rng.uniform(9, 26)
            arr += (np.sin((xx * fx + yy * fy) * freq + phase) * amp)[..., None]
        vein = np.sin((xx * fx - yy * fy) * rng.uniform(0.004, 0.010) + rng.uniform(0, 6.283))
        arr -= (np.clip(1.0 - np.abs(vein) * rng.uniform(10, 18), 0, 1) * rng.uniform(28, 55))[..., None]

    elif style == "wood":
        planks = int(rng.integers(3, 6))
        width = size // planks
        for p in range(planks):
            x0, x1 = p * width, (p + 1) * width if p < planks - 1 else size
            offset = rng.uniform(0, size)
            freq = rng.uniform(0.012, 0.032)
            amp = rng.uniform(12, 26)
            grain = np.sin(
                (xx[:, x0:x1] + offset) * freq
                + np.sin(yy[:, x0:x1] * rng.uniform(0.002, 0.006)) * rng.uniform(1, 5)
            )
            arr[:, x0:x1] += (grain * amp)[..., None]
            arr[:, x0:x1] *= rng.uniform(0.93, 1.07)
            arr[:, max(0, x0 - 2):x0 + 2] *= 0.74

    elif style == "terrazzo":
        for _ in range(int(rng.integers(120, 220))):
            cx, cy = rng.integers(0, size, 2)
            radius = rng.integers(5, 26)
            mask = (xx - cx) ** 2 + (yy - cy) ** 2 < radius * radius
            color = np.array([rng.integers(60, 245) for _ in range(3)], np.float32)
            arr[mask] = arr[mask] * 0.2 + color * 0.8

    elif style == "stone":
        arr += rng.normal(0, 14, (size, size, 1))
        for _ in range(int(rng.integers(2, 5))):
            cx, cy = rng.uniform(0, size, 2)
            angle = rng.uniform(0, np.pi)
            dist = np.abs(np.cos(angle) * (xx - cx) + np.sin(angle) * (yy - cy))
            arr -= (np.clip(1.0 - dist / rng.uniform(2, 6), 0, 1) * rng.uniform(20, 45))[..., None]

    else:  # concrete
        arr += rng.normal(0, 8, (size, size, 1))
        for _ in range(int(rng.integers(3, 7))):
            cx, cy = rng.uniform(0, size, 2)
            radius = rng.uniform(0.05, 0.28) * size
            arr += (
                np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * radius * radius))
                * rng.uniform(-12, 12)
            )[..., None]

    arr += rng.normal(0, 4.5, (size, size, 1))

    # soft directional light
    light = (1.0 - 0.14 * (xx / size) - 0.10 * (yy / size))[..., None]
    arr *= light

    # grout border, like a real product shot
    border = int(size * 0.018)
    arr[:border, :, :] *= 0.90
    arr[-border:, :, :] *= 0.90
    arr[:, :border, :] *= 0.90
    arr[:, -border:, :] *= 0.90

    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def save_jpeg(img: Image.Image, path: Path, quality: int = 92) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, format="JPEG", quality=quality)


# --------------------------------------------------------------------------- #
# Catalogue definition: (sku, name, collection, style, finish, price, defect)
# --------------------------------------------------------------------------- #
CLEAN = [
    ("TV-MAR-1001", "Carrara Bianco", "Marble", "marble", "Polished", 1299, "marble"),
    ("TV-MAR-1002", "Statuario Venato", "Marble", "marble", "Polished", 1499, "marble"),
    ("TV-MAR-1003", "Calacatta Gold", "Marble", "marble", "Honed", 1699, "marble"),
    ("TV-MAR-1004", "Nero Marquina", "Marble", "marble", "Polished", 1399, "marble"),
    ("TV-MAR-1005", "Emperador Dark", "Marble", "marble", "Honed", 1249, "marble"),
    ("TV-MAR-1006", "Bianco Lasa", "Marble", "marble", "Polished", 1150, "marble"),
    ("TV-TRZ-2001", "Terrazzo Grigio", "Terrazzo", "terrazzo", "Matt", 899, "terrazzo"),
    ("TV-TRZ-2002", "Terrazzo Avorio", "Terrazzo", "terrazzo", "Matt", 949, "terrazzo"),
    ("TV-TRZ-2003", "Terrazzo Nero", "Terrazzo", "terrazzo", "Matt", 979, "terrazzo"),
    ("TV-TRZ-2004", "Terrazzo Rosa", "Terrazzo", "terrazzo", "Matt", 929, "terrazzo"),
    ("TV-WOD-3001", "Oak Natural", "Wood", "wood", "Brushed", 1099, "wood"),
    ("TV-WOD-3002", "Walnut Smoked", "Wood", "wood", "Brushed", 1199, "wood"),
    ("TV-WOD-3003", "Teak Amber", "Wood", "wood", "Matt", 1149, "wood"),
    ("TV-WOD-3004", "Ash Nordic", "Wood", "wood", "Brushed", 1049, "wood"),
]

DEFECTS = [
    # sku,            name,                collection, style,     finish,    price, defect
    ("TV-MAR-1007", "Travertine Classico", "Marble", "marble", "Honed", 1180, "blurry"),
    ("TV-MAR-1008", "Bardiglio Nuvolato", "Marble", "marble", "Polished", 1320, "blurry"),
    ("TV-TRZ-2005", "Terrazzo Verde", "Terrazzo", "terrazzo", "Matt", 899, "tiny"),
    ("TV-TRZ-2006", "Terrazzo Blu", "Terrazzo", "terrazzo", "Matt", 910, "blank"),
    ("TV-WOD-3005", "Iroko Rustic", "Wood", "wood", "Rustic", 1210, "corrupt"),
    ("TV-STN-4001", "Slate Anthracite", "Stone", "stone", "Natural", 1050, "missing"),
    ("TV-STN-4002", "Basalt Grey", "Stone", "stone", "Natural", 1080, "oversized"),
    ("TV-STN-4003", "Limestone Dune", "Stone", "stone", "Honed", 1120, "aspect"),
    ("TV-CON-5001", "Microcement Sand", "Concrete", "concrete", "Matt", 780, "gif"),
    ("TV-CON-5002", "Microcement Ash", "Concrete", "concrete", "Matt", 790, "dup_exact"),
    ("TV-CON-5003", "Microcement Clay", "Concrete", "concrete", "Matt", 800, "dup_near"),
]


def build_images() -> dict[str, str]:
    """Render the images and return {sku: relative image path}."""
    IMG.mkdir(parents=True, exist_ok=True)
    mapping: dict[str, str] = {}
    seed = 1000

    for sku, name, _collection, style, _finish, _price, _style_name in CLEAN:
        seed += 1
        path = IMG / f"{sku}.jpg"
        save_jpeg(tile(seed, PALETTES[_style_name][seed % 3], style), path)
        mapping[sku] = f"images/{path.name}"

    for sku, name, _collection, style, _finish, _price, defect in DEFECTS:
        seed += 1
        base = PALETTES[style][0]
        path = IMG / f"{sku}.jpg"

        if defect == "blurry":
            img = tile(seed, base, style).filter(ImageFilter.GaussianBlur(radius=7.0))
            save_jpeg(img, path, quality=70)
            mapping[sku] = f"images/{path.name}"

        elif defect == "tiny":
            img = tile(seed, base, style, size=1000).resize((300, 300), Image.LANCZOS)
            save_jpeg(img, path, quality=60)
            mapping[sku] = f"images/{path.name}"

        elif defect == "blank":
            Image.new("RGB", (1000, 1000), (247, 247, 245)).save(
                path, format="JPEG", quality=85
            )
            mapping[sku] = f"images/{path.name}"

        elif defect == "corrupt":
            path.write_bytes(
                b"\xff\xd8\xff\xe0JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
                b"--- this asset was uploaded by a failed FTP sync ---"
            )
            mapping[sku] = f"images/{path.name}"

        elif defect == "missing":
            mapping[sku] = f"images/{sku}-MASTER.jpg"  # never written on purpose

        elif defect == "oversized":
            rng = np.random.default_rng(seed)
            noise = rng.integers(0, 256, (2600, 2600, 3), dtype=np.uint8)
            big = Image.fromarray(noise)
            save_jpeg(big, path, quality=100)
            mapping[sku] = f"images/{path.name}"

        elif defect == "aspect":
            img = tile(seed, base, style, size=1600).crop((0, 200, 1600, 1400))
            save_jpeg(img, path)
            mapping[sku] = f"images/{path.name}"

        elif defect == "gif":
            img = tile(seed, base, style, size=900).convert("P", palette=Image.ADAPTIVE)
            path = IMG / f"{sku}.gif"
            img.save(path, format="GIF")
            mapping[sku] = f"images/{path.name}"

        elif defect == "dup_exact":
            source = IMG / "TV-STN-4003.jpg"  # byte-for-byte copy of another product
            shutil.copyfile(source, path)
            mapping[sku] = f"images/{path.name}"

        elif defect == "dup_near":
            source = IMG / "TV-MAR-1001.jpg"  # same photo, re-encoded
            img = Image.open(source).convert("RGB")
            save_jpeg(img, path, quality=88)
            mapping[sku] = f"images/{path.name}"

        else:
            save_jpeg(tile(seed, base, style), path)
            mapping[sku] = f"images/{path.name}"

    return mapping


def write_products(images: dict[str, str]) -> None:
    rows = []
    for sku, name, collection, _style, finish, price, _style_name in CLEAN:
        rows.append(
            {
                "sku": sku,
                "product_name": name,
                "collection": collection,
                "size": "60x60 cm",
                "material": "Porcelain",
                "finish": finish,
                "price": f"{price}.00",
                "currency": "USD",
                "image_url": images[sku],
                "visualizer_url": GOOD_VIS,
                "description": f"{name} porcelain tile, {collection.lower()} effect, 60x60 cm.",
            }
        )

    for sku, name, collection, _style, finish, price, defect in DEFECTS:
        row = {
            "sku": sku,
            "product_name": name,
            "collection": collection,
            "size": "60x60 cm",
            "material": "Porcelain",
            "finish": finish,
            "price": f"{price}.00",
            "currency": "USD",
            "image_url": images.get(sku, ""),
            "visualizer_url": GOOD_VIS,
            "description": f"{name} porcelain tile, {collection.lower()} effect, 60x60 cm.",
        }
        # ---- inject the data-level defects that match the visual ones ---- #
        if sku == "TV-MAR-1009":
            row["collection"] = ""
        if sku == "TV-MAR-1010":
            row["description"] = "<b>Premium</b> marble look &amp; feel<br/>"
        if sku == "TV-TRZ-2007":
            row["finish"] = "CafÃ© Matt"
        if sku == "TV-WOD-3006":
            row["price"] = "TBD"
        if sku == "TV-WOD-3007":
            row["size"] = "Large"
        if sku == "TV-CON-5004":
            row["currency"] = "DHS"
            row["visualizer_url"] = "tilesview/room/5004"
        if sku == "TV-STN-4008":
            row["price"] = "-25.00"
        if sku == "TV-STN-4009":
            row["price"] = "99999.00"
            row["sku"] = "TV-STN-4002"  # duplicate of an existing SKU
        if sku == "TV-CON-5005":
            row["sku"] = ""
            row["product_name"] = ""
        if sku == "TV-CON-5006":
            row["product_name"] = "  Microcement Sand  "
            row["finish"] = "  Matt  "
        rows.append(row)

    # extra rows that carry data-only defects
    extras = [
        dict(sku="TV-MAR-1009", product_name="Portoro Gold", collection="", size="60x60 cm",
             material="Porcelain", finish="Polished", price="1340.00", currency="USD",
             image_url=images["TV-MAR-1008"], visualizer_url=GOOD_VIS,
             description="Portoro gold marble effect porcelain tile."),
        dict(sku="TV-MAR-1010", product_name="Fantastico Grey", collection="Marble",
             size="60x60 cm", material="Porcelain", finish="Honed", price="1180.00",
             currency="USD", image_url=images["TV-MAR-1005"], visualizer_url=GOOD_VIS,
             description="<b>Premium</b> marble look &amp; feel<br/>"),
        dict(sku="TV-TRZ-2007", product_name="Terrazzo Cafe", collection="Terrazzo",
             size="60x60 cm", material="Porcelain", finish="CafÃ© Matt", price="935.00",
             currency="USD", image_url=images["TV-TRZ-2004"], visualizer_url=GOOD_VIS,
             description="Warm terrazzo effect for hospitality spaces."),
        dict(sku="TV-WOD-3006", product_name="Oak Smoked", collection="Wood", size="60x60 cm",
             material="Porcelain", finish="Brushed", price="TBD", currency="USD",
             image_url=images["TV-WOD-3003"], visualizer_url=GOOD_VIS,
             description="Smoked oak effect plank tile."),
        dict(sku="TV-WOD-3007", product_name="Maple Honey", collection="Wood", size="Large",
             material="Porcelain", finish="Matt", price="1075.00", currency="USD",
             image_url=images["TV-WOD-3004"], visualizer_url=GOOD_VIS,
             description="Honey maple effect tile."),
        dict(sku="TV-CON-5004", product_name="Microcement Bone", collection="Concrete",
             size="60x60 cm", material="Porcelain", finish="Matt", price="810.00",
             currency="DHS", image_url=images["TV-CON-5001"],
             visualizer_url="tilesview/room/5004",
             description="Bone microcement effect tile."),
        dict(sku="TV-STN-4008", product_name="Quartzite Silver", collection="Stone",
             size="60x60 cm", material="Porcelain", finish="Natural", price="-25.00",
             currency="USD", image_url=images["TV-STN-4001"],
             visualizer_url=GOOD_VIS, description="Silver quartzite effect tile."),
        dict(sku="TV-STN-4002", product_name="Basalt Grey Re-export", collection="Stone",
             size="60x60 cm", material="Porcelain", finish="Natural", price="99999.00",
             currency="USD", image_url=images["TV-STN-4002"],
             visualizer_url=BAD_VIS, description="Duplicate export of Basalt Grey."),
        dict(sku="", product_name="", collection="Concrete", size="60x60 cm",
             material="Porcelain", finish="Matt", price="795.00", currency="USD",
             image_url=images["TV-CON-5003"], visualizer_url=BAD_VIS,
             description="Orphan row with no SKU or name."),
        dict(sku="TV-CON-5006", product_name="  Microcement Sand  ", collection="Concrete",
             size="60x60 cm", material="Porcelain", finish="  Matt  ", price="780.00",
             currency="USD", image_url=images["TV-CON-5001"], visualizer_url=BAD_VIS,
             description="Whitespace padding from a spreadsheet edit."),
    ]
    rows.extend(extras)

    # broken.html is used by a few rows so the visualizer module has failures too
    for row in rows:
        if row["sku"] in ("TV-STN-4002", "TV-CON-5006", ""):
            row["visualizer_url"] = BAD_VIS

    _write_csv(SAMPLE / "products.csv", rows)


def write_clean(images: dict[str, str]) -> None:
    """A fully valid catalogue - proves the agent returns ~100/100 when fixed."""
    rng = np.random.default_rng(4242)
    rows = []
    styles = ["marble", "terrazzo", "wood", "stone", "concrete"]
    collections = {"marble": "Marble", "terrazzo": "Terrazzo", "wood": "Wood",
                   "stone": "Stone", "concrete": "Concrete"}
    for i in range(20):
        style = styles[i % len(styles)]
        sku = f"TV-{collections[style][:3].upper()}-{7000 + i}"
        seed = 5000 + i
        path = IMG / f"{sku}.jpg"
        if not path.exists():
            save_jpeg(tile(seed, PALETTES[style][i % 3], style), path)
        rows.append(
            dict(
                sku=sku,
                product_name=f"Reference {collections[style]} {i + 1:02d}",
                collection=collections[style],
                size=f"{60 + (i % 3) * 30}x{60 + (i % 3) * 30} cm",
                material="Porcelain",
                finish=["Polished", "Matt", "Honed", "Brushed"][i % 4],
                price=f"{700 + i * 37}.00",
                currency="USD",
                image_url=f"images/{path.name}",
                visualizer_url=GOOD_VIS,
                description=f"Reference {collections[style].lower()} tile for QA baselines.",
            )
        )
    _write_csv(SAMPLE / "products_clean.csv", rows)


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {path} ({len(rows)} rows)")


# --------------------------------------------------------------------------- #
# Visualizer fixtures
# --------------------------------------------------------------------------- #
GOOD_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Tilesview Room Visualizer - Carrara Bianco</title>
<style>
  body{margin:0;font-family:Segoe UI,sans-serif;background:#0f172a;color:#e2e8f0}
  header{padding:14px 22px;background:#111c31;display:flex;gap:14px;align-items:center}
  .dot{width:10px;height:10px;border-radius:50%;background:#22c55e}
  main{display:grid;grid-template-columns:1fr 280px;gap:18px;padding:18px 22px}
  canvas{width:100%;height:540px;background:#1e293b;border-radius:12px;display:block}
  aside{background:#111c31;border-radius:12px;padding:16px}
  .swatch{height:90px;border-radius:8px;background:linear-gradient(135deg,#eae6de,#cfcbc5)}
  button{margin-top:10px;width:100%;padding:10px;border:0;border-radius:8px;
         background:#0ea5e9;color:#fff;font-weight:600;cursor:pointer}
</style></head>
<body>
<header><span class="dot"></span><b>Tilesview Visualizer</b>
  <span style="opacity:.6">Room &middot; Living Room &middot; 60x60 cm</span></header>
<main>
  <canvas id="stage" width="1100" height="620"></canvas>
  <aside>
    <h3 style="margin:0 0 10px">Carrara Bianco</h3>
    <div class="swatch"></div>
    <p style="font-size:13px;opacity:.7">Polished porcelain &middot; TV-MAR-1001</p>
    <button onclick="document.getElementById('stage').style.filter='brightness(1.1)'">
      Brighten room</button>
  </aside>
</main>
<script>
  const c = document.getElementById('stage');
  const ctx = c.getContext('2d');
  // draw a simple isometric tiled floor so the screenshot looks like a render
  ctx.fillStyle = '#1e293b'; ctx.fillRect(0, 0, c.width, c.height);
  const tileW = 90, tileH = 46, rows = 9, cols = 14;
  for (let r = 0; r < rows; r++) {
    for (let col = 0; col < cols; col++) {
      const x = c.width / 2 + (col - r) * tileW / 2 - cols * tileW / 4;
      const y = 120 + (col + r) * tileH / 2;
      const shade = 208 + ((r * 7 + col * 11) % 22);
      ctx.fillStyle = `rgb(${shade},${shade - 4},${shade - 10})`;
      ctx.beginPath();
      ctx.moveTo(x, y); ctx.lineTo(x + tileW / 2, y + tileH / 2);
      ctx.lineTo(x, y + tileH); ctx.lineTo(x - tileW / 2, y + tileH / 2);
      ctx.closePath(); ctx.fill();
      ctx.strokeStyle = 'rgba(15,23,42,.35)'; ctx.stroke();
    }
  }
  const gl = document.createElement('canvas').getContext('webgl');
  window.__visualizer = { ready: true, webgl: !!gl, tiles: rows * cols };
  console.log('visualizer ready', window.__visualizer);
</script>
</body></html>"""

BROKEN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Tilesview Visualizer - Basalt Grey</title>
<style>
  body{margin:0;font-family:Segoe UI,sans-serif;background:#111827;color:#e5e7eb}
  header{padding:14px 22px;background:#1f2937}
  main{padding:40px;text-align:center}
</style></head>
<body>
<header><b>Tilesview Visualizer</b></header>
<main>
  <h2>Loading room&hellip;</h2>
  <img src="missing-texture.jpg" alt="room preview" width="320">
  <div id="stage"></div>
</main>
<script>
  // 1. dependency failed to load
  VisualizerEngine.init({ room: 'living-room-01', sku: 'TV-STN-4002' });
</script>
<script src="assets/three-bundle.js"></script>
</body></html>"""


def write_visualizers() -> None:
    VIS.mkdir(parents=True, exist_ok=True)
    (VIS / "good.html").write_text(GOOD_HTML, encoding="utf-8")
    (VIS / "broken.html").write_text(BROKEN_HTML, encoding="utf-8")
    print(f"wrote {VIS / 'good.html'}")
    print(f"wrote {VIS / 'broken.html'}")


# --------------------------------------------------------------------------- #
def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Tilesview QA demo data")
    parser.add_argument("--force", action="store_true", help="regenerate everything")
    args = parser.parse_args()

    if args.force and IMG.exists():
        shutil.rmtree(IMG)

    print("Rendering product swatches ...")
    images = build_images()
    write_products(images)
    write_clean(images)
    write_visualizers()
    print("done - open the app and press 'Load demo catalogue'")


if __name__ == "__main__":
    main()
