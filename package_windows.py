"""从干净的 Windows x64 CPython 3.12 发行目录和指定的项目文件构建下载包。"""
import argparse
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
APP = ('install.bat', 'voice_input_launcher.bat', 'voice_input_launcher.vbs',
       'requirements.txt', 'requirements-gpu.txt', 'voice_input.py', 'voice_input_setup.py',
       'voice_input_start.py', 'voice_input_config.py', 'voice_input_recognition.py',
       'voice_input_pipeline.py', 'voice_input_autostart.py', 'voice_input_check.py',
       'voice_input_clean.py', 'voice_input_indicator.py', 'voice_input_settings_pyside.py')


def build(runtime, archive):
    if not all((runtime / name).is_file() for name in ('python.exe', 'pythonw.exe', 'python312.dll', 'LICENSE.txt')):
        raise ValueError('需要全新的 Python 3.12 Windows x64 发行目录')
    with ZipFile(archive, 'x', ZIP_DEFLATED, compresslevel=5) as package:
        guide = (ROOT / '使用说明.txt').read_text(encoding='utf8').replace('\n', '\r\n')
        package.writestr('00_先读我.txt', guide.encode('utf-8-sig'))
        for label, script in [('01_首次安装.bat', 'install.bat'), ('02_启动衔音令.bat', 'voice_input_launcher.bat')]:
            command = ('@echo off\r\nsetlocal DisableDelayedExpansion\r\nchcp 65001 >nul\r\n'
                       'cd /d "%~dp0" || goto missing\r\n'
                       f'if not exist "app\\{script}" goto missing\r\n'
                       f'call "app\\{script}" %*\r\nexit /b %errorlevel%\r\n'
                       ':missing\r\necho 请右键下载的 ZIP，选择全部解压，并保留 app 文件夹。\r\npause\r\nexit /b 1\r\n')
            package.writestr(label, command.encode('utf8'))
        for name in APP:
            path = ROOT / name
            if path.suffix == '.bat':
                package.writestr('app/' + name, path.read_text(encoding='utf8').replace('\n', '\r\n').encode('utf8'))
            else:
                package.write(path, 'app/' + name)
        for path in sorted(runtime.rglob('*')):
            relative = path.relative_to(runtime)
            if path.is_symlink():
                raise ValueError(f'不能打包符号链接：{relative}')
            if not path.is_file() or '__pycache__' in relative.parts or path.suffix == '.pyc':
                continue
            package.write(path, 'app/runtime/' + relative.as_posix())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runtime', type=Path)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    build(args.runtime, args.archive)
