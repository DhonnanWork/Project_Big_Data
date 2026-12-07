"""Topic modelling for the gold layer.

LDA over the government-flagged articles, scikit-learn only - no torch, no
embeddings, so the scheduler image does not grow.

Choosing k is the honest problem here. A sweep of k=3..9 scored by NPMI
coherence is noisy on a few hundred short articles: the same k can move by 0.1
depending only on the seed. So each candidate is scored by the coherence it
would still reach on an unlucky seed - mean minus spread over three seeds -
and the best pessimistic score wins. That is a one-standard-deviation lower
bound, not a tuned constant.

Coherence alone has a failure mode worth guarding against: a model can score
well by sweeping everything into one bucket. On the 30 November corpus the best
score belonged to a 4-topic model whose largest topic held 45% of the
documents, which is a genre label, not a topic. Candidates whose largest topic
exceeds ``MAX_TOPIC_SHARE`` are therefore excluded before the pessimistic score
decides. The sweep is written to ``mart_topic_model`` with both numbers, so the
choice can be checked instead of taken on faith.

``TOPIC_K`` can override the sweep, but the DAG does not set it: re-tuning k on
every daily run would make yesterday's topic numbers incomparable.

Other limitations, stated rather than hidden:

* no stemming or lemmatisation - ``pemerintah`` and ``pemerintahan`` stay
  separate words. Sastrawi would fix it for a dependency and a modest gain.
* full bodies work better than ledes alone: restricting the text to the first
  600 characters dropped mean coherence from ~0.11 to ~0.02, because the lede
  is mostly dateline and attribution.
* the title is repeated once because in Indonesian news the headline usually
  states the whole story.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field

import numpy as np
from sklearn.decomposition import LatentDirichletAllocation
from sklearn.feature_extraction.text import CountVectorizer

# Optional manual override. Left unset in the DAG: picking k per run would
# make the previous run's topic ids and counts incomparable.
TOPIC_K = int(os.environ.get("TOPIC_K", "0")) or None
K_MIN, K_MAX = 3, 9
# A "topic" holding more than this share of the corpus is a genre, not a
# subject. Coherence rewards lumping, so such models are excluded from selection.
MAX_TOPIC_SHARE = float(os.environ.get("TOPIC_MAX_SHARE", "0.40"))
SEEDS = (13, 42, 77)
REPORT_SEED = 42  # the run the warehouse keeps, so assignments are stable

# --------------------------------------------------------------------------
# text preparation
# --------------------------------------------------------------------------
# Indonesian function words plus the reporting verbs that every news article
# repeats. Left in, they dominate every topic: "kata", "ujar" and "menurut"
# would show up as the top term of all of them.
STOPWORDS = frozenset(
    """
    ada adalah adanya adapun agak agaknya agar akan akankah akhir akhiri
    akhirnya aku akulah amat amatlah anda andalah antar antara antaranya apa
    apaan apabila apakah apalagi apatah artinya asal asalkan atas atau ataukah
    ataupun awal awali awalnya bagai bagaikan bagaimana bagaimanakah
    bagaimanapun bagi bagian bahkan bahwa bahwasanya baik bakal bakalan balik
    banyak bapak baru bawah beberapa begini beginian beginikah beginilah begitu
    begitukah begitulah begitupun bekerja belakang belakangan belum belumlah
    benar benarkah benarlah berada berakhirnya berapa berapakah berapalah
    berapapun berarti berawal berbagai beri berikan berikut berilah berlangsung
    bersamaan bersiap bertanya berturut berubah berpuluh besar betul betulkah
    biasa biasanya bila bilakah bisa bisakah boleh bolehkah bolehlah buat
    buatlah bukan bukankah bukanlah bukannya bulan cara caranya cukup cukupkah
    cukuplah cuma dahulu dalam dan dapat dari daripada datang dekat demi
    demikian demikianlah dengan depan di dia dialah diantara diantaranya diberi
    dibuat didapat digunakan diingat dijawab dijelaskan dikarenakan dikatakan
    dikerjakan diketahui dikira dilakukan dilihat dimaksud dimaksudkan diminta
    dimulai dimungkinkan dini dipastikan diperbuat dipergunakan diperkirakan
    diperlukan dipersoalkan dipertanyakan dipunyai diri dirinya disampaikan
    disebut disebutkan disini disinilah ditambahkan ditandaskan ditanya
    ditanyakan ditegaskan ditujukan ditunjuk ditunjukkan dituturkan diucapkan
    diungkapkan dong dua dulu empat enggak enggaknya entah entahlah guna
    gunakan hal hampir hanya hanyalah hari harus haruslah harusnya hendak
    hendaklah hendaknya hingga ia ialah ibarat ibaratkan ibaratnya ibu ikut
    ingat ingatlah ini inikah inilah itu itukah itulah jadi jadilah jadinya
    jangan jangankan janganlah jauh jawab jawaban jawabnya jelas jelaskan
    jelaslah jelasnya jika jikalau juga jumlah jumlahnya justru kala kalau
    kalaulah kalaupun kalian kami kamilah kamu kamulah kan kapan kapankah
    kapanpun karena karenanya kasus kata katakan katakanlah katanya ke keadaan
    kebetulan kecil kedua keduanya keinginan kemudian kenapa kepada kepadanya
    kesan kesimpulannya kini kinilah kiranya kita kitalah kok lagi lagian
    lah lain lainnya lalu lama lamanya lancar lancarnya langsung langsungnya
    lebih maupun masa masalahnya masih masihkah mau maunya maksud maksudnya
    mampukah mana manakala manalagi manusia mereka merekalah merupakan
    meski meskipun melalui mulai mulailah mulanya mungkin mungkinkah nah
    namun nanti nantinya nyaris nyatanya oleh olehnya pada padahal padanya
    paling panjang pantas para pasti pastilah per percuma perlu perlukah
    perlunya pernah persoalan pertama pertanyaan pihak pihaknya pula pun
    rasa rasanya ratus rupanya saat saatnya saja sajalah saling sama sambil
    sampai sampaikan sana sangat sangatlah satu saya sayalah sebab sebabnya
    secara sedang sedangkan sedikit sedikitnya segala segalanya segera
    seharusnya sehingga sejak sejenak sekali sekalian sekaligus sekalipun
    sekarang sekitarnya sela selagi selain selaku selalu selama selamanya
    seluruh seluruhnya semacam semakin semampu semampunya semasa semata sempat
    semua semuanya semula sendiri sendirian senyatanya senyuman seolah seorang
    sepanjang sepantasnya sepertinya sepuluh serius seriusnya sesuai serta
    sesuatu sesudah sesungguhnya setelah setiap setidaknya sedikit
    sewaktu siapa siapakah siapapun sini sinilah soal suatunya sudah
    sudahkah sudahlah supaya tadi tadinya tahu tahun tak tambah tambahnya
    tanpa tapi telah tentang tentu tentulah tentunya terhadap terlebih
    terangnya terdiri termasuk ternyata terus tetapi tiap
    tiba tidak tidakkah tidaklah tiga tinggi toh tunjukkan turut ujar ujarnya
    umum umumnya ungkap ungkapnya untuk usah usai walau walaupun
    waktunya ketika sebagai seperti menjadi membuat menjadikan
    menyebut menyatakan menjelaskan menegaskan menambahkan mengungkapkan
    menuturkan mengaku mengakui berharap berjanji meminta menilai melihat
    terkait perihal ihwal menurut tegas tegasnya imbuh imbuhnya
    sambung sambungnya pungkas pungkasnya lanjut lanjutnya sebut sebutnya
    terang tandas tandasnya beber bebernya
    """.split()
)

# Words about the medium rather than the subject.
BOILERPLATE = frozenset(
    """
    tvone tvonenews kompas detik republika cnbc antaranews antara foto video
    simak baca artikel berita news redaksi editor reporter wartawan jurnalis
    liputan dokumentasi sumber diakses tribun
    """.split()
)

# Nouns so general they head every topic. Without this list a 132-article
# catch-all forms and the rest of the model is read through it.
GENERIC = frozenset(
    """
    indonesia pemerintah masyarakat daerah orang melakukan jalan wakil negara
    nasional program kegiatan kejadian peristiwa berbagai terkait tersebut
    sejumlah seorang banyak sudah harus bisa akan juga kata ujar
    """.split()
)

CLEAN_RE = re.compile(r"[^a-z\s-]")
URL_RE = re.compile(r"https?://\S+|www\.\S+")


def tokenize(text: str) -> list[str]:
    """Lowercase, drop URLs/punctuation, strip stopwords and short tokens."""
    text = URL_RE.sub(" ", (text or "").lower())
    text = CLEAN_RE.sub(" ", text)
    tokens: list[str] = []
    for chunk in text.split():
        for part in chunk.split("-"):
            if len(part) < 4:
                continue
            if part in STOPWORDS or part in BOILERPLATE or part in GENERIC:
                continue
            tokens.append(part)
    return tokens


# --------------------------------------------------------------------------
# coherence
# --------------------------------------------------------------------------
def npmi_coherence(dtm, topic_term_matrix, top_n: int = 8) -> float:
    """Average NPMI over the top terms of every topic.

    Document-level co-occurrence, not a sliding window: with ~270 documents,
    document pairs are stable and cheap. Range [-1, 1]; higher is better.
    """
    n_docs = dtm.shape[0]
    binary = (dtm > 0).astype(np.int8).tocsr()
    doc_freq = np.asarray(binary.sum(axis=0)).ravel().astype(float)

    scores: list[float] = []
    eps = 1e-12
    for topic_idx in range(topic_term_matrix.shape[0]):
        top = np.argsort(topic_term_matrix[topic_idx])[::-1][:top_n]
        pair_scores: list[float] = []
        for a in range(len(top)):
            for b in range(a + 1, len(top)):
                i, j = int(top[a]), int(top[b])
                co = float(binary[:, i].multiply(binary[:, j]).sum())
                p_i = doc_freq[i] / n_docs
                p_j = doc_freq[j] / n_docs
                p_ij = co / n_docs
                if p_i <= 0 or p_j <= 0:
                    continue
                npmi = math.log((p_ij + eps) / (p_i * p_j)) / -math.log(p_ij + eps)
                pair_scores.append(max(-1.0, min(1.0, npmi)))
        if pair_scores:
            scores.append(sum(pair_scores) / len(pair_scores))
    return sum(scores) / len(scores) if scores else 0.0


# --------------------------------------------------------------------------
# model fitting
# --------------------------------------------------------------------------
@dataclass
class TopicModel:
    k: int
    coherence: float
    labels: list[str]
    terms: list[list[tuple[str, float]]]
    article_topics: list[dict] = field(default_factory=list)
    article_counts: list[int] = field(default_factory=list)
    scores: dict[int, float] = field(default_factory=dict)
    spreads: dict[int, float] = field(default_factory=dict)
    largest: dict[int, float] = field(default_factory=dict)
    vocab_size: int = 0
    doc_count: int = 0


def _label(terms: list[tuple[str, float]]) -> str:
    return " · ".join(term for term, _ in terms[:3])


def fit(
    articles: list[dict],
    k: int | None = None,
    k_min: int = K_MIN,
    k_max: int = K_MAX,
    top_n: int = 8,
) -> TopicModel:
    """Sweep k, keep the most defensible one, publish every score.

    ``articles`` needs ``url``, ``title``, ``content`` and ``published_at``.
    """
    docs = [
        tokenize(f"{a['title'] or ''} {a['title'] or ''} {a['content'] or ''}")
        for a in articles
    ]
    keep = [i for i, tokens in enumerate(docs) if len(tokens) >= 25]
    if len(keep) < 5:
        raise ValueError(f"not enough usable documents: {len(keep)}")
    docs = [" ".join(docs[i]) for i in keep]
    kept_articles = [articles[i] for i in keep]

    vectorizer = CountVectorizer(
        tokenizer=str.split,
        lowercase=False,
        token_pattern=None,
        min_df=3,
        max_df=0.55,
    )
    dtm = vectorizer.fit_transform(docs)
    vocab = vectorizer.get_feature_names_out()
    if dtm.shape[0] < k_min or len(vocab) < 20:
        raise ValueError(
            f"corpus too small for topic modelling: {dtm.shape[0]} docs, "
            f"{len(vocab)} terms"
        )

    wanted = k or TOPIC_K
    upper = min(k_max, max(k_min, dtm.shape[0] // 8))
    scores: dict[int, float] = {}
    spreads: dict[int, float] = {}
    largest: dict[int, float] = {}
    models: dict[int, LatentDirichletAllocation] = {}

    for candidate in range(k_min, upper + 1):
        per_seed: list[float] = []
        for seed in SEEDS:
            lda = LatentDirichletAllocation(
                n_components=candidate,
                random_state=seed,
                learning_method="batch",
                max_iter=20,
                n_jobs=-1,
            )
            lda.fit(dtm)
            per_seed.append(npmi_coherence(dtm, lda.components_, top_n=top_n))
            if seed == REPORT_SEED:
                models[candidate] = lda
        mean = sum(per_seed) / len(per_seed)
        spread = max(per_seed) - min(per_seed)
        scores[candidate] = round(mean, 4)
        spreads[candidate] = round(spread, 4)

        assignment = models[candidate].transform(dtm).argmax(axis=1)
        counts = np.bincount(assignment, minlength=candidate)
        largest[candidate] = round(float(counts.max()) / dtm.shape[0], 4)

    if wanted:
        chosen = min(max(wanted, k_min), upper)
    else:
        # Pessimistic score: the coherence this k would still reach on an
        # unlucky seed. Candidates whose biggest topic is a catch-all bucket
        # are dropped first, otherwise coherence rewards lumping everything
        # into one "topic".
        pool = [c for c in scores if largest[c] <= MAX_TOPIC_SHARE] or list(scores)
        chosen = max(pool, key=lambda c: scores[c] - spreads[c])

    if chosen not in models:  # configured k outside the swept range
        lda = LatentDirichletAllocation(
            n_components=chosen,
            random_state=REPORT_SEED,
            learning_method="batch",
            max_iter=20,
            n_jobs=-1,
        ).fit(dtm)
        models[chosen] = lda

    best = models[chosen]
    terms: list[list[tuple[str, float]]] = []
    for row in best.components_:
        total = row.sum() or 1.0
        order = np.argsort(row)[::-1][:top_n]
        terms.append([(str(vocab[i]), round(float(row[i] / total), 5)) for i in order])

    topic_docs = best.transform(dtm)
    assignment = topic_docs.argmax(axis=1)
    if chosen not in largest:
        sizes = np.bincount(assignment, minlength=chosen)
        largest[chosen] = round(float(sizes.max()) / dtm.shape[0], 4)
    counts = [0] * chosen
    article_topics: list[dict] = []
    for row_idx, article in enumerate(kept_articles):
        topic = int(assignment[row_idx])
        counts[topic] += 1
        article_topics.append(
            {
                "url": article["url"],
                "title": article.get("title"),
                "published_at": article.get("published_at"),
                "topic": topic,
                "weight": round(float(topic_docs[row_idx, topic]), 4),
            }
        )

    return TopicModel(
        k=chosen,
        coherence=scores.get(chosen, 0.0),
        labels=[_label(t) for t in terms],
        terms=terms,
        article_topics=article_topics,
        article_counts=counts,
        scores=scores,
        spreads=spreads,
        largest=largest,
        vocab_size=int(len(vocab)),
        doc_count=int(dtm.shape[0]),
    )
