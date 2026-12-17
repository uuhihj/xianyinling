@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "VENV_PY=.venv\Scripts\python.exe"
if /i "%~1"=="--check" goto check
if not exist ".install-tmp" mkdir ".install-tmp" || goto fail
set "TMP=%CD%\.install-tmp"
set "TEMP=%TMP%"
set "PIP_CACHE_DIR=%TMP%\pip"
set "MODELSCOPE_CACHE=%TMP%\modelscope"
echo [1/3] 正在检查项目独立环境...
if not exist "%VENV_PY%" python -m venv .venv || goto fail
"%VENV_PY%" -c "import sys,site;sys.exit(int(sys.prefix==sys.base_prefix or site.ENABLE_USER_SITE or sys.version_info[:2]!=(3,12)))" || goto fail
echo [2/3] 安装独立依赖，保留已有模型和配置...
"%VENV_PY%" -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt || goto fail
if exist "models\model.bin" goto verify
"%VENV_PY%" -m pip install --disable-pip-version-check --no-cache-dir modelscope || goto fail
".venv\Scripts\modelscope.exe" download --model keepitsimple/faster-whisper-large-v3 --local_dir models || goto fail
:verify
echo [3/3] 加载模型并检查运行库...
call :check || goto fail
>".venv\voice-ready" echo verified
if errorlevel 1 goto fail
echo 安装完成。双击 voice_input_launcher.bat 启动衔音令。
pause
exit /b 0
:check
"%VENV_PY%" -B -m pip --disable-pip-version-check check || exit /b 1
"%VENV_PY%" -B -X utf8 voice_input_check.py --load || exit /b 1
exit /b 0
:fail
echo 安装未完成。请核对 Python 3.12、网络、模型文件及上面的错误信息。已存在的模型不会被强制覆盖。
pause
exit /b 1
