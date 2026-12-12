"""
Module 2 - Computer Vision Image Inspector
==========================================

Checks every product image against the delivery standard using only Pillow +
NumPy (no OpenCV, no cloud vision, no imagehash dependency):

* missing / corrupt / unreadable files
* format and file-weight budgets
* minimum and maximum resolution
* focus quality        -> variance of the Laplacian
* blank / solid colour -> luminance spread
* near-duplicate swatches -> dHash (perceptual hash) + Hamming distance
* exact duplicates        -> MD5 of the file bytes
* square-ness             -> tiles should render on a 1:1 swatch

Every metric is written onto the ImageRecord so the UI and report can show the
raw evidence, not just a verdict.
"""

from __future__ import annotations

import hashlib
import io
import math
import urllib.request
import base64
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

import numpy as np
from PIL import Image, ImageFile, ImageFilter, UnidentifiedImageError

from config import DEFAULT_SETTINGS, PROJECT_ROOT, QASettings
from .models import DuplicateGroup, ImageRecord

ImageFile.LOAD_TRUNCATED_IMAGES = False  # a truncated file should fail loudly

READABLE_FORMATS = {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF"}
DELIVERY_FORMATS = {"JPEG", "PNG", "WEBP"}          # what the CDN should serve
UNSUPPORTED_HINTS = {"AVIF", "HEIC", "HEIF", "SVG", "JXL"}
BLUR_SAMPLE_SIZE = 900  # px; normalise scale so the blur score is comparable


@dataclass
class ImageInspection:
    records: list[ImageRecord] = field(default_factory=list)
    duplicate_groups: list[DuplicateGroup] = field(default_factory=list)
    stats: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def inspect_images(
    refs: Iterable[str],
    base_dir: str | Path | None = None,
    settings: QASettings = DEFAULT_SETTINGS,
    max_images: int = 400,
) -> ImageInspection:
    base = Path(base_dir) if base_dir else PROJECT_ROOT
    ordered: list[str] = []
    for ref in refs:
        ref = (ref or "").strip()
        if ref and ref not in ordered:
            ordered.append(ref)

    truncated = len(ordered) > max_images
    ordered = ordered[:max_images]

    records: list[ImageRecord] = []
    for ref in ordered:
        records.append(_inspect_one(ref, base, settings))

    groups = _group_duplicates(records, settings.dup_hamming)

    stats = {
        "requested": len(ordered),
        "checked": len(records),
        "ok": sum(1 for r in records if r.ok and not r.flags),
        "flagged": sum(1 for r in records if r.flags),
        "missing": sum(1 for r in records if "missing" in r.flags),
        "unreadable": sum(1 for r in records if "corrupt" in r.flags),
        "duplicate_groups": len(groups),
        "truncated": truncated,
        "avg_kb": round(
            sum(r.size_bytes for r in records) / max(1, len(records)) / 1024, 1
        ),
    }
    return ImageInspection(records=records, duplicate_groups=groups, stats=stats)


def thumbnail_bytes(record: ImageRecord, size: int = 220) -> bytes | None:
    """Small JPEG preview used by the dashboard and the HTML report."""
    if not record.local_path:
        return None
    try:
        with Image.open(record.local_path) as img:
            img = img.convert("RGB")
            img.thumbnail((size, size), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            return buf.getvalue()
    except Exception:
        return None


# --------------------------------------------------------------------------- #
# Per-image inspection
# --------------------------------------------------------------------------- #
def _resolve(ref: str, base: Path) -> tuple[str, str]:
    """Return (source, local_path_or_empty)."""
    if ref.lower().startswith(("http://", "https://")):
        cached = _download(ref)
        return ref, cached
    candidate = Path(ref)
    if not candidate.is_absolute():
        candidate = base / ref
    if not candidate.exists():
        alt = PROJECT_ROOT / ref
        if alt.exists():
            candidate = alt
    return str(candidate), str(candidate) if candidate.exists() else ""


def _download(url: str, timeout: int = 15) -> str:
    from config import CACHE_DIR

    key = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    suffix = Path(url.split("?")[0]).suffix or ".img"
    target = CACHE_DIR / f"{key}{suffix}"
    if target.exists() and target.stat().st_size > 0:
        return str(target)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "TilesviewQA/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            target.write_bytes(resp.read())
        return str(target)
    except Exception:
        return ""


def _inspect_one(ref: str, base: Path, settings: QASettings) -> ImageRecord:
    source, local = _resolve(ref, base)
    rec = ImageRecord(ref=ref, source=source, local_path=local)

    if not local or not Path(local).exists():
        rec.error = "File not found (or download failed)"
        rec.flags.append("missing")
        return rec

    path = Path(local)
    rec.size_bytes = path.stat().st_size
    rec.md5 = _md5(path)

    if rec.size_bytes < settings.min_file_kb * 1024:
        rec.flags.append("undersized_file")

    try:
        with Image.open(path) as img:
            img.load()
            rec.format = (img.format or "").upper()
            rec.mode = img.mode
            rec.width, rec.height = img.size
            rgb = img.convert("RGB")
    except UnidentifiedImageError:
        rec.error = "Not a readable image (corrupt or wrong extension)"
        rec.flags.append("corrupt")
        _flag_suffix_mismatch(path, rec)
        return rec
    except Exception as exc:  # truncated / zero-byte / codec failure
        rec.error = f"Open failed: {type(exc).__name__}"
        rec.flags.append("corrupt")
        return rec

    rec.ok = True

    # ---- format ---------------------------------------------------------- #
    if rec.format not in DELIVERY_FORMATS:
        rec.flags.append("unsupported_format")

    # ---- weight ---------------------------------------------------------- #
    if rec.size_bytes > settings.max_file_mb * 1024 * 1024:
        rec.flags.append("oversized_file")

    # ---- resolution ------------------------------------------------------ #
    short_side, long_side = sorted((rec.width, rec.height))
    if short_side < settings.min_dim:
        rec.flags.append("too_small")
    elif long_side > settings.max_dim:
        rec.flags.append("too_large")

    # ---- square-ness ----------------------------------------------------- #
    if settings.require_square and rec.height:
        ratio = rec.width / rec.height
        if abs(1.0 - ratio) > settings.square_tolerance:
            rec.flags.append("aspect")

    # ---- blank / solid colour ------------------------------------------- #
    gray = np.asarray(rgb.convert("L"), dtype=np.float32)
    rec.is_blank = _is_blank(gray)
    if rec.is_blank:
        rec.flags.append("blank")

    # ---- focus quality --------------------------------------------------- #
    rec.blur_score = _laplacian_variance(gray)
    if not rec.is_blank and rec.blur_score < settings.blur_threshold:
        rec.flags.append("blurry")

    # ---- perceptual hash ------------------------------------------------- #
    rec.phash = _dhash(rgb)
    rec.sig = _signature_b64(rgb)

    return rec


# --------------------------------------------------------------------------- #
# Vision helpers
# --------------------------------------------------------------------------- #
def _is_blank(gray: np.ndarray) -> bool:
    spread = float(gray.std())
    white_ratio = float((gray > 250).mean())
    black_ratio = float((gray < 5).mean())
    return spread < 4.0 or white_ratio > 0.985 or black_ratio > 0.985


def _laplacian_variance(gray: np.ndarray) -> float:
    """
    Variance of the discrete Laplacian - the standard, dependency-free focus
    metric. Sharp edges produce a high value; a soft render produces near zero.
    """
    arr = _resize_for_blur(gray)
    if arr.shape[0] < 3 or arr.shape[1] < 3:
        return 0.0
    lap = (
        4.0 * arr[1:-1, 1:-1]
        - arr[:-2, 1:-1]
        - arr[2:, 1:-1]
        - arr[1:-1, :-2]
        - arr[1:-1, 2:]
    )
    return float(lap.var())


def _resize_for_blur(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape
    scale = BLUR_SAMPLE_SIZE / max(h, w)
    if scale >= 1:
        return gray
    new = (max(3, int(round(w * scale))), max(3, int(round(h * scale))))
    img = Image.fromarray(gray.clip(0, 255).astype(np.uint8))
    return np.asarray(img.resize(new, Image.LANCZOS), dtype=np.float32)


def _dhash(rgb: Image.Image, hash_size: int = 8) -> str:
    """64-bit difference hash: gradient direction between neighbouring pixels."""
    small = rgb.convert("L").resize((hash_size + 1, hash_size), Image.LANCZOS)
    px = np.asarray(small, dtype=np.int16)
    bits = (px[:, 1:] > px[:, :-1]).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return f"{value:0{hash_size * hash_size // 4}x}"


def hamming(a: str, b: str) -> int:
    if not a or not b:
        return 64
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def _signature_b64(rgb: Image.Image, dim: int = 128) -> str:
    """
    Compact luminance fingerprint used to confirm a hash match.

    The signature is high-pass filtered (image minus a blurred copy) so that
    lighting gradients cannot make two different textures look identical. That
    matters for product photography, where every swatch shares the same soft
    studio light.
    """
    gray = np.asarray(rgb.convert("L").resize((dim, dim), Image.LANCZOS), dtype=np.float32)
    blurred = np.asarray(
        Image.fromarray(gray.clip(0, 255).astype(np.uint8)).filter(
            ImageFilter.GaussianBlur(radius=2)
        ),
        dtype=np.float32,
    )
    high_pass = gray - blurred
    high_pass /= high_pass.std() + 1e-6
    quantised = np.clip(high_pass * 16, -127, 127).astype(np.int8)
    return base64.b64encode(quantised.tobytes()).decode("ascii")


def _decode_signature(rec: ImageRecord, dim: int = 128) -> np.ndarray | None:
    if not rec.sig:
        return None
    try:
        raw = base64.b64decode(rec.sig)
        if len(raw) != dim * dim:
            return None
        return np.frombuffer(raw, dtype=np.int8).reshape(dim, dim).astype(np.float32)
    except Exception:
        return None


def _ncc(a: np.ndarray, b: np.ndarray) -> float:
    """Normalised cross-correlation: lighting-invariant structural similarity."""
    a = a - a.mean()
    b = b - b.mean()
    denom = float(np.sqrt((a * a).sum() * (b * b).sum())) + 1e-6
    return float((a * b).sum() / denom)


def _group_duplicates(records: list[ImageRecord], threshold: int) -> list[DuplicateGroup]:
    """
    Greedy clustering so one image can only belong to one duplicate group.

    A perceptual-hash match is necessary but not sufficient: smooth textures can
    share a hash pattern, so every candidate pair is confirmed with normalised
    cross-correlation on a 32x32 luminance signature.
    """
    candidates = [r for r in records if r.phash and r.ok]
    used: set[int] = set()
    groups: list[DuplicateGroup] = []

    # exact byte-for-byte matches first - those are always duplicates
    by_md5: dict[str, list[ImageRecord]] = {}
    for rec in candidates:
        if rec.md5:
            by_md5.setdefault(rec.md5, []).append(rec)
    for md5, recs in by_md5.items():
        if len(recs) > 1:
            for r in recs:
                if "duplicate" not in r.flags:
                    r.flags.append("duplicate")
                used.add(id(r))
            groups.append(
                DuplicateGroup(hash=md5, refs=[r.ref for r in recs], distance=0)
            )

    for i, base_rec in enumerate(candidates):
        if id(base_rec) in used:
            continue
        base_sig = _decode_signature(base_rec)
        cluster = [base_rec]
        worst = 0
        for other in candidates[i + 1:]:
            if id(other) in used:
                continue
            dist = hamming(base_rec.phash, other.phash)
            if dist > threshold:
                continue
            other_sig = _decode_signature(other)
            if base_sig is not None and other_sig is not None:
                if _ncc(base_sig, other_sig) < 0.90:
                    continue
            cluster.append(other)
            worst = max(worst, dist)
            used.add(id(other))
        if len(cluster) > 1:
            used.add(id(base_rec))
            for rec in cluster:
                if "duplicate" not in rec.flags:
                    rec.flags.append("duplicate")
            groups.append(
                DuplicateGroup(
                    hash=base_rec.phash, refs=[r.ref for r in cluster], distance=worst
                )
            )
    return groups


def _md5(path: Path) -> str:
    h = hashlib.md5()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def _flag_suffix_mismatch(path: Path, rec: ImageRecord) -> None:
    """A .jpg that is actually an AVIF/SVG is a very common delivery bug."""
    try:
        head = path.read_bytes()[:64]
    except Exception:
        return
    if head.startswith(b"RIFF") and b"AVIF" in head:
        rec.error += " (file is AVIF, not JPEG)"
        rec.flags.append("unsupported_format")
    elif head.lstrip().startswith(b"<svg") or head.lstrip().startswith(b"<?xml"):
        rec.error += " (file is SVG, not a raster image)"
        rec.flags.append("unsupported_format")


def blur_grade(score: float) -> str:
    if score <= 0:
        return "-"
    if score >= 500:
        return "very sharp"
    if score >= 200:
        return "sharp"
    if score >= 90:
        return "acceptable"
    if score >= 40:
        return "soft"
    return "blurry"


def human_file_size(num: float) -> str:
    if num <= 0:
        return "-"
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024:
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


def aspect_ratio(rec: ImageRecord) -> float:
    if not rec.height:
        return 0.0
    return round(rec.width / rec.height, 3)


def is_square(rec: ImageRecord, tol: float = 0.12) -> bool:
    return abs(1.0 - aspect_ratio(rec)) <= tol if rec.height else False


def focus_heat(score: float) -> int:
    """0-100 quick indicator for dashboards."""
    if score <= 0:
        return 0
    return int(min(100, 100 * math.log10(1 + score) / math.log10(1 + 2000)))
