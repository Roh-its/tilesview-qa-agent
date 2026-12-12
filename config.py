"""
Central configuration for the Tilesview AI Technical QA Agent.

Every threshold used by the QA modules lives here so the team can tune
behaviour without touching business logic.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, asdict
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
PROJECT_ROOT = Path(__file__).resolve().parent
SAMPLE_DIR = PROJECT_ROOT / "sample_data"
RUNS_DIR = PROJECT_ROOT / "runs"
CACHE_DIR = PROJECT_ROOT / ".cache"

for _p in (RUNS_DIR, CACHE_DIR):
    _p.mkdir(parents=True, exist_ok=True)

# --------------------------------------------------------------------------- #
# Identity
# --------------------------------------------------------------------------- #
APP_NAME = "Tilesview AI Technical QA Agent"
APP_VERSION = "1.0.0"

# --------------------------------------------------------------------------- #
# Expected product schema
# --------------------------------------------------------------------------- #
# Columns the auditor looks for. `aliases` lets the same rule set work against
# exports from different internal tools.
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "sku": ("sku", "sku_code", "sku id", "sku_id", "product sku", "product_sku", "code"),
    "product_name": ("product_name", "name", "product", "title", "product title"),
    "collection": ("collection", "series", "brand", "range", "category"),
    "size": ("size", "dimensions", "dimension", "tile_size", "tile size"),
    "material": ("material", "type", "body"),
    "finish": ("finish", "surface", "texture"),
    "price": ("price", "unit_price", "cost", "mrp", "rate"),
    "currency": ("currency", "curr", "currency_code"),
    "image_url": ("image_url", "image", "image_link", "img", "photo", "image path"),
    "visualizer_url": (
        "visualizer_url",
        "visualiser_url",
        "visualizer",
        "visualiser",
        "viewer_url",
        "ar_url",
    ),
    "description": ("description", "desc", "notes", "product_description"),
}

CRITICAL_COLUMNS = ("sku", "product_name", "image_url")

REQUIRED_FIELD_LABELS = {
    "sku": "SKU",
    "product_name": "Product name",
    "collection": "Collection",
    "size": "Size",
    "material": "Material",
    "finish": "Finish",
    "price": "Price",
    "currency": "Currency",
    "image_url": "Image URL",
    "visualizer_url": "Visualizer URL",
}

# Example Tilesview SKU convention: TV-<COLLECTION>-<4 digits>, e.g. TV-MAR-1042
SKU_PATTERN = r"^TV-[A-Z]{2,4}-\d{4}$"
VALID_CURRENCIES = {"USD", "EUR", "GBP", "INR", "AED", "AUD", "CAD", "SGD"}

# Words that usually mean an unresolved placeholder leaked into production data.
PLACEHOLDER_TOKENS = ("tbd", "todo", "xxx", "lorem", "placeholder", "test123", "n/a")


# --------------------------------------------------------------------------- #
# Tunable quality thresholds
# --------------------------------------------------------------------------- #
@dataclass
class QASettings:
    # --- Image rules ------------------------------------------------------ #
    min_dim: int = 800             # px, shortest side
    max_dim: int = 8000            # px, longest side
    max_file_mb: float = 2.5       # delivery weight budget per swatch
    min_file_kb: float = 3.0       # below this a file is almost certainly broken
    blur_threshold: float = 90.0   # Laplacian variance; lower = blurrier
    dup_hamming: int = 6           # dHash distance for "same picture"
    require_square: bool = True    # tile swatches should be ~1:1
    square_tolerance: float = 0.12 # allowed |1 - (w/h)| before flagging

    # --- Visualizer rules ------------------------------------------------- #
    max_urls: int = 8              # cap per run so a demo stays fast
    headless: bool = True
    nav_timeout_ms: int = 20_000
    settle_ms: int = 2_500         # extra wait for WebGL/3D to settle

    # --- AI report -------------------------------------------------------- #
    model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    max_top_risks_in_prompt: int = 15

    def to_dict(self) -> dict:
        return asdict(self)


DEFAULT_SETTINGS = QASettings()


def openai_api_key() -> str | None:
    """Read the key lazily so the app still runs fully offline without one."""
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key or key.lower().startswith(("sk-your", "your", "<")):
        return None
    return key
