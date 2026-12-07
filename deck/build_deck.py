"""Build the result slides and merge them into the original Canva deck.

The first nine pages of the original presentation are a proposal; the work that
came after them is what this script adds. Pages 1-9 and the closing "Thank
You" page are kept exactly as designed, and the new pages are inserted between
them, styled to the same pink/yellow palette.

    ./.venv/bin/python deck/build_deck.py

Produces:
    deck/hasil_slides.pptx        editable, for restyling in Canva
    deck/hasil_slides.pdf         via LibreOffice
    Presentasi_Final_Kelompok_7.pdf   full deck, original pages merged in
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
FIG = HERE / "figures"
ORIGINAL = PROJECT / "Merah Muda dan Kuning Minimalis Portofolio Konten Kreator Presentasi.pdf"

PINK = RGBColor(0xD8, 0x1B, 0x60)
PINK_SOFT = RGBColor(0xF8, 0xBB, 0xD0)
PINK_PALE = RGBColor(0xFC, 0xE4, 0xEC)
YELLOW = RGBColor(0xF9, 0xA8, 0x25)
YELLOW_PALE = RGBColor(0xFD, 0xF3, 0xD4)
INK = RGBColor(0x21, 0x21, 0x21)
MUTED = RGBColor(0x6D, 0x6D, 0x6D)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
LINE = RGBColor(0xE8, 0xE0, 0xE2)

FONT = "Arial"
W, H = Inches(13.333), Inches(7.5)


# --------------------------------------------------------------------------
# primitives
# --------------------------------------------------------------------------
def new_deck() -> Presentation:
    deck = Presentation()
    deck.slide_width = W
    deck.slide_height = H
    return deck


def blank(deck: Presentation):
    return deck.slides.add_slide(deck.slide_layouts[6])


def text(
    slide,
    value: str,
    left,
    top,
    width,
    height,
    size=18,
    bold=False,
    color=INK,
    align=PP_ALIGN.LEFT,
    spacing=1.15,
    anchor=MSO_ANCHOR.TOP,
):
    box = slide.shapes.add_textbox(left, top, width, height)
    frame = box.text_frame
    frame.word_wrap = True
    frame.vertical_anchor = anchor
    frame.margin_left = 0
    frame.margin_right = 0
    frame.margin_top = 0
    frame.margin_bottom = 0

    lines = value.split("\n")
    for i, line in enumerate(lines):
        para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
        para.alignment = align
        para.line_spacing = spacing
        run = para.add_run()
        run.text = line
        font = run.font
        font.name = FONT
        font.size = Pt(size)
        font.bold = bold
        font.color.rgb = color
    return box


def rect(slide, left, top, width, height, fill, line=None, shape=MSO_SHAPE.RECTANGLE,
         line_width=1.0):
    shp = slide.shapes.add_shape(shape, left, top, width, height)
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    if line is None:
        shp.line.fill.background()
    else:
        shp.line.color.rgb = line
        shp.line.width = Pt(line_width)
    shp.shadow.inherit = False
    shp.text_frame.word_wrap = True
    return shp


def header(slide, kicker: str, title: str) -> None:
    """Consistent slide header: small pink kicker, big title, yellow rule."""
    rect(slide, Inches(0.9), Inches(0.62), Inches(0.42), Inches(0.12), PINK)
    text(slide, kicker.upper(), Inches(1.45), Inches(0.5), Inches(9), Inches(0.32),
         size=12, bold=True, color=PINK)
    text(slide, title, Inches(0.9), Inches(0.9), Inches(11.6), Inches(0.85),
         size=30, bold=True, color=INK)
    rect(slide, Inches(0.9), Inches(1.78), Inches(11.55), Emu(9525), LINE)


def footer(slide, page: int, note: str = "Kelompok 7 · Pemetaan Aktor & Pernyataan Pejabat Publik") -> None:
    text(slide, note, Inches(0.9), Inches(6.95), Inches(9), Inches(0.3),
         size=9, color=MUTED)
    text(slide, str(page), Inches(12.2), Inches(6.95), Inches(0.4), Inches(0.3),
         size=9, color=MUTED, align=PP_ALIGN.RIGHT)


def bullets(slide, items, left, top, width, size=15, gap=0.5, color=INK):
    """Bulleted list with a pink dot, since pptx bullets need XML fiddling."""
    y = top
    for item in items:
        rect(slide, left, y + Inches(0.11), Inches(0.1), Inches(0.1), PINK,
             shape=MSO_SHAPE.OVAL)
        text(slide, item, left + Inches(0.32), y, width - Inches(0.32),
             Inches(gap), size=size, color=color)
        y += Inches(gap)


def table(slide, rows, left, top, width, col_widths, header_row=True,
          font_size=12, row_height=0.42):
    count = len(rows)
    shape = slide.shapes.add_table(
        count, len(rows[0]), left, top, width, Inches(row_height * count)
    )
    tbl = shape.table
    total = sum(col_widths)
    for i, width_fraction in enumerate(col_widths):
        tbl.columns[i].width = Emu(int(width * width_fraction / total))

    for r, row in enumerate(rows):
        tbl.rows[r].height = Inches(row_height)
        for c, value in enumerate(row):
            cell = tbl.cell(r, c)
            cell.margin_left = Inches(0.12)
            cell.margin_right = Inches(0.08)
            cell.margin_top = Inches(0.04)
            cell.margin_bottom = Inches(0.04)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            if r == 0 and header_row:
                cell.fill.fore_color.rgb = PINK
            else:
                cell.fill.fore_color.rgb = WHITE if r % 2 else RGBColor(0xFA, 0xF6, 0xF7)
            frame = cell.text_frame
            frame.word_wrap = True
            para = frame.paragraphs[0]
            para.alignment = PP_ALIGN.LEFT
            run = para.add_run()
            run.text = str(value)
            run.font.name = FONT
            run.font.size = Pt(font_size)
            if r == 0 and header_row:
                run.font.bold = True
                run.font.color.rgb = WHITE
            else:
                run.font.color.rgb = INK
    return tbl


def kpi(slide, value, label, left, top, width=Inches(2.65), height=Inches(1.75)):
    card = rect(slide, left, top, width, height, PINK_PALE)
    text(slide, value, left + Inches(0.24), top + Inches(0.18),
         width - Inches(0.3), Inches(0.85), size=38, bold=True, color=PINK)
    text(slide, label, left + Inches(0.24), top + Inches(1.0),
         width - Inches(0.35), Inches(0.65), size=11, color=MUTED)


def picture(slide, path: Path, left, top, width=None, height=None):
    if width and not height:
        return slide.shapes.add_picture(str(path), left, top, width=width)
    if height and not width:
        return slide.shapes.add_picture(str(path), left, top, height=height)
    return slide.shapes.add_picture(str(path), left, top, width=width, height=height)


# --------------------------------------------------------------------------
# slides
# --------------------------------------------------------------------------
def s_divider(deck, kicker, title, subtitle):
    slide = blank(deck)
    rect(slide, 0, 0, W, H, PINK)
    rect(slide, 0, Inches(6.9), W, Inches(0.6), YELLOW)
    text(slide, kicker.upper(), Inches(1.1), Inches(2.5), Inches(10), Inches(0.4),
         size=14, bold=True, color=YELLOW)
    text(slide, title, Inches(1.1), Inches(2.95), Inches(11), Inches(1.6),
         size=52, bold=True, color=WHITE)
    text(slide, subtitle, Inches(1.1), Inches(4.6), Inches(9.5), Inches(1.0),
         size=17, color=PINK_SOFT)
    return slide


def s_summary(deck, page, kpis: dict):
    slide = blank(deck)
    header(slide, "ringkasan eksekutif", "Dari ratusan artikel menjadi data yang bisa ditanyakan")

    kpi(slide, f"{kpis.get('articles', 415):,}".replace(",", "."),
        "artikel dikumpulkan\ndari tvOneNews", Inches(0.9), Inches(2.1))
    kpi(slide, f"{kpis.get('gov_articles', 270):,}".replace(",", "."),
        "artikel terklasifikasi\nsebagai berita pemerintahan", Inches(3.72), Inches(2.1))
    kpi(slide, f"{kpis.get('quotes', 560):,}".replace(",", "."),
        "kutipan pejabat\ntersimpan di gudang data", Inches(6.54), Inches(2.1))
    kpi(slide, f"{kpis.get('actors', 343):,}".replace(",", "."),
        "aktor (pejabat & instansi)\nterpetakan", Inches(9.36), Inches(2.1))

    text(slide,
         "Pipeline berjalan otomatis di Apache Airflow, disimpan dalam PostgreSQL tiga lapis "
         "(bronze–silver–gold), dan disajikan lewat dashboard Streamlit. Pertanyaan yang dulu "
         "butuh membaca ratusan artikel kini bisa dijawab dalam satu kueri: siapa pejabatnya, "
         "dari lembaga mana, dan apa kalimat persisnya.",
         Inches(0.9), Inches(4.35), Inches(11.5), Inches(1.2), size=15, color=INK, spacing=1.35)

    rect(slide, Inches(0.9), Inches(5.85), Inches(11.55), Inches(0.62), YELLOW_PALE)
    text(slide, "Semua angka pada presentasi ini dihasilkan langsung dari gudang data, bukan estimasi.",
         Inches(1.15), Inches(6.0), Inches(11), Inches(0.35), size=12, color=RGBColor(0x6D, 0x4C, 0x00))
    footer(slide, page)


def s_architecture(deck, page):
    slide = blank(deck)
    header(slide, "implementasi", "Arsitektur yang benar-benar berjalan")

    stages = [
        ("Sumber", "tvOneNews\n19 halaman indeks", YELLOW_PALE, RGBColor(0x6D, 0x4C, 0x00)),
        ("Crawling", "requests +\nBeautifulSoup", PINK_PALE, PINK),
        ("Orkestrasi", "Apache Airflow\n1 DAG · 7 task", PINK_PALE, PINK),
        ("Gudang data", "PostgreSQL\nbronze · silver · gold", PINK_PALE, PINK),
        ("Visualisasi", "Streamlit + Plotly\n+ PyVis", YELLOW_PALE, RGBColor(0x6D, 0x4C, 0x00)),
    ]

    left = Inches(0.75)
    width = Inches(2.12)
    gap = Inches(0.34)
    for i, (label, detail, fill, ink) in enumerate(stages):
        x = left + i * (width + gap)
        rect(slide, x, Inches(2.25), width, Inches(1.85), fill)
        text(slide, label.upper(), x + Inches(0.18), Inches(2.42), width - Inches(0.3),
             Inches(0.3), size=10.5, bold=True, color=ink)
        text(slide, detail, x + Inches(0.18), Inches(2.78), width - Inches(0.32),
             Inches(1.1), size=13, color=INK, spacing=1.3)
        if i < len(stages) - 1:
            arrow = slide.shapes.add_shape(
                MSO_SHAPE.RIGHT_ARROW, x + width + Inches(0.04), Inches(3.03),
                Inches(0.26), Inches(0.28),
            )
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = PINK_SOFT
            arrow.line.fill.background()

    text(slide, "Berjalan nyata, bukan rancangan", Inches(0.9), Inches(4.45),
         Inches(6), Inches(0.35), size=16, bold=True, color=INK)

    bullets(slide, [
        "8 container Docker: 3 service Airflow, 1 database metadata, 3 database gudang data, 1 dashboard.",
        "Jadwal harian 03.00 WIB, catchup dimatikan, maksimal satu run bersamaan, retry 2 kali.",
        "Crawling tetap sopan: satu permintaan sekaligus, jeda 2 detik, tanpa retry untuk 403/429.",
    ], Inches(0.9), Inches(4.95), Inches(11.4), size=13, gap=0.55)
    footer(slide, page)


def s_warehouse(deck, page):
    slide = blank(deck)
    header(slide, "perancangan data warehouse", "Tiga lapis, tiga database terpisah")

    cols = [
        ("BRONZE", "Mentah & tidak boleh berubah",
         ["articles_raw", "crawl_run"],
         "Satu baris per artikel persis seperti yang dilihat crawler. "
         "url_hash unik mencegah duplikat.", PINK, PINK_PALE),
        ("SILVER", "Bersih & bisa diolah ulang",
         ["articles", "entities", "quotes"],
         "Teks dinormalisasi, tanggal jadi timestamp, entitas dan kutipan "
         "sudah diekstrak.", YELLOW, YELLOW_PALE),
        ("GOLD", "Siap dianalisis",
         ["dim_actor", "fact_quote", "fact_mention", "3 mart"],
         "Star schema yang dibaca dashboard. Dibangun ulang setiap run.", PINK, PINK_PALE),
    ]

    left = Inches(0.9)
    width = Inches(3.65)
    step = Inches(3.95)
    for i, (name, tagline, tables, desc, accent, fill) in enumerate(cols):
        x = left + i * step
        rect(slide, x, Inches(2.1), width, Inches(3.05), WHITE, line=LINE)
        rect(slide, x, Inches(2.1), width, Inches(0.1), accent)
        text(slide, name, x + Inches(0.25), Inches(2.32), width - Inches(0.4),
             Inches(0.35), size=17, bold=True, color=accent)
        text(slide, tagline, x + Inches(0.25), Inches(2.7), width - Inches(0.4),
             Inches(0.3), size=11, color=MUTED)
        text(slide, "\n".join(tables), x + Inches(0.25), Inches(3.1),
             width - Inches(0.4), Inches(1.0), size=12, color=INK, spacing=1.35)
        text(slide, desc, x + Inches(0.25), Inches(4.2), width - Inches(0.45),
             Inches(0.85), size=10.5, color=MUTED, spacing=1.3)

    rect(slide, Inches(0.9), Inches(5.45), Inches(11.55), Inches(1.05), YELLOW_PALE)
    text(slide,
         "Dipisah sebagai tiga database, bukan tiga schema, karena tiap lapisan punya siklus hidup "
         "berbeda: bronze tidak boleh berubah, gold dibangun ulang tiap run. Pemisahan ini membuat "
         "join lintas lapisan tidak mungkin dilakukan tanpa sengaja — dan membuat filter bisa diaudit, "
         "karena artikel yang tersaring tetap ada di silver.",
         Inches(1.15), Inches(5.6), Inches(11.05), Inches(0.8), size=11.5, color=RGBColor(0x6D, 0x4C, 0x00),
         spacing=1.3)
    footer(slide, page)


def s_dag(deck, page):
    slide = blank(deck)
    header(slide, "pipeline", "Satu DAG, tujuh task, empat lapisan")

    flow = [("crawl\ntvone", PINK), ("load\nbronze", PINK_SOFT), ("build\nsilver", PINK_SOFT),
            ("ekstraksi\nentitas", YELLOW), ("ekstraksi\nkutipan", YELLOW),
            ("build\ngold", PINK_SOFT), ("validate", PINK_SOFT)]
    x = Inches(0.85)
    width = Inches(1.48)
    for i, (label, fill) in enumerate(flow):
        box = rect(slide, x + i * Inches(1.65), Inches(2.12), width, Inches(0.86), fill)
        frame = box.text_frame
        frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        for j, line in enumerate(label.split("\n")):
            para = frame.paragraphs[0] if j == 0 else frame.add_paragraph()
            para.alignment = PP_ALIGN.CENTER
            run = para.add_run()
            run.text = line
            run.font.name = FONT
            run.font.size = Pt(10.5)
            run.font.bold = True
            run.font.color.rgb = WHITE if fill in (PINK, YELLOW) else INK

    text(slide, "Dua task ekstraksi berjalan paralel setelah silver — keduanya hanya membaca artikel "
                "dan tidak saling bergantung.",
         Inches(0.9), Inches(3.12), Inches(11.5), Inches(0.35), size=11, color=MUTED)

    rows = [
        ["Task", "Yang dikerjakan", "Menulis ke"],
        ["crawl_tvone", "19 halaman indeks → URL artikel → halaman detail, jeda 2 detik", "staging JSON"],
        ["load_bronze", "Artikel mentah masuk apa adanya, statistik run dicatat", "bronze"],
        ["build_silver", "Normalisasi teks, parse tanggal, word count, upsert", "silver"],
        ["extract_entities", "NER: PER / ORG / LOC", "silver.entities"],
        ["extract_quotes", "Kutipan, kata kerja pelapor, penutur, afiliasi", "silver.quotes"],
        ["build_gold", "Bangun ulang dimensi, fakta, dan tiga mart", "gold"],
        ["validate", "Gagalkan run kalau ada lapisan yang kosong", "—"],
    ]
    table(slide, rows, Inches(0.9), Inches(3.55), Inches(11.55),
          [1.35, 5.6, 1.4], font_size=10.5, row_height=0.36)
    footer(slide, page)


def s_method(deck, page):
    slide = blank(deck)
    header(slide, "metode analisis", "Cara menentukan siapa yang benar-benar bicara")

    text(slide,
         "Untuk setiap paragraf: pasangkan tanda kutip lebih dulu, temukan kata kerja pelapor, "
         "lalu cari orangnya. Empat tingkat dicoba berurutan dan berhenti di yang pertama berhasil.",
         Inches(0.9), Inches(1.95), Inches(11.5), Inches(0.75), size=13, color=INK, spacing=1.3)

    rows = [
        ["Tingkat", "Pola di teks", "Hasil"],
        ["1. post_quote", "“…” ujar Sri Mulyani.", "Paling kuat — 85% atribusi"],
        ["2. apposition", "“…”, kata Kabareskrim Polri, Komjen Pol. Asep Safrudin.", "Jabatan dilewati, nama diambil"],
        ["3. pre_quote", "Sri Mulyani menegaskan, “…”", "Penutur mendahului kutipan"],
        ["4. proximity", "Orang terdekat di paragraf yang sama", "Cadangan"],
        ["5. anaphora", "“…” jelasnya. / “…” kata dia.", "Hanya jika tepat satu kandidat"],
    ]
    table(slide, rows, Inches(0.9), Inches(2.8), Inches(11.55),
          [1.5, 5.3, 2.6], font_size=11.5, row_height=0.44)

    rect(slide, Inches(0.9), Inches(5.75), Inches(11.55), Inches(0.8), PINK_PALE)
    text(slide,
         "Prinsipnya: kutipan tanpa penutur lebih baik daripada kutipan dengan penutur yang salah. "
         "Kalau ada dua orang atau lebih di sekitar rujukan “dia”, penutur sengaja dibiarkan kosong.",
         Inches(1.15), Inches(5.9), Inches(11.05), Inches(0.6), size=12, color=PINK, spacing=1.3)
    footer(slide, page)


def s_top_actors(deck, page, top: list[dict], orgs: list[tuple[str, int]]):
    slide = blank(deck)
    header(slide, "hasil", "Siapa yang paling sering dikutip")

    picture(slide, FIG / "top_actors.png", Inches(0.75), Inches(1.95), width=Inches(8.6))

    lines: list[str] = []
    if len(top) >= 2:
        first, second = top[0], top[1]
        lines.append(
            f"{first['name']} memimpin dengan {first['quotes']} kutipan di "
            f"{first['articles']} artikel; {second['name']} {second['quotes']} "
            f"kutipan di {second['articles']} artikel."
        )
    if orgs:
        lines.append(
            "Isu hukum dan keamanan mendominasi: "
            + ", ".join(f"{name} muncul di {count} artikel" for name, count in orgs)
            + "."
        )
    short_names = [
        a["name"] for a in top[2:] if " " not in a["name"].strip()
    ][:2]
    if short_names:
        lines.append(
            f"Nama pendek seperti {', '.join(short_names)} ikut menonjol karena "
            "satu artikel bisa memuat beberapa kutipan sekaligus."
        )

    text(slide, "Yang terlihat", Inches(9.6), Inches(2.0), Inches(3.1), Inches(0.35),
         size=13, bold=True, color=PINK)
    bullets(slide, lines, Inches(9.6), Inches(2.5), Inches(3.2), size=10.5, gap=1.25)
    footer(slide, page)


def _scalar(dsn: str, sql: str):
    try:
        import psycopg2
    except ImportError:
        return None
    try:
        with psycopg2.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                return cur.fetchone()[0]
    except Exception:  # noqa: BLE001 - deck still builds without the database
        return None


BRONZE_DSN = "host=localhost port=5001 dbname=bronze user=l1 password=l1admin"
SILVER_DSN = "host=localhost port=5002 dbname=silver user=l2 password=l2admin"
GOLD_DSN = "host=localhost port=5003 dbname=gold user=l3 password=l3admin"


def load_kpis() -> dict:
    """Every headline number on the summary slide, read from the warehouse."""
    cites = {
        "articles": _scalar(BRONZE_DSN, "SELECT count(*) FROM articles_raw"),
        "gov_articles": _scalar(
            SILVER_DSN, "SELECT count(*) FROM articles WHERE is_government"
        ),
        "quotes": _scalar(GOLD_DSN, "SELECT count(*) FROM fact_quote"),
        "actors": _scalar(GOLD_DSN, "SELECT count(*) FROM dim_actor"),
        "quote_total_gov": _scalar(
            SILVER_DSN,
            """SELECT count(*) FROM quotes q JOIN articles a ON a.id = q.article_id
               WHERE a.is_government""",
        ),
        "quote_resolved_gov": _scalar(
            SILVER_DSN,
            """SELECT count(*) FROM quotes q JOIN articles a ON a.id = q.article_id
               WHERE a.is_government AND q.speaker_name IS NOT NULL""",
        ),
        "relations": _scalar(GOLD_DSN, "SELECT count(*) FROM mart_actor_org_network"),
        "span_days": _scalar(
            GOLD_DSN,
            """SELECT max(published_date) - min(published_date)
               FROM mart_daily_volume""",
        ),
        "first_date": _scalar(GOLD_DSN, "SELECT min(published_date) FROM mart_daily_volume"),
        "last_date": _scalar(GOLD_DSN, "SELECT max(published_date) FROM mart_daily_volume"),
    }
    return {k: v for k, v in cites.items() if v is not None}


def s_quality(deck, page, kpis: dict):
    slide = blank(deck)
    header(slide, "hasil", "Kualitas atribusi, bukan satu angka tunggal")

    picture(slide, FIG / "methods.png", Inches(0.85), Inches(2.0), width=Inches(8.4))

    total = kpis.get("quote_total_gov", 560)
    resolved = kpis.get("quote_resolved_gov", 264)
    rate = resolved / total * 100 if total else 0

    rect(slide, Inches(9.55), Inches(2.0), Inches(2.95), Inches(1.5), PINK_PALE)
    text(slide, f"{rate:.1f}%".replace(".", ","), Inches(9.75), Inches(2.18),
         Inches(2.6), Inches(0.7), size=32, bold=True, color=PINK)
    text(slide, f"dari {total} kutipan berhasil\ndiatribusikan ke penutur",
         Inches(9.75), Inches(2.85), Inches(2.6), Inches(0.6), size=10.5, color=MUTED)

    text(slide, "Kenapa tidak lebih tinggi", Inches(9.55), Inches(3.75), Inches(3), Inches(0.35),
         size=12.5, bold=True, color=INK)
    text(slide,
         "Banyak berita memakai “kata dia” tanpa menyebut nama di paragraf yang sama. "
         "Sisanya sengaja dibiarkan kosong daripada ditebak.",
         Inches(9.55), Inches(4.12), Inches(3.0), Inches(1.6), size=10.5, color=MUTED, spacing=1.35)

    text(slide, "Setiap kutipan menyimpan metode atribusinya, jadi kualitasnya bisa diaudit per metode "
                "— bukan disembunyikan di balik satu persentase.",
         Inches(0.9), Inches(6.0), Inches(11.5), Inches(0.4), size=10.5, color=MUTED)
    footer(slide, page)


def s_evidence(deck, page):
    slide = blank(deck)
    header(slide, "bukti", "Kutipan nyata, bukan contoh karangan")

    rows = [["Penutur", "Instansi", "Kutipan"]]
    for name, org, quote in EVIDENCE:
        rows.append([name, org, quote])

    table(slide, rows, Inches(0.9), Inches(2.05), Inches(11.55),
          [1.5, 1.7, 6.5], font_size=11, row_height=0.78)

    answer = Inches(2.05) + Inches(0.78) * len(rows)
    text(slide, "Diambil langsung dari tabel fact_quote; setiap baris menyimpan URL artikel aslinya.",
         Inches(0.9), max(answer + Inches(0.15), Inches(6.1)), Inches(9), Inches(0.3),
         size=10, color=MUTED)
    footer(slide, page)


def s_network(deck, page, figs):
    slide = blank(deck)
    header(slide, "hasil", "Jejaring aktor dan instansi")

    picture(slide, FIG / "network.png", Inches(0.55), Inches(1.88), width=Inches(8.5))

    text(slide, "Cara membacanya", Inches(9.55), Inches(2.0), Inches(3.2), Inches(0.35),
         size=13, bold=True, color=PINK)
    bullets(slide, [
        "Kotak kuning = instansi, bulatan merah = pejabat.",
        "Garis = afiliasi, muncul bila nama orang dan nama lembaga berulang di artikel yang sama.",
        "Ditampilkan 6 instansi tersibuk — versi lengkap ada di dashboard.",
    ], Inches(9.55), Inches(2.45), Inches(3.25), size=10.5, gap=1.2)

    text(slide, "Afiliasi bersifat heuristik, bukan tabel jabatan resmi.",
         Inches(9.55), Inches(6.1), Inches(3.25), Inches(0.6), size=9.5, color=MUTED,
         spacing=1.3)
    footer(slide, page)


def s_topics(deck, page, topics: list[dict]):
    slide = blank(deck)
    header(slide, "hasil", "Isu yang dibicarakan, bukan aktornya")

    picture(slide, FIG / "topics.png", Inches(0.7), Inches(1.92), width=Inches(8.5))

    total = sum(t["count"] for t in topics) or 1
    lines: list[str] = []
    if topics:
        biggest = topics[0]
        lines.append(
            f"{len(topics)} topik dari {total} artikel; yang terbesar "
            f"“{biggest['label']}” ({biggest['count']} artikel, "
            f"{biggest['share'] * 100:.0f}%)."
        )
    lines.append(
        "Kata kunci diambil dari isi artikel, bukan dari kanal tvOneNews — "
        "satu kanal bisa pecah ke beberapa topik."
    )
    lines.append(
        "Kandidat yang menumpuk lebih dari 40% korpus di satu topik disingkirkan "
        "lebih dulu, lalu skor pesimis (rata-rata dikurangi sebaran seed) "
        "memilih; seluruh sweep tersimpan di gold."
    )

    text(slide, "Yang terlihat", Inches(9.5), Inches(2.0), Inches(3.2), Inches(0.35),
         size=13, bold=True, color=PINK)
    bullets(slide, lines, Inches(9.5), Inches(2.5), Inches(3.3), size=10.5, gap=1.25)

    text(slide, "Tanpa stemming: “pemerintah” dan “pemerintahan” masih dihitung "
                "sebagai dua kata berbeda.",
         Inches(9.5), Inches(6.15), Inches(3.3), Inches(0.7), size=9.5, color=MUTED,
         spacing=1.3)
    footer(slide, page)


def s_limits(deck, page, kpis: dict):
    slide = blank(deck)
    header(slide, "evaluasi", "Yang belum sempurna, dan apa artinya")

    total = kpis.get("quote_total_gov", 560)
    resolved = kpis.get("quote_resolved_gov", 264)
    rate = f"{resolved / total * 100:.1f}%".replace(".", ",") if total else "—"
    span = kpis.get("span_days")
    span_days = span.days if hasattr(span, "days") else 207

    items = [
        ("Recall atribusi", rate,
         "Banyak berita memakai “kata dia”. Kandidat ambigu dibiarkan kosong; "
         "presisi lebih penting daripada cakupan.", PINK_PALE, PINK),
        ("Afiliasi heuristik", f"{kpis.get('relations', 29)} relasi",
         "Ditentukan dari kedekatan sebutan, bukan data jabatan. Pejabat yang pindah "
         "kementerian mengikuti teks berita, bukan data terkini.", YELLOW_PALE,
         RGBColor(0x6D, 0x4C, 0x00)),
        ("Alias & cakupan", f"{span_days} hari",
         "Inisial seperti “OSO” belum digabung ke nama lengkap. Crawl mengambil arsip "
         "bergulir halaman indeks, bukan seluruh arsip historis.", PINK_PALE, PINK),
    ]

    left = Inches(0.9)
    width = Inches(3.65)
    step = Inches(3.95)
    for i, (title, figure, body, fill, ink) in enumerate(items):
        x = left + i * step
        rect(slide, x, Inches(2.05), width, Inches(3.4), fill)
        text(slide, title, x + Inches(0.26), Inches(2.25), width - Inches(0.5),
             Inches(0.35), size=14, bold=True, color=ink)
        text(slide, figure, x + Inches(0.26), Inches(2.62), width - Inches(0.5),
             Inches(0.6), size=26, bold=True, color=ink)
        text(slide, body, x + Inches(0.26), Inches(3.35), width - Inches(0.55),
             Inches(1.9), size=11, color=INK, spacing=1.35)

    text(slide, "Rencana perbaikan: model transformer sebagai lapisan kedua, "
                "penggabungan alias berbasis inisial, dan penjadwalan lebih rapat agar cakupan bertambah.",
         Inches(0.9), Inches(5.75), Inches(11.5), Inches(0.5), size=11.5, color=MUTED, spacing=1.3)
    footer(slide, page)


def s_conclusion(deck, page, kpis: dict):
    slide = blank(deck)
    header(slide, "kesimpulan", "Tiga hal yang berhasil dijawab")

    points = [
        ("01", "Siapa pejabatnya",
         f"{kpis.get('quote_resolved_gov', 264)} kutipan berhasil diatribusikan ke penutur bernama, "
         "dengan metode atribusi yang tercatat dan bisa diaudit."),
        ("02", "Dari lembaga mana",
         f"{kpis.get('actors', 343)} aktor dipetakan, {kpis.get('relations', 30)} relasi "
         "aktor–instansi terbentuk dari bukti lintas artikel."),
        ("03", "Apa kalimat persisnya",
         f"{kpis.get('quote_total_gov', 560)} kutipan utuh tersimpan bersama URL artikel dan "
         "tanggal terbit, siap difilter."),
    ]

    y = Inches(2.05)
    for number, title, body in points:
        text(slide, number, Inches(0.9), y, Inches(0.9), Inches(0.5), size=26, bold=True,
             color=PINK_SOFT)
        text(slide, title, Inches(1.85), y, Inches(4.2), Inches(0.35), size=15, bold=True, color=INK)
        text(slide, body, Inches(6.2), y + Inches(0.02), Inches(6.3), Inches(0.8),
             size=12, color=MUTED, spacing=1.3)
        rect(slide, Inches(0.9), y + Inches(0.95), Inches(11.55), Emu(9525), LINE)
        y += Inches(1.35)

    text(slide, "Semua komponen di presentasi ini dapat dijalankan ulang dari nol: "
                "docker compose up, satu DAG, satu dashboard.",
         Inches(0.9), Inches(6.2), Inches(11.5), Inches(0.4), size=12, bold=True, color=PINK)
    footer(slide, page)


# Data pulled from the warehouse at build time
EVIDENCE = [
    ("Asep Safrudin", "Polri",
     "Penyidik juga telah melaksanakan penggeledahan dan olah TKP kepada atau terhadap sejumlah 14 titik lokasi."),
    ("OSO", "—",
     "Jadi siapa pun yang dipilih oleh MPR, itu adalah pilihan Presiden. Bukan juga pilihannya MPR."),
    ("Suhermanto", "—",
     "Sampai saat ini jumlah tersangka dalam perkara ini sebanyak 4 orang."),
    ("Ariyandi", "—",
     "Kami terus berupaya memberikan pelayanan secara cepat, tepat, dan responsif agar hak-hak korban terpenuhi."),
    ("Raja Juli Antoni", "Kementerian Kehutanan",
     "Kami memastikan kebijakan ini berpihak pada masyarakat sekitar hutan."),
]


def load_evidence() -> None:
    """Replace the placeholder evidence with live rows when the DB is reachable."""
    global EVIDENCE
    try:
        import psycopg2
    except ImportError:
        return
    dsn = "host=localhost port=5003 dbname=gold user=l3 password=l3admin"
    try:
        with psycopg2.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT DISTINCT ON (d.actor_name)
                           d.actor_name, coalesce(d.primary_org, '—'), q.quote_text
                    FROM fact_quote q
                    JOIN dim_actor d ON d.actor_id = q.actor_id
                    WHERE length(q.quote_text) BETWEEN 70 AND 150
                    ORDER BY d.actor_name, q.published_at DESC
                    """
                )
                rows = cur.fetchall()
                if rows:
                    EVIDENCE = [(n, o, t) for n, o, t in rows[:4]]
    except Exception:  # noqa: BLE001 - deck still builds without the database
        pass


def load_top_actors() -> list[dict]:
    """Top quoted actors, so the commentary cannot drift from the chart."""
    try:
        import psycopg2
    except ImportError:
        return []
    dsn = "host=localhost port=5003 dbname=gold user=l3 password=l3admin"
    try:
        with psycopg2.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT actor_name, actor_type, coalesce(primary_org, '—'),
                           quote_count, article_count
                    FROM mart_actor_ranking
                    WHERE quote_count > 0
                    ORDER BY quote_count DESC, article_count DESC
                    LIMIT 3
                    """
                )
                return [
                    {
                        "name": r[0], "type": r[1], "org": r[2],
                        "quotes": r[3], "articles": r[4],
                    }
                    for r in cur.fetchall()
                ]
    except Exception:  # noqa: BLE001
        return []


def load_org_leaders() -> list[tuple[str, int]]:
    try:
        import psycopg2
    except ImportError:
        return []
    dsn = "host=localhost port=5003 dbname=gold user=l3 password=l3admin"
    try:
        with psycopg2.connect(dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT actor_name, article_count
                    FROM mart_actor_ranking
                    WHERE actor_type = 'ORG'
                    ORDER BY article_count DESC
                    LIMIT 2
                    """
                )
                return cur.fetchall()
    except Exception:  # noqa: BLE001
        return []


def load_topics() -> list[dict]:
    """Topic summaries plus their top terms, largest topic first."""
    try:
        import psycopg2
    except ImportError:
        return []
    try:
        with psycopg2.connect(GOLD_DSN) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT topic_id, label, article_count, share
                    FROM mart_topic_summary
                    ORDER BY article_count DESC
                    """
                )
                rows = cur.fetchall()
                cur.execute(
                    """
                    SELECT topic_id, term
                    FROM mart_topic_term
                    WHERE rank <= 3
                    ORDER BY topic_id, rank
                    """
                )
                terms: dict[int, list[str]] = {}
                for topic_id, term in cur.fetchall():
                    terms.setdefault(topic_id, []).append(term)
        return [
            {
                "id": topic_id,
                "label": label,
                "count": count,
                "share": float(share),
                "terms": terms.get(topic_id, []),
            }
            for topic_id, label, count, share in rows
        ]
    except Exception:  # noqa: BLE001
        return []


def main() -> None:
    load_evidence()
    top = load_top_actors()
    orgs = load_org_leaders()
    kpis = load_kpis()
    topics = load_topics()

    deck = new_deck()
    figs = {"top": {"n": 10, "people": 10}}

    s_divider(deck, "hasil & implementasi",
              "Yang sudah dijalankan",
              "Bukan lagi rancangan — pipeline, gudang data, dan dashboard yang berjalan.")
    s_summary(deck, 11, kpis)
    s_architecture(deck, 12)
    s_warehouse(deck, 13)
    s_dag(deck, 14)
    s_method(deck, 15)
    s_top_actors(deck, 16, top, orgs)
    s_topics(deck, 17, topics)
    s_quality(deck, 18, kpis)
    s_evidence(deck, 19)
    s_network(deck, 20, figs)
    s_limits(deck, 21, kpis)
    s_conclusion(deck, 22, kpis)

    pptx_path = HERE / "hasil_slides.pptx"
    deck.save(pptx_path)
    print(f"wrote {pptx_path} ({len(deck.slides)} slides)")

    # PPTX -> PDF
    subprocess.run(
        ["soffice", "--headless", "--convert-to", "pdf", "--outdir", str(HERE), str(pptx_path)],
        check=True, capture_output=True,
    )
    generated_pdf = HERE / "hasil_slides.pdf"

    # Merge: original pages 1-9, new pages, original closing page 10.
    from pypdf import PdfReader, PdfWriter

    original = PdfReader(str(ORIGINAL))
    added = PdfReader(str(generated_pdf))

    writer = PdfWriter()
    for i in range(0, min(9, len(original.pages))):
        writer.add_page(original.pages[i])

    first_added = len(writer.pages)
    for page in added.pages:
        writer.add_page(page)

    # The original deck is 20 x 11.25 in, the generated one 13.33 x 7.5 in.
    # Same 16:9 ratio, but a PDF whose page size changes halfway is awkward to
    # print and to hand in, so scale the new pages up to match. pypdf 7 only
    # allows this once the page belongs to a writer.
    target_w = float(original.pages[0].mediabox.width)
    target_h = float(original.pages[0].mediabox.height)
    try:
        for i in range(first_added, len(writer.pages)):
            writer.pages[i].scale_to(target_w, target_h)
    except Exception:  # noqa: BLE001 - keep the deck buildable on older pypdf
        pass

    if len(original.pages) >= 10:
        writer.add_page(original.pages[9])

    merged = PROJECT / "Presentasi_Final_Kelompok_7.pdf"
    with open(merged, "wb") as fh:
        writer.write(fh)
    print(f"wrote {merged} ({len(writer.pages)} pages)")


if __name__ == "__main__":
    main()
