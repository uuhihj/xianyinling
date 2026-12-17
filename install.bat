@echo off
setlocal DisableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0" || goto fail
set "PYTHONPATH="
set "PYTHONHOME="
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
echo 衔音令 2.2 - 安装与检查
if not exist "voice_input_setup.py" goto incomplete
if exist "runtime\python.exe" goto bundled
if exist ".venv\Scripts\python.exe" goto existing
py -3.12 -I -B -c "import tkinter" >nul 2>nul
if not errorlevel 1 goto launcher
python -I -B -c "import tkinter" >nul 2>nul
if errorlevel 1 goto incomplete
python -I -B -X utf8 voice_input_setup.py %*
goto result
:launcher
py -3.12 -I -B -X utf8 voice_input_setup.py %*
goto result
:existing
".venv\Scripts\python.exe" -I -B -X utf8 voice_input_setup.py %*
goto result
:bundled
"runtime\python.exe" -I -B -X utf8 voice_input_setup.py %*
:result
if errorlevel 1 goto fail
if /i not "%~1"=="--check" pause
exit /b 0
:incomplete
echo 请先全部解压。缺少 Python 3.12 或运行文件时，请下载自带环境的 Windows 版：
echo https://github.com/uuhihj/xianyinling/releases/latest
:fail
echo 安装未完成，请保留上面的报错信息。请查看使用说明。
if /i not "%~1"=="--check" pause
exit /b 1
