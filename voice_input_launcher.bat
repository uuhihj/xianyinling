@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0" || goto missing
if not exist ".venv\voice-ready" goto missing
if not exist ".venv\Scripts\pythonw.exe" goto missing
if not exist ".venv\Scripts\python.exe" goto missing
if not exist "voice_input_start.py" goto missing
if /i "%~1"=="--check" (echo .venv\Scripts\pythonw.exe& exit /b 0)
echo 正在加载衔音令，请稍候。看到绿色圆点后即可使用。
".venv\Scripts\python.exe" -E -B -u -X utf8 voice_input_start.py
if errorlevel 1 goto fail
timeout /t 4 /nobreak >nul 2>nul
exit /b 0
:missing
echo 请先完整解压，再运行 01_首次安装.bat（源码版 install.bat）。
:fail
echo 启动未完成。请按上面的提示处理，或截取本窗口的报错。
if /i not "%~1"=="--check" pause
exit /b 1
