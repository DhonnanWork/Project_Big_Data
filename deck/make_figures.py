"""Render the deck's figures straight from the gold warehouse.

Charts are generated rather than screenshotted so the deck carries real,
regenerable output: rerun the pipeline, rerun this script, and every number in
the presentation updates.

    GOLD_HOST=localhost ./.venv/bin/python deck/make_figures.py
"""

from __future__ import annotations

import os
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import networkx as nx
import numpy as np
import psycopg2
import psycopg2.extras

HERE = Path(__file__).resolve().parent
FIG = HERE / "figures"
FIG.mkdir(exist_ok=True)

DSN = os.environ.get(
    "GOLD_DSN",
    "host={h} port={p} dbname=gold user=l3 password=l3admin".format(
        h=os.environ.get("GOLD_HOST", "localhost"),
        p=os.environ.get("GOLD_PORT", "5003"),
    ),
)
SILVER_DSN = os.environ.get(
    "SILVER_DSN",
    "host={h} port={p} dbname=silver user=l2 password=l2admin".format(
        h=os.environ.get("SILVER_HOST", "localhost"),
        p=os.environ.get("SILVER_PORT", "5002"),
    ),
)

PINK = "#D81B60"
PINK_SOFT = "#F8BBD0"
YELLOW = "#F9A825"
YELLOW_SOFT = "#FDE9A9"
INK = "#212121"
MUTED = "#757575"

plt.rcParams.update(
    {
        "font.family": "DejaVu Sans",
        "font.size": 13,
        "text.color": INK,
        "axes.labelcolor": INK,
        "xtick.color": MUTED,
        "ytick.color": INK,
        "axes.edgecolor": "#E0E0E0",
        "axes.linewidth": 0.8,
        "figure.facecolor": "white",
        "savefig.facecolor": "white",
    }
)


def fetch(dsn: str, sql: str):
    with psycopg2.connect(dsn) as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(sql)
            return [dict(r) for r in cur.fetchall()]


def _clean(ax, grid_axis="x"):
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.grid(axis=grid_axis, color="#EEEEEE", linewidth=1)
    ax.set_axisbelow(True)


# --------------------------------------------------------------------------
def top_actors() -> dict:
    rows = fetch(
        DSN,
        """
        SELECT actor_name, actor_type, quote_count
        FROM mart_actor_ranking
        WHERE quote_count > 0
        ORDER BY quote_count DESC, article_count DESC
        LIMIT 10
        """,
    )
    labels = [r["actor_name"] for r in rows][::-1]
    values = [r["quote_count"] for r in rows][::-1]
    colors = [PINK if r["actor_type"] == "PER" else YELLOW for r in rows][::-1]

    fig, ax = plt.subplots(figsize=(9.2, 4.6))
    bars = ax.barh(labels, values, color=colors, height=0.62)
    for bar, value in zip(bars, values):
        ax.text(
            bar.get_width() + 0.12, bar.get_y() + bar.get_height() / 2,
            str(value), va="center", fontsize=12, color=MUTED,
        )
    _clean(ax)
    ax.set_xlabel("Jumlah kutipan")
    ax.set_xlim(0, max(values) * 1.16)
    ax.tick_params(axis="y", length=0, labelsize=13)
    ax.tick_params(axis="x", length=0)
    fig.tight_layout()
    path = FIG / "top_actors.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)

    people = sum(1 for r in rows if r["actor_type"] == "PER")
    return {"path": path, "n": len(rows), "people": people}


def attribution_methods() -> dict:
    rows = fetch(
        SILVER_DSN,
        """
        SELECT q.method, count(*) AS n
        FROM quotes q
        JOIN articles a ON a.id = q.article_id
        WHERE a.is_government
        GROUP BY 1
        ORDER BY 2 DESC
        """,
    )
    total = sum(r["n"] for r in rows)
    resolved = total - next((r["n"] for r in rows if r["method"] == "unresolved"), 0)

    pretty = {
        "post_quote": "Kutipan \u2192 kata kerja \u2192 nama",
        "anaphora": "Rujukan (\"ujarnya\", \"dia\")",
        "proximity": "Penutur terdekat",
        "pre_quote": "Nama \u2192 kata kerja \u2192 kutipan",
        "apposition": "Jabatan, lalu nama",
    }
    rows = [r for r in rows if r["method"] != "unresolved"]
    rows.sort(key=lambda r: r["n"])
    labels = [pretty.get(r["method"], r["method"]) for r in rows]
    values = [r["n"] for r in rows]
    shares = [v / resolved * 100 for v in values]

    fig, ax = plt.subplots(figsize=(9.2, 3.6))
    bars = ax.barh(labels, shares, color=PINK_SOFT, height=0.6)
    bars[-1].set_color(PINK)
    for bar, share, value in zip(bars, shares, values):
        ax.text(
            bar.get_width() + 1.2, bar.get_y() + bar.get_height() / 2,
            f"{share:.0f}%  ({value})", va="center", fontsize=12, color=MUTED,
        )
    _clean(ax)
    ax.set_xlabel(f"Porsi dari {resolved} kutipan yang berhasil diatribusikan (%)")
    ax.set_xlim(0, 100)
    ax.tick_params(axis="y", length=0, labelsize=12)
    ax.tick_params(axis="x", length=0)
    fig.tight_layout()
    path = FIG / "methods.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return {"path": path, "total": total, "resolved": resolved}


def network(top_orgs: int = 6, per_org: int = 3) -> dict:
    rows = fetch(
        DSN,
        """
        SELECT n.source_actor, n.target_org, r.article_count
        FROM mart_actor_org_network n
        JOIN mart_actor_ranking r
          ON r.actor_name = n.target_org AND r.actor_type = 'ORG'
        ORDER BY r.article_count DESC, n.source_actor
        """,
    )

    # At 42 nodes the graph is a hairball: labels collide and the reader cannot
    # follow an edge. An excerpt of the busiest institutions stays honest as
    # long as the slide says it is an excerpt, and it is the only version a
    # projector can actually carry.
    org_order: list[str] = []
    for row in rows:
        if row["target_org"] not in org_order:
            org_order.append(row["target_org"])
    chosen = org_order[:top_orgs]

    members: dict[str, list[str]] = {org: [] for org in chosen}
    for row in rows:
        if row["target_org"] in members and len(members[row["target_org"]]) < per_org:
            members[row["target_org"]].append(row["source_actor"])

    import math

    def short(name: str, limit: int = 26) -> str:
        return name if len(name) <= limit else name[: limit - 1] + "\u2026"

    fig, ax = plt.subplots(figsize=(10.6, 5.9))
    centre = 2.15

    for i, org in enumerate(chosen):
        angle = 2 * math.pi * i / len(chosen) + math.pi / 2
        ox, oy = centre * math.cos(angle), centre * math.sin(angle)
        people = members[org]

        for j, person in enumerate(people):
            step = 0.68
            offset = (j - (len(people) - 1) / 2) * step
            ux = math.cos(angle) * 0.82 - math.sin(angle) * offset
            uy = math.sin(angle) * 0.82 + math.cos(angle) * offset
            px, py = ox + ux, oy + uy
            ax.plot([ox, px], [oy, py], color="#E4E4E4", linewidth=1.3, zorder=1)
            ax.scatter([px], [py], s=170, color=PINK, zorder=3,
                       edgecolors="white", linewidths=1.2)

            # Label away from the institution, along the same radius, so labels
            # in a cluster spread out instead of stacking on one baseline.
            norm = math.hypot(ux, uy) or 1.0
            dx, dy = ux / norm, uy / norm
            ax.annotate(
                short(person, 17), (px, py), textcoords="offset points",
                xytext=(dx * 15, dy * 15),
                ha="center", va="bottom" if dy >= 0 else "top",
                fontsize=7.8, color=INK, zorder=4,
                bbox=dict(boxstyle="round,pad=0.14", fc="white", ec="none", alpha=0.85),
            )

        ax.scatter([ox], [oy], s=620, marker="s", color=YELLOW, zorder=3,
                   edgecolors="white", linewidths=1.6)
        ax.annotate(
            short(org, 22), (ox, oy), textcoords="offset points", xytext=(0, -20),
            ha="center", va="top", fontsize=9.4, fontweight="bold", color=INK,
            bbox=dict(boxstyle="round,pad=0.24", fc="white", ec="none", alpha=0.9),
            zorder=5,
        )

    ax.set_xlim(-centre - 1.55, centre + 1.55)
    ax.set_ylim(-centre - 1.5, centre + 1.5)
    ax.axis("off")
    fig.tight_layout()
    path = FIG / "network.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    shown = sum(len(v) for v in members.values())
    return {"path": path, "orgs": len(chosen), "people": shown}


def volume() -> dict:
    rows = fetch(
        DSN,
        """
        SELECT published_date, article_count
        FROM mart_daily_volume
        ORDER BY published_date
        """,
    )
    dates = [r["published_date"] for r in rows]
    counts = [r["article_count"] for r in rows]

    fig, ax = plt.subplots(figsize=(9.2, 2.8))
    ax.fill_between(dates, counts, color=PINK_SOFT, alpha=0.55, linewidth=0)
    ax.plot(dates, counts, color=PINK, linewidth=2)
    _clean(ax, grid_axis="y")
    ax.set_ylabel("Artikel / hari")
    ax.tick_params(length=0)
    ax.xaxis.set_major_locator(matplotlib.dates.AutoDateLocator(maxticks=7))
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d %b"))
    fig.tight_layout()
    path = FIG / "volume.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return {"path": path, "days": len(rows), "peak": max(counts), "total": sum(counts)}


def topics() -> dict:
    """Article count per LDA topic, labelled with the topic's top three terms."""
    rows = fetch(
        DSN,
        """
        SELECT topic_id, label, article_count, share
        FROM mart_topic_summary
        ORDER BY topic_id
        """,
    )
    labels = [f"{r['topic_id'] + 1}. {r['label']}" for r in rows]
    values = [r["article_count"] for r in rows]

    fig, ax = plt.subplots(figsize=(9.2, 4.4))
    bars = ax.barh(labels, values, color=PINK, height=0.62)
    for bar, value in zip(bars, values):
        ax.text(
            bar.get_width() + 1.2, bar.get_y() + bar.get_height() / 2,
            str(value), va="center", fontsize=12, color=MUTED,
        )
    _clean(ax)
    ax.set_xlabel("Artikel")
    ax.set_xlim(0, max(values) * 1.14 if values else 1)
    ax.tick_params(axis="y", length=0, labelsize=12.5)
    ax.tick_params(axis="x", length=0)
    fig.tight_layout()
    path = FIG / "topics.png"
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return {"path": path, "k": len(rows), "total": sum(values)}


if __name__ == "__main__":
    print(top_actors())
    print(attribution_methods())
    print(network())
    print(volume())
    print(topics())
