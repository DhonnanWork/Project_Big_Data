"""Streamlit dashboard over the gold layer.

    streamlit run dashboard/app.py

Reads only from gold: three pre-computed marts plus the star schema. No
aggregation happens here, which is the point of building marts in the first
place - the dashboard stays fast and the definitions of "most quoted" live in
one place.
"""

from __future__ import annotations

import os

import pandas as pd
import plotly.express as px
import psycopg2
import streamlit as st
import streamlit.components.v1 as components
from pyvis.network import Network

GOLD_DSN = os.environ.get(
    "GOLD_DSN",
    "host={h} port={p} dbname=gold user=l3 password=l3admin".format(
        h=os.environ.get("GOLD_HOST", "localhost"),
        p=os.environ.get("GOLD_PORT", "5003"),
    ),
)

ACCENT = "#c2185b"      # the deck's pink
SECONDARY = "#f9a825"   # the deck's yellow


st.set_page_config(
    page_title="Pemetaan Aktor & Pernyataan Pejabat Publik",
    page_icon="🗞️",
    layout="wide",
)


@st.cache_data(ttl=60)
def load(sql: str) -> pd.DataFrame:
    with psycopg2.connect(GOLD_DSN) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            columns = [desc[0] for desc in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=columns)


@st.cache_data(ttl=60)
def kpis() -> dict:
    row = load("""
        SELECT
          (SELECT count(*) FROM dim_actor)                        AS actors,
          (SELECT count(*) FROM fact_quote)                       AS quotes,
          (SELECT count(*) FROM fact_quote WHERE actor_id IS NOT NULL) AS attributed,
          (SELECT count(*) FROM fact_mention)                     AS mentions,
          (SELECT coalesce(sum(article_count), 0) FROM mart_daily_volume) AS articles
    """).iloc[0]
    return row.to_dict()


def main() -> None:
    st.title("Pemetaan Aktor & Pernyataan Pejabat Publik")
    st.caption(
        "tvOneNews · pipeline batch Airflow · bronze → silver → gold · "
        "Kelompok 7"
    )

    try:
        stats = kpis()
    except Exception as exc:  # noqa: BLE001 - surface a readable error
        st.error(
            "Tidak dapat terhubung ke gudang data `gold`. "
            "Jalankan `docker compose up -d` lalu DAG-nya terlebih dahulu.\n\n"
            f"Detail: {exc}"
        )
        st.stop()

    if not stats.get("actors"):
        st.warning("Gudang data masih kosong. Jalankan DAG `tvone_actor_mapping`.")
        st.stop()

    attributed = int(stats["attributed"] or 0)
    total_quotes = int(stats["quotes"] or 0)
    rate = (attributed / total_quotes * 100) if total_quotes else 0

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Artikel", f"{int(stats['articles']):,}")
    c2.metric("Kutipan", f"{total_quotes:,}")
    c3.metric("Aktor teridentifikasi", f"{int(stats['actors']):,}")
    c4.metric("Kutipan dengan penutur", f"{rate:.0f}%")

    st.divider()

    # ---------------------------------------------------------------- ranking
    st.subheader("Pejabat & instansi paling sering dikutip")

    rank = load("""
        SELECT actor_name, actor_type, primary_org, quote_count, article_count
        FROM mart_actor_ranking
        WHERE quote_count > 0
        ORDER BY quote_count DESC, article_count DESC
        LIMIT 15
    """)

    if rank.empty:
        st.info("Belum ada kutipan yang berhasil diatribusikan ke aktor.")
    else:
        left, right = st.columns([3, 2])

        with left:
            top = rank.head(10).sort_values("quote_count")
            fig = px.bar(
                top,
                x="quote_count",
                y="actor_name",
                orientation="h",
                color="actor_type",
                color_discrete_map={"PER": ACCENT, "ORG": SECONDARY},
                labels={
                    "quote_count": "Jumlah kutipan",
                    "actor_name": "",
                    "actor_type": "Tipe",
                },
                height=420,
            )
            fig.update_layout(
                margin=dict(l=0, r=10, t=10, b=0),
                legend_title_text="",
            )
            st.plotly_chart(fig, width="stretch")

        with right:
            st.dataframe(
                rank.rename(
                    columns={
                        "actor_name": "Aktor",
                        "actor_type": "Tipe",
                        "primary_org": "Instansi",
                        "quote_count": "Kutipan",
                        "article_count": "Artikel",
                    }
                ),
                hide_index=True,
                width="stretch",
                height=420,
            )

    st.divider()

    # ------------------------------------------------------------------ table
    st.subheader("Tabel kutipan interaktif")

    quotes = load("""
        SELECT
            coalesce(d.actor_name, '(tidak teridentifikasi)') AS penutur,
            coalesce(d.primary_org, '-')                      AS instansi,
            q.quote_text                                      AS kutipan,
            q.reporting_verb                                  AS kata_kerja,
            q.article_title                                   AS artikel,
            q.article_url                                     AS url,
            q.published_at                                    AS tanggal
        FROM fact_quote q
        LEFT JOIN dim_actor d ON d.actor_id = q.actor_id
        ORDER BY q.published_at DESC NULLS LAST
    """)

    f1, f2, f3 = st.columns([2, 2, 3])
    speakers = sorted(quotes["penutur"].dropna().unique())
    chosen = f1.multiselect("Penutur", speakers, default=[])
    orgs = sorted(o for o in quotes["instansi"].dropna().unique() if o != "-")
    chosen_org = f2.multiselect("Instansi", orgs, default=[])
    needle = f3.text_input("Cari teks kutipan", "")

    view = quotes
    if chosen:
        view = view[view["penutur"].isin(chosen)]
    if chosen_org:
        view = view[view["instansi"].isin(chosen_org)]
    if needle:
        view = view[view["kutipan"].str.contains(needle, case=False, na=False)]

    st.caption(f"{len(view):,} kutipan")
    st.dataframe(
        view[["penutur", "instansi", "kutipan", "kata_kerja", "tanggal", "artikel"]],
        hide_index=True,
        width="stretch",
        column_config={
            "kutipan": st.column_config.TextColumn(width="large"),
            "artikel": st.column_config.TextColumn(width="medium"),
            "url": None,
        },
        height=380,
    )

    st.divider()

    # ---------------------------------------------------------------- network
    st.subheader("Jejaring aktor–instansi")
    st.caption(
        "Garis menghubungkan pejabat dengan instansi yang paling dekat "
        "penyebutannya di dalam artikel. Tebal garis = jumlah kutipan."
    )

    edges = load("""
        SELECT n.source_actor, n.target_org,
               coalesce(r.quote_count, 1) AS weight
        FROM mart_actor_org_network n
        LEFT JOIN mart_actor_ranking r
               ON r.actor_name = n.source_actor AND r.actor_type = n.actor_type
    """)

    if edges.empty:
        st.info("Belum ada relasi aktor–instansi yang bisa digambarkan.")
    else:
        html = build_network(edges)
        components.html(html, height=620, scrolling=False)

    st.divider()

    # ----------------------------------------------------------------- topics
    st.subheader("Topik pemberitaan (LDA)")
    st.caption(
        "Topik dihitung dari artikel pemerintahan, bukan dari label kategori "
        "tvOneNews. Jumlah topik dipilih otomatis: skor pesimis (coherence "
        "rata-rata − sebaran antar-seed), dan model yang menaruh lebih dari "
        "40% korpus di satu topik disingkirkan lebih dulu. Sweep lengkapnya "
        "ada di expander di bawah."
    )

    try:
        topic_summary = load("""
            SELECT topic_id, label, article_count, share
            FROM mart_topic_summary
            ORDER BY topic_id
        """)
        topic_terms = load("""
            SELECT topic_id, term
            FROM mart_topic_term
            WHERE rank <= 5
            ORDER BY topic_id, rank
        """)
    except Exception:  # noqa: BLE001 - table may not exist before the task runs
        topic_summary = pd.DataFrame()

    if topic_summary.empty:
        st.info(
            "Model topik belum dijalankan. Task `build_topics` mengisi tabel "
            "`mart_topic_*` di gold."
        )
    else:
        terms_txt = (
            topic_terms.groupby("topic_id")["term"]
            .apply(lambda s: ", ".join(s))
            .rename("kata_kunci")
        )
        merged = topic_summary.merge(terms_txt, left_on="topic_id", right_index=True)
        merged["topik"] = "Topik " + (merged["topic_id"] + 1).astype(str)
        merged["bagian"] = (merged["share"] * 100).round(1).astype(str) + "%"

        left, right = st.columns([3, 2])
        with left:
            chart = merged.assign(
                nama=merged["topik"] + " — " + merged["label"]
            ).sort_values("article_count")
            fig = px.bar(
                chart,
                x="article_count",
                y="nama",
                orientation="h",
                labels={"article_count": "Artikel", "nama": ""},
                height=340,
            )
            fig.update_traces(marker_color=ACCENT)
            fig.update_layout(margin=dict(l=0, r=10, t=10, b=0), showlegend=False)
            st.plotly_chart(fig, width="stretch")

        with right:
            st.dataframe(
                merged[["topik", "kata_kunci", "article_count", "bagian"]].rename(
                    columns={
                        "kata_kunci": "Kata kunci",
                        "article_count": "Artikel",
                        "bagian": "Porsi",
                    }
                ),
                hide_index=True,
                width="stretch",
                height=340,
            )

        st.markdown("**Siapa yang muncul di topik ini**")
        topic_labels = {
            int(row.topic_id): f"Topik {int(row.topic_id) + 1} — {row.label}"
            for row in topic_summary.itertuples()
        }
        picked = st.selectbox(
            "Pilih topik",
            list(topic_labels),
            format_func=topic_labels.get,
            label_visibility="collapsed",
        )

        topic_actors = load(f"""
            SELECT actor_name, actor_type, article_count
            FROM mart_topic_actor
            WHERE topic_id = {int(picked)}
            ORDER BY article_count DESC, actor_name
            LIMIT 12
        """)
        topic_articles = load(f"""
            SELECT article_title, published_date
            FROM mart_topic_article
            WHERE topic_id = {int(picked)}
            ORDER BY weight DESC
            LIMIT 6
        """)

        col_actors, col_articles = st.columns([3, 2])
        with col_actors:
            if topic_actors.empty:
                st.info("Belum ada aktor yang terhubung ke topik ini.")
            else:
                fig = px.bar(
                    topic_actors.sort_values("article_count"),
                    x="article_count",
                    y="actor_name",
                    orientation="h",
                    color="actor_type",
                    color_discrete_map={"PER": ACCENT, "ORG": SECONDARY},
                    labels={
                        "article_count": "Artikel",
                        "actor_name": "",
                        "actor_type": "Tipe",
                    },
                    height=320,
                )
                fig.update_layout(
                    margin=dict(l=0, r=10, t=10, b=0), legend_title_text=""
                )
                st.plotly_chart(fig, width="stretch")

        with col_articles:
            st.caption("Artikel dengan bobot topik tertinggi")
            st.dataframe(
                topic_articles.rename(
                    columns={"article_title": "Artikel", "published_date": "Tanggal"}
                ),
                hide_index=True,
                width="stretch",
                height=320,
            )

        with st.expander("Bagaimana jumlah topik dipilih"):
            sweep = load("""
                SELECT k, coherence, spread, largest_share, chosen
                FROM mart_topic_model
                ORDER BY k
            """)
            if sweep.empty:
                st.info("Data sweep belum tersedia.")
            else:
                fig = px.line(
                    sweep,
                    x="k",
                    y="coherence",
                    markers=True,
                    labels={"k": "Jumlah topik (k)", "coherence": "Coherence NPMI"},
                    height=280,
                )
                max_coh = sweep["coherence"].max()
                fig.update_yaxes(range=[0, max(max_coh * 1.35, 0.15)])
                fig.update_layout(margin=dict(l=0, r=10, t=10, b=0))
                st.plotly_chart(fig, width="stretch")
                st.caption(
                    "Rata-rata tiga seed per k. Kurvanya datar dan sebaran "
                    "antar-seed besar, jadi tidak ada puncak yang bisa dipakai "
                    "sebagai dasar argmax. `chosen` menandai k yang dipakai."
                )
                st.dataframe(
                    sweep.rename(
                        columns={
                            "k": "k",
                            "coherence": "Coherence (rata-rata)",
                            "spread": "Sebaran seed",
                            "largest_share": "Topik terbesar",
                            "chosen": "Dipakai",
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                )

    st.divider()

    # --------------------------------------------------------------- sentimen
    st.subheader("Nada pemberitaan (sentimen)")
    st.caption(
        "Tiap artikel dinilai positif / netral / negatif oleh RoBERTa bahasa "
        "Indonesia (125 juta parameter). Berbeda dari bagian lain halaman ini, "
        "angka sentimen **tidak** dihasilkan DAG: modelnya butuh PyTorch dan "
        "~500 MB bobot, jadi dijalankan sekali dari "
        "`notebooks/sentiment_per_article.ipynb`, lalu dibaca dari "
        "`fact_article_sentiment`. Modelnya dilatih di media sosial (SmSA), "
        "bukan berita, sehingga teks formal lebih sering dibaca netral."
    )

    NADA = {"positive": "#2f855a", "neutral": "#8a8a8a", "negative": "#c53030"}
    NAMA_NADA = {"positive": "positif", "neutral": "netral", "negative": "negatif"}

    try:
        sent = load("""
            SELECT article_title, article_url, published_date, category,
                   is_government, label, p_positive, p_neutral, p_negative,
                   confidence, n_chunks
            FROM fact_article_sentiment
            ORDER BY published_date DESC NULLS LAST, article_title
        """)
    except Exception:  # noqa: BLE001 - tabel terisi setelah notebook dijalankan
        sent = pd.DataFrame()

    if sent.empty:
        st.info(
            "Belum ada hasil sentimen. Jalankan "
            "`notebooks/sentiment_per_article.ipynb` dari `~/venv`; tabel "
            "`fact_article_sentiment` akan terisi sendiri."
        )
    else:
        for kolom in ["p_positive", "p_neutral", "p_negative", "confidence"]:
            sent[kolom] = sent[kolom].astype(float)
        sent["bulan"] = (
            pd.to_datetime(sent["published_date"]).dt.to_period("M").astype(str)
        )

        kiri, kanan = st.columns([2, 3])

        with kiri:
            hitung = (
                sent.groupby("label")
                .size()
                .reindex(list(NADA), fill_value=0)
                .rename("artikel")
                .reset_index()
            )
            hitung["nama"] = hitung["label"].map(NAMA_NADA)
            hitung["porsi"] = hitung["artikel"] / max(hitung["artikel"].sum(), 1)
            fig = px.bar(
                hitung,
                x="artikel",
                y="nama",
                orientation="h",
                color="label",
                color_discrete_map=NADA,
                text=hitung["porsi"].map(lambda p: f"{p:.0%}"),
                labels={"artikel": "Artikel", "nama": "", "label": "Nada"},
                height=230,
            )
            fig.update_traces(textposition="outside")
            fig.update_layout(
                margin=dict(l=0, r=10, t=10, b=0),
                showlegend=False,
                xaxis_range=[0, hitung["artikel"].max() * 1.25],
            )
            st.plotly_chart(fig, width="stretch")

        with kanan:
            tren = sent.groupby(["bulan", "label"]).size().rename("artikel").reset_index()
            fig = px.histogram(
                tren,
                x="bulan",
                y="artikel",
                color="label",
                color_discrete_map=NADA,
                barnorm="percent",
                labels={"bulan": "", "artikel": "Porsi", "label": "Nada"},
                height=230,
            )
            fig.update_layout(
                margin=dict(l=0, r=10, t=10, b=0),
                legend_title_text="",
                yaxis_ticksuffix="%",
                yaxis_range=[0, 100],
            )
            st.plotly_chart(fig, width="stretch")
            st.caption(
                "Porsi per bulan terbit. Bulan dengan sedikit artikel wajar "
                "bergerak liar; April dan Mei hanya sedikit."
            )

        f1, f2, f3 = st.columns([2, 2, 3])
        pilih_nada = f1.multiselect(
            "Nada", list(NADA), format_func=NAMA_NADA.get, default=[]
        )
        kanal = sorted(sent["category"].dropna().unique())
        pilih_kanal = f2.multiselect("Kanal", kanal, default=[])
        cari = f3.text_input("Cari judul", "")

        lihat = sent
        if pilih_nada:
            lihat = lihat[lihat["label"].isin(pilih_nada)]
        if pilih_kanal:
            lihat = lihat[lihat["category"].isin(pilih_kanal)]
        if cari:
            lihat = lihat[
                lihat["article_title"].str.contains(cari, case=False, na=False)
            ]
        if st.toggle("Hanya artikel bertanda pemerintahan", value=False):
            lihat = lihat[lihat["is_government"].fillna(False)]

        lihat = lihat.assign(
            tanggal=pd.to_datetime(lihat["published_date"]).dt.date,
            nada=lihat["label"].map(NAMA_NADA),
        )

        st.caption(f"{len(lihat):,} artikel")
        st.dataframe(
            lihat[
                [
                    "tanggal",
                    "nada",
                    "article_title",
                    "category",
                    "is_government",
                    "p_positive",
                    "p_neutral",
                    "p_negative",
                    "confidence",
                    "n_chunks",
                ]
            ].rename(
                columns={
                    "tanggal": "Tanggal",
                    "nada": "Nada",
                    "article_title": "Artikel",
                    "category": "Kanal",
                    "is_government": "Pemerintahan",
                    "p_positive": "p positif",
                    "p_neutral": "p netral",
                    "p_negative": "p negatif",
                    "confidence": "Keyakinan",
                    "n_chunks": "Jendela",
                }
            ),
            hide_index=True,
            width="stretch",
            height=360,
            column_config={
                "Artikel": st.column_config.TextColumn(width="large"),
                "p positif": st.column_config.NumberColumn(format="%.3f"),
                "p netral": st.column_config.NumberColumn(format="%.3f"),
                "p negatif": st.column_config.NumberColumn(format="%.3f"),
                "Keyakinan": st.column_config.NumberColumn(format="%.3f"),
                "Jendela": st.column_config.NumberColumn(
                    help="Potongan 510 token yang dirata-rata. >1 berarti artikel panjang."
                ),
            },
        )

        st.download_button(
            "Unduh CSV hasil filter",
            lihat[
                [
                    "tanggal",
                    "nada",
                    "article_title",
                    "article_url",
                    "category",
                    "is_government",
                    "p_positive",
                    "p_neutral",
                    "p_negative",
                    "confidence",
                    "n_chunks",
                ]
            ].to_csv(index=False).encode("utf-8"),
            file_name="sentimen_tvone.csv",
            mime="text/csv",
        )

        with st.expander("Contoh paling ekstrem per nada"):
            pilih = st.selectbox(
                "Nada", list(NADA), format_func=NAMA_NADA.get, index=2
            )
            kolom = f"p_{pilih}"
            ekstrem = (
                lihat[lihat["label"] == pilih]
                .sort_values(kolom, ascending=False)
                .head(5)
            )
            if ekstrem.empty:
                st.info("Tidak ada artikel untuk nada ini di hasil filter.")
            else:
                st.dataframe(
                    ekstrem[["article_title", "published_date", kolom]].rename(
                        columns={
                            "article_title": "Artikel",
                            "published_date": "Tanggal",
                            kolom: "Probabilitas",
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                    column_config={
                        "Artikel": st.column_config.TextColumn(width="large"),
                        "Probabilitas": st.column_config.NumberColumn(format="%.3f"),
                    },
                )
                st.caption(
                    "Tanpa label emas tidak ada angka akurasi; tabel ini yang "
                    "menggantikannya — baca sendiri apakah nadanya masuk akal."
                )

    st.divider()
    with st.expander("Volume pemberitaan harian"):
        daily = load("""
            SELECT published_date, article_count, government_count, quote_count
            FROM mart_daily_volume
            ORDER BY published_date
        """)
        if daily.empty:
            st.info("Belum ada tanggal terbit yang terbaca.")
        else:
            fig = px.line(
                daily,
                x="published_date",
                y=["article_count", "government_count", "quote_count"],
                labels={"value": "Jumlah", "published_date": "Tanggal", "variable": ""},
                height=340,
                color_discrete_sequence=[ACCENT, SECONDARY, "#455a64"],
            )
            fig.update_layout(margin=dict(l=0, r=10, t=10, b=0))
            st.plotly_chart(fig, width="stretch")


def build_network(edges: pd.DataFrame) -> str:
    """Render the actor graph with PyVis and return a standalone HTML page."""
    net = Network(
        height="600px",
        width="100%",
        bgcolor="#ffffff",
        font_color="#212121",
        directed=False,
        notebook=False,
        cdn_resources="in_line",
    )
    net.barnes_hut(gravity=-14000, spring_length=180)

    people = set(edges["source_actor"])
    orgs = set(edges["target_org"])

    for person in people:
        net.add_node(
            person,
            label=person,
            title=person,
            shape="dot",
            size=14,
            color=ACCENT,
            font={"size": 14},
        )
    for org in orgs:
        net.add_node(
            org,
            label=org,
            title=org,
            shape="box",
            color=SECONDARY,
            font={"size": 13},
        )
    for _, row in edges.iterrows():
        net.add_edge(
            row["source_actor"],
            row["target_org"],
            value=float(row["weight"]),
            title=f"{int(row['weight'])} kutipan",
            color="#b0bec5",
        )

    net.set_options(
        """
        var options = {
          "physics": {"stabilization": {"iterations": 200}},
          "interaction": {"hover": true, "tooltipDelay": 120},
          "edges": {"smooth": {"type": "continuous"}}
        }
        """
    )
    return net.generate_html()


if __name__ == "__main__":
    main()
