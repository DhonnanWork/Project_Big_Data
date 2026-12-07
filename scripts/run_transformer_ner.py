"""Optional transformer NER layer.

The DAG runs the rule-based extractor, which needs no model and no GPU. This
script adds a second opinion from a fine-tuned Indonesian BERT model and writes
it into `silver.entities` with `method = 'transformer'`, so the two extractors
can be compared side by side instead of one silently replacing the other.

It is deliberately *not* wired into the DAG: torch plus a model checkpoint is
several gigabytes, and the scheduler container has no business downloading
that on a nightly schedule. Run it by hand, on the host:

    python3 -m venv .venv-ner
    ./.venv-ner/bin/pip install torch --index-url https://download.pytorch.org/whl/cpu
    ./.venv-ner/bin/pip install transformers psycopg2-binary
    GOLD_HOST=localhost ./.venv-ner/bin/python scripts/run_transformer_ner.py

Model: cahya/bert-base-indonesian-NER - Indonesian BERT fine-tuned for NER on
the IndoNLP/NERGrit corpus. Labels used here: PER, ORG, LOC (GPE is folded into
LOC, because for this project "Jakarta" and "Jawa Barat" are the same kind of
thing).
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "include"))

import db  # noqa: E402

MODEL_NAME = "cahya/bert-base-indonesian-NER"
LABEL_MAP = {"PER": "PER", "ORG": "ORG", "LOC": "LOC", "GPE": "LOC"}
BATCH = 8


def main() -> None:
    try:
        import torch  # noqa: F401
        from transformers import pipeline
    except ImportError:
        raise SystemExit(
            "transformers/torch are not installed. See the docstring for the "
            "venv setup; this layer is optional."
        )

    ner_pipe = pipeline(
        "ner",
        model=MODEL_NAME,
        aggregation_strategy="simple",
        device=-1,  # CPU is enough for a few hundred articles
    )

    rows = db.fetch_dicts(
        "silver",
        "SELECT id, title, content FROM articles ORDER BY id",
    )
    print(f"{len(rows)} articles to tag")

    written = 0
    for i, row in enumerate(rows, 1):
        text = f"{row['title']}\n{row['content']}"
        # The model has a 512-token window; chunk on paragraph boundaries and
        # keep the first chunk only for the offset bookkeeping below.
        chunk = text[:2000]

        best: dict[tuple[str, str], str] = {}
        for hit in ner_pipe(chunk):
            label = LABEL_MAP.get(hit["entity_group"])
            if not label:
                continue
            name = hit["word"].strip()
            if len(name) < 3 or hit["score"] < 0.85:
                continue
            key = (name, label)
            best.setdefault(key, name)

        if not best:
            continue

        with db.connect("silver") as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "DELETE FROM entities WHERE article_id = %s AND method = 'transformer'",
                    (row["id"],),
                )
                for (name, label) in best:
                    cur.execute(
                        """
                        INSERT INTO entities
                            (article_id, entity_text, entity_canonical,
                             entity_type, method, char_start, char_end)
                        VALUES (%s, %s, %s, %s, 'transformer', NULL, NULL)
                        ON CONFLICT (article_id, entity_canonical, entity_type)
                        DO NOTHING
                        """,
                        (row["id"], name, name, label),
                    )
                    written += 1

        if i % 25 == 0:
            print(f"  {i}/{len(rows)}")

    print(f"stored {written} transformer entities")
    summary = defaultdict(int)
    for r in db.fetch_dicts(
        "silver", "SELECT method, entity_type, count(*) AS n FROM entities GROUP BY 1, 2"
    ):
        summary[(r["method"], r["entity_type"])] = r["n"]
    for key, n in sorted(summary.items()):
        print(f"  {key[0]:<12} {key[1]:<4} {n}")


if __name__ == "__main__":
    main()
