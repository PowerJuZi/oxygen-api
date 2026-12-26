@echo off
REM Oxygen Api launcher (ASCII only - cmd uses ANSI codepage)
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
set "PY=%~dp0..\.runtime\python\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" run.py
pause
