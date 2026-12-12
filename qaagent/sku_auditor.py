"""
Module 1 - AI SKU Auditor
=========================

Validates a product CSV the way a technical support engineer would before a
catalogue goes live: identity, completeness, consistency, and the little
things that break the storefront or the visualizer.

The auditor is deliberately *rule based on purpose*: 100% reproducible, no API
call needed, and every finding can be explained to a customer or a merchandiser.
The AI layer (Module 4) sits on top and explains the findings in prose.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pandas as pd

from config import (
    COLUMN_ALIASES,
    CRITICAL_COLUMNS,
    PLACEHOLDER_TOKENS,
    REQUIRED_FIELD_LABELS,
    SKU_PATTERN,
    VALID_CURRENCIES,
)
from .models import Finding, Severity, SkuAudit

# --------------------------------------------------------------------------- #
# Small parsing helpers
# --------------------------------------------------------------------------- #
_PRICE_JUNK = re.compile(r"[^\d.\-]")
_SIZE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:x|×|X|\*)\s*(\d+(?:\.\d+)?)\s*(mm|cm|m|in|inch)?",
    re.IGNORECASE,
)
_HTML_RE = re.compile(r"<[^>]+>")
_MOJIBAKE_RE = re.compile(r"(Ã[\x80-\xbf]|â€|Â[\xa0-\xbf]|ï»¿)")
_URL_RE = re.compile(r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE)
_LOCAL_HTML_RE = re.compile(r"^(?:\.{1,2}/)?[\w\-./]+\.html?$", re.IGNORECASE)


def clean(value: Any) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def blank(value: Any) -> bool:
    return clean(value) == ""


def norm_key(value: Any) -> str:
    """Loose key used for duplicate detection (case/space/punctuation blind)."""
    return re.sub(r"[^a-z0-9]+", "", clean(value).lower())


def parse_price(value: Any) -> float | None:
    if blank(value):
        return None
    raw = _PRICE_JUNK.sub("", clean(value))
    if raw in ("", "-", ".", "-."):
        return None
    try:
        return float(raw)
    except ValueError:
        return None


def parse_size(value: Any) -> tuple[float, float, str] | None:
    if blank(value):
        return None
    m = _SIZE_RE.search(clean(value))
    if not m:
        return None
    return float(m.group(1)), float(m.group(2)), (m.group(3) or "cm").lower()


def looks_like_url(value: str) -> bool:
    return bool(_URL_RE.match(value))


# --------------------------------------------------------------------------- #
# Column normalisation
# --------------------------------------------------------------------------- #
def normalise_columns(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, str], list[str]]:
    """
    Map whatever headers the export used onto the canonical schema.

    Returns (normalised_frame, mapping{canonical: original}, missing_columns).
    """
    lookup = {norm_key(c): c for c in df.columns}
    mapping: dict[str, str] = {}
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            hit = lookup.get(norm_key(alias))
            if hit is not None:
                mapping[canonical] = hit
                break

    out = pd.DataFrame(index=df.index)
    for canonical, original in mapping.items():
        out[canonical] = df[original]
    for canonical in COLUMN_ALIASES:
        if canonical not in out.columns:
            out[canonical] = ""

    missing_critical = [c for c in CRITICAL_COLUMNS if c not in mapping]
    return out, mapping, missing_critical


# --------------------------------------------------------------------------- #
# Main entry point
# --------------------------------------------------------------------------- #
def audit_csv(path: str | Path) -> SkuAudit:
    df_raw = _read_csv(Path(path))
    return audit_frame(df_raw)


def audit_frame(df_raw: pd.DataFrame) -> SkuAudit:
    df, mapping, missing_critical = normalise_columns(df_raw)
    result = SkuAudit(frame=df)
    add = _add_factory(result)

    # ---------------- structural checks ---------------------------------- #
    for col in missing_critical:
        add(
            "SKU_MISSING_COLUMN",
            Severity.CRITICAL,
            f"Required column '{col}' is missing",
            f"The file has no usable '{col}' column. Accepted headers: "
            + ", ".join(COLUMN_ALIASES[col]),
            suggestion="Add the column (or rename an existing one) and re-run the audit.",
        )

    if df.empty:
        add(
            "SKU_EMPTY_FILE",
            Severity.CRITICAL,
            "CSV contains no data rows",
            "The file was parsed but produced zero product rows.",
        )
        return _finalise(result, mapping)

    # Completely empty columns are a strong sign of a broken export.
    for canonical in ("collection", "size", "material", "finish", "price", "currency"):
        if canonical in df.columns and clean_col(df[canonical]).eq("").all():
            add(
                "SKU_EMPTY_COLUMN",
                Severity.MEDIUM,
                f"Column '{canonical}' is present but empty",
                f"All {len(df)} rows have a blank '{canonical}' value.",
                suggestion="Re-export the catalogue including this field.",
            )

    # ---------------- dataset level duplicate analysis -------------------- #
    sku_groups = _duplicate_groups(df["sku"], exact=False)
    for key, rows in sku_groups.items():
        for r in rows:
            result.issues.append(
                {"row": r, "sku": clean(df.at[r, "sku"]), "column": "sku",
                 "issue": "Duplicate SKU", "severity": Severity.CRITICAL.value}
            )
        add(
            "SKU_DUPLICATE",
            Severity.CRITICAL,
            f"Duplicate SKU '{clean(df.at[rows[0], 'sku'])}'",
            f"SKU appears on {len(rows)} rows (CSV lines {_lines(rows)}). "
            "Duplicate SKUs collide in the CMS and can serve the wrong image.",
            entity=clean(df.at[rows[0], "sku"]),
            suggestion="Merge the rows or issue a new SKU for the variant.",
            evidence={"rows": rows},
        )

    name_groups = _duplicate_groups(
        df["product_name"].astype(str) + "|" + df["size"].astype(str), exact=True
    )
    for key, rows in name_groups.items():
        add(
            "SKU_DUPLICATE_PRODUCT",
            Severity.MEDIUM,
            f"Possible duplicate listing for '{clean(df.at[rows[0], 'product_name'])}'",
            f"Same product name and size on {len(rows)} rows (CSV lines {_lines(rows)}).",
            entity=clean(df.at[rows[0], "sku"]),
            suggestion="Confirm whether these are distinct variants; if not, remove the extra rows.",
            evidence={"rows": rows},
        )

    full_dupes = _duplicate_groups(
        df[list(mapping.keys())].astype(str).agg("|".join, axis=1), exact=True
    )
    for key, rows in full_dupes.items():
        if len(rows) > 1:
            add(
                "SKU_DUPLICATE_ROW",
                Severity.HIGH,
                "Fully duplicated row",
                f"CSV lines {_lines(rows)} are identical across every column.",
                entity=clean(df.at[rows[0], "sku"]),
                evidence={"rows": rows},
            )

    # ---------------- per-row checks -------------------------------------- #
    for idx in df.index:
        row = df.loc[idx]
        line = int(idx) + 2 if isinstance(idx, (int,)) else idx
        sku = clean(row["sku"])
        entity = sku or f"row {line}"

        def row_issue(column: str, issue: str, severity: Severity) -> None:
            result.issues.append(
                {"row": line, "sku": sku, "column": column,
                 "issue": issue, "severity": severity.value}
            )

        # -- identity ------------------------------------------------------
        if blank(row["sku"]):
            row_issue("sku", "SKU is blank", Severity.CRITICAL)
            add("SKU_BLANK", Severity.CRITICAL, "Row has no SKU",
                f"CSV line {line} ({clean(row['product_name']) or 'unnamed product'}) has no SKU.",
                entity=f"line {line}",
                suggestion="Every product must have a unique SKU before upload.")
        elif not re.match(SKU_PATTERN, sku):
            row_issue("sku", "SKU does not match TV-XXX-0000", Severity.LOW)
            add("SKU_FORMAT", Severity.LOW, "SKU does not follow convention",
                f"'{sku}' does not match {SKU_PATTERN}.",
                entity=entity,
                suggestion="Rename to the standard pattern or confirm this is an intentional exception.")

        # -- completeness --------------------------------------------------
        for col, label in REQUIRED_FIELD_LABELS.items():
            if col in ("sku",):
                continue
            if blank(row.get(col, "")):
                sev = Severity.HIGH if col in ("product_name", "image_url") else Severity.MEDIUM
                row_issue(col, f"{label} is missing", sev)
                add("SKU_MISSING_FIELD", sev, f"Missing {label.lower()}",
                    f"'{entity}' has no value for {col}.",
                    entity=entity,
                    suggestion=f"Populate {col} from the PIM before delivery.")

        # -- placeholders / dirty values -----------------------------------
        for col in df.columns:
            val = clean(row.get(col, ""))
            if not val:
                continue
            low = val.lower()
            if any(tok in low for tok in PLACEHOLDER_TOKENS):
                row_issue(col, "Placeholder value", Severity.MEDIUM)
                add("SKU_PLACEHOLDER", Severity.MEDIUM, "Placeholder value in product data",
                    f"'{entity}' / {col} contains '{val}'.",
                    entity=entity,
                    suggestion="Replace placeholder text with real catalogue content.")
            if val != str(row.get(col, "")).strip() or "  " in val:
                row_issue(col, "Stray whitespace", Severity.LOW)
            if _HTML_RE.search(val):
                row_issue(col, "HTML markup in field", Severity.MEDIUM)
                add("SKU_HTML", Severity.MEDIUM, "HTML markup inside a data field",
                    f"'{entity}' / {col} contains raw tags: {val[:80]}",
                    entity=entity,
                    suggestion="Strip tags; the CMS already escapes text.")
            if _MOJIBAKE_RE.search(val):
                row_issue(col, "Encoding artefacts", Severity.LOW)
                add("SKU_ENCODING", Severity.LOW, "Character encoding damage",
                    f"'{entity}' / {col} looks like mis-decoded UTF-8: {val[:60]}",
                    entity=entity,
                    suggestion="Re-export as UTF-8 (without BOM) and re-run.")

        # -- price ----------------------------------------------------------
        price = parse_price(row.get("price"))
        if blank(row.get("price")):
            pass  # already reported as missing field
        elif price is None:
            row_issue("price", "Price is not numeric", Severity.HIGH)
            add("SKU_PRICE_INVALID", Severity.HIGH, "Unparseable price",
                f"'{entity}' price = '{clean(row.get('price'))}'.",
                entity=entity, suggestion="Use a plain number, e.g. 1299.00")
        elif price <= 0:
            row_issue("price", "Price is zero or negative", Severity.MEDIUM)
            add("SKU_PRICE_RANGE", Severity.MEDIUM, "Price is zero or negative",
                f"'{entity}' price = {price}.", entity=entity,
                suggestion="Free/placeholder pricing rejects some checkout flows.")

        # -- currency -------------------------------------------------------
        cur = clean(row.get("currency")).upper()
        if cur and cur not in VALID_CURRENCIES:
            row_issue("currency", "Unknown currency code", Severity.LOW)
            add("SKU_CURRENCY", Severity.LOW, "Unrecognised currency code",
                f"'{entity}' currency = '{cur}'.", entity=entity,
                suggestion="Use an ISO-4217 code such as USD or INR.")

        # -- size -----------------------------------------------------------
        size_val = clean(row.get("size"))
        if size_val and parse_size(size_val) is None:
            row_issue("size", "Size not in WxH unit format", Severity.MEDIUM)
            add("SKU_SIZE_FORMAT", Severity.MEDIUM, "Unparseable tile size",
                f"'{entity}' size = '{size_val}' (expected e.g. 60x60 cm).",
                entity=entity,
                suggestion="Normalise to '<width>x<height> cm' so the visualizer can scale it.")

        # -- URLs -----------------------------------------------------------
        img = clean(row.get("image_url"))
        if img and not looks_like_url(img) and not _looks_like_file_ref(img):
            row_issue("image_url", "Image URL is malformed", Severity.HIGH)
            add("SKU_IMAGE_URL", Severity.HIGH, "Malformed image URL",
                f"'{entity}' image_url = '{img}'.",
                entity=entity, suggestion="Use an absolute https:// URL or a valid relative path.")

        vis = clean(row.get("visualizer_url"))
        if vis and not looks_like_url(vis) and not _LOCAL_HTML_RE.match(vis):
            row_issue("visualizer_url", "Visualizer URL is malformed", Severity.MEDIUM)
            add("SKU_VIS_URL", Severity.MEDIUM, "Malformed visualizer URL",
                f"'{entity}' visualizer_url = '{vis}'.",
                entity=entity, suggestion="Point to the published visualizer route.")

    # ---------------- price outlier pass ---------------------------------- #
    prices = df["price"].map(parse_price).dropna()
    if len(prices) >= 8:
        q1, q3 = prices.quantile(0.25), prices.quantile(0.75)
        iqr = q3 - q1
        if iqr > 0:
            lo, hi = q1 - 3 * iqr, q3 + 3 * iqr
            for idx, value in df["price"].map(parse_price).items():
                if value is None:
                    continue
                if value < lo or value > hi:
                    sku = clean(df.at[idx, "sku"]) or f"line {idx + 2}"
                    add("SKU_PRICE_OUTLIER", Severity.LOW, "Price far outside the catalogue range",
                        f"'{sku}' price = {value:.2f} while the typical range is "
                        f"{q1:.2f}-{q3:.2f}.",
                        entity=sku,
                        suggestion="Confirm the price is not a decimal or currency mistake.")

    return _finalise(result, mapping)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _read_csv(path: Path) -> pd.DataFrame:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return pd.read_csv(path, encoding=encoding, dtype=str, keep_default_na=False)
        except UnicodeDecodeError as exc:  # try the next encoding
            last_error = exc
        except pd.errors.EmptyDataError:
            return pd.DataFrame()
    raise ValueError(f"Could not decode {path.name}: {last_error}")


def _like_file_ref(value: str) -> bool:
    return bool(re.search(r"\.(jpe?g|png|webp|avif|gif|tiff?)$", value, re.IGNORECASE))


_looks_like_file_ref = _like_file_ref


def _add_factory(result: SkuAudit):
    def add(
        code: str,
        severity: Severity,
        title: str,
        detail: str,
        entity: str = "",
        suggestion: str = "",
        evidence: dict | None = None,
    ) -> None:
        result.findings.append(
            Finding(
                module="sku_auditor",
                code=code,
                severity=severity,
                title=title,
                detail=detail,
                entity=entity,
                suggestion=suggestion,
                evidence=evidence or {},
            )
        )

    return add


def _duplicate_groups(series: pd.Series, exact: bool) -> dict[str, list]:
    groups: dict[str, list] = {}
    for idx, value in series.items():
        if blank(value):
            continue
        key = clean(value) if exact else norm_key(value)
        if not key:
            continue
        groups.setdefault(key, []).append(int(idx) if isinstance(idx, (int,)) else idx)
    return {k: v for k, v in groups.items() if len(v) > 1}


def clean_col(series: pd.Series) -> pd.Series:
    return series.map(clean)


def _lines(rows: list) -> str:
    return ", ".join(str(r + 2) for r in rows)  # +2 = header + 1-based


def _finalise(result: SkuAudit, mapping: dict[str, str]) -> SkuAudit:
    df = result.frame
    result.stats = {
        "rows": int(len(df)),
        "columns_found": len(mapping),
        "columns_expected": len(COLUMN_ALIASES),
        "mapped": mapping,
        "unique_skus": int(df["sku"].map(norm_key).replace("", pd.NA).dropna().nunique()),
        "missing_skus": int(df["sku"].map(blank).sum()),
        "missing_images": int(df["image_url"].map(blank).sum()),
        "missing_visualizers": int(df["visualizer_url"].map(blank).sum()),
        "findings": len(result.findings),
    }
    return result
