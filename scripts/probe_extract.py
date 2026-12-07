"""Quick manual check of the extractors against staged crawl output.

    PYTHONPATH=include python3 scripts/probe_extract.py data/staging/<file>.json
"""

from __future__ import annotations

import json
import sys

import cleaner
import ner
import quotes


def main(path: str) -> None:
    payload = json.loads(open(path, encoding="utf-8").read())
    for rec in payload["records"]:
        cleaned = cleaner.clean_record(rec)
        text = f"{cleaned['title']}\n{cleaned['content']}"
        ents = ner.extract(text)
        qs = quotes.extract(text, ents)

        print("=" * 78)
        print(cleaned["title"][:110])
        print(f"  gov={cleaned['is_government']} words={cleaned['word_count']}")
        by_type: dict[str, list[str]] = {}
        for e in ents:
            by_type.setdefault(e.type, []).append(e.canonical)
        for kind in ("PER", "ORG", "LOC"):
            vals = list(dict.fromkeys(by_type.get(kind, [])))
            print(f"  {kind}: {', '.join(vals[:8]) or '-'}")
        for q in qs[:4]:
            speaker = q.speaker or "??"
            print(f"  QUOTE [{q.method}/{q.verb}] {speaker}: {q.text[:95]}")


if __name__ == "__main__":
    main(sys.argv[1])
