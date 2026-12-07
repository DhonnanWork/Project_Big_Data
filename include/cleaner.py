"""Text normalisation for the silver layer.

The crawler stores whatever the page said; this module turns it into something
comparable. Two things matter most here:

1. Indonesian news markup leaves spaces inside punctuation ("KKEP )", "Ujung
   Kulon , Banten") because the source documents those tokens separately.
   Left alone, those spaces break quote and entity boundaries later on.
2. Dates arrive in at least three shapes depending on how a page was rendered.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

DROP_LINE_PREFIXES = (
    "baca juga", "simak juga", "lihat juga", "advertisement",
    "gulir untuk lanjut", "saksikan", "ikuti ", "download ",
    "penulis:", "editor:", "tags:", "tag:", "foto:", "video:",
)

_WS = re.compile(r"[ \t\u00a0]+")
_MULTI_NEWLINE = re.compile(r"\n{3,}")
_SPACE_BEFORE_PUNCT = re.compile(r"\s+([,.;:!?%)\]}])")
_SPACE_AFTER_OPEN = re.compile(r"([(\[{])\s+")
_QUOTES = str.maketrans({"“": '"', "”": '"', "„": '"', "‘": "'", "’": "'"})


def normalise_text(text: str) -> str:
    if not text:
        return ""
    text = text.translate(_QUOTES)

    # Drop boilerplate lines that survived the crawler's paragraph filter.
    kept = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            kept.append("")
            continue
        if stripped.lower().startswith(DROP_LINE_PREFIXES):
            continue
        kept.append(stripped)
    text = "\n".join(kept)

    text = _SPACE_BEFORE_PUNCT.sub(r"\1", text)
    text = _SPACE_AFTER_OPEN.sub(r"\1", text)
    text = _WS.sub(" ", text)
    text = _MULTI_NEWLINE.sub("\n\n", text)
    return text.strip()


def sentencise(text: str) -> list[str]:
    """Split prose into sentences, keeping the terminator.

    Abbreviations that end a token with a full stop (Dr., Ir., S.H., Rp.) are
    protected first, otherwise "Ir. Slamet" becomes two sentences.
    """
    protected = text
    for abbr in ("Dr", "Ir", "Drs", "Hj", "H", "S.H", "M.H", "S.T", "M.M",
                 "S.E", "M.Si", "Ph.D", "No", "Rp", "Jl", "Kab", "Kec", "Prov"):
        protected = re.sub(rf"\b{re.escape(abbr)}\.", f"{abbr}<DOT>", protected)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", protected)
    out = [p.replace("<DOT>", ".").strip() for p in parts]
    return [p for p in out if p]


def parse_datetime(value: str) -> datetime | None:
    """Best-effort parse of the date shapes tvOneNews emits."""
    if not value:
        return None
    value = value.strip()

    # ISO 8601, sometimes with a numeric offset, sometimes with 'Z'.
    iso = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(iso)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass

    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y",
        "%d-%m-%Y %H:%M",
        "%d %B %Y %H:%M",
        "%d %B %Y",
    ):
        try:
            dt = datetime.strptime(value, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def content_hash(text: str) -> str:
    return hashlib.sha256(normalise_text(text).encode("utf-8")).hexdigest()


def word_count(text: str) -> int:
    return len(re.findall(r"\b[\w'-]+\b", text))


def clean_record(rec: dict) -> dict:
    """Turn one staging record into a silver-ready row."""
    content = normalise_text(rec.get("content", ""))
    title = normalise_text(rec.get("title", ""))
    published = parse_datetime(rec.get("published_date", ""))
    return {
        "url": rec.get("url", ""),
        "url_hash": _url_hash(rec.get("url", "")),
        "title": title,
        "category": (rec.get("category") or "").strip().lower(),
        "author": normalise_text(rec.get("author", "")),
        "published_at": published,
        "content": content,
        "content_hash": content_hash(content),
        "word_count": word_count(content),
        "is_government": bool(rec.get("is_government")),
        "crawled_at": rec.get("crawled_at"),
    }


def _url_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()
