"""Spokesperson and quote extraction.

The rule, in words: find the quoted span, find the reporting verb, find the
person. Indonesian news puts the speaker after the quote
(", ujar Sri Mulyani."), before it ("Sri Mulyani menegaskan, "...""), or in an
apposition ("..., kata Kabareskrim Polri, Komjen Pol. Asep Safrudin."). All
three are tried, then a proximity fallback picks the nearest person in the same
paragraph.

Two details make or break this on real articles:

* Pairing is per paragraph, never across the document. One stray quotation mark
  in a headline would otherwise shift every later pair by one and turn ordinary
  narration into fake quotes.
* Nested quotes exist. A quote often contains a slogan in quotes of its own
  ("...bertuliskan "Sadar Dipalak, Sadar Dibakar"...", ungkap Asep). Sequential
  pairing splits those into two fragments, so the outermost pair is taken first
  whenever the text after it is a reporting verb.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from gazetteer import CITIES, NON_PERSON_WORDS, PROVINCES, QUOTE_SPAN_RE, QUOTE_VERB_RE, QUOTE_VERBS
from ner import ORG_TOKENS, PER, PORTFOLIO_TOKENS, RANK_TOKENS, ROLE_WORDS, Entity

_LOC_NAMES = {n.lower() for n in (*PROVINCES, *CITIES)}

NAME_RE = r"[A-Z][\w'’\-]+(?:\s+[A-Z][\w'’\-]+){0,3}"

VERB_ALT = "|".join(sorted(set(QUOTE_VERBS), key=len, reverse=True))

# Only the verb alternation is case-insensitive: making the whole pattern
# insensitive would let lowercase words match the capitalised-name slot.
AFTER_RE = re.compile(rf"[,;]?\s*(?i:{VERB_ALT})\s+(?P<name>{NAME_RE})")

# "", ujar Ketua Umum Partai Hanura, Oesman Sapta.
APPOSITION_RE = re.compile(
    rf"(?i:{VERB_ALT})\b[^,.]{{0,80}},\s*(?P<name>{NAME_RE})\s*(?=[.,]|$)"
)

# Sri Mulyani menegaskan, "..."
BEFORE_RE = re.compile(
    rf"(?P<name>{NAME_RE})\s+(?:juga\s+|kembali\s+|kemudian\s+)?(?i:{VERB_ALT})\b"
)

# "..., kata dia" style pronouns - recorded but speaker unresolved.
PRONOUN_RE = re.compile(rf"\b(?i:{VERB_ALT})\s+(?:dia|ia|dirinya)\b")

TAIL_VERB_RE = re.compile(rf"^[,;]?\s*(?i:{VERB_ALT})\b")

MIN_QUOTE_CHARS = 25
CONTEXT_CHARS = 260


@dataclass(frozen=True, slots=True)
class Quote:
    text: str
    verb: str
    speaker: str | None
    start: int
    end: int
    method: str


def _clean_quote(body: str) -> str:
    body = re.sub(r"\s+", " ", body).strip()
    return body.strip(" .,-–—")


def _plausible_person(name: str) -> bool:
    """Shape test for a name NER may not have produced a span for."""
    tokens = [t.strip(".,") for t in name.split() if t.strip(".,")]
    if not 1 <= len(tokens) <= 4:
        return False
    if any(t in ORG_TOKENS for t in tokens):
        return False
    if any(t in RANK_TOKENS for t in tokens):
        return False
    if any(t in PORTFOLIO_TOKENS or t in NON_PERSON_WORDS for t in tokens):
        return False
    if any(t in ROLE_WORDS for t in tokens):
        return False
    if name.lower() in _LOC_NAMES:
        return False
    if any(QUOTE_VERB_RE.fullmatch(t) for t in tokens):
        return False
    if not all(t[:1].isupper() for t in tokens):
        return False
    if len(tokens) > 1:
        return True
    # Single token: a nickname acronym ("OSO"), or a name long enough that it
    # is unlikely to be punctuation noise ("Asep", "Nazly"). Two-or-three
    # letter all-caps words are accepted because that is exactly how news
    # copy refers to figures known by initials.
    token = tokens[0]
    if token.isupper() and 2 <= len(token) <= 5:
        return True
    return len(token) >= 4


def _person_in(name: str, entities: list[Entity]) -> str | None:
    """Prefer a span NER already found; otherwise accept a plausible shape."""
    name = name.strip().rstrip(".,")
    if not name:
        return None
    for ent in entities:
        if ent.type != PER:
            continue
        if name == ent.text or name in ent.text or ent.text in name:
            return ent.canonical
    return name if _plausible_person(name) else None


def _nearest_person(pos: int, entities: list[Entity], window: int) -> str | None:
    best, best_distance = None, window + 1
    for ent in entities:
        if ent.type != PER:
            continue
        distance = min(abs(pos - ent.start), abs(pos - ent.end))
        if distance <= window and distance < best_distance:
            best, best_distance = ent.canonical, distance
    return best


def _anaphora_person(
    pos: int, entities: list[Entity], window: int = 600
) -> str | None:
    """Resolve "jelasnya" / "dia" to the last person, but only if unambiguous.

    A quote attributed to the wrong official is worse than an unattributed
    one, so this returns nothing whenever two or more different people were
    named in the lookback window.
    """
    recent = {
        ent.canonical
        for ent in entities
        if ent.type == PER and 0 <= pos - ent.end <= window
    }
    return recent.pop() if len(recent) == 1 else None


def _apposition_speaker(after: str, entities: list[Entity]) -> str | None:
    """Handle "..., kata Kabareskrim Polri, Komjen Pol. Asep Safrudin."

    Requires the shape verb -> role/org phrase -> comma -> name -> sentence end.
    Anything looser starts harvesting fragments of the next clause.
    """
    for match in APPOSITION_RE.finditer(after):
        candidate = match.group("name").strip().rstrip(".,")
        if _plausible_person(candidate):
            return _person_in(candidate, entities)
    return None


def _quote_spans(paragraph: str) -> list[tuple[int, int]]:
    """Pair quotation marks, preferring the outermost pair when nested."""
    positions = [m.start() for m in re.finditer(r'"', paragraph)]
    spans: list[tuple[int, int]] = []

    def pair(ps: list[int]) -> None:
        if len(ps) < 2:
            return
        if len(ps) % 2:
            ps = ps[1:]  # a dangling opener with no closer
        if len(ps) == 2:
            spans.append((ps[0], ps[1]))
            return
        outer = (ps[0], ps[-1])
        tail = paragraph[outer[1] + 1: outer[1] + 40].strip()
        if tail and TAIL_VERB_RE.match(tail):
            spans.append(outer)
            pair(ps[1:-1])
        else:
            spans.extend(zip(ps[0::2], ps[1::2]))

    pair(positions)
    # Drop spans nested inside a longer accepted span: the outer quote is the
    # statement, the inner one is usually a slogan or a title.
    kept = [
        span
        for span in spans
        if not any(
            other != span and other[0] <= span[0] and span[1] <= other[1]
            for other in spans
        )
    ]
    return sorted(set(kept))


def extract(text: str, entities: list[Entity]) -> list[Quote]:
    if not text:
        return []

    quotes: list[Quote] = []
    seen: set[str] = set()

    offset = 0
    for paragraph in text.split("\n"):
        para_end = offset + len(paragraph)
        para_entities = [
            e for e in entities if e.start >= offset and e.end <= para_end
        ]
        for open_at, close_at in _quote_spans(paragraph):
            body = _clean_quote(paragraph[open_at + 1: close_at])
            if len(body) < MIN_QUOTE_CHARS:
                continue
            key = body.lower()[:120]
            if key in seen:
                continue
            seen.add(key)

            g_start = offset + open_at
            g_end = offset + close_at
            after = paragraph[close_at + 1: close_at + 1 + CONTEXT_CHARS]
            before = paragraph[max(0, open_at - CONTEXT_CHARS): open_at]

            verb_match = QUOTE_VERB_RE.search(after) or QUOTE_VERB_RE.search(before)
            verb = verb_match.group(0).lower() if verb_match else ""

            speaker: str | None = None
            method = "unresolved"

            # 1. speaker named right after the quote
            for cand in AFTER_RE.finditer(after):
                speaker = _person_in(cand.group("name"), para_entities)
                if speaker:
                    method = "post_quote"
                    break

            # 2. apposition: role, then the name
            if not speaker:
                speaker = _apposition_speaker(after, para_entities)
                if speaker:
                    method = "apposition"

            # 3. speaker named before the quote
            if not speaker:
                for cand in reversed(list(BEFORE_RE.finditer(before))):
                    speaker = _person_in(cand.group("name"), para_entities)
                    if speaker:
                        method = "pre_quote"
                        break

            # 4. nearest recognised person in the paragraph
            if not speaker:
                speaker = _nearest_person(g_start, para_entities, len(paragraph))
                if speaker:
                    method = "proximity"

            # 5. "-nya" / "dia" speaker: the referent is the last person named
            #    before the quote, which is often in the previous paragraph.
            if not speaker and (
                verb.endswith("nya")
                or PRONOUN_RE.search(paragraph[max(0, open_at - 8): close_at + 12])
            ):
                speaker = _anaphora_person(g_start, entities)
                if speaker:
                    method = "anaphora"

            quotes.append(
                Quote(
                    text=body,
                    verb=verb,
                    speaker=speaker,
                    start=g_start,
                    end=g_end,
                    method=method,
                )
            )
        offset += len(paragraph) + 1

    return quotes


def has_pronoun_speaker(text: str) -> bool:
    """True when a quote exists but the speaker is only 'dia'/'ia'."""
    return bool(PRONOUN_RE.search(text)) and bool(QUOTE_SPAN_RE.search(text))
