@echo off
title Server Absensi Satpam PTPN
cd /d "%~dp0backend"
echo Memeriksa kebutuhan program...
python -m pip install -q -r requirements.txt
if errorlevel 1 (
  echo.
  echo [GAGAL] Instalasi paket gagal. Pastikan Python terpasang dan komputer terhubung internet.
  pause
  exit /b 1
)
python app.py
echo.
echo Server berhenti. Jika ada pesan error di atas, kirimkan ke pengembang.
pause
