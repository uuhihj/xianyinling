@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "VOICE_PY=pythonw.exe"
if exist ".venv\voice-ready" if exist ".venv\Scripts\pythonw.exe" set "VOICE_PY=.venv\Scripts\pythonw.exe"
if /i "%~1"=="--check" (echo %VOICE_PY%& exit /b 0)
"%VOICE_PY%" -E -B voice_input.py
