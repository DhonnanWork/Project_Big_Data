"""Domain dictionaries for Indonesian government news.

This file is the backbone of the rule-based extractor. It holds no opinions
about who currently holds which office — it only knows how institutions and
titles are *named*, so the pipeline can recognise them in text. Affiliations
between people and institutions are derived from the articles themselves, not
from a hardcoded table that would go stale.
"""

from __future__ import annotations

import re

# --------------------------------------------------------------------------
# Institutions  (entity type ORG)
# --------------------------------------------------------------------------
# Canonical spelling on the left, aliases on the right. Matching is
# longest-first on word boundaries, so "Kementerian Keuangan" wins over
# "Kementerian".
AGENCY_ALIASES: dict[str, tuple[str, ...]] = {
    # --- executive core ---------------------------------------------------
    "Presiden RI": ("Presiden RI", "Presiden Republik Indonesia"),
    "Wakil Presiden RI": ("Wakil Presiden RI", "Wakil Presiden Republik Indonesia"),
    "Istana Kepresidenan": (
        "Istana Kepresidenan", "Istana Negara", "Istana Merdeka", "Istana Bogor",
    ),
    "Sekretariat Negara": ("Sekretariat Negara", "Setneg"),
    "Sekretariat Kabinet": ("Sekretariat Kabinet", "Setkab"),
    "Kementerian Sekretariat Negara": ("Kementerian Sekretariat Negara",),
    # --- coordinating ministries -----------------------------------------
    "Kemenko Polkam": (
        "Kementerian Koordinator Bidang Politik dan Keamanan",
        "Kemenko Polkam", "Kemenko Polhukam",
        "Kementerian Koordinator Bidang Politik, Hukum dan Keamanan",
    ),
    "Kemenko Kumham Imipas": (
        "Kementerian Koordinator Bidang Hukum, HAM, Imigrasi dan Pemasyarakatan",
        "Kemenko Kumham Imipas",
    ),
    "Kemenko Perekonomian": (
        "Kementerian Koordinator Bidang Perekonomian", "Kemenko Perekonomian",
    ),
    "Kemenko PMK": (
        "Kementerian Koordinator Bidang Pembangunan Manusia dan Kebudayaan",
        "Kemenko PMK",
    ),
    "Kemenko Infrastruktur": (
        "Kementerian Koordinator Bidang Infrastruktur dan Pembangunan Kewilayahan",
        "Kemenko Infrastruktur",
    ),
    "Kemenko Pemberdayaan Masyarakat": (
        "Kementerian Koordinator Bidang Pemberdayaan Masyarakat",
        "Kemenko Pemberdayaan Masyarakat",
    ),
    # --- technical ministries --------------------------------------------
    "Kementerian Dalam Negeri": ("Kementerian Dalam Negeri", "Kemendagri"),
    "Kementerian Luar Negeri": ("Kementerian Luar Negeri", "Kemlu"),
    "Kementerian Pertahanan": ("Kementerian Pertahanan", "Kemenhan", "Kemhan"),
    "Kementerian Keuangan": ("Kementerian Keuangan", "Kemenkeu"),
    "Kementerian Agama": ("Kementerian Agama", "Kemenag"),
    "Kementerian Pendidikan Dasar dan Menengah": (
        "Kementerian Pendidikan Dasar dan Menengah", "Kemendikdasmen",
    ),
    "Kementerian Pendidikan Tinggi, Sains dan Teknologi": (
        "Kementerian Pendidikan Tinggi, Sains dan Teknologi", "Kemendiktisaintek",
    ),
    "Kementerian Kebudayaan": ("Kementerian Kebudayaan", "Kemenbud"),
    "Kementerian Kesehatan": ("Kementerian Kesehatan", "Kemenkes"),
    "Kementerian Sosial": ("Kementerian Sosial", "Kemensos"),
    "Kementerian Ketenagakerjaan": ("Kementerian Ketenagakerjaan", "Kemnaker"),
    "Kementerian Pelindungan Pekerja Migran Indonesia": (
        "Kementerian Pelindungan Pekerja Migran Indonesia", "Kemen P2MI",
    ),
    "Kementerian Perindustrian": ("Kementerian Perindustrian", "Kemenperin"),
    "Kementerian Perdagangan": ("Kementerian Perdagangan", "Kemendag"),
    "Kementerian Energi dan Sumber Daya Mineral": (
        "Kementerian Energi dan Sumber Daya Mineral", "Kementerian ESDM", "ESDM",
    ),
    "Kementerian Perhubungan": ("Kementerian Perhubungan", "Kemenhub"),
    "Kementerian Pekerjaan Umum": (
        "Kementerian Pekerjaan Umum", "Kementerian PU",
    ),
    "Kementerian Perumahan dan Kawasan Permukiman": (
        "Kementerian Perumahan dan Kawasan Permukiman", "PKP",
    ),
    "Kementerian Pertanian": ("Kementerian Pertanian", "Kementan"),
    "Kementerian Kehutanan": ("Kementerian Kehutanan",),
    "Kementerian Kelautan dan Perikanan": (
        "Kementerian Kelautan dan Perikanan", "KKP",
    ),
    "Kementerian Agraria dan Tata Ruang/BPN": (
        "Kementerian Agraria dan Tata Ruang", "ATR/BPN", "Kementerian ATR",
    ),
    "Kementerian Komunikasi dan Digital": (
        "Kementerian Komunikasi dan Digital", "Komdigi",
    ),
    "Kementerian Koperasi": ("Kementerian Koperasi", "Kemenkop"),
    "Kementerian Usaha Mikro, Kecil dan Menengah": (
        "Kementerian Usaha Mikro, Kecil dan Menengah", "Kementerian UMKM",
    ),
    "Kementerian Pariwisata": ("Kementerian Pariwisata", "Kemenpar"),
    "Kementerian Ekonomi Kreatif": ("Kementerian Ekonomi Kreatif",),
    "Kementerian Pemberdayaan Perempuan dan Perlindungan Anak": (
        "Kementerian Pemberdayaan Perempuan dan Perlindungan Anak", "Kemen PPPA",
    ),
    "Kementerian Pemuda dan Olahraga": (
        "Kementerian Pemuda dan Olahraga", "Kemenpora",
    ),
    "Kementerian Desa dan Pembangunan Daerah Tertinggal": (
        "Kementerian Desa dan Pembangunan Daerah Tertinggal", "Kemendes",
    ),
    "Kementerian Transmigrasi": ("Kementerian Transmigrasi", "Kementrans"),
    "Kementerian Perencanaan Pembangunan Nasional": (
        "Kementerian Perencanaan Pembangunan Nasional", "Bappenas",
    ),
    "Kementerian Pendayagunaan Aparatur Negara dan Reformasi Birokrasi": (
        "Kementerian Pendayagunaan Aparatur Negara dan Reformasi Birokrasi",
        "KemenPAN-RB", "Kemenpan RB", "PANRB",
    ),
    # --- legislature ------------------------------------------------------
    "MPR": ("MPR", "Majelis Permusyawaratan Rakyat", "MPR RI"),
    "DPR": ("DPR", "DPR RI", "Dewan Perwakilan Rakyat"),
    "DPD": ("DPD", "DPD RI", "Dewan Perwakilan Daerah"),
    "DPRD": ("DPRD", "DPRD Provinsi", "DPRD Kabupaten", "DPRD Kota"),
    "Parlemen": ("Parlemen",),
    # --- law enforcement & courts ----------------------------------------
    "KPK": ("KPK", "Komisi Pemberantasan Korupsi"),
    "Kejaksaan Agung": (
        "Kejaksaan Agung", "Kejagung", "Kejaksaan Agung RI", "Kejaksaan Negeri",
        "Kejaksaan Tinggi",
    ),
    "Polri": ("Polri", "Kepolisian Negara Republik Indonesia", "Mabes Polri"),
    "TNI": ("TNI", "Tentara Nasional Indonesia", "Mabes TNI"),
    "Kepolisian Daerah": ("Kepolisian Daerah", "Polda", "Polres", "Polsek"),
    "Mahkamah Konstitusi": ("Mahkamah Konstitusi", "MK"),
    "Mahkamah Agung": ("Mahkamah Agung", "MA RI"),
    "Komisi Yudisial": ("Komisi Yudisial", "KY"),
    # --- oversight & finance ---------------------------------------------
    "BPK": ("BPK", "Badan Pemeriksa Keuangan"),
    "BPKP": ("BPKP", "Badan Pengawasan Keuangan dan Pembangunan"),
    "Bank Indonesia": ("Bank Indonesia", "BI", "Bank Sentral"),
    "Otoritas Jasa Keuangan": ("Otoritas Jasa Keuangan", "OJK"),
    "Lembaga Penjamin Simpanan": ("Lembaga Penjamin Simpanan", "LPS"),
    "Komisi Nasional Hak Asasi Manusia": ("Komnas HAM",),
    "KPU": ("KPU", "Komisi Pemilihan Umum"),
    "Bawaslu": ("Bawaslu", "Badan Pengawas Pemilu"),
    # --- other state bodies ----------------------------------------------
    "BRIN": ("BRIN", "Badan Riset dan Inovasi Nasional"),
    "BMKG": ("BMKG", "Badan Meteorologi, Klimatologi dan Geofisika"),
    "BNPB": ("BNPB", "Badan Nasional Penanggulangan Bencana"),
    "BNPT": ("BNPT", "Badan Nasional Penanggulangan Terorisme"),
    "Basarnas": ("Basarnas", "Badan SAR Nasional"),
    "Bakamla": ("Bakamla", "Badan Keamanan Laut"),
    "Badan Gizi Nasional": ("Badan Gizi Nasional", "BGN"),
    "Danantara": ("Danantara", "Badan Pengelola Investasi Daya Anagata Nusantara"),
    "Bulog": ("Bulog", "Perum Bulog"),
    "Pertamina": ("Pertamina", "PT Pertamina"),
    "PLN": ("PLN", "PT PLN"),
    "KAI": ("KAI", "PT KAI", "Kereta Api Indonesia"),
    "BUMN": ("BUMN", "Badan Usaha Milik Negara", "Kementerian BUMN"),
    "BPJS Kesehatan": ("BPJS Kesehatan",),
    "BPJS Ketenagakerjaan": ("BPJS Ketenagakerjaan", "BPJS TK"),
    # --- regional government ---------------------------------------------
    "Pemerintah Pusat": ("Pemerintah Pusat",),
    "Pemerintah Provinsi": ("Pemerintah Provinsi", "Pemprov"),
    "Pemerintah Kabupaten": ("Pemerintah Kabupaten", "Pemkab"),
    "Pemerintah Kota": ("Pemerintah Kota", "Pemkot"),
    "Dewan Perwakilan Rakyat Daerah": ("Dewan Perwakilan Rakyat Daerah",),
    "APBN": ("APBN", "Anggaran Pendapatan dan Belanja Negara"),
    "APBD": ("APBD", "Anggaran Pendapatan dan Belanja Daerah"),
}

# Offices that are ministries: "Menteri Keuangan" <-> "Kementerian Keuangan".
MINISTRIES: tuple[str, ...] = (
    "Dalam Negeri", "Luar Negeri", "Pertahanan", "Keuangan", "Agama",
    "Pendidikan Dasar dan Menengah", "Pendidikan Tinggi, Sains dan Teknologi",
    "Kebudayaan", "Kesehatan", "Sosial", "Ketenagakerjaan",
    "Perindustrian", "Perdagangan", "Energi dan Sumber Daya Mineral",
    "Perhubungan", "Pekerjaan Umum", "Perumahan dan Kawasan Permukiman",
    "Pertanian", "Kehutanan", "Kelautan dan Perikanan",
    "Komunikasi dan Digital", "Koperasi", "Pariwisata", "Transmigrasi",
    "Pemuda dan Olahraga", "Ekonomi Kreatif",
)

# --------------------------------------------------------------------------
# Roles  (entity type PER, whenever a person name follows)
# --------------------------------------------------------------------------
ROLE_PATTERNS: tuple[str, ...] = (
    r"Presiden", r"Wakil Presiden", r"Wapres",
    r"Menteri(?: Koordinator| Menteri)?", r"Wakil Menteri", r"Wamen",
    r"Ketua Umum", r"Wakil Ketua Umum", r"Ketum", r"Ketua Harian",
    r"Ketua Fraksi", r"Ketua Badan", r"Ketua Panitia",
    r"Gubernur", r"Wakil Gubernur", r"Bupati", r"Wakil Bupati",
    r"Wali Kota", r"Wakil Wali Kota", r"Wakil WaliKota",
    r"Kapolri", r"Kapolda", r"Kapolres", r"Jaksa Agung", r"Jaksa Agung Muda",
    r"Irjen", r"Brigjen", r"Komjen", r"Kombes", r"AKBP", r"Kabareskrim",
    r"Kadiv", r"Kabid", r"Kapus", r"Karo",
    r"Ketua KPK", r"Wakil Ketua KPK", r"Ketua DPR", r"Ketua MPR",
    r"Ketua DPD", r"Wakil Ketua DPR", r"Ketua Komisi", r"Anggota DPR",
    r"Anggota DPRD", r"Anggota DPD", r"Panglima TNI", r"Kepala Staf",
    r"Kepala Badan", r"Kepala BIN", r"Kepala BNPT", r"Kepala BNPB",
    r"Sekretaris Jenderal", r"Sekjen", r"Dirjen", r"Direktur Jenderal",
    r"Ketua MPR", r"Ketua Mahkamah", r"Hakim Konstitusi",
    r"Juru Bicara", r"Staf Khusus", r"Staf Ahli", r"Dubes", r"Duta Besar",
)

# Explicit role -> institution pairs, for the common cases where the generic
# "Menteri X -> Kementerian X" rule does not apply.
ROLE_TO_ORG: dict[str, str] = {
    "presiden": "Presiden RI",
    "wakil presiden": "Wakil Presiden RI",
    "wapres": "Wakil Presiden RI",
    "kapolri": "Polri",
    "jaksa agung": "Kejaksaan Agung",
    "panglima tni": "TNI",
    "ketua kpk": "KPK",
    "ketua dpr": "DPR",
    "ketua mpr": "MPR",
    "ketua dpd": "DPD",
    "ketua mahkamah konstitusi": "Mahkamah Konstitusi",
    "gubernur": "Pemerintah Provinsi",
    "bupati": "Pemerintah Kabupaten",
    "wali kota": "Pemerintah Kota",
    "menteri keuangan": "Kementerian Keuangan",
    "menteri dalam negeri": "Kementerian Dalam Negeri",
    "menteri luar negeri": "Kementerian Luar Negeri",
    "menteri pertahanan": "Kementerian Pertahanan",
    "menteri agama": "Kementerian Agama",
    "menteri kesehatan": "Kementerian Kesehatan",
    "menteri sosial": "Kementerian Sosial",
    "menteri pertanian": "Kementerian Pertanian",
    "menteri perdagangan": "Kementerian Perdagangan",
    "menteri perhubungan": "Kementerian Perhubungan",
    "menteri ketenagakerjaan": "Kementerian Ketenagakerjaan",
    "menteri esdm": "Kementerian Energi dan Sumber Daya Mineral",
    "menteri energi dan sumber daya mineral": "Kementerian Energi dan Sumber Daya Mineral",
    "menteri bumn": "BUMN",
    "menteri pariwisata": "Kementerian Pariwisata",
    "menteri pendidikan dasar dan menengah": "Kementerian Pendidikan Dasar dan Menengah",
    "menteri pendidikan tinggi, sains dan teknologi": "Kementerian Pendidikan Tinggi, Sains dan Teknologi",
    "menteri komunikasi dan digital": "Kementerian Komunikasi dan Digital",
    "menteri koordinator bidang perekonomian": "Kemenko Perekonomian",
    "menko perekonomian": "Kemenko Perekonomian",
    "menteri koordinator bidang politik dan keamanan": "Kemenko Polkam",
    "menko polkam": "Kemenko Polkam",
}

# --------------------------------------------------------------------------
# Person seeds
# --------------------------------------------------------------------------
# Names only — this list exists so the extractor recognises prominent public
# figures even when an article mentions them without a title on first use.
# It deliberately asserts nothing about their position.
PERSON_SEEDS: tuple[str, ...] = (
    "Prabowo Subianto", "Gibran Rakabuming Raka", "Joko Widodo", "Jokowi",
    "Megawati Soekarnoputri", "Sri Mulyani", "Sri Mulyani Indrawati",
    "Airlangga Hartarto", "Bahlil Lahadalia", "Erick Thohir",
    "Agus Harimurti Yudhoyono", "Sjafrie Sjamsoeddin", "Sugiono",
    "Tito Karnavian", "Budi Gunawan", "Sanitiar Burhanuddin",
    "Nawawi Pomolango", "Setyo Budiyanto", "Hadi Tjahjanto",
    "Muhaimin Iskandar", "Sufmi Dasco Ahmad", "Puan Maharani",
    "Ahmad Muzani", "Meutya Hafid", "Zulkifli Hasan", "Dedi Mulyadi",
    "Ridwan Kamil", "Anies Baswedan", "Basuki Tjahaja Purnama",
    "Maruarar Sirait", "Rosan Roeslani", "Abdul Mu'ti",
    "Agus Gumiwang Kartasasmita", "Amran Sulaiman", "Sakti Wahyu Trenggono",
    "Raja Juli Antoni", "Maman Abdurrahman", "Nasaruddin Umar",
    "Natalius Pigai", "Yassierli", "Dito Ariotedjo", "Wihaji",
    "Prasetyo Hadi", "Budi Santoso", "Brian Yuliarto",
    "Teuku Riefky Harsya", "Arifatul Choiri Fauzi", "Rini Widyantini",
    "Fadli Zon", "Siti Nurbaya", "Susi Pudjiastuti", "Mahfud MD",
)

# --------------------------------------------------------------------------
# Locations  (entity type LOC)
# --------------------------------------------------------------------------
PROVINCES: tuple[str, ...] = (
    "Aceh", "Sumatera Utara", "Sumatera Barat", "Riau", "Kepulauan Riau",
    "Jambi", "Bengkulu", "Sumatera Selatan", "Kepulauan Bangka Belitung",
    "Lampung", "Banten", "DKI Jakarta", "Jawa Barat", "Jawa Tengah",
    "DI Yogyakarta", "Jawa Timur", "Bali", "Nusa Tenggara Barat",
    "Nusa Tenggara Timur", "Kalimantan Barat", "Kalimantan Tengah",
    "Kalimantan Selatan", "Kalimantan Timur", "Kalimantan Utara",
    "Sulawesi Utara", "Sulawesi Tengah", "Sulawesi Selatan",
    "Sulawesi Tenggara", "Gorontalo", "Sulawesi Barat", "Maluku",
    "Maluku Utara", "Papua", "Papua Barat", "Papua Selatan",
    "Papua Tengah", "Papua Pegunungan", "Papua Barat Daya",
)

CITIES: tuple[str, ...] = (
    "Jakarta", "Jakarta Pusat", "Jakarta Selatan", "Jakarta Barat",
    "Jakarta Timur", "Jakarta Utara", "Surabaya", "Bandung", "Medan",
    "Semarang", "Makassar", "Palembang", "Tangerang", "Depok", "Bekasi",
    "Bogor", "Yogyakarta", "Malang", "Denpasar", "Padang", "Pekanbaru",
    "Banjarmasin", "Balikpapan", "Samarinda", "Pontianak", "Manado",
    "Jayapura", "Ambon", "Mataram", "Kupang", "Batam", "Solo",
    "Surakarta", "Cimahi", "Tasikmalaya", "Serang", "Cilegon", "Kediri",
    "Jember", "Madiun", "Probolinggo", "Pasuruan", "Sidoarjo", "Gresik",
)

# Capitalised words that are never person names, so the capitalised-sequence
# heuristic does not mistake them for one.
NON_PERSON_WORDS: frozenset[str] = frozenset(
    {
        "RI", "NKRI", "Republik",
        "Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu",
        "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
        "Agustus", "September", "Oktober", "November", "Desember",
        "Indonesia", "Jakarta", "Tahun", "Bulan", "Hari", "Menurut",
        "Namun", "Selain", "Sementara", "Adapun", "Karena", "Sehingga",
        "Republik", "Negara", "Pemerintah", "Masyarakat", "Warga",
        "Pembangunan", "Perekonomian", "Nasional", "Daerah", "Pusat",
        "Rakyat", "Dewan", "Komisi", "Badan", "Lembaga", "Kementerian",
        "Pernyataan", "Keterangan", "Konferensi", "Pers", "Siaran",
        "Undang", "Peraturan", "Keputusan", "Program", "Kebijakan",
        # Headlines capitalise the whole clause. Without these, a title such as
        # "Presiden Prabowo Resmi Serahkan Dua ..." becomes a person called
        # "Prabowo Resmi Serahkan Dua" - and that junk name then makes the
        # alias merge ambiguous, so the real "Prabowo" never folds into
        # "Prabowo Subianto".
        "Resmi", "Terkait", "Kepada", "Serahkan", "Hasilkan", "Usulkan",
        "Usulan", "Turun", "Tangan", "Bantu", "Bongkar", "Tetapkan",
        "Gelar", "Minta", "Dukung", "Tolak", "Buka", "Tutup", "Ancam",
        "Janji", "Hadiri", "Kunjungi", "Resmikan", "Luncurkan", "Umumkan",
        "Pastikan", "Tegaskan", "Bakal", "Akan", "Segera", "Usai", "Soal",
        "Hingga", "Sampai", "Dua", "Tiga", "Empat", "Lima", "Juta",
        "Miliar", "Ribu", "Puluh", "Ratus", "Besar", "Kecil", "Baru",
        "Lama", "Mantan", "Calon", "Pilih", "Pilihan", "Menang", "Kalah",
        # More headline verbs. Each one below showed up in production as part
        # of a fake person: "Prabowo Lihat Barang Bukti", "Prabowo Kenang
        # Kapolri Pertama", "Prabowo Tingkatkan Kompetensi". Because the pile
        # of fake "Prabowo ..." names makes the alias merge ambiguous, the real
        # single-token "Prabowo" never folds into "Prabowo Subianto".
        "Akui", "Ceritakan", "Izinkan", "Kenang", "Lihat", "Sematkan",
        "Tingkatkan", "Beri", "Puji", "Sambut", "Tinjau", "Cek", "Pantau",
        "Evaluasi", "Rombak", "Lantik", "Angkat", "Copot", "Tunjuk",
        "Panggil", "Perintahkan", "Ajak", "Ingatkan", "Peringatkan",
        "Tekankan", "Serukan", "Kritik", "Bela", "Bantah", "Sangkal",
        "Klaim", "Tuding", "Laporkan", "Bebaskan", "Tangkap", "Tahan",
        "Periksa", "Selidiki", "Usut", "Tegur", "Pecat", "Ganti", "Pilih",
        "Setuju", "Menolak", "Mendukung", "Bicara", "Buka", "Tutup",
        # A title in the middle of a captured span is not part of the name.
        "Presiden", "Wakil", "Menteri", "Gubernur", "Bupati", "Wali",
        # police sub-unit titles and wire-service fragments that trail a name
        "AS", "Kabid", "Kabareskrim", "Kasat", "Kanit", "Kasi", "Kasubdit",
        "Dirkrimum", "Sumber", "Editor", "Penulis", "Foto", "Video",
        # province / city abbreviations that precede a name in headlines
        "Jateng", "Jabar", "Jatim", "Jakut", "Jaksel", "Jaktim", "Jakbar",
        "Jakpus", "Sumut", "Sumbar", "Sumsel", "Kaltim", "Kalsel", "Kalteng",
        "Kalbar", "Sulsel", "Sulut", "Sulteng", "Sultra", "Malut", "NTB",
        "NTT", "DIY", "DKI", "Babel", "Jateng",
    }
)

# --------------------------------------------------------------------------
# Quote / statement vocabulary
# --------------------------------------------------------------------------
# Reporting verbs, all inflections written out because Indonesian prefixes
# (me-, meN-) are irregular enough that a regex on the root is unreliable.
QUOTE_VERBS: tuple[str, ...] = (
    "kata", "ujar", "tegas", "ungkap", "jelas", "tutur", "terang", "beber",
    "imbuh", "pungkas", "tambah", "sebut", "akui", "tandas", "papar",
    "sambung", "ungkapkan", "menegaskan", "mengungkapkan", "menjelaskan",
    "menuturkan", "menerangkan", "membeberkan", "menambahkan",
    "menyebutkan", "mengakui", "memaparkan", "menyampaikan", "menekankan",
    "menegaskan", "mengatakan", "berkata", "menyatakan",
)

QUOTE_VERB_RE = re.compile(
    r"\b(?:"
    + "|".join(sorted(set(QUOTE_VERBS), key=len, reverse=True))
    + r")(?:nya)?\b",
    re.IGNORECASE,
)

# "...", “...”, ‘...’
QUOTE_SPAN_RE = re.compile(
    r"(?P<q>[\"“”‘’'])(?P<body>[^\"“”‘’']{15,600})(?P=q)"
)

# --------------------------------------------------------------------------
# What counts as government news
# --------------------------------------------------------------------------
# Strong signals: an article that names one of these is about the state even
# if nothing else matches. An article needs a weighted score of 2 to pass, so
# one strong hit (weight 2) is enough, while one weak hit (weight 1) is not.
STRONG_GOVERNMENT_KEYWORDS: tuple[str, ...] = (
    "Pemerintah", "Prabowo", "Kabinet", "Menteri", "Istana", "Kementerian",
    "Presiden", "Wakil Presiden", "Wapres", "DPR", "MPR", "DPD", "DPRD",
    "KPK", "Kejagung", "Kejaksaan", "Polri", "Kapolri", "TNI", "Panglima",
    "Gubernur", "Bupati", "Wali Kota", "Pemprov", "Pemkab", "Pemkot",
    "BPK", "OJK", "Bank Indonesia", "Perpres", "Perppu", "RUU",
    "Undang-Undang", "Anggaran", "APBN", "APBD",
)

GOVERNMENT_KEYWORDS: tuple[str, ...] = (
    # executive
    "Pemerintah", "Prabowo", "Kabinet", "Menteri", "Istana", "Kementerian",
    "Presiden", "Wakil Presiden", "Wapres", "Kebijakan", "Perpres",
    "Perppu", "APBN", "Anggaran", "Subsidi", "Program",
    # legislature & oversight
    "DPR", "DPR RI", "Komisi DPR", "Parlemen", "MPR", "DPD", "DPRD",
    "KPK", "Kejagung", "Kejaksaan", "BPK", "OJK", "Bank Indonesia",
    # security
    "Polri", "Kapolri", "TNI", "Panglima", "Keamanan",
    # regional
    "Gubernur", "Bupati", "Wali Kota", "Pemprov", "Pemkab", "Pemkot",
    # governance topics
    "Regulasi", "RUU", "Undang-Undang", "Korupsi", "Gratifikasi",
    "Pemilu", "Pilkada", "Demokrasi", "Birokrasi", "Reformasi",
)

GOVERNMENT_SECTIONS = frozenset(
    {"nasional", "politik", "ekonomi", "news", "investigasi", "opini"}
)
