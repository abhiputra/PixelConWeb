@echo off
rem Double-click to start PixelForge Studio. The first time it installs what it needs.
cd /d "%~dp0"
title PixelForge Studio
if exist .venv\ready goto start

echo Menyiapkan PixelForge Studio. Cuma sekali, butuh internet dan beberapa menit...
if exist .venv\Scripts\python.exe goto packages
py -3 -m venv .venv 2>nul || python -m venv .venv || goto nopython
:packages
.venv\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt || goto failed
echo ok> .venv\ready

:start
.venv\Scripts\python.exe app.py %*
if errorlevel 1 goto failed
exit /b 0

:nopython
echo.
echo Python belum ada. Pasang dari https://www.python.org/downloads/ lalu coba lagi.
pause
exit /b 1

:failed
echo.
echo Ada yang gagal. Pesannya ada di atas.
pause
exit /b 1
