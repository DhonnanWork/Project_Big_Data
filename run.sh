#!/usr/bin/env bash
# =============================================================================
# run.sh — nyalakan seluruh proyek dengan satu perintah.
#
#   bash run.sh              # nyalakan stack, pulihkan data kalau kosong
#   bash run.sh --crawl      # sama, lalu trigger crawl baru dari tvOneNews
#   bash run.sh --reset      # HAPUS volume dulu, mulai dari nol (minta konfirmasi)
#
# Aman dijalankan berulang: kalau stack sudah hidup, skrip tidak merusak apa pun.
# Butuh: Docker + Docker Compose v2. Di Windows: jalankan di dalam WSL (Ubuntu),
# BUKAN dari drive NTFS — lihat bagian "PENTING" di bawah.
# =============================================================================
set -Eeuo pipefail

DO_CRAWL=0
DO_RESET=0
for arg in "$@"; do
    case "$arg" in
        --crawl) DO_CRAWL=1 ;;
        --reset) DO_RESET=1 ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) echo "argumen tidak dikenal: $arg (pakai --crawl / --reset / --help)"; exit 2 ;;
    esac
done

LOG="$PWD/run-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
STEP="persiapan"
say() { printf '\n\033[1m== %s\033[0m\n' "$*"; }
ok()  { printf '   [ok] %s\n' "$*"; }
bad() { printf '   [!!] %s\n' "$*"; }

on_error() {
    local code=$?
    printf '\n\033[1m================ GAGAL ================\033[0m\n'
    printf 'Langkah : %s\n' "$STEP"
    printf 'Exit    : %s\n' "$code"
    printf 'Log     : %s\n' "$LOG"
    printf '\n--- diagnosa otomatis (salin bagian ini kalau minta bantuan) ---\n'
    docker compose ps -a 2>&1 | head -20 || true
    for svc in postgres bronze silver gold airflow-init airflow-apiserver airflow-scheduler dashboard; do
        printf '\n--- %s (20 baris terakhir) ---\n' "$svc"
        docker compose logs --tail=20 "$svc" 2>&1 | tail -20 || true
    done
    printf '\n================ AKHIR DIAGNOSA ================\n'
    exit "$code"
}
trap on_error ERR

# ---------------------------------------------------------------------------
# PENTING: jangan jalan dari drive NTFS.
# crawl_tvone menulis file bernama crawl_scheduled__2026-12-01T20:00:00+00:00.json
# dan tanda ':' ilegal di NTFS, jadi crawl akan gagal menulis.
# Kalau skrip ini dijalankan dari /mnt/c atau /mnt/d, proyek disalin dulu ke
# ~/bigdata (filesystem Linux milik WSL), lalu skrip menjalankan dirinya lagi
# dari sana.
# ---------------------------------------------------------------------------
if [[ "$PWD" == /mnt/* ]]; then
    STEP="salin proyek ke filesystem Linux"
    say "$STEP"
    bad "folder ini ada di drive Windows ($PWD)"
    echo "   crawl akan gagal di NTFS karena nama file staging mengandung ':'."
    DEST="$HOME/bigdata/Project"
    echo "   menyalin ke $DEST ..."
    mkdir -p "$(dirname "$DEST")"
    cp -a "$PWD/." "$DEST/"
    ok "tersalin, menjalankan ulang dari $DEST"
    cd "$DEST"
    exec bash "$DEST/run.sh" "$@"
fi

STEP="cari folder proyek"
say "$STEP"
if [[ -f ./docker-compose.yml ]]; then
    :
elif [[ -f ../Project/docker-compose.yml ]]; then
    cd ../Project
elif [[ -f ../docker-compose.yml ]]; then
    cd ..
else
    bad "docker-compose.yml tidak ditemukan di $PWD maupun folder induknya"
    echo "   jalankan skrip ini dari dalam folder Project."
    exit 1
fi
PROJECT_DIR="$PWD"
ok "proyek: $PROJECT_DIR"

# ---------------------------------------------------------------------------
# Pakai stack yang SUDAH ADA, jangan bikin yang baru.
# Docker Compose menamai volume dari nama project (default: nama folder).
# Kalau di mesin ini sudah pernah jalan dengan nama folder lain, memaksa
# -p project akan membuat volume kosong kedua di samping data yang sudah ada.
# Jadi nama project dideteksi dari container/volume yang sudah ada; hanya kalau
# benar-benar belum ada apa-apa, dipakai nama folder seperti biasa.
# ---------------------------------------------------------------------------
detect_project() {
    local name
    if docker inspect tvone-gold >/dev/null 2>&1; then
        name=$(docker inspect tvone-gold \
               --format '{{index .Config.Labels "com.docker.compose.project"}}' 2>/dev/null || true)
        [[ -n "$name" && "$name" != "<no value>" ]] && { echo "$name"; return; }
    fi
    name=$(docker volume ls --format '{{.Name}}' 2>/dev/null | sed -n 's/_gold-volume$//p' | head -1)
    [[ -n "$name" ]] && { echo "$name"; return; }
    basename "$PWD" | tr '[:upper:]' '[:lower:]' | tr -cd 'a-z0-9_-'
}
export COMPOSE_PROJECT_NAME="$(detect_project)"
ok "docker compose project: $COMPOSE_PROJECT_NAME (volume yang ada dipakai ulang)"

STEP="cek Docker"
say "$STEP"
if ! command -v docker >/dev/null 2>&1; then
    bad "perintah 'docker' tidak ada."
    echo "   Windows : buka Docker Desktop, aktifkan 'Use the WSL 2 based engine',"
    echo "             lalu jalankan skrip ini di terminal WSL Ubuntu."
    echo "   Linux   : install Docker Engine + plugin compose."
    exit 1
fi
if ! docker info >/dev/null 2>&1; then
    bad "Docker terpasang tapi daemon-nya tidak jalan."
    echo "   nyalakan Docker Desktop / 'sudo systemctl start docker', lalu ulangi."
    exit 1
fi
docker compose version >/dev/null 2>&1 || {
    bad "plugin 'docker compose' (v2) tidak ada. Coba 'docker-compose' versi lama tidak didukung."
    exit 1
}
ok "$(docker --version)"
ok "$(docker compose version --short 2>/dev/null || echo 'compose v2')"

STEP="cek port"
say "$STEP"
port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1; }
CONFLICT=0
for p in 5001 5002 5003 8085 8501; do
    if port_busy "$p"; then
        if docker compose ps --format '{{.Ports}}' 2>/dev/null | grep -q ":$p->"; then
            ok "port $p dipakai stack ini (normal)"
        else
            bad "port $p dipakai proses lain di laptop ini"
            CONFLICT=1
        fi
    else
        ok "port $p bebas"
    fi
done
if [[ $CONFLICT -eq 1 ]]; then
    echo "   ubah sisi kiri port di docker-compose.yml, misal \"8086:8080\", lalu ulangi."
    exit 1
fi

if [[ $DO_RESET -eq 1 ]]; then
    STEP="reset volume"
    say "$STEP"
    bad "ini akan MENGHAPUS semua artikel, hasil olahan, dan riwayat run Airflow."
    read -r -p "   ketik 'hapus' untuk lanjut: " answer
    [[ "$answer" == "hapus" ]] || { echo "   dibatalkan."; exit 0; }
    docker compose down -v
    ok "volume dihapus"
fi

q() { docker compose exec -T "$1" psql -U "$2" -d "$3" -tAc "$4" 2>/dev/null || echo ""; }
count() { q "$1" "$2" "$3" "select count(*) from $4" | tr -d '[:space:]'; }

STEP="pakai stack yang sudah ada?"
say "$STEP"
ALREADY=0
if [[ $DO_RESET -eq 0 ]] \
   && docker compose ps --status running --format '{{.Service}}' 2>/dev/null | grep -qx gold; then
    RUNNING_N=$(count bronze l1 bronze articles_raw)
    if [[ "$RUNNING_N" =~ ^[0-9]+$ ]] && [[ "$RUNNING_N" -gt 0 ]]; then
        ALREADY=1
        ok "stack sudah jalan dengan $RUNNING_N artikel di bronze"
        ok "dipakai apa adanya: tidak ada database baru, tidak ada restore, tidak ada build ulang"
    else
        bad "container jalan tapi bronze masih kosong"
    fi
else
    ok "belum ada stack yang jalan"
fi

STEP="build + start container"
say "$STEP"
if [[ $ALREADY -eq 1 ]]; then
    ok "dilewati (memakai yang sudah jalan)"
else
    echo "   pertama kali bisa 5-10 menit (menarik image Airflow ~2 GB)."
    timeout 1800 docker compose up -d --build || {
        bad "compose gagal. Kalau soal jaringan, coba lagi; kalau soal disk, cek ruang."
        exit 1
    }
    ok "container diminta naik"
fi

STEP="tunggu database siap"
say "$STEP"
wait_healthy() {
    local svc=$1 name status i
    for i in $(seq 1 60); do
        name=$(docker compose ps -q "$svc" 2>/dev/null || true)
        if [[ -n "$name" ]]; then
            status=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$name" 2>/dev/null || echo unknown)
            [[ "$status" == "healthy" || "$status" == "running" ]] && { ok "$svc: $status"; return 0; }
        fi
        sleep 2
    done
    bad "$svc tidak siap setelah 120 detik"
    return 1
}
for s in bronze silver gold; do wait_healthy "$s"; done

STEP="tunggu Airflow siap"
say "$STEP"
for i in $(seq 1 90); do
    if docker compose exec -T airflow-scheduler airflow version >/dev/null 2>&1; then
        ok "airflow-scheduler merespons"; break
    fi
    if [[ $i -eq 90 ]]; then bad "Airflow tidak siap setelah ~3 menit"; exit 1; fi
    sleep 2
done

# ---------------------------------------------------------------------------
# Restore dump kalau warehouse masih kosong.
# ---------------------------------------------------------------------------
STEP="pulihkan data"
say "$STEP"
BRONZE_N=$(count bronze l1 bronze articles_raw)
if [[ "$BRONZE_N" =~ ^[0-9]+$ ]] && [[ "$BRONZE_N" -gt 0 ]]; then
    ok "bronze sudah berisi $BRONZE_N artikel, restore dilewati"
else
    if [[ -f ../database/bronze.dump && -f ../database/silver.dump && -f ../database/gold.dump ]]; then
        echo "   bronze kosong -> memulihkan tiga dump (butuh ~30 detik)"
        docker compose exec -T bronze pg_restore -U l1 -d bronze --no-owner --clean --if-exists < ../database/bronze.dump
        docker compose exec -T silver pg_restore -U l2 -d silver --no-owner --clean --if-exists < ../database/silver.dump
        docker compose exec -T gold   pg_restore -U l3 -d gold   --no-owner --clean --if-exists < ../database/gold.dump
        ok "dump dipulihkan"
    elif [[ -f sql/dump/bronze.sql.gz && -f sql/dump/silver.sql.gz && -f sql/dump/gold.sql.gz ]]; then
        # Dump yang ada di repo (plain SQL + gzip). sql/ di-mount read-only ke
        # container database di /sql, jadi dekompresi terjadi di dalam container.
        echo "   bronze kosong -> memulihkan dump dari sql/dump (butuh ~30 detik)"
        docker compose exec -T bronze sh -c 'gunzip -c /sql/dump/bronze.sql.gz | psql -U l1 -d bronze -q'
        docker compose exec -T silver sh -c 'gunzip -c /sql/dump/silver.sql.gz | psql -U l2 -d silver -q'
        docker compose exec -T gold   sh -c 'gunzip -c /sql/dump/gold.sql.gz | psql -U l3 -d gold -q'
        ok "dump repo dipulihkan"
    else
        bad "warehouse kosong dan tidak ada dump (../database/*.dump atau sql/dump/*.sql.gz)"
        echo "   tanpa dump, jalankan crawl: bash run.sh --crawl (butuh internet ~3 menit)"
    fi
fi

STEP="verifikasi isi"
say "$STEP"
BRONZE_N=$(count bronze l1 bronze articles_raw)
SILVER_A=$(count silver l2 silver articles)
SILVER_Q=$(count silver l2 silver quotes)
GOLD_A=$(count gold l3 gold dim_actor)
GOLD_Q=$(count gold l3 gold fact_quote)
printf '   bronze.articles_raw : %s\n' "${BRONZE_N:-0}"
printf '   silver.articles     : %s\n' "${SILVER_A:-0}"
printf '   silver.quotes       : %s\n' "${SILVER_Q:-0}"
printf '   gold.dim_actor      : %s\n' "${GOLD_A:-0}"
printf '   gold.fact_quote     : %s\n' "${GOLD_Q:-0}"
if [[ "${BRONZE_N:-0}" == "0" && "$DO_CRAWL" -eq 0 ]]; then
    bad "warehouse masih kosong; tambahkan --crawl untuk mengambil data baru"
fi

if [[ $DO_CRAWL -eq 1 ]]; then
    STEP="trigger crawl"
    say "$STEP"
    docker compose exec -T airflow-scheduler airflow dags unpause tvone_actor_mapping >/dev/null
    docker compose exec -T airflow-scheduler airflow dags trigger tvone_actor_mapping >/dev/null
    ok "DAG di-unpause dan di-trigger; pantau di http://localhost:8085"
    echo "   crawl menghormati jeda 2 detik per artikel, total ~2-3 menit."
fi

STEP="cek dashboard"
say "$STEP"
for i in $(seq 1 45); do
    if curl -fsS http://127.0.0.1:8501/_stcore/health >/dev/null 2>&1; then
        ok "dashboard sehat"
        break
    fi
    if [[ $i -eq 45 ]]; then
        bad "dashboard belum sehat setelah 90 detik"
        echo "   cek: docker compose logs --tail=40 dashboard"
    fi
    sleep 2
done

say "SELESAI"
cat <<EOF

   Airflow   http://localhost:8085        airflow / airflow
   Dashboard http://127.0.0.1:8501        (buka di browser laptop ini)

   Database (GUI seperti DBeaver / TablePlus):
     gold    localhost:5003  l3 / l3admin
     silver  localhost:5002  l2 / l2admin
     bronze  localhost:5001  l1 / l1admin

   Perintah lain:
     docker compose ps                     status container
     docker compose logs -f dashboard      log dashboard
     docker compose down                   matikan (data tetap)
     bash run.sh --crawl                   ambil artikel baru dari tvOneNews

   JANGAN pakai 'docker compose down -v' kecuali memang mau menghapus data.

   Log sesi ini: $LOG
EOF
