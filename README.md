# Pemetaan Aktor & Pernyataan Pejabat Publik di tvOneNews.com

Project Akhir — Teknologi Big Data, Kelompok 7.

A batch pipeline that turns tvOneNews article text into a structured map of
**who said what**: which public officials and institutions are quoted, what
they actually said, and which institution each speaker belongs to.

Everything here runs: real crawl, real Airflow, real PostgreSQL, real dashboard.

---

## 1. Latar belakang

Portal berita nasional memproduksi ratusan artikel per hari. Artikelnya kaya
kutipan resmi pejabat, tapi teksnya tidak terstruktur, sehingga untuk melacak
"respons pemerintah terhadap isu X" seorang analis harus membaca ratusan
artikel manual. Analisis media konvensional (word cloud) juga tidak bisa
menjawab pertanyaan yang paling penting: **siapa** pejabatnya, **dari lembaga
mana**, dan **apa** kalimat persisnya.

Pipeline ini menjawab tiga hal itu secara otomatis dan terjadwal.

## 2. Arsitektur

```
tvOneNews  ──►  Airflow DAG (8 task)  ──►  PostgreSQL  ──►  Streamlit
 section            crawl                   bronze            dashboard
 indexes            → clean                 silver
                    → NER + quote           gold
```

### Teknologi

| Lapisan | Teknologi | Fungsi |
|---|---|---|
| Crawling & ingestion | Python, `requests`, `BeautifulSoup4` | Ambil artikel + metadata dari halaman indeks dan halaman detail |
| Orkestrasi | Apache Airflow 3.3.2 | Jadwal harian, retry, timeout, lineage tiap task |
| Pemrosesan NLP | Python murni (regex + gazetteer), `transformers` opsional | NER, ekstraksi kutipan, ekstraksi penutur |
| Data warehouse | PostgreSQL 17 (3 database) | bronze / silver / gold |
| Visualisasi | Streamlit, Plotly, PyVis | Bar chart, tabel kutipan, network graph |

Batasan tugas dipatuhi: **scraping hanya memakai `requests` + `BeautifulSoup`**
(tanpa Selenium/Playwright/proxy). Model transformer tidak dipakai di jalur
scraping, hanya di lapisan analisis, dan sifatnya opsional.

## 3. Perancangan data warehouse

Tiga database terpisah, bukan tiga schema, karena tiap lapisan punya siklus
hidup berbeda: bronze tidak boleh berubah, gold dibangun ulang tiap run.
Memisahkannya membuat join lintas lapisan tidak mungkin dilakukan tanpa sengaja.

| Tier | Database | Sifat | Isi |
|---|---|---|---|
| Bronze | `bronze` (port 5001) | append-only, mentah | `articles_raw`, `crawl_run` |
| Silver | `silver` (port 5002) | bersih, idempoten | `articles`, `entities`, `quotes` |
| Gold | `gold` (port 5003) | dimensi + mart, dibangun ulang | `dim_actor`, `fact_quote`, `fact_mention`, 3 mart |

### Skema

**Bronze** — satu baris per artikel persis seperti yang dilihat crawler.
Menyimpan `url_hash` unik supaya artikel yang sama tidak masuk dua kali.

```
crawl_run(run_id PK, started_at, finished_at, urls_found, articles_fetched,
          articles_skipped, government_hits, status, notes)
articles_raw(id, run_id, url, url_hash UNIQUE, article_id, title, category,
             author, published_date, content, body_chars, is_government,
             source, crawled_at, ingested_at)
```

**Silver** — teks dinormalisasi, tanggal jadi `timestamptz`, entitas dan
kutipan sudah diekstrak.

```
articles(id, url_hash UNIQUE, url, title, category, author, published_at,
         content, content_hash, word_count, is_government, run_id, processed_at)
entities(id, article_id FK, entity_text, entity_canonical, entity_type
         CHECK IN (PER,ORG,LOC), method, char_start, char_end)
quotes(id, article_id FK, quote_text, reporting_verb, speaker_name,
       speaker_org, method, char_start, char_end)
```

**Gold** — star schema yang dibaca dashboard. Grain: satu baris `dim_actor`
per aktor unik, satu baris `fact_quote` per kutipan, satu baris `fact_mention`
per pasangan (aktor, artikel).

```
dim_actor(actor_id, actor_name, actor_type PER/ORG, primary_org,
          first_seen, last_seen)
fact_quote(quote_id, actor_id, article_url, quote_text, reporting_verb,
           method, published_at)
fact_mention(actor_id, article_url, published_at, mention_count)
mart_actor_ranking(actor_id, quote_count, article_count, rank_quotes, rank_articles)
mart_actor_org_network(source_actor, target_org, weight)
mart_daily_volume(published_date, article_count, government_count, quote_count)
```

Mart dihitung di warehouse, bukan di dashboard, supaya definisi "paling sering
dikutip" hanya ada di satu tempat dan dashboard tidak melakukan agregasi.

## 4. Pipeline dan DAG

**Jumlah DAG: 1.** Delapan task, karena tahapannya berurutan secara alami dan
satu DAG membuat lineage mudah dibaca di graph view.

```
crawl_tvone ──► load_bronze ──► build_silver ──┬──► extract_entities ──┐
                                               └──► extract_quotes  ───┴──► build_gold ──► build_topics ──► validate
```

| Task | Yang dikerjakan | Tulis ke |
|---|---|---|
| `crawl_tvone` | Baca 19 halaman indeks, kumpulkan URL, ambil tiap artikel dengan jeda 2 detik, simpan ke staging JSON | `data/staging/` |
| `load_bronze` | Masukkan artikel mentah, catat statistik run | bronze |
| `build_silver` | Normalisasi teks, parse tanggal, hitung word count, upsert | silver |
| `extract_entities` | NER: PER / ORG / LOC | silver.entities |
| `extract_quotes` | Ekstraksi kutipan + penutur + afiliasi | silver.quotes |
| `build_gold` | Bangun ulang dim + fact + mart | gold |
| `build_topics` | LDA atas artikel pemerintahan, pilih k, tulis mart topik | gold |
| `validate` | Gagalkan run kalau ada lapisan kosong | — |

Jadwal: `0 3 * * *` (03.00 WIB, setelah siklus berita hari itu tutup),
`catchup=False`, `max_active_runs=1`, retry 2× dengan jeda 5 menit.

Dua task ekstraksi berjalan paralel setelah `build_silver`, karena keduanya
hanya membaca artikel dan tidak saling bergantung.

## 5. Metode analisis

### 5.1 NER — tiga strategi berlapis

Urutannya sengaja dari yang paling pasti ke yang paling longgar, dan hasil
terpanjang menang saat dua kandidat bertumpang tindih.

1. **Gazetteer** (`include/gazetteer.py`) — nama kementerian, lembaga negara,
   provinsi, dan kota. Akronim pendek seperti `MA`, `MK`, `BI` hanya cocok
   kalau huruf kapital semua, supaya tidak salah tangkap di tengah kata.
2. **Aturan pola** — `Menteri Keuangan Sri Mulyani` menghasilkan PER
   `Sri Mulyani` dengan petunjuk afiliasi dari portofolio `Keuangan`.
   Pangkat (`Irjen`, `Komjen`) dibuang dari awal nama, jadi
   `Irjen Slamet Uliandi` menjadi PER `Slamet Uliandi`.
3. **Seed names** — daftar nama tokoh publik, untuk sebutan tanpa jabatan.
   Daftar ini hanya berisi **nama**, tidak berisi klaim jabatan, supaya tidak
   basi ketika kabinet berubah.

### 5.2 Ekstraksi kutipan dan penutur

Untuk setiap paragraf:

1. Pasangkan tanda kutip **per paragraf**, bukan per dokumen. Satu tanda kutip
   nyasar di judul (`"One Piece"`) akan menggeser seluruh pasangan setelahnya
   dan mengubah narasi menjadi kutipan palsu.
2. Tangani **kutipan bersarang** — slogan di dalam kutipan
   (`...bertuliskan "Sadar Dipalak, Sadar Dibakar"..., ungkap Asep`). Pasangan
   terluar diambil lebih dulu kalau teks setelahnya adalah kata kerja pelapor.
3. Cari penutur dengan empat tingkat, berhenti di yang pertama berhasil:

| Tingkat | Pola | Contoh |
|---|---|---|
| `post_quote` | kutipan, kata kerja, nama | `"..." ujar Sri Mulyani.` |
| `apposition` | kata kerja, jabatan, koma, nama | `"..." kata Kabareskrim Polri, Komjen Pol. Asep Safrudin.` |
| `pre_quote` | nama, kata kerja, kutipan | `Sri Mulyani menegaskan, "..."` |
| `proximity` | orang terdekat di paragraf yang sama | — |
| `anaphora` | `ujarnya` / `jelasnya` / `dia` | hanya kalau tepat **satu** kandidat orang di 600 karakter sebelumnya |

Tingkat `anaphora` sengaja dibuat konservatif: kalau ada dua orang atau lebih
di sekitar, penutur dibiarkan kosong. **Kutipan tanpa penutur lebih baik
daripada kutipan yang salah penutur** — untuk proyek yang isinya memetakan
siapa mengatakan apa, atribusi keliru adalah kegagalan yang paling mahal.

Setiap kutipan menyimpan `method`, jadi kualitas atribusi bisa diaudit dan
dibandingkan per metode, bukan disembunyikan di balik satu angka.

### 5.3 Catatan jujur soal IndoBERT

Di slide disebutkan IndoBERT. Yang benar: **IndoBERT bukan model NER siap
pakai** — ia model bahasa dasar. NER butuh checkpoint yang sudah di-fine-tune.
Yang dipakai di sini:

- **Jalur utama (default DAG):** regex + gazetteer. Tanpa model, tanpa GPU,
  deterministik, bisa dijalankan di scheduler container yang kecil.
- **Jalur opsional:** `scripts/run_transformer_ner.py` memakai
  `cahya/bert-base-indonesian-NER` (BERT Indonesia yang sudah di-fine-tune
  untuk NER) dan menulis hasilnya ke `silver.entities` dengan
  `method = 'transformer'`.

Keduanya disimpan terpisah justru supaya bisa dibandingkan, bukan supaya yang
satu menutupi yang lain. Karena torch + checkpoint berukuran gigabyte, jalur
ini tidak dimasukkan ke DAG harian dan dijalankan manual di host.

### 5.4 Pemodelan topik (LDA)

Topik dihitung dari **isi artikel**, bukan dari label kanal tvOneNews. Inputnya
`silver.articles` dengan `is_government`, karena gold tidak menyimpan badan
artikel — yang ditulis balik ke gold hanya hasilnya (topik per URL, kata kunci,
dan sweep pemilihan k).

Pipeline teksnya sengaja sederhana dan tanpa dependensi baru:

1. Lowercase, buang URL, angka, dan tanda baca; token minimal 4 huruf.
2. Buang stopword bahasa Indonesia **plus** kata kerja pelapor (`ujar`,
   `menegaskan`, `menurut`) dan kata generik yang muncul di semua topik
   (`indonesia`, `pemerintah`, `masyarakat`). Tanpa daftar terakhir ini, LDA
   membentuk satu topik keranjang sampah berisi 132 artikel.
3. Judul diulang sekali, lalu `CountVectorizer(min_df=3, max_df=0.55)`.
4. LDA (`sklearn`, batch, 20 iterasi) untuk setiap k dalam 3..9, **tiga seed
   per k**, lalu coherence NPMI dihitung per topik.

**Cara memilih k.** Coherence antar-seed tidak stabil: k yang sama bisa
bergerak 0,1 hanya karena seed. Karena itu setiap k dinilai dengan **skor
pesimis = rata-rata − sebaran**, yaitu coherence yang masih dicapai kalau
seed-nya kurang beruntung. Ini batas bawah satu simpangan baku, bukan angka
yang dicari-cari supaya hasilnya bagus.

Coherence punya satu cacat: ia bisa dimenangkan dengan menumpuk hampir semua
artikel ke satu topik. Di korpus 30 November, skor terbaik justru milik model
4 topik yang topik terbesarnya memuat 45% dokumen — itu label genre, bukan isu.
Karena itu kandidat yang topik terbesarnya melebihi **40%** disingkirkan lebih
dulu, baru skor pesimis menentukan. Di korpus 1 Desember aturan itu menyingkirkan
k=3 (topik terbesar 45,9%) walaupun skor mentahnya tidak buruk; k=8 menang dengan
maupun tanpa aturan ini (0,140 vs 0,063 untuk k=4), jadi aturan ini jaring
pengaman, bukan penentu hasil. Ketiga angka (coherence, spread, `largest_share`)
ditulis ke `mart_topic_model`, sehingga pilihan k bisa diperiksa ulang, bukan
sekadar dipercaya.

Yang **tidak** dipakai, dan alasannya:

| Percobaan | Hasil | Keputusan |
|---|---|---|
| Hanya lede (600 karakter pertama) | coherence ~0,02 | ditolak — lede isinya dateline dan atribusi |
| Buang nama aktor dari teks | coherence turun ~0,02 | ditolak — nama justru sinyal topik |
| Stemming Sastrawi | butuh dependensi + kamus | tidak dipakai; batasannya dicatat |

Batasannya nyata: artikel berita pendek, tanpa stemming, dan banyak kutipan
yang tidak nyambung dengan isu paragrafnya. Topiknya karena itu **kasar** —
cukup untuk menunjukkan isu besar (hukum, ekonomi, tata kelola daerah), tidak
cukup untuk taksonomi berita yang rapi. Dashboard dan deck menampilkan kata
kunci tiap topik apa adanya supaya pembaca bisa menilai sendiri.

### 5.5 Sentimen per artikel (di luar DAG)

Nada tiap artikel dinilai dengan
`w11wo/indonesian-roberta-base-sentiment-classifier` — RoBERTa 125 juta
parameter, tiga kelas (positif, netral, negatif). Ini satu-satunya bagian
proyek yang **tidak** dijalankan Airflow: bobotnya ~500 MB dan butuh PyTorch
~2 GB, sementara image scheduler sengaja hanya berisi scikit-learn. Hasilnya
juga tidak berubah setiap hari, jadi cukup dijalankan sekali dari laptop:

```bash
~/venv/bin/jupyter lab          # kernel python3 = ~/venv
# buka notebooks/sentiment_per_article.ipynb, Run All
```

Cara menangani teks yang lebih panjang dari 512 token:

1. **Judul diulang sekali** di depan isi. Di berita Indonesia judul memuat inti
   peristiwanya; tanpa judul, sinyal nada bergantung pada lede yang isinya
   sering hanya dateline.
2. **Jendela 510 token dengan overlap 64.** Tanpa overlap, kalimat yang
   terpotong tepat di batas jendela bisa kehilangan kata penentu seperti
   `tidak` atau `gagal`.
3. **Probabilitas dirata-rata antar jendela**, label = kelas tertinggi. Rata-rata
   dipilih supaya satu paragraf bernada keras tidak mendominasi seluruh artikel.

Yang disimpan bukan hanya label: `p_positive`, `p_neutral`, `p_negative`,
`confidence`, `n_chunks`, dan nama model ada di `fact_article_sentiment`.
Dengan begitu nada tiap artikel bisa diperiksa dan dihitung ulang tanpa
menjalankan model lagi, dan penggantian model di masa depan bisa dibandingkan.

Batasannya: model dilatih di **SmSA** — komentar media sosial dan ulasan
produk, bukan berita. Register formal dibaca "netral" lebih sering, jadi angka
netral yang tinggi sebagian adalah sifat model, bukan hanya sifat korpus. Karena
tidak ada label emas, tidak ada angka akurasi; penggantinya adalah contoh
artikel paling ekstrem di bagian 6 notebook yang bisa dibaca sendiri.

## 6. Visualisasi

Dashboard Streamlit (`dashboard/app.py`) membaca **hanya dari gold**:

1. **KPI** — jumlah artikel, kutipan, aktor, dan persentase kutipan yang
   berhasil diatribusikan.
2. **Horizontal bar chart** — 10 aktor paling sering dikutip, dibedakan warna
   untuk pejabat (PER) dan instansi (ORG).
3. **Tabel kutipan interaktif** — bukti nyata hasil ekstraksi, bisa difilter
   per penutur, per instansi, dan dicari berdasarkan teks kutipan.
4. **Network graph (PyVis)** — jejaring aktor ↔ instansi; tebal garis
   mengikuti jumlah kutipan.
5. **Topik pemberitaan (LDA)** — distribusi artikel per topik, kata kunci tiap
   topik, aktor yang muncul di topik terpilih, dan expander berisi sweep k.
6. **Nada pemberitaan (sentimen)** — porsi positif/netral/negatif, tren per
   bulan, tabel per artikel (bisa difilter per nada, kanal, dan flag
   pemerintahan), unduhan CSV, serta contoh paling ekstrem per nada. Datanya
   dari `fact_article_sentiment`, yang diisi notebook di §5.5 — bukan DAG.
7. **Volume pemberitaan harian** — artikel vs artikel pemerintahan vs kutipan.

Dashboard berjalan sebagai service di `docker-compose.yml`, jadi
`docker compose up -d` sudah cukup. Port-nya di-publish ke `127.0.0.1:8501`
saja (bukan `0.0.0.0`): dashboard ini tanpa autentikasi, dan mengikat semua
antarmuka berarti ikut terbuka lewat IP VPN kalau VPN-nya aktif.

## 7. Cara menjalankan

Satu perintah, aman diulang, dan **tidak** membuat database baru kalau stack
sudah ada:

```bash
cd Project
bash run.sh                 # nyalakan, pulihkan dump kalau warehouse kosong
bash run.sh --crawl         # sekalian trigger crawl baru
bash run.sh --reset         # hapus volume dulu (minta konfirmasi "hapus")
```

Di Windows, tidak perlu WSL dan tidak perlu bash:

```
run-windows.cmd            klik dua kali
.\run-windows.ps1          atau dari PowerShell
.\run-windows.ps1 -Crawl   sekalian ambil artikel baru
```

`run-windows.cmd` cuma pembungkus yang menjalankan `run-windows.ps1` dengan
ExecutionPolicy bypass, supaya setting PowerShell di mesin itu tidak perlu
diubah. Butuh Docker Desktop; backend WSL2 maupun Hyper-V sama-sama bisa.

`docker compose up -d` polos **juga sudah aman di Windows**: nama file staging
dan folder log dibersihkan di kode (`config.staging_path()`,
`AIRFLOW__LOGGING__LOG_FILENAME_TEMPLATE`), jadi tidak ada lagi `:` yang
ditolak NTFS. Langkah manual, tabel masalah-dan-solusi, dan cara mengisi
database dari dump ada di **[WINDOWS.md](WINDOWS.md)**.

`docker-compose.windows.yml` sekarang **opsional**. Isinya memindahkan `data/`
dan `logs/` dari bind mount ke **volume Docker** agar lebih cepat di Windows
(9p/drvfs lambat). Sebelum nama file dibersihkan, file ini wajib, karena NTFS
menolak karakter `:` dan dua hal ini menghasilkannya:
`crawl_scheduled__2026-12-01T20:00:00+00:00.json` (crawler) serta folder log
`run_id=scheduled__.../` (Airflow). Volume Docker berada di filesystem Linux di
dalam VM Docker Desktop, jadi aman. Konsekuensinya: di Windows, file staging
tidak terlihat di folder proyek — datanya tetap sampai ke bronze seperti biasa.

Langkah manual, kalau lebih suka mengendalikan sendiri:

```bash
cd ~/mikochi/work/Big_Data/Project

# 1. nyalakan Airflow + 3 database warehouse + dashboard
docker compose up -d

# 2. buka Airflow, unpause DAG-nya, lalu trigger
#    http://localhost:8085   (airflow / airflow)

# 3. buka dashboard
#    http://127.0.0.1:8501
```

Tiga hal yang perlu diketahui soal cara ini:

- **Pertama kali** `docker compose up` akan membangun image dashboard
  (`dashboard/Dockerfile`, ~1 menit). Setelah itu pakai cache.
- **Dashboard ikut compose**, tapi port-nya di-publish ke `127.0.0.1:8501`
  saja. Container-nya tetap listen di `0.0.0.0` — itu yang membuat mapping
  port bekerja — sementara dari luar laptop tidak ada yang terbuka.
- **Jangan pakai `docker compose down -v`.** Flag `-v` menghapus volume, dan
  volume itulah yang menyimpan artikel serta riwayat run Airflow. `down`
  tanpa `-v` aman.

`scripts/run_dashboard.sh` masih ada untuk menjalankan dashboard dari venv host
(tanpa Docker), misalnya saat mengubah `app.py` dan tidak ingin rebuild image.

Menjalankan tahapan tanpa Airflow (berguna saat iterasi):

```bash
./scripts/run_local.sh
```

Menjalankan satu tahap saja:

```bash
PYTHONPATH=include RUN_MODE=host python3 -m tasks silver
```

Menjalankan analisis sentimen (butuh `~/venv`, bukan image Docker):

```bash
~/venv/bin/jupyter lab
# notebooks/sentiment_per_article.ipynb -> Run All
# hasilnya masuk gold.fact_article_sentiment (2.036 baris, ~100 detik di GPU)
```

Menghitung ulang topik saja, tanpa crawl:

```bash
docker compose exec airflow-scheduler python -c "import tasks; print(tasks.build_topics())"
```

## 8. Hasil

Dijalankan penuh di laptop (Airflow + 3 database + dashboard dalam Docker),
1 Desember 2026. Kedelapan task berstatus `success`.

| Metrik | Nilai |
|---|---|
| Artikel masuk bronze | 813 |
| Artikel terklasifikasi pemerintahan (masuk gold) | 536 (66%) |
| Rentang tanggal terbit | 30 April – 30 November 2026 |
| Entitas PER / ORG / LOC (lingkup gold) | 580 / 660 / 1.114 |
| Kutipan diekstrak (lingkup gold) | 1.187 |
| Kutipan dengan penutur teridentifikasi | 574 (48,4%) |
| Aktor di `dim_actor` | 560 (488 orang, 72 instansi) |
| Relasi aktor–instansi | 74 |
| Topik LDA | 8 topik dari 536 artikel |

Silver menyimpan seluruh korpus (813 artikel, 1.704 kutipan); **gold hanya
berisi artikel yang lolos filter pemerintahan**. Pemisahan ini yang membuat
filter bisa diaudit: kalau klasifikasinya salah, artikel yang tersaring masih
ada di silver untuk diperiksa, tidak hilang.

Asal atribusi penutur:

| Metode | Kutipan | Porsi dari yang teratribusi |
|---|---|---|
| `post_quote` (`"..." ujar X`) | 480 | 84% |
| `anaphora` (`ujarnya`, `dia`) | 55 | 10% |
| `proximity` (orang terdekat) | 31 | 5% |
| `apposition` (`..., kata Jabatan, Nama`) | 6 | 1% |
| `pre_quote` (`X menegaskan, "..."`) | 2 | <1% |
| `unresolved` (penutur tidak jelas) | 613 | — |

Lima aktor paling sering dikutip: `Prabowo Subianto` (53 kutipan di 91
artikel), `Asep` (21), `Trunoyudo Wisnu Andiko` (12), `Suyudi Ario Seto` (10),
`Dekananto` (7). Instansi yang paling sering muncul: `Polri` (93 artikel),
`Kepolisian Daerah` (88), `DPR` (47), `TNI` (30).

`Asep` sengaja tetap sendiri: ada lebih dari satu tokoh bernama depan Asep di
korpus, jadi menggabungkannya ke salah satu nama lengkap berarti menebak.

Delapan topik dari 536 artikel pemerintahan (k dipilih otomatis, lihat §5.4):

| Topik | Kata kunci | Artikel | Porsi |
|---|---|---|---|
| 1 | guru · jawa · persen | 100 | 18,7% |
| 2 | ekonomi · usaha · lingkungan | 93 | 17,4% |
| 3 | korban · anak · malang | 91 | 17,0% |
| 4 | presiden · partai · prabowo | 71 | 13,3% |
| 5 | hukum · undang · pidana | 57 | 10,6% |
| 6 | polri · tersangka · prabowo | 51 | 9,5% |
| 7 | warga · wilayah · hujan | 41 | 7,7% |
| 8 | hubungan · huang · kepolisian | 32 | 6,0% |

Topiknya masih kasar — artikel berita pendek dan tanpa stemming membuat LDA
sulit memisahkan isu yang bertumpuk dalam satu artikel. Tapi tidak ada lagi
topik keranjang sampah: yang terbesar 18,7%, bukan 45% seperti sebelum ada
batas keseimbangan.

### Sentimen (18 Desember 2026)

Setelah korpus bertambah ke **2.036 artikel** (30 April – 17 Desember),
sentimen dihitung untuk seluruh isi silver, bukan hanya yang lolos filter
pemerintahan:

| Nada | Artikel | Porsi | Rata-rata confidence |
|---|---|---|---|
| netral | 1.357 | 66,7% | 0,873 |
| positif | 454 | 22,3% | 0,828 |
| negatif | 225 | 11,1% | 0,746 |

Artikel yang flag pemerintahaannya menyala (`is_government`, skor kata kunci
≥ 2 — 1.360 artikel) sedikit lebih netral daripada sisanya (70,7% vs 58,6%)
dan lebih sedikit negatif (9,3% vs 14,5%). Selisihnya kecil. Yang bisa
dikatakan hanya bahwa nada teksnya berbeda tipis, bukan bahwa pemberitaannya
berpihak — flag itu sendiri hanya hitungan kata kunci lembaga, bukan penilaian
editorial.

**Idempotensi, dibuktikan oleh jadwalnya sendiri.** Run harian 03.00 WIB
berjalan tanpa intervensi; lima run terakhir menambah 127, 74, 87, 32, dan 69
artikel baru, sedangkan ratusan URL lain dilewati karena `url_hash` sudah ada
di bronze.
Deck presentasi dibangun ulang dari gold setelah run terakhir, sehingga
angkanya ikut berubah.

**Catatan angka.** Angka di atas bergerak setiap kali DAG jalan. Karena README
dan deck sama-sama membaca gudang data pada waktu yang berbeda, keduanya bisa
berbeda tipis; yang otoritatif selalu isi gold.

## 9. Struktur folder

```
Project/
├── docker-compose.yml        Airflow + bronze/silver/gold + dashboard
├── .env                      kredensial lokal + setelan crawler
├── dags/tvone_pipeline.py    definisi DAG (8 task)
├── include/
│   ├── config.py             path, koneksi, target crawl
│   ├── db.py                 helper psycopg2
│   ├── crawler.py            crawl + parse halaman tvOneNews
│   ├── cleaner.py            normalisasi teks & tanggal
│   ├── gazetteer.py          kamus lembaga, jabatan, lokasi, kata kerja kutipan
│   ├── ner.py                ekstraksi PER / ORG / LOC
│   ├── quotes.py             ekstraksi kutipan + penutur
│   ├── topics.py             LDA, coherence NPMI, pemilihan k
│   └── tasks.py              8 task DAG
├── sql/{bronze,silver,gold}_ddl.sql
├── dashboard/
│   ├── app.py                Streamlit
│   ├── Dockerfile            image dashboard (python-slim + 5 paket)
│   └── requirements.txt
├── deck/
│   ├── make_figures.py       grafik hasil langsung dari gudang data
│   ├── build_deck.py         menyusun slide + menggabung ke PDF asli
│   ├── figures/              PNG hasil generate
│   └── hasil_slides.pptx     13 slide baru, bisa diedit/di-restyle
├── scripts/
│   ├── run_local.sh
│   ├── run_dashboard.sh         dashboard dari venv host (tanpa Docker)
│   ├── run_transformer_ner.py   lapisan IndoBERT opsional
│   └── probe_extract.py         cek kualitas ekstraksi tanpa database
├── notebooks/
│   └── sentiment_per_article.ipynb   sentimen per artikel (jalan di ~/venv)
└── data/staging/             JSON mentah per run
```

## 10. Presentasi

Dua berkas di root project:

- `Presentasi_Final_Kelompok_7.pdf` — 23 halaman. Sembilan halaman desain asli,
  13 halaman hasil baru, ditutup halaman "Thank You" asli.
- `deck/hasil_slides.pptx` — 13 halaman baru saja, untuk di-restyle di Canva
  kalau ingin disamakan persis dengan tema aslinya.

Angka di slide **tidak ditulis tangan**. `deck/make_figures.py` membaca gold dan
menggambar grafiknya, `deck/build_deck.py` membaca gold lagi untuk KPI dan tabel
kutipan. Jadi kalau pipeline dijalankan ulang dengan data baru:

```bash
GOLD_HOST=localhost ./.venv/bin/python deck/make_figures.py
GOLD_HOST=localhost ./.venv/bin/python deck/build_deck.py
```

…presentasinya ikut diperbarui, termasuk persentase atribusi dan daftar aktor.
Ini juga alasan deck bisa berbeda tipis dari README kalau datanya berubah:
keduanya membaca sumber yang sama pada waktu yang berbeda.

## 11. Batasan

- **Cakupan.** Yang diambil hanya artikel yang muncul di halaman indeks saat
  pipeline jalan. Ini arsip bergulir, bukan arsip historis penuh.
- **Atribusi penutur.** Recall-nya tidak 100%. Banyak berita memakai `kata dia`
  tanpa menyebut nama di paragraf yang sama; kalau kandidatnya ambigu,
  penutur dibiarkan kosong.
- **Afiliasi.** Ditentukan dari kedekatan posisi nama orang dan nama lembaga di
  dalam artikel, bukan dari tabel jabatan resmi. Untuk pejabat yang pindah
  kementerian, hasilnya mengikuti teks berita, bukan data terkini.
- **Alias.** Tokoh yang disebut dengan inisial (`OSO`) tercatat sebagai `OSO`,
  tidak digabung otomatis dengan nama lengkapnya.
- **Topik LDA.** Kasar dan tidak stabil kalau di-tuning ulang: coherence
  antar-seed bisa bergerak 0,1 untuk k yang sama. Karena itu k dipilih dengan
  skor pesimis dan seluruh sweep disimpan, bukan diklaim sebagai optimum.
  Tanpa stemming, `pemerintah` dan `pemerintahan` tetap dua kata berbeda.
- **Sopan santun crawl.** Satu permintaan pada satu waktu, jeda 2 detik, dan
  tidak ada retry untuk 403/429 — dinding tetap dinding, bukan tantangan.
