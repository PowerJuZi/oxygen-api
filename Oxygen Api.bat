@echo off
REM Oxygen Api unified launcher: pool engine (:7864) + portal (:8020)
cd /d "%~dp0"
start "Oxygen Api - Pool Engine" /min cmd /c "windows\start.cmd"
start "Oxygen Api - Portal" /min cmd /c "oxygen-api\start.bat"
timeout /t 4 /nobreak >nul
start "" http://127.0.0.1:8020
