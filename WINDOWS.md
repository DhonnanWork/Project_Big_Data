# Menjalankan proyek di Windows

Tidak perlu WSL, tidak perlu bash, tidak perlu install Python atau PostgreSQL.
Semua berat ada di Docker Desktop.

Panduan ini untuk teman yang baru pertama kali menjalankan proyek ini.

## 1. Prasyarat

| Yang dibutuhkan | Catatan |
|---|---|
| Windows 10/11 64-bit | RAM minimal 8 GB, ruang disk ~6 GB |
| Docker Desktop | https://www.docker.com/products/docker-desktop/ |
| Backend WSL2 | dipilih otomatis saat instalasi, biarkan default |
| Internet | hanya untuk unduh image pertama kali (~2 GB) |

Setelah Docker Desktop terpasang, **buka aplikasinya dan tunggu sampai tulisan
"Engine running"** di pojok kiri bawah. Docker Desktop harus jalan, bukan cuma
terpasang.

Kalau memori laptop kecil, naikkan batasnya: *Settings → Resources → Memory*,
minimal 4 GB untuk 9 container ini.

## 2. Cara paling gampang

1. Buka folder `Project` di File Explorer.
2. Klik dua kali **`run-windows.cmd`**.
3. Tunggu. Pertama kali 5–10 menit (mengunduh image Airflow).

Skrip itu memeriksa Docker, memakai ulang container dan volume yang sudah ada,
mengisi database dari `sql/dump/` kalau kosong, lalu menunggu semua service
sehat. Kalau ada yang gagal, dia mencetak blok `GAGAL` + `DIAGNOSA` — itulah
yang dikirim kalau minta bantuan.

Dari PowerShell boleh juga:

```powershell
.\run-windows.ps1            # nyalakan, isi database kalau kosong
.\run-windows.ps1 -Crawl     # sekalian ambil artikel baru dari tvOneNews
.\run-windows.ps1 -Reset     # HAPUS volume dulu (minta ketik "hapus")
```

## 3. Cara manual

Kalau lebih suka mengendalikan sendiri, `docker compose up -d` sekarang sudah
aman di Windows:

```powershell
cd Project
docker compose up -d
```

Dulu perintah ini gagal di Windows karena NTFS menolak karakter `:` di nama
file, sedangkan run id Airflow berbentuk `scheduled__2026-12-07T20:00:00+00:00`.
Sekarang nama file staging dan folder log sudah dibersihkan di kode
(`include/config.py`, `AIRFLOW__LOGGING__LOG_FILENAME_TEMPLATE`), jadi tidak
lagi bergantung pada trik mount.

Setelah container naik, isi database:

```powershell
docker compose exec -T bronze sh -c "gunzip -c /sql/dump/bronze.sql.gz | psql -U l1 -d bronze -q"
docker compose exec -T silver sh -c "gunzip -c /sql/dump/silver.sql.gz | psql -U l2 -d silver -q"
docker compose exec -T gold   sh -c "gunzip -c /sql/dump/gold.sql.gz | psql -U l3 -d gold -q"
```

Atau, kalau ingin data baru dari internet: buka http://localhost:8085
(`airflow` / `airflow`), unpause DAG `tvone_actor_mapping`, lalu **Trigger**.

## 4. Kalau berhasil

| Alamat | Isi |
|---|---|
| http://localhost:8085 | Airflow, login `airflow` / `airflow` |
| http://127.0.0.1:8501 | Dashboard Streamlit |
| `localhost:5001` | bronze — `l1` / `l1admin` |
| `localhost:5002` | silver — `l2` / `l2admin` |
| `localhost:5003` | gold — `l3` / `l3admin` |

Cek cepat tanpa membuka aplikasi apa pun:

```powershell
docker compose ps
docker compose exec -T gold psql -U l3 -d gold -c "select count(*) from dim_actor;"
```

Kalau `dim_actor` berisi angka, berarti data sudah masuk.

## 5. Kalau gagal

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `'docker' is not recognized` | Docker Desktop belum terpasang | pasang, lalu buka PowerShell baru |
| `error during connect: ... pipe/dockerDesktopLinuxEngine` | daemon belum jalan | buka Docker Desktop, tunggu "Engine running" |
| `'docker compose' is not a docker command` | Docker Desktop terlalu lama (compose v1) | update Docker Desktop |
| `port is already allocated` di 5001/5002/5003/8085/8501 | port dipakai program lain | tutup program itu, atau ubah angka kiri di `docker-compose.yml` |
| `Invalid argument` saat crawl, menyebut `data/staging` atau `logs` | versi lama proyek, masih pakai `:` di nama file | `git pull`, lalu jalankan lewat `docker-compose.windows.yml` |
| Airflow mati berulang, log menyebut memory | RAM Docker Desktop kurang | *Settings → Resources*, naikkan ke 4–8 GB |
| Dashboard 8501 kosong / connection refused | image dashboard belum selesai dibangun | `docker compose build dashboard` lalu `docker compose up -d` |
| Semua container `running` tapi angka 0 | database belum diisi | restore dump (bagian 3), atau trigger DAG |
| Data hilang setelah restart | pernah menjalankan `down -v` | jangan pakai `-v`; `down` tanpa `-v` aman |

Kalau masih gagal, kirim tiga hal ini:

```powershell
docker compose ps -a
docker compose logs --tail=50 airflow-scheduler
docker compose logs --tail=50 postgres
```

## 6. Yang sebaiknya tidak dilakukan

- **Jangan** `docker compose down -v`. Flag `-v` menghapus volume, dan volume
  itulah yang menyimpan artikel, hasil olahan, dan riwayat run Airflow.
- **Jangan** menjalankan `docker-compose.yml` dan `docker-compose.windows.yml`
  campur tangan sendiri dalam satu perintah tanpa `-f` keduanya. Kalau ragu,
  pakai `run-windows.cmd`.
- **Jangan** menaruh folder proyek di drive jaringan atau folder yang
  disinkronkan OneDrive — Docker Desktop sering gagal mount dari sana.
