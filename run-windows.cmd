@echo off
REM ===========================================================================
REM  run-windows.cmd - klik dua kali di laptop Windows.
REM  Ini cuma pembungkus: menjalankan run-windows.ps1 dengan ExecutionPolicy
REM  bypass, supaya tidak perlu mengubah setting PowerShell di mesin itu.
REM ===========================================================================
setlocal
set "PS1=%~dp0run-windows.ps1"

if not exist "%PS1%" (
    echo [!!] run-windows.ps1 tidak ada di folder ini.
    pause
    exit /b 1
)

where powershell >nul 2>&1
if errorlevel 1 (
    echo [!!] powershell.exe tidak ditemukan. Ini bukan Windows standar?
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1%" %*
set "RC=%ERRORLEVEL%"

echo.
if not "%RC%"=="0" (
    echo [!!] berhenti dengan kode %RC%.
    echo      Salin blok GAGAL dan DIAGNOSA di atas untuk dikirim.
) else (
    echo [ok] selesai. Tekan tombol apa saja untuk menutup.
)
pause
exit /b %RC%
