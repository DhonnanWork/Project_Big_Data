# =============================================================================
#  run-windows.ps1 - nyalakan seluruh proyek dari Windows, tanpa WSL/bash.
#
#  Pemakaian (dari folder Project):
#      .\run-windows.ps1              nyalakan, pulihkan dump kalau kosong
#      .\run-windows.ps1 -Crawl       sekalian trigger crawl baru
#      .\run-windows.ps1 -Reset       HAPUS volume dulu (minta konfirmasi)
#
#  Atau klik dua kali run-windows.cmd (jalankan versi ini dengan policy bypass).
#
#  Butuh: Docker Desktop (backend WSL2 atau Hyper-V, keduanya bisa).
#
#  Catatan desain: data/ dan logs/ TIDAK di-bind mount dari drive Windows.
#  NTFS menolak ':' dan dua hal ini menghasilkan nama ber-':':
#     crawl_scheduled__2026-12-01T20:00:00+00:00.json   (crawler)
#     run_id=scheduled__2026-12-01T20:00:00+00:00/      (folder log Airflow)
#  Karena itu docker-compose.windows.yml memindahkannya ke volume Docker, yang
#  secara fisik berada di filesystem Linux di dalam VM Docker Desktop.
# =============================================================================
[CmdletBinding()]
param(
    [switch]$Crawl,
    [switch]$Reset
)

# Sengaja bukan 'Stop': di PowerShell 5.1, stderr dari perintah native (docker,
# psql) berubah menjadi error yang mematikan. Itu bikin skrip berhenti hanya
# karena psql menulis "relation ... does not exist" saat database masih kosong.
# Kesalahan nyata tetap ditangani eksplisit lewat $LASTEXITCODE + throw di bawah.
$ErrorActionPreference = 'Continue'
Set-Location -LiteralPath $PSScriptRoot

$ComposeFiles = @('-f', 'docker-compose.yml', '-f', 'docker-compose.windows.yml')
$LogPath = Join-Path $PSScriptRoot ('run-{0}.log' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
$Step = 'persiapan'

try { Start-Transcript -Path $LogPath -Append | Out-Null } catch { }

function Say($m) { Write-Host ''; Write-Host ("== " + $m) -ForegroundColor Cyan }
function Ok($m)  { Write-Host ("   [ok] " + $m) }
function Bad($m) { Write-Host ("   [!!] " + $m) -ForegroundColor Yellow }

function Invoke-Compose {
    $cargs = $args
    & docker compose @ComposeFiles @cargs
    if ($LASTEXITCODE -ne 0) {
        throw ("docker compose " + ($cargs -join ' ') + " gagal (exit " + $LASTEXITCODE + ")")
    }
}

function Invoke-ComposeQuiet {
    $cargs = $args
    $out = & docker compose @ComposeFiles @cargs 2>$null
    return @{ Code = $LASTEXITCODE; Out = $out }
}

function Get-DbCount {
    param($Service, $User, $Db, $Table)
    $r = Invoke-ComposeQuiet @('exec', '-T', $Service, 'psql', '-U', $User, '-d', $Db, '-tAc', "select count(*) from $Table")
    if ($r.Code -ne 0) { return $null }
    $text = (($r.Out | Out-String).Trim())
    if ($text -match '^\d+$') { return [int]$text }
    return $null
}

function Test-PortBusy {
    param([int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $client.Connect('127.0.0.1', $Port)
        return $true
    } catch {
        return $false
    } finally {
        $client.Dispose()
    }
}

function Wait-Healthy {
    param($Service)
    for ($i = 0; $i -lt 60; $i++) {
        $id = (& docker compose @ComposeFiles ps -q $Service 2>$null | Out-String).Trim()
        if ($id) {
            $status = (& docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' $id 2>$null | Out-String).Trim()
            if ($status -eq 'healthy' -or $status -eq 'running') {
                Ok ($Service + ': ' + $status)
                return
            }
        }
        Start-Sleep -Seconds 2
    }
    throw ($Service + ' tidak siap setelah 120 detik')
}

function Show-Diagnostics {
    Write-Host ''
    Write-Host '================ GAGAL ================' -ForegroundColor Red
    Write-Host ('Langkah : ' + $Step)
    Write-Host ('Log     : ' + $LogPath)
    Write-Host ''
    Write-Host '--- salin bagian ini kalau minta bantuan ---'
    try { & docker compose @ComposeFiles ps -a } catch { }
    foreach ($svc in @('postgres', 'bronze', 'silver', 'gold', 'airflow-init', 'airflow-apiserver', 'airflow-scheduler', 'dashboard')) {
        Write-Host ''
        Write-Host ('--- ' + $svc + ' (20 baris terakhir) ---')
        try { & docker compose @ComposeFiles logs --tail=20 $svc } catch { }
    }
    Write-Host ''
    Write-Host '=============== AKHIR DIAGNOSA ===============' -ForegroundColor Red
}

try {
    # ------------------------------------------------------------------ Docker
    $Step = 'cek Docker'
    Say $Step
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "perintah 'docker' tidak ditemukan. Pasang Docker Desktop, nyalakan, lalu ulangi."
    }
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker terpasang tapi daemon-nya belum jalan. Nyalakan Docker Desktop lalu ulangi.'
    }
    $dv = (& docker --version | Out-String).Trim()
    Ok $dv
    & docker compose version *> $null
    if ($LASTEXITCODE -ne 0) {
        throw "plugin 'docker compose' v2 tidak ada. Update Docker Desktop."
    }
    $cv = (& docker compose version --short 2>$null | Out-String).Trim()
    Ok ('compose ' + $cv)

    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'docker-compose.windows.yml'))) {
        throw 'docker-compose.windows.yml tidak ada di folder ini.'
    }

    # ------------------------------------------------- pakai project yang ada
    $Step = 'deteksi project yang sudah ada'
    Say $Step
    $project = $null
    # Jangan pakai --format dengan tanda kutip di dalam template: PowerShell 5.1
    # membuang kutip itu sebelum sampai ke docker, dan Go template lalu gagal
    # ("function com not defined"). Baca JSON-nya, parse di PowerShell.
    # PowerShell 5.1 mengubah stderr dari perintah native menjadi error yang
    # mematikan selama $ErrorActionPreference = 'Stop'. Container tvone-gold
    # memang belum ada saat pertama kali jalan, jadi itu bukan kegagalan.
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $info = (& docker inspect tvone-gold 2>$null | Out-String)
    $inspectCode = $LASTEXITCODE
    $ErrorActionPreference = $prevEap
    if ($inspectCode -eq 0 -and $info.Trim()) {
        try {
            $obj = @($info | ConvertFrom-Json)
            if ($obj.Count -gt 0 -and $obj[0].Config.Labels) {
                $project = $obj[0].Config.Labels.'com.docker.compose.project'
            }
        } catch {
            $project = $null
        }
    }
    if (-not $project) {
        $vol = (& docker volume ls --format '{{.Name}}' 2>$null | Where-Object { $_ -like '*_gold-volume' } | Select-Object -First 1)
        if ($vol) { $project = ($vol -replace '_gold-volume$', '') }
    }
    if (-not $project) {
        $project = ((Split-Path -Leaf $PSScriptRoot).ToLower() -replace '[^a-z0-9_-]', '')
    }
    $env:COMPOSE_PROJECT_NAME = $project
    Ok ('project: ' + $project + ' (volume yang ada dipakai ulang, bukan bikin baru)')

    # ------------------------------------------------------------------- port
    $Step = 'cek port'
    Say $Step
    $ownPorts = ((& docker compose @ComposeFiles ps --format '{{.Ports}}' 2>$null | Out-String))
    foreach ($p in @(5001, 5002, 5003, 8085, 8501)) {
        if (Test-PortBusy $p) {
            if ($ownPorts -match (':' + $p + '->')) {
                Ok ('port ' + $p + ' dipakai stack ini (normal)')
            } else {
                throw ('port ' + $p + ' dipakai program lain. Ubah sisi kiri port di docker-compose.yml lalu ulangi.')
            }
        } else {
            Ok ('port ' + $p + ' bebas')
        }
    }

    if ($Reset) {
        $Step = 'reset volume'
        Say $Step
        Bad 'ini MENGHAPUS semua artikel, hasil olahan, dan riwayat run Airflow.'
        $answer = Read-Host "ketik 'hapus' untuk lanjut"
        if ($answer -ne 'hapus') { Write-Host 'dibatalkan.'; exit 0 }
        Invoke-Compose @('down', '-v')
        Ok 'volume dihapus'
    }

    # ----------------------------------------------------- pakai yang sudah ada
    $Step = 'pakai stack yang sudah ada'
    Say $Step
    $already = $false
    if (-not $Reset) {
        # Harus SEMUA service hidup, bukan cuma gold: kalau airflow-* atau
        # dashboard masih "Created", stack belum lengkap dan up -d tetap perlu.
        $required = @('postgres', 'bronze', 'silver', 'gold',
                      'airflow-apiserver', 'airflow-scheduler', 'airflow-dag-processor', 'dashboard')
        $running = @(& docker compose @ComposeFiles ps --status running --format '{{.Service}}' 2>$null |
                     ForEach-Object { $_.Trim() } | Where-Object { $_ })
        $missing = @($required | Where-Object { $running -notcontains $_ })

        if ($missing.Count -eq 0) {
            $n = Get-DbCount 'bronze' 'l1' 'bronze' 'articles_raw'
            if ($null -ne $n -and $n -gt 0) {
                $already = $true
                Ok ('stack sudah lengkap dan berisi ' + $n + ' artikel di bronze')
                Ok 'dipakai apa adanya: tidak ada database baru, tidak ada restore, tidak ada build ulang'
            } else {
                Bad 'stack jalan tapi bronze masih kosong'
                Write-Host '   akan dilanjutkan: restore dump, atau crawl kalau dump tidak ada.'
            }
        } elseif ($running.Count -gt 0) {
            Bad ('stack belum lengkap; belum jalan: ' + ($missing -join ', '))
            Write-Host '   akan dinyalakan sekarang. Volume dan data yang ada tidak dihapus.'
        } else {
            Ok 'belum ada stack yang jalan'
        }
    }

    # -------------------------------------------------------- build dan start
    $Step = 'build + start container'
    Say $Step
    if ($already) {
        Ok 'dilewati (memakai yang sudah jalan)'
    } else {
        Write-Host '   pertama kali bisa 5-10 menit (menarik image Airflow ~2 GB).'
        Invoke-Compose @('up', '-d', '--build')
        Ok 'container diminta naik'
    }

    # ----------------------------------------------------------- tunggu siap
    $Step = 'tunggu database siap'
    Say $Step
    foreach ($s in @('bronze', 'silver', 'gold')) { Wait-Healthy $s }

    $Step = 'tunggu Airflow siap'
    Say $Step
    $airflowReady = $false
    for ($i = 0; $i -lt 90; $i++) {
        & docker compose @ComposeFiles exec -T airflow-scheduler airflow version *> $null
        if ($LASTEXITCODE -eq 0) { $airflowReady = $true; break }
        Start-Sleep -Seconds 2
    }
    if (-not $airflowReady) { throw 'Airflow tidak siap setelah ~3 menit' }
    Ok 'airflow-scheduler merespons'

    # ------------------------------------------------------- pulihkan database
    $Step = 'pulihkan data'
    Say $Step
    $bronzeN = Get-DbCount 'bronze' 'l1' 'bronze' 'articles_raw'
    if ($null -ne $bronzeN -and $bronzeN -gt 0) {
        Ok ('bronze sudah berisi ' + $bronzeN + ' artikel, restore dilewati')
    } else {
        $dumps = @{
            'bronze' = @('bronze', 'l1', 'bronze.dump')
            'silver' = @('silver', 'l2', 'silver.dump')
            'gold'   = @('gold',   'l3', 'gold.dump')
        }
        $dumpDir = Join-Path (Split-Path -Parent $PSScriptRoot) 'database'
        if (-not (Test-Path -LiteralPath $dumpDir)) { $dumpDir = Join-Path $PSScriptRoot 'database' }
        $haveDumps = $true
        if ($dumpDir) {
            foreach ($k in $dumps.Keys) {
                $f = Join-Path $dumpDir ($dumps[$k][2])
                if (-not (Test-Path -LiteralPath $f)) { $haveDumps = $false }
            }
        } else { $haveDumps = $false }

        if ($haveDumps) {
            Write-Host '   bronze kosong -> memulihkan tiga dump (~30 detik)'
            foreach ($k in @('bronze', 'silver', 'gold')) {
                $svc = $dumps[$k][0]; $usr = $dumps[$k][1]; $file = Join-Path $dumpDir ($dumps[$k][2])
                # cmd dipakai karena PowerShell tidak mendukung redirection '<'
                $line = 'docker compose -f docker-compose.yml -f docker-compose.windows.yml exec -T ' + $svc + ' pg_restore -U ' + $usr + ' -d ' + $svc + ' --no-owner --clean --if-exists < "' + $file + '"'
                cmd /c $line
                if ($LASTEXITCODE -ne 0) { throw ('pg_restore ' + $svc + ' gagal') }
            }
            Ok 'dump dipulihkan'
        } elseif ((Test-Path -LiteralPath 'sql/dump/bronze.sql.gz') -and
                  (Test-Path -LiteralPath 'sql/dump/silver.sql.gz') -and
                  (Test-Path -LiteralPath 'sql/dump/gold.sql.gz')) {
            # Dump yang ada di repo (plain SQL + gzip). sql/ di-mount read-only ke
            # container database di /sql, jadi dekompresi terjadi di dalam
            # container: tidak perlu biner gzip di Windows, tidak perlu 'cmd <'.
            Write-Host '   bronze kosong -> memulihkan dump dari sql/dump (~30 detik)'
            foreach ($t in @(@('bronze', 'l1'), @('silver', 'l2'), @('gold', 'l3'))) {
                $svc = $t[0]; $usr = $t[1]
                $inner = 'gunzip -c /sql/dump/' + $svc + '.sql.gz | psql -U ' + $usr + ' -d ' + $svc + ' -q'
                Invoke-Compose @('exec', '-T', $svc, 'sh', '-c', $inner)
            }
            Ok 'dump repo dipulihkan'
        } else {
            Bad 'warehouse kosong dan tidak ada dump (../database/*.dump atau sql/dump/*.sql.gz)'
            Write-Host '   tanpa dump, jalankan: .\run-windows.ps1 -Crawl (butuh internet ~3 menit)'
        }
    }

    # ----------------------------------------------------------- verifikasi isi
    $Step = 'verifikasi isi'
    Say $Step
    $stats = [ordered]@{
        'bronze.articles_raw' = Get-DbCount 'bronze' 'l1' 'bronze' 'articles_raw'
        'silver.articles'     = Get-DbCount 'silver' 'l2' 'silver' 'articles'
        'silver.quotes'       = Get-DbCount 'silver' 'l2' 'silver' 'quotes'
        'gold.dim_actor'      = Get-DbCount 'gold' 'l3' 'gold' 'dim_actor'
        'gold.fact_quote'     = Get-DbCount 'gold' 'l3' 'gold' 'fact_quote'
    }
    foreach ($k in $stats.Keys) {
        $v = $stats[$k]; if ($null -eq $v) { $v = 0 }
        Write-Host ('   ' + $k.PadRight(20) + ': ' + $v)
    }
    if (-not $Crawl -and ($null -eq $stats['bronze.articles_raw'] -or $stats['bronze.articles_raw'] -eq 0)) {
        Bad 'warehouse masih kosong; tambahkan -Crawl untuk mengambil data baru'
    }

    # ------------------------------------------------------------------- crawl
    if ($Crawl) {
        $Step = 'trigger crawl'
        Say $Step
        Invoke-Compose @('exec', '-T', 'airflow-scheduler', 'airflow', 'dags', 'unpause', 'tvone_actor_mapping')
        Invoke-Compose @('exec', '-T', 'airflow-scheduler', 'airflow', 'dags', 'trigger', 'tvone_actor_mapping')
        Ok 'DAG di-unpause dan di-trigger; pantau di http://localhost:8085'
        Write-Host '   crawl menghormati jeda 2 detik per artikel, total ~2-3 menit.'
    }

    # --------------------------------------------------------------- dashboard
    $Step = 'cek dashboard'
    Say $Step
    $healthy = $false
    for ($i = 0; $i -lt 45; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8501/_stcore/health' -UseBasicParsing -TimeoutSec 3
            if ($resp.StatusCode -eq 200) { $healthy = $true; break }
        } catch { }
        Start-Sleep -Seconds 2
    }
    if ($healthy) { Ok 'dashboard sehat' } else { Bad 'dashboard belum sehat; cek: docker compose logs --tail=40 dashboard' }

    # ------------------------------------------------------------------ selesai
    Say 'SELESAI'
    Write-Host ''
    Write-Host '   Airflow   http://localhost:8085        airflow / airflow'
    Write-Host '   Dashboard http://127.0.0.1:8501'
    Write-Host ''
    Write-Host '   Database (butuh client PostgreSQL, bukan SQL Server):'
    Write-Host '     gold    localhost:5003  l3 / l3admin'
    Write-Host '     silver  localhost:5002  l2 / l2admin'
    Write-Host '     bronze  localhost:5001  l1 / l1admin'
    Write-Host ''
    Write-Host '   Perintah lain:'
    Write-Host '     docker compose -f docker-compose.yml -f docker-compose.windows.yml ps'
    Write-Host '     docker compose -f docker-compose.yml -f docker-compose.windows.yml down      (data tetap)'
    Write-Host '     .\run-windows.ps1 -Crawl                                                     (artikel baru)'
    Write-Host ''
    Write-Host '   JANGAN pakai down -v kecuali memang mau menghapus data.'
    Write-Host ('   Log sesi ini: ' + $LogPath)
    exit 0
}
catch {
    Write-Host ''
    Write-Host $_.Exception.Message -ForegroundColor Red
    Show-Diagnostics
    exit 1
}
finally {
    try { Stop-Transcript | Out-Null } catch { }
}
