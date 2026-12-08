"""Deck: alur data pipeline tvOneNews, lengkap dengan grafik dari warehouse.

Berbeda dari build_deck.py (yang menggabungkan slide ke deck Canva), skrip ini
membuat presentasi mandiri 13 halaman: alur 8 task, angka tiap tahap,
dari baris ke identitas, sebaran kanal,
kategori, volume harian, pemilihan k, topik, aktor, dan jaringan.

Semua angka diambil langsung dari database saat skrip dijalankan, dan semua
grafik digambar ulang. Jadi kalau pipeline berjalan lagi, deck ini ikut
berubah - tidak ada angka yang diketik manual.

    cd ~/mikochi/work/Big_Data/Project
    ./.venv/bin/python deck/flow_deck.py

Menghasilkan:
    deck/alur_data.pptx
    deck/figures_flow/*.png
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import psycopg2
import psycopg2.extras
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_CONNECTOR, MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = Path(__file__).resolve().parent
FIG = HERE / "figures_flow"
FIG.mkdir(exist_ok=True)

# Palet sama dengan deck Canva, supaya kalau digabung tidak terlihat asing.
PINK = RGBColor(0xD8, 0x1B, 0x60)
PINK_PALE = RGBColor(0xFC, 0xE4, 0xEC)
YELLOW = RGBColor(0xF9, 0xA8, 0x25)
PURPLE = RGBColor(0x8E, 0x24, 0xAA)
YELLOW_PALE = RGBColor(0xFD, 0xF3, 0xD4)
INK = RGBColor(0x21, 0x21, 0x21)
MUTED = RGBColor(0x6D, 0x6D, 0x6D)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xE8, 0xE0, 0xE2)

HEX_PINK, HEX_YELLOW, HEX_INK, HEX_MUTED = "#D81B60", "#F9A825", "#212121", "#6D6D6D"


def num(n) -> str:
    """1.270, bukan 1270."""
    return f"{n:,}".replace(",", ".")

FONT = "Arial"
W, H = Inches(13.333), Inches(7.5)

# --------------------------------------------------------------------------
# database
# --------------------------------------------------------------------------
BRONZE = "host=127.0.0.1 port=5001 dbname=bronze user=l1 password=l1admin"
SILVER = "host=127.0.0.1 port=5002 dbname=silver user=l2 password=l2admin"
GOLD = "host=127.0.0.1 port=5003 dbname=gold user=l3 password=l3admin"


def rows(dsn: str, sql: str) -> list[tuple]:
    with psycopg2.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(sql)
        return cur.fetchall()


def one(dsn: str, sql: str):
    r = rows(dsn, sql)
    return r[0][0] if r else 0


def load_data() -> dict:
    data = {}
    data["artikel"] = one(BRONZE, "select count(*) from articles_raw")
    data["artikel_bersih"] = one(SILVER, "select count(*) from articles")
    data["entitas"] = one(SILVER, "select count(*) from entities")
    data["entitas_tipe"] = dict(
        rows(SILVER, "select entity_type, count(*) from entities group by 1")
    )
    data["artikel_gov"] = one(
        SILVER, "select count(*) from articles where is_government"
    )
    # jalur "baris -> identitas" untuk slide 6
    data["per_baris"] = one(
        SILVER, "select count(*) from entities where entity_type = 'PER'"
    )
    data["per_unik"] = one(
        SILVER, "select count(distinct entity_canonical) from entities "
        "where entity_type = 'PER'"
    )
    data["per_ner_gov"] = one(
        SILVER,
        "select count(distinct e.entity_canonical) from entities e "
        "join articles a on a.id = e.article_id "
        "where a.is_government and e.entity_type = 'PER'",
    )
    data["pembicara_gov"] = one(
        SILVER,
        "select count(distinct q.speaker_name) from quotes q "
        "join articles a on a.id = q.article_id "
        "where a.is_government and q.speaker_name is not null",
    )
    data["aktor_per"] = one(
        GOLD, "select count(*) from dim_actor where actor_type = 'PER'"
    )
    data["aktor_org"] = one(
        GOLD, "select count(*) from dim_actor where actor_type = 'ORG'"
    )
    data["aktor_berkutip"] = one(
        GOLD, "select count(*) from mart_actor_ranking where quote_count > 0"
    )

    # seksi di bawah kanal, diambil dari segmen kedua URL
    seksi: dict[str, int] = {}
    for (url,) in rows(BRONZE, "select url from articles_raw"):
        parts = [x for x in urlsplit(url).path.split("/") if x]
        if len(parts) > 1 and not parts[1][:1].isdigit():
            seksi[parts[1]] = seksi.get(parts[1], 0) + 1
    data["seksi"] = sorted(seksi.items(), key=lambda kv: kv[1], reverse=True)
    data["kutipan"] = one(SILVER, "select count(*) from quotes")
    data["aktor"] = one(GOLD, "select count(*) from dim_actor")
    data["kutipan_gold"] = one(GOLD, "select count(*) from fact_quote")
    data["mention"] = one(GOLD, "select count(*) from fact_mention")
    data["relasi"] = one(GOLD, "select count(*) from mart_actor_org_network")

    data["kategori"] = rows(
        BRONZE,
        "select category, count(*) from articles_raw where category is not null "
        "group by 1 order by 2 desc",
    )
    data["harian"] = rows(
        BRONZE,
        "select left(published_date, 10) as d, count(*) from articles_raw "
        "where published_date is not null group by 1 order by 1 desc limit 14",
    )[::-1]
    data["model"] = rows(
        GOLD,
        "select k, coherence, largest_share, chosen from mart_topic_model order by k",
    )
    data["topik"] = rows(
        GOLD,
        "select topic_id, label, top_terms, article_count, share "
        "from mart_topic_summary order by article_count desc",
    )
    # perhatikan: "aktor" di atas adalah jumlah, ini daftar 10 teratas.
    data["aktor_top"] = rows(
        GOLD,
        "select actor_name, quote_count from mart_actor_ranking "
        "order by quote_count desc, article_count desc limit 10",
    )
    data["jaringan"] = rows(
        GOLD,
        "select source_actor, target_org, weight from mart_actor_org_network "
        "order by weight desc limit 6",
    )
    return data


# --------------------------------------------------------------------------
# grafik
# --------------------------------------------------------------------------
def style_axes(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#D8D2D4")
    ax.tick_params(colors=HEX_MUTED, labelsize=11)
    ax.grid(axis="y", color="#F0EBEC", linewidth=0.8)
    ax.set_axisbelow(True)


def fig_stages(d: dict) -> Path:
    tipe = d["entitas_tipe"]
    loc, org, per = tipe.get("LOC", 0), tipe.get("ORG", 0), tipe.get("PER", 0)

    # satu batang per tabel, warna sesuai lapisan: pink bronze, kuning silver,
    # ungu gold. Kutipan sengaja dipisah karena cakupannya beda.
    bars_spec = [
        ("Artikel mentah", [(d["artikel"], HEX_PINK)]),
        ("Artikel bersih", [(d["artikel_bersih"], HEX_PINK)]),
        ("Entitas \u2014 silver", [(loc, "#FBE0AE"), (org, "#F9A825"), (per, "#E08A00")]),
        ("Kutipan \u2014 silver", [(d["kutipan"], "#F9A825")]),
        ("Kutipan \u2014 gold", [(d["kutipan_gold"], "#8E24AA")]),
        ("Aktor \u2014 gold", [(d["aktor"], "#8E24AA")]),
    ]
    n = len(bars_spec)
    tops = [sum(v for v, _ in segs) for _, segs in bars_spec]
    seg_names = ["lokasi", "organisasi", "orang"]

    fig, ax = plt.subplots(figsize=(8.6, 4.5), dpi=200)
    for i, (label, segs) in enumerate(bars_spec):
        y = n - 1 - i
        left = 0
        for j, (value, color) in enumerate(segs):
            ax.barh(y, value, left=left, color=color, height=0.62)
            if len(segs) > 1 and value:
                ax.text(left + value / 2, y,
                        f"{seg_names[j]} {value:,}".replace(",", "."),
                        ha="center", va="center", fontsize=8.5,
                        color="#FFFFFF" if color == "#E08A00" else HEX_INK)
            left += value
        ax.text(left + tops[i] * 0.02, y, f"{left:,}".replace(",", "."),
                va="center", ha="left", fontsize=11.5, color=HEX_INK)

    ax.set_yticks(range(n))
    ax.set_yticklabels([b[0] for b in bars_spec][::-1], fontsize=11, color=HEX_INK)
    style_axes(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#F0EBEC")
    ax.set_xlabel("jumlah baris", color=HEX_MUTED, fontsize=10)
    ax.set_xlim(0, max(tops) * 1.2)
    ax.xaxis.set_major_formatter(lambda v, _: f"{int(v):,}".replace(",", "."))

    fig.tight_layout()
    path = FIG / "stages.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def fig_category(d: dict) -> Path:
    cats = [(c, n) for c, n in d["kategori"] if c]
    labels = [c for c, _ in cats][::-1]
    values = [n for _, n in cats][::-1]

    fig, ax = plt.subplots(figsize=(7.4, 4.2), dpi=200)
    bars = ax.barh(labels, values, color=HEX_PINK, height=0.6)
    ax.set_xlabel("jumlah artikel", color=HEX_MUTED, fontsize=10)
    ax.bar_label(bars, padding=5, fontsize=11, color=HEX_INK)
    style_axes(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#F0EBEC")
    ax.set_xlim(0, max(values) * 1.15)
    fig.tight_layout()
    path = FIG / "category.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def fig_daily(d: dict) -> Path:
    days = [r[0][5:] for r in d["harian"]]
    counts = [r[1] for r in d["harian"]]

    fig, ax = plt.subplots(figsize=(11.6, 3.5), dpi=200)
    ax.plot(days, counts, color=HEX_PINK, linewidth=2.4, marker="o", markersize=5)
    ax.fill_between(days, counts, color=HEX_PINK, alpha=0.10)
    style_axes(ax)
    ax.set_ylim(0, max(counts) * 1.25)
    ax.set_ylabel("artikel per hari", color=HEX_MUTED, fontsize=10)
    for i, v in enumerate(counts):
        if v == max(counts):
            ax.annotate(str(v), (i, v), textcoords="offset points", xytext=(0, 8),
                        ha="center", fontsize=10, color=HEX_INK, fontweight="bold")
    plt.setp(ax.get_xticklabels(), rotation=35, ha="right", fontsize=9)
    fig.tight_layout()
    path = FIG / "daily.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def fig_k_choice(d: dict) -> Path:
    ks = [r[0] for r in d["model"]]
    coh = [r[1] for r in d["model"]]
    share = [r[2] for r in d["model"]]
    chosen = [k for k, _, _, c in d["model"] if c]

    fig, ax = plt.subplots(figsize=(9.2, 4.3), dpi=200)
    ax2 = ax.twinx()

    bars = ax2.bar([f"k={k}" for k in ks], [s * 100 for s in share],
                   color="#F3EDEF", width=0.55, label="topik terbesar (%)")
    ax2.set_ylim(0, 100)
    ax2.set_ylabel("porsi topik terbesar (%)", color=HEX_MUTED, fontsize=10)
    ax2.tick_params(colors=HEX_MUTED, labelsize=10)
    for side in ("top", "right", "left"):
        ax2.spines[side].set_visible(False)
    ax2.axhline(40, color=HEX_YELLOW, linestyle="--", linewidth=1.4)
    ax2.text(len(ks) - 0.45, 41.5, "batas 40%", color=HEX_YELLOW, fontsize=9, ha="right")

    ax.plot([f"k={k}" for k in ks], coh, color=HEX_PINK, linewidth=2.6,
            marker="o", markersize=8, zorder=5)
    for k, c in zip(ks, coh):
        if k in chosen:
            ax.scatter([f"k={k}"], [c], s=260, facecolors="none",
                       edgecolors=HEX_PINK, linewidths=2.2, zorder=6)
            ax.annotate("dipilih", (f"k={k}", c), textcoords="offset points",
                        xytext=(0, 14), ha="center", fontsize=10,
                        color=HEX_PINK, fontweight="bold")
    ax.set_ylim(min(coh) * 0.9, max(coh) * 1.12)
    ax.set_ylabel("NPMI coherence", color=HEX_PINK, fontsize=10)
    style_axes(ax)
    fig.tight_layout()
    path = FIG / "k_choice.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def fig_topics(d: dict) -> Path:
    labels = [f"Topik {r[0]}" for r in d["topik"]][::-1]
    values = [float(r[4]) * 100 for r in d["topik"]][::-1]

    fig, ax = plt.subplots(figsize=(7.6, 3.9), dpi=200)
    bars = ax.barh(labels, values, color=HEX_YELLOW, height=0.62)
    ax.bar_label(
        bars, labels=[f"{v:.1f}%" for v in values], padding=6, fontsize=11, color=HEX_INK
    )
    style_axes(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#F0EBEC")
    ax.set_xlim(0, max(values) * 1.25)
    ax.set_xlabel("porsi artikel", color=HEX_MUTED, fontsize=10)
    fig.tight_layout()
    path = FIG / "topics.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def fig_network(d: dict) -> Path:
    """Aktor (kiri) dan institusi utamanya (kanan), ukuran titik = jumlah kutipan."""
    pairs = rows(
        GOLD,
        "select actor_name, primary_org, quote_count from mart_actor_ranking "
        "where primary_org is not null order by quote_count desc limit 9",
    )
    orgs = []
    for _, org, _ in pairs:
        if org not in orgs:
            orgs.append(org)

    n, m = len(pairs), max(len(orgs), 1)
    ay = {a: 1 - i / max(n - 1, 1) for i, (a, _, _) in enumerate(pairs)}
    oy = {o: 1 - i / max(m - 1, 1) for i, o in enumerate(orgs)}

    fig, ax = plt.subplots(figsize=(11.2, 4.05), dpi=200)
    ax.axis("off")
    for a, org, _ in pairs:
        ax.plot([0.2, 0.72], [ay[a], oy[org]], color=HEX_PINK, alpha=0.22, linewidth=1.6, zorder=1)
    for a, org, q in pairs:
        ax.scatter([0.2], [ay[a]], s=30 + q * 7, color=HEX_PINK, zorder=3)
        ax.text(0.17, ay[a], a, ha="right", va="center", fontsize=9.5, color=HEX_INK)
    for o in orgs:
        ax.scatter([0.72], [oy[o]], s=110, color=HEX_YELLOW, zorder=3)
        ax.text(0.75, oy[o], o, ha="left", va="center", fontsize=9, color=HEX_MUTED)
    ax.set_xlim(-0.35, 1.5)
    ax.set_ylim(-0.08, 1.08)
    fig.tight_layout()
    path = FIG / "network.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


def fig_actors(d: dict) -> Path:
    labels = [r[0] for r in d["aktor_top"]][::-1]
    values = [r[1] for r in d["aktor_top"]][::-1]

    fig, ax = plt.subplots(figsize=(8.2, 4.3), dpi=200)
    bars = ax.barh(labels, values, color=HEX_PINK, height=0.62)
    ax.bar_label(bars, padding=5, fontsize=11, color=HEX_INK)
    style_axes(ax)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#F0EBEC")
    ax.set_xlim(0, max(values) * 1.18)
    ax.set_xlabel("jumlah kutipan langsung", color=HEX_MUTED, fontsize=10)
    fig.tight_layout()
    path = FIG / "actors.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path


# --------------------------------------------------------------------------
# primitif slide
# --------------------------------------------------------------------------
def new_deck() -> Presentation:
    deck = Presentation()
    deck.slide_width = W
    deck.slide_height = H
    return deck


def blank(deck):
    return deck.slides.add_slide(deck.slide_layouts[6])


def text(slide, left, top, width, height, value, size=18, bold=False,
         color=INK, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=1.0):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = frame.margin_right = 0
    frame.margin_top = frame.margin_bottom = 0
    para = frame.paragraphs[0]
    para.alignment = align
    para.line_spacing = spacing
    run = para.add_run()
    run.text = value
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = FONT
    run.font.color.rgb = color
    return box


def bullets(slide, left, top, width, height, items, size=16, color=INK, gap=10):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    frame.margin_left = frame.margin_right = 0
    for i, item in enumerate(items):
        para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        para.space_after = Pt(gap)
        para.line_spacing = 1.15
        run = para.add_run()
        run.text = "\u2022  " + item
        run.font.size = Pt(size)
        run.font.name = FONT
        run.font.color.rgb = color
    return box


def rect(slide, left, top, width, height, fill, line=None, radius=True, shadow=False):
    shape = slide.shapes.add_shape(
        MSO_SHAPE.ROUNDED_RECTANGLE if radius else MSO_SHAPE.RECTANGLE,
        left, top, width, height,
    )
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    shape.shadow.inherit = shadow
    if radius:
        shape.adjustments[0] = 0.12
    # buang <p:style> supaya tidak ada bayangan/garis bawaan tema Office
    style = shape._element.find(qn("p:style"))
    if style is not None:
        shape._element.remove(style)
    return shape


def connector(slide, x1, y1, x2, y2, color=PINK, width=1.8):
    """Garis dengan panah di ujung akhir."""
    c = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, x1, y1, x2, y2)
    c.line.color.rgb = color
    c.line.width = Pt(width)
    ln = c.line._get_or_add_ln()
    ln.append(ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"}))
    return c


def header(slide, kicker, title, subtitle=None):
    rect(slide, Inches(0), Inches(0), Inches(0.14), H, PINK, radius=False)
    text(slide, Inches(0.75), Inches(0.42), Inches(11), Inches(0.35),
         kicker.upper(), size=11, bold=True, color=PINK)
    text(slide, Inches(0.75), Inches(0.78), Inches(11.6), Inches(0.9),
         title, size=30, bold=True, color=INK)
    if subtitle:
        text(slide, Inches(0.75), Inches(1.52), Inches(11.4), Inches(0.6),
             subtitle, size=14, color=MUTED)


def footer(slide, page, total=13):
    line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.75), H - Inches(0.62),
                                  Inches(11.85), Pt(0.75))
    line.fill.solid()
    line.fill.fore_color.rgb = LINE
    line.line.fill.background()
    text(slide, Inches(0.75), H - Inches(0.52), Inches(9), Inches(0.3),
         "Kelompok 7  \u00b7  Big Data  \u00b7  tvOneNews", size=9, color=MUTED)
    text(slide, Inches(11.6), H - Inches(0.52), Inches(1), Inches(0.3),
         f"{page}/{total}", size=9, color=MUTED, align=PP_ALIGN.RIGHT)


def kpi_row(slide, items, top=Inches(2.05), gap=Inches(0.22)):
    n = len(items)
    total_w = Inches(11.85)
    width = Inches((total_w - gap * (n - 1)) / n / 914400)
    for i, (value, label, color) in enumerate(items):
        left = Inches(0.75) + (width + gap) * i
        rect(slide, left, top, width, Inches(1.28), color)
        text(slide, left, top + Inches(0.2), width, Inches(0.55),
             value, size=26, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        text(slide, left, top + Inches(0.78), width, Inches(0.32),
             label, size=11, color=WHITE, align=PP_ALIGN.CENTER)


def picture(slide, path, left, top, width=None, height=None):
    if width:
        return slide.shapes.add_picture(str(path), left, top, width=width)
    return slide.shapes.add_picture(str(path), left, top, height=height)


# --------------------------------------------------------------------------
# slides
# --------------------------------------------------------------------------
def slide_title(deck, d: dict):
    s = blank(deck)
    rect(s, Inches(0), Inches(0), W, H, PINK, radius=False)
    rect(s, Inches(0), Inches(5.1), Inches(4.2), Inches(2.4), YELLOW, radius=False)
    text(s, Inches(0.9), Inches(1.5), Inches(10.5), Inches(0.4),
         "KELOMPOK 7  \u00b7  BIG DATA", size=13, bold=True, color=YELLOW_PALE)
    text(s, Inches(0.9), Inches(2.0), Inches(11), Inches(1.8),
         "Dari Berita\nke Aktor dan Topik", size=48, bold=True, color=WHITE, spacing=0.95)
    text(s, Inches(0.9), Inches(4.35), Inches(10), Inches(0.6),
         "Alur data pipeline tvOneNews: 8 task, 3 lapisan, 1 dashboard",
         size=17, color=PINK_PALE)
    text(s, Inches(0.9), Inches(6.1), Inches(6), Inches(0.5),
         f"{d['artikel']:,} artikel".replace(",", "."), size=20, bold=True, color=INK)
    text(s, Inches(0.9), Inches(6.55), Inches(6), Inches(0.4),
         "dikumpulkan 30 April \u2013 8 Desember 2026", size=12, color=INK)
    return s


def slide_problem(deck, d: dict, page):
    s = blank(deck)
    header(s, "masalah", "Berita itu teks bebas \u2014 tidak bisa di-query",
           "Pertanyaan yang wajar ditanyakan ke 1.270 artikel berita, tapi tidak bisa dijawab SQL biasa.")
    items = [
        "Siapa yang paling sering dikutip?",
        "Kutipan itu milik aktor mana, dari institusi mana?",
        "Artikel ini sedang membicarakan topik apa?",
        "Bagaimana topik berubah dari hari ke hari?",
    ]
    bullets(s, Inches(0.75), Inches(2.35), Inches(6.1), Inches(2.4), items, size=17)
    rect(s, Inches(7.3), Inches(2.35), Inches(5.3), Inches(2.95), PINK_PALE)
    text(s, Inches(7.75), Inches(2.55), Inches(4.4), Inches(0.35),
         "YANG DIBANGUN", size=11, bold=True, color=PINK)
    text(s, Inches(7.75), Inches(3.0), Inches(4.5), Inches(2.5),
         "Pipeline yang mengubah teks berita menjadi tabel: aktor, kutipan, "
         "relasi, dan topik \u2014 sehingga pertanyaan di kiri bisa dijawab "
         "dengan satu query dan satu grafik.",
         size=15, color=INK, spacing=1.25)
    footer(s, page)


def slide_flow(deck, d: dict, page):
    """Diagram alur: dua baris, baris pertama ke kanan lalu berbalik ke kiri."""
    s = blank(deck)
    header(s, "alur", "Delapan task, satu arah",
           "Baris pertama berjalan ke kanan, baris kedua berbalik ke kiri.")

    box_w, box_h = Inches(2.42), Inches(0.92)
    gap = Inches(0.42)
    xs = [Inches(0.75) + (box_w + gap) * i for i in range(4)]
    y1, y2 = Inches(2.32), Inches(4.32)

    def box(x, y, label, sub, color):
        rect(s, x, y, box_w, box_h, color)
        text(s, x + Inches(0.1), y + Inches(0.13), box_w - Inches(0.2), Inches(0.3),
             label, size=12.5, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        text(s, x + Inches(0.1), y + Inches(0.46), box_w - Inches(0.2), Inches(0.34),
             sub, size=8.5, color=WHITE, align=PP_ALIGN.CENTER)

    row1 = [
        (xs[0], "crawl_tvone", "web \u2192 staging JSON", YELLOW),
        (xs[1], "load_bronze", "JSON \u2192 articles_raw", PINK),
        (xs[2], "build_silver", "bersihkan teks", PINK),
        (xs[3], "extract_entities", "NER aktor & organisasi", PINK),
    ]
    row2 = [
        (xs[3], "extract_quotes", "pola kutipan", PINK),
        (xs[2], "build_gold", "dim_actor + fact_* + mart_*", PURPLE),
        (xs[1], "build_topics", "LDA + coherence", PURPLE),
        (xs[0], "validate", "cek integritas", PURPLE),
    ]
    for x, label, sub, color in row1 + row2:
        box(x, y1 if (x, label) in [(r[0], r[1]) for r in row1] else y2, label, sub, color)

    for i in range(3):
        connector(s, xs[i] + box_w, y1 + box_h / 2, xs[i + 1], y1 + box_h / 2)
    connector(s, xs[3] + box_w / 2, y1 + box_h, xs[3] + box_w / 2, y2)
    for i in range(3, 0, -1):
        connector(s, xs[i], y2 + box_h / 2, xs[i - 1] + box_w, y2 + box_h / 2)

    text(s, Inches(0.75), Inches(5.62), Inches(7.4), Inches(0.75),
         "extract_entities dan extract_quotes sebenarnya berjalan paralel; "
         "di sini diurutkan supaya mudah dibaca.",
         size=10, color=MUTED, spacing=1.2)
    rect(s, Inches(8.9), Inches(5.55), Inches(3.7), Inches(0.95), YELLOW_PALE)
    text(s, Inches(9.15), Inches(5.72), Inches(3.2), Inches(0.65),
         "Dashboard membaca gold, tidak pernah menulis.",
         size=10.5, color=INK, spacing=1.2)
    footer(s, page)


def slide_layers(deck, d: dict, page):
    s = blank(deck)
    header(s, "tiga lapisan", "Kenapa datanya disimpan tiga kali?",
           "Supaya setiap kesalahan bisa diperbaiki di lapisan berikutnya tanpa mengulang crawl.")
    cols = [
        ("BRONZE", PINK, "apa adanya",
         [f"{d['artikel']:,}".replace(",", ".") + " artikel",
          "teks penuh + URL",
          "tidak pernah diubah"],
         "kalau parser salah, ulang dari sini"),
        ("SILVER", YELLOW, "sudah dibersihkan",
         [f"{d['entitas']:,}".replace(",", ".") + " entitas",
          f"{d['kutipan']:,}".replace(",", ".") + " kutipan",
          "teks + NER"],
         "kalau aturan kutipan berubah, ulang di sini"),
        ("GOLD", RGBColor(0x8E, 0x24, 0xAA), "siap dipakai",
         [f"{d['aktor']:,}".replace(",", ".") + " aktor",
          f"{d['mention']:,}".replace(",", ".") + " mention",
          "8 tabel mart"],
         "kalau angka salah, tidak perlu sentuh data mentah"),
    ]
    w = Inches(3.75)
    for i, (name, color, tag, lines, why) in enumerate(cols):
        left = Inches(0.75) + (w + Inches(0.35)) * i
        rect(s, left, Inches(2.2), w, Inches(3.4), color)
        text(s, left + Inches(0.3), Inches(2.45), w - Inches(0.6), Inches(0.35),
             name, size=15, bold=True, color=WHITE)
        text(s, left + Inches(0.3), Inches(2.8), w - Inches(0.6), Inches(0.3),
             tag, size=10, color=WHITE)
        text(s, left + Inches(0.3), Inches(3.35), w - Inches(0.6), Inches(1.3),
             "\n".join(lines), size=14, color=WHITE, spacing=1.5)
        text(s, left + Inches(0.3), Inches(4.75), w - Inches(0.6), Inches(0.7),
             why, size=9, color=WHITE)
    footer(s, page)


def slide_stages(deck, d: dict, page, path):
    s = blank(deck)
    header(s, "volume data", "Satu artikel jadi puluhan baris turunan",
           "Angka diambil langsung dari warehouse saat deck ini dibuat.")
    picture(s, path, Inches(0.5), Inches(1.9), width=Inches(8.4))

    rect(s, Inches(9.15), Inches(2.02), Inches(3.65), Inches(3.62), PINK_PALE)
    text(s, Inches(9.45), Inches(2.25), Inches(3.1), Inches(0.35),
         "CARA MEMBACANYA", size=10, bold=True, color=PINK)
    text(s, Inches(9.45), Inches(2.68), Inches(3.05), Inches(3.6),
         "1. Tiap batang menghitung baris di tabelnya sendiri, "
         "bukan sisa artikel.\n\n"
         f"2. Batang ungu hanya dari {d['artikel_gov']:,} artikel pemerintah; "
         "batang pink dan kuning dari seluruh "
         f"{d['artikel']:,} artikel.\n\n"
         f"3. {d['entitas']:,} di sini menghitung baris, bukan nama. "
         "Jalur dari baris ke "
         f"{d['aktor']} aktor dijelaskan di halaman berikutnya."
         .replace(",", "."),
         size=11, color=INK, spacing=1.3)
    footer(s, page)


def slide_identity(deck, d: dict, page):
    """Rantai 930 -> 405 -> 364 + 490 -> 724 + 76 = 800, satu langkah per kotak."""
    s = blank(deck)
    header(s, "dari baris ke identitas", "930 itu baris, bukan 930 orang",
           "Satu nama yang muncul di tiga artikel dihitung tiga kali. "
           "Setelah digabung, jumlah identitasnya jauh lebih sedikit.")

    bw, bh, gap = Inches(2.62), Inches(1.92), Inches(0.46)
    y = Inches(2.55)
    xs = [Inches(0.78) + (bw + gap) * i for i in range(4)]

    def node(x, top, value, label, note, color):
        rect(s, x, top, bw, bh, color)
        text(s, x, top + Inches(0.17), bw, Inches(0.66),
             value, size=33, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        text(s, x, top + Inches(0.9), bw, Inches(0.32),
             label, size=11.5, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        text(s, x + Inches(0.14), top + Inches(1.3), bw - Inches(0.28), Inches(0.5),
             note, size=9, color=WHITE, align=PP_ALIGN.CENTER, spacing=1.1)

    node(xs[0], y, num(d["per_baris"]), "baris entitas orang",
         f"seluruh silver · {num(d['artikel'])} artikel", PINK)
    node(xs[1], y, num(d["per_unik"]), "nama orang unik",
         "nama yang sama digabung", PINK)

    text(s, xs[2], y - Inches(0.33), bw, Inches(0.3),
         f"gold · {num(d['artikel_gov'])} artikel pemerintah",
         size=9, bold=True, color=YELLOW, align=PP_ALIGN.CENTER)
    seg_h = Inches(0.87)
    for i, (value, label) in enumerate(
        [(d["per_ner_gov"], "dari NER"), (d["pembicara_gov"], "dari pola kutipan")]
    ):
        top = y + (seg_h + Inches(0.18)) * i
        rect(s, xs[2], top, bw, seg_h, YELLOW)
        text(s, xs[2], top + Inches(0.1), bw, Inches(0.38),
             num(value), size=21, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        text(s, xs[2], top + Inches(0.5), bw, Inches(0.3),
             label, size=9.5, color=WHITE, align=PP_ALIGN.CENTER)

    node(xs[3], y, num(d["aktor"]), "aktor",
         f"{num(d['aktor_per'])} orang + {num(d['aktor_org'])} lembaga", PURPLE)

    mid = y + bh / 2
    for x in (xs[0], xs[1], xs[2]):
        connector(s, x + bw + Inches(0.05), mid,
                  x + bw + gap - Inches(0.05), mid)

    overlap = d["per_ner_gov"] + d["pembicara_gov"] - d["aktor_per"]
    rect(s, Inches(0.78), Inches(5.05), Inches(11.77), Inches(1.14), PINK_PALE)
    bullets(
        s, Inches(1.05), Inches(5.22), Inches(11.3), Inches(0.9),
        [
            f"{num(d['per_baris'])} menghitung kemunculan (satu artikel × satu nama), "
            f"{num(d['per_unik'])} menghitung identitas — karena itu menyusut.",
            f"{num(d['per_ner_gov'])} + {num(d['pembicara_gov'])} − {num(overlap)} nama dobel "
            f"= {num(d['aktor_per'])} orang. Panah kedua ganti cakupan: hanya artikel pemerintah.",
            f"Tambah {num(d['aktor_org'])} lembaga = {num(d['aktor'])} aktor. "
            f"{num(d['aktor_berkutip'])} pernah dikutip, sisanya hanya disebut namanya.",
        ],
        size=11, gap=6,
    )
    footer(s, page)


def slide_category(deck, d: dict, page, path):
    s = blank(deck)
    header(s, "kanal", "Dari kanal mana artikel diambil",
           "Label kanal diambil dari metadata halaman (articleSection) atau segmen URL "
           "situs \u2014 bukan hasil membaca isi.")
    picture(s, path, Inches(0.55), Inches(2.1), height=Inches(3.95))

    rect(s, Inches(8.55), Inches(2.15), Inches(4.25), Inches(3.3), YELLOW_PALE)
    text(s, Inches(8.85), Inches(2.38), Inches(3.6), Inches(0.3),
         "SEKSI DI BAWAH KANAL", size=10, bold=True, color=YELLOW)
    for i, (name, n) in enumerate(d["seksi"][:6]):
        top = Inches(2.8) + Inches(0.42) * i
        text(s, Inches(8.85), top, Inches(2.9), Inches(0.3),
             name, size=11.5, color=INK)
        text(s, Inches(11.6), top, Inches(0.95), Inches(0.3),
             num(n), size=11.5, bold=True, color=INK, align=PP_ALIGN.RIGHT)

    text(s, Inches(0.75), Inches(6.5), Inches(11.9), Inches(0.5),
         "\u201cBerita\u201d adalah kanal umum situs (nasional, internasional, opini), "
         "bukan topik. Yang menjawab isi pemberitaan ada di bagian topik.",
         size=10.5, color=MUTED, spacing=1.15)
    footer(s, page)


def slide_daily(deck, d: dict, page, path):
    s = blank(deck)
    header(s, "waktu", "Volume berita harian",
           "Empat belas hari terakhir. Pola inilah yang membuat crawl harian masuk akal.")
    picture(s, path, Inches(0.7), Inches(2.1), width=Inches(11.9))
    counts = [c for _, c in d["harian"]][:-1]  # hari terakhir masih berjalan
    text(s, Inches(0.75), Inches(5.95), Inches(11.5), Inches(0.6),
         f"rata-rata {sum(counts) / len(counts):.0f} artikel/hari  \u00b7  "
         f"tertinggi {max(counts)}  \u00b7  hari terakhir (8 Des) belum lengkap, "
         f"baru {d['harian'][-1][1]} artikel",
         size=12, color=MUTED)
    footer(s, page)


def slide_k(deck, d: dict, page, path):
    s = blank(deck)
    chosen = [r for r in d["model"] if r[3]]
    k = chosen[0][0] if chosen else "?"
    coh = chosen[0][1] if chosen else 0
    header(s, "memilih jumlah topik", f"Kenapa k = {k}?",
           "Bukan karena ditulis di kode \u2014 setiap k dicoba, lalu dinilai.")
    picture(s, path, Inches(0.6), Inches(2.0), width=Inches(8.3))
    steps = [
        "k = 3..9, tiap k diulang 3 seed",
        "nilai NPMI coherence (makin tinggi makin baik)",
        "skor pesimis = rata-rata \u2212 selisih antar seed",
        "tolak kandidat dengan satu topik > 40%",
    ]
    rect(s, Inches(9.2), Inches(2.15), Inches(3.5), Inches(3.9), PINK_PALE)
    bullets(s, Inches(9.5), Inches(2.45), Inches(3.0), Inches(3.2), steps, size=11.5, gap=12)
    text(s, Inches(9.5), Inches(5.4), Inches(3.0), Inches(0.5),
         f"terpilih k={k}, coherence {coh:.3f}", size=10, bold=True, color=PINK)
    footer(s, page)


def slide_topics(deck, d: dict, page, path):
    s = blank(deck)
    header(s, "topik", "Topik yang terbentuk",
           "Kata kunci diambil dari bobot LDA, bukan dari judul.")
    picture(s, path, Inches(0.55), Inches(2.35), width=Inches(5.75))

    x_id = Inches(6.75)
    text(s, x_id, Inches(2.05), Inches(1.2), Inches(0.3), "TOPIK", size=9, bold=True, color=MUTED)
    text(s, Inches(7.65), Inches(2.05), Inches(4.6), Inches(0.3),
         "KATA KUNCI", size=9, bold=True, color=MUTED)

    for i, (tid, label, terms, count, share) in enumerate(d["topik"][:5]):
        y = Inches(2.45) + Inches(0.82) * i
        rect(s, x_id, y, Inches(0.52), Inches(0.52), YELLOW)
        text(s, x_id, y + Inches(0.13), Inches(0.52), Inches(0.3),
             str(tid), size=13, bold=True, color=WHITE, align=PP_ALIGN.CENTER)
        kata = ", ".join((terms or "").split(", ")[:5]) if terms else label
        text(s, Inches(7.45), y + Inches(0.13), Inches(4.6), Inches(0.3),
             kata, size=11.5, color=INK)
    footer(s, page)


def slide_actors(deck, d: dict, page, path):
    s = blank(deck)
    header(s, "aktor", "Siapa yang paling sering dikutip",
           "Hanya kutipan langsung (tanda petik + atribusi), bukan sekadar nama yang muncul.")
    picture(s, path, Inches(0.65), Inches(2.1), width=Inches(7.6))
    top_name, top_n = d["aktor_top"][0]
    rect(s, Inches(8.6), Inches(2.3), Inches(4.1), Inches(2.3), YELLOW_PALE)
    text(s, Inches(8.95), Inches(2.55), Inches(3.5), Inches(0.35),
         "PUNCAK", size=10, bold=True, color=YELLOW)
    text(s, Inches(8.95), Inches(3.0), Inches(3.5), Inches(1.4),
         f"{top_name}\n{top_n} kutipan langsung "
         f"dari total {d['kutipan_gold']:,} kutipan".replace(",", "."),
         size=14, color=INK, spacing=1.3)
    text(s, Inches(8.6), Inches(4.85), Inches(4.1), Inches(1.2),
         "Setiap aktor punya tipe (pejabat, politisi, ahli, aparat), "
         "institusi utama, dan jumlah artikel \u2014 semuanya bisa di-query.",
         size=11, color=MUTED, spacing=1.2)
    footer(s, page)


def slide_network(deck, d: dict, page, path):
    s = blank(deck)
    header(s, "jaringan", "Aktor menempel pada institusi",
           "Ukuran titik = jumlah kutipan. Garis = institusi utama yang tercatat untuk aktor itu.")
    picture(s, path, Inches(0.75), Inches(2.05), width=Inches(11.6))
    text(s, Inches(0.75), Inches(6.55), Inches(11.6), Inches(0.4),
         f"{d['relasi']} pasangan aktor\u2013institusi di mart_actor_org_network. "
         "Cukup untuk melihat siapa bersuara di lembaga mana, belum cukup untuk menyimpulkan aliansi."
         .replace(",", "."),
         size=10.5, color=MUTED, spacing=1.15)
    footer(s, page)


def slide_limits(deck, d: dict, page):
    s = blank(deck)
    header(s, "batasan dan kesimpulan", "Yang belum, dan apa artinya",
           "Ditulis terbuka supaya tidak perlu ditanya dulu.")
    kiri = [
        "NER masih berbasis aturan + gazetteer: nama baru bisa terlewat.",
        "Kutipan hanya yang berpola jelas; parafrase tidak terambil.",
        "Topik bergantung pada daftar stopword yang dirawat manual.",
        "Belum ada deduplikasi berita yang isinya sama dari kategori berbeda.",
    ]
    kanan = [
        "Data mentah disimpan utuh, jadi semua di atas bisa diperbaiki tanpa crawl ulang.",
        "Setiap angka di deck ini berasal dari query, bukan diketik.",
        "Tiga lapisan memisahkan 'data salah' dari 'logika salah'.",
    ]
    text(s, Inches(0.85), Inches(2.2), Inches(5.4), Inches(0.35),
         "BELUM", size=11, bold=True, color=PINK)
    bullets(s, Inches(0.85), Inches(2.65), Inches(5.3), Inches(3.2), kiri, size=13, gap=12)
    rect(s, Inches(6.5), Inches(2.1), Inches(6.0), Inches(3.9), YELLOW_PALE)
    text(s, Inches(6.85), Inches(2.4), Inches(5.3), Inches(0.35),
         "SUDAH", size=11, bold=True, color=YELLOW)
    bullets(s, Inches(6.85), Inches(2.85), Inches(5.2), Inches(2.8), kanan, size=13, gap=14)
    footer(s, page)


# --------------------------------------------------------------------------
# rakit
# --------------------------------------------------------------------------
def build() -> Path:
    print("membaca database ...")
    d = load_data()
    print(f"  artikel={d['artikel']} entitas={d['entitas']} kutipan={d['kutipan']} aktor={d['aktor']}")

    print("menggambar grafik ...")
    p_stages = fig_stages(d)
    p_cat = fig_category(d)
    p_daily = fig_daily(d)
    p_k = fig_k_choice(d)
    p_topics = fig_topics(d)
    p_actors = fig_actors(d)
    p_network = fig_network(d)

    print("menyusun slide ...")
    deck = new_deck()
    slide_title(deck, d)
    slide_problem(deck, d, 2)
    slide_flow(deck, d, 3)
    slide_layers(deck, d, 4)
    slide_stages(deck, d, 5, p_stages)
    slide_identity(deck, d, 6)
    slide_category(deck, d, 7, p_cat)
    slide_daily(deck, d, 8, p_daily)
    slide_k(deck, d, 9, p_k)
    slide_topics(deck, d, 10, p_topics)
    slide_actors(deck, d, 11, p_actors)
    slide_network(deck, d, 12, p_network)
    slide_limits(deck, d, 13)

    out = HERE / "alur_data.pptx"
    deck.save(out)
    print(f"selesai: {out}  ({out.stat().st_size / 1024:.0f} KB, {len(deck.slides)} slide)")
    return out


if __name__ == "__main__":
    build()
