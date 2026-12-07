"""Named entity recognition for Indonesian government news.

Three complementary strategies, applied longest-first so specific institutions
win over the generic words inside them:

* gazetteer  - ministry / agency / province names, curated and unambiguous
* rules      - "Menteri Keuangan Sri Mulyani": role word, then a person name
* seeds      - prominent public figures, for mentions without a title

The transformer layer in `transformer_ner.py` is optional and additive; this
module alone produces usable output, which is what the DAG runs by default.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from gazetteer import (
    AGENCY_ALIASES,
    CITIES,
    MINISTRIES,
    NON_PERSON_WORDS,
    PERSON_SEEDS,
    PROVINCES,
    ROLE_PATTERNS,
    ROLE_TO_ORG,
)

PER, ORG, LOC = "PER", "ORG", "LOC"

NAME_RE = r"[A-Z][\w'’\-]+(?:\s+[A-Z][\w'’\-]+){0,3}"


@dataclass(frozen=True, slots=True)
class Entity:
    text: str
    canonical: str
    type: str
    start: int
    end: int
    method: str

    @property
    def span(self) -> tuple[int, int]:
        return self.start, self.end


# --------------------------------------------------------------------------
# Gazetteer indexes, compiled once
# --------------------------------------------------------------------------
def _boundary(alias: str) -> str:
    return rf"(?<![\w]){re.escape(alias)}(?![\w])"


def _alias_flags(alias: str) -> int:
    """Short all-caps acronyms are matched case-sensitively.

    Without this, "MA" (Mahkamah Agung) would match inside ordinary words and
    "BI" (Bank Indonesia) would match almost anywhere.
    """
    if alias.isupper() and len(alias) <= 6:
        return 0
    return re.IGNORECASE


ORG_INDEX: list[tuple[re.Pattern[str], str]] = []
for _canonical, _aliases in AGENCY_ALIASES.items():
    for _alias in _aliases:
        ORG_INDEX.append(
            (re.compile(_boundary(_alias), _alias_flags(_alias)), _canonical)
        )
ORG_INDEX.sort(key=lambda item: len(item[0].pattern), reverse=True)

LOC_INDEX: list[tuple[re.Pattern[str], str]] = [
    (re.compile(_boundary(name)), name) for name in (*PROVINCES, *CITIES)
]
LOC_INDEX.sort(key=lambda item: len(item[0].pattern), reverse=True)

PORTFOLIO_ALT = "|".join(
    re.escape(m) for m in sorted(MINISTRIES, key=len, reverse=True)
)

ROLE_ALT = "|".join(f"(?:{p})" for p in ROLE_PATTERNS)

# Bare role nouns, used to reject "Wali Kota Bandung" style captures.
ROLE_WORDS = {
    word
    for pattern in ROLE_PATTERNS
    for word in re.split(r"[\s()?]+", pattern)
    if word and word.isalpha() and word[0].isupper()
}

# "Menteri Keuangan Sri Mulyani" -> PER= Sri Mulyani, org hinted by portfolio.
ROLE_PORTFOLIO_RE = re.compile(
    rf"\b(?:Menteri|Wakil Menteri|Wamen)\s+(?:Koordinator\s+)?"
    rf"(?:Bidang\s+)?(?P<portfolio>{PORTFOLIO_ALT})\s+(?P<name>{NAME_RE})"
)

ROLE_NAME_RE = re.compile(rf"\b(?:{ROLE_ALT})\s+(?P<name>{NAME_RE})")

SEED_RES = [
    (re.compile(_boundary(seed), re.IGNORECASE), seed)
    for seed in sorted(PERSON_SEEDS, key=len, reverse=True)
]

LOC_PHRASE_RE = re.compile(
    rf"\b(?:Kota|Kabupaten|Provinsi|Kecamatan)\s+(?P<name>{NAME_RE})"
)

ORG_LOOKUP = {alias: canonical for canonical, aliases in AGENCY_ALIASES.items() for alias in aliases}

# Tokens that make a capitalised span an institution rather than a person.
ORG_TOKENS = frozenset(
    {
        "Partai", "Kementerian", "Badan", "Dewan", "Komisi", "Direktorat",
        "Pemerintah", "Provinsi", "Kabupaten", "Kota", "Universitas",
        "Institut", "Sekolah", "Polri", "TNI", "DPR", "MPR", "DPD", "KPK",
        "Kejaksaan", "Mahkamah", "Pemprov", "Pemkab", "Pemkot", "Negara",
        "Rakyat", "Republik", "Indonesia",
        # police / military organisational words
        "Mabes", "Bareskrim", "Propam", "Divisi", "Humas", "Penmas", "Baintelkam",
        "Reserse", "Ditreskrimum", "Polda", "Polres", "Polsek", "Satgas",
        "Direktorat", "Detasemen", "Brigade",
    }
)

# Rank prefixes that sit in front of a person's name. They are stripped from
# the start of a captured name rather than treated as part of it, so
# "Irjen Slamet Uliandi" yields the person "Slamet Uliandi".
RANK_TOKENS = frozenset(
    {
        "Irjen", "Brigjen", "Komjen", "Jenderal", "Letjen", "Mayjen",
        "AKBP", "Kombes", "Kompol", "AKP", "Bripka", "Brigadir", "Pol",
        "Laksamana", "Marsekal", "Kolonel", "Letkol", "Mayor", "Kapten",
    }
)

# Words that belong to a portfolio name ("Keuangan"), never to a person. They
# stop "Menteri Keuangan Sri Mulyani" from yielding a PER of
# "Keuangan Sri Mulyani".
PORTFOLIO_TOKENS = {
    token
    for ministry in MINISTRIES
    for token in re.split(r"[\s,/]+", ministry)
    if token
} | {"Koordinator", "Bidang", "Menteri", "Wakil", "Wamen"}


_LOC_NAMES = {n.lower() for n in (*PROVINCES, *CITIES)}


def _is_person_like(name: str) -> bool:
    tokens = [t for t in re.split(r"\s+", name.strip()) if t]
    if not tokens:
        return False
    if tokens[0] in PORTFOLIO_TOKENS or tokens[0] in ROLE_WORDS:
        return False
    if any(t.strip(".,") in NON_PERSON_WORDS for t in tokens):
        return False
    if any(t.strip(".,") in ORG_TOKENS for t in tokens):
        return False
    # "Gubernur Jawa Tengah" must not become a person called "Jawa Tengah".
    if name.lower() in _LOC_NAMES:
        return False
    if name in ORG_LOOKUP:
        return False
    # A single token is only accepted if it is a known figure ("Sugiono").
    if len(tokens) == 1:
        return any(name.lower() == seed.lower() for seed in PERSON_SEEDS)
    return True


def _strip_leading(tokens: list[str]) -> list[str]:
    """Drop ranks, province names and stop words that sit before a name.

    "Gubernur Jawa Barat Dedi Mulyadi" should yield "Dedi Mulyadi", not
    "Jawa Barat Dedi Mulyadi" and not "Jateng Irjen Roy Hardi".
    """
    out = list(tokens)
    while out:
        bare = out[0].strip(".,")
        if bare in RANK_TOKENS or bare in NON_PERSON_WORDS:
            out.pop(0)
            continue
        if len(out) >= 2:
            pair = f"{out[0].strip('.,')} {out[1].strip('.,')}".lower()
            if pair in _LOC_NAMES:
                out = out[2:]
                continue
        if bare.lower() in _LOC_NAMES:
            out.pop(0)
            continue
        break
    return out


def _trim_name(raw: str) -> str:
    """Cut a captured name at the first non-name token.

    Leading tokens are skipped rather than stopping the capture, so
    "Presiden RI Prabowo Subianto" yields "Prabowo Subianto" instead of "RI
    Prabowo Subianto".
    """
    tokens = _strip_leading(raw.split())
    keep: list[str] = []
    for tok in tokens:
        bare = tok.strip(".,")
        if _looks_like_org_token(tok) or bare in ORG_LOOKUP:
            if keep:
                break
            continue
        if bare in NON_PERSON_WORDS:
            if keep:
                break
            continue
        keep.append(tok)
    return " ".join(keep).rstrip(".,")


def _looks_like_org_token(token: str) -> bool:
    return token in ORG_LOOKUP or token in {"Kementerian", "Menteri", "Badan",
                                            "Direktorat", "Dewan", "Komisi"}


def extract(text: str) -> list[Entity]:
    """Return de-duplicated entities with character offsets."""
    if not text:
        return []

    found: list[Entity] = []

    # --- ORG: longest alias first, first match wins per alias -------------
    for pattern, canonical in ORG_INDEX:
        for m in pattern.finditer(text):
            found.append(
                Entity(m.group(0), canonical, ORG, m.start(), m.end(), "gazetteer")
            )

    # --- LOC --------------------------------------------------------------
    for pattern, canonical in LOC_INDEX:
        for m in pattern.finditer(text):
            found.append(
                Entity(m.group(0), canonical, LOC, m.start(), m.end(), "gazetteer")
            )
    for m in LOC_PHRASE_RE.finditer(text):
        found.append(
            Entity(m.group(0), m.group(0), LOC, m.start(), m.end(), "rules")
        )

    # --- PER: role + portfolio + name -------------------------------------
    for m in ROLE_PORTFOLIO_RE.finditer(text):
        name = _trim_name(m.group("name"))
        if _is_person_like(name):
            start = m.start("name")
            found.append(
                Entity(name, name, PER, start, start + len(name), "rules")
            )

    # --- PER: role + name -------------------------------------------------
    for m in ROLE_NAME_RE.finditer(text):
        name = _trim_name(m.group("name"))
        if _is_person_like(name):
            start = m.start("name")
            found.append(
                Entity(name, name, PER, start, start + len(name), "rules")
            )

    # --- PER: seed names --------------------------------------------------
    for pattern, canonical in SEED_RES:
        for m in pattern.finditer(text):
            found.append(
                Entity(m.group(0), canonical, PER, m.start(), m.end(), "seed")
            )

    return _resolve_overlaps(found)


def _resolve_overlaps(entities: list[Entity]) -> list[Entity]:
    """Keep the outermost, most specific span when two entities overlap.

    "Kementerian Keuangan" (ORG) and "Keuangan" (LOC-ish noise) can both fire;
    only the longer ORG span should survive. Person spans beat location spans
    of equal length, because a city name inside a person's name is rare while
    the reverse is common.
    """
    priority = {PER: 0, ORG: 1, LOC: 2}
    ordered = sorted(
        entities,
        key=lambda e: (-(e.end - e.start), priority[e.type], e.start),
    )
    kept: list[Entity] = []
    for cand in ordered:
        if any(
            not (cand.end <= k.start or cand.start >= k.end) for k in kept
        ):
            continue
        kept.append(cand)
    return sorted(kept, key=lambda e: e.start)


def affiliations(text: str, entities: list[Entity], window: int = 160) -> dict[str, str]:
    """Map each person to the closest institution mentioned near them.

    Distance is measured in characters within the same article, which is a
    crude proxy but works well for Indonesian news style, where the speaker
    and their ministry are almost always named in the same sentence.
    """
    orgs = [e for e in entities if e.type == ORG]
    mapping: dict[str, str] = {}
    for person in (e for e in entities if e.type == PER):
        best, best_distance = None, window + 1
        for org in orgs:
            distance = min(abs(person.start - org.end), abs(org.start - person.end))
            if distance < best_distance:
                best, best_distance = org, distance
        if best is not None:
            mapping[person.canonical] = best.canonical
    return mapping
