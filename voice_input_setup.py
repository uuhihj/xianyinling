"""仅使用标准库引导安装；所有下载和运行依赖都放在程序目录。"""
import argparse
import hashlib
import http.client
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
VENV = ROOT / '.venv'
PY = VENV / 'Scripts' / 'python.exe'
READY = VENV / 'voice-ready'
SOURCE = 'https://www.modelscope.cn/models/keepitsimple/faster-whisper-large-v3/resolve/master/'
FILES = {
    'config.json': (2394, 'a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9'),
    'preprocessor_config.json': (340, '7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711'),
    'tokenizer.json': (2480617, '6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca'),
    'vocabulary.json': (1068114, 'c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1'),
    'model.bin': (3087284237, '69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1'),
}


def matches(path, size, digest):
    if path.stat().st_size != size:
        return False
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest() == digest


def download(path, size, digest):
    if path.exists():
        if matches(path, size, digest):
            return
        raise FileExistsError(f'{path.name} 与标准模型不符，已保留。请先备份并移走 models 文件夹再重试。')
    partial = path.with_suffix(path.suffix + '.part')
    offset = partial.stat().st_size if partial.exists() else 0
    if offset == size and matches(partial, size, digest):
        partial.rename(path)
        return
    if offset >= size:
        offset = 0
    request = urllib.request.Request(SOURCE + path.name, headers={'Range': f'bytes={offset}-'})
    with urllib.request.urlopen(request, timeout=45) as response:
        if response.status == 200:
            offset = 0
        elif response.status != 206 or response.headers.get('Content-Range') != f'bytes {offset}-{size-1}/{size}':
            raise ValueError('服务器未返回正确的下载范围，已保留进度，请稍后重试。')
        last = 0
        with partial.open('ab' if offset else 'wb') as stream:
            while block := response.read(1024 * 1024):
                offset += len(block)
                if offset > size:
                    raise ValueError('服务器返回了错误的文件大小，请稍后重试。')
                stream.write(block)
                if time.monotonic() - last > 2 or offset == size:
                    print(f'  {path.name}  {offset / size:.1%}   {offset / 1e6:.1f} / {size / 1e6:.1f} MB', flush=True)
                    last = time.monotonic()
    if offset < size:
        raise ConnectionError('下载中断')
    if not matches(partial, size, digest):
        raise ValueError(f'{path.name} 校验失败，重试将重新下载损坏的文件。')
    partial.rename(path)


def install_models(folder):
    folder.mkdir(exist_ok=True)
    for name, (size, digest) in FILES.items():
        print('下载或校验：', name, flush=True)
        for attempt in range(3):
            try:
                download(folder / name, size, digest)
                break
            except (FileExistsError, PermissionError):
                raise
            except (OSError, http.client.HTTPException) as exc:
                if attempt == 2 or getattr(exc, 'errno', None) == 28:
                    raise
                print('连接中断，保留进度后重试：', type(exc).__name__, flush=True)
                time.sleep(2)


def run(*args):
    subprocess.run([str(PY), '-B', '-X', 'utf8', *args], cwd=ROOT, check=True)


def pip_install(file):
    for index in ('https://pypi.org/simple', 'https://pypi.tuna.tsinghua.edu.cn/simple'):
        print('正在获取组件：', index, flush=True)
        try:
            run('-m', 'pip', '--disable-pip-version-check', 'install', '--retries', '2',
                '--timeout', '30', '--progress-bar', 'on', '-i', index, '-r', file)
            return
        except subprocess.CalledProcessError:
            if index != 'https://pypi.org/simple':
                raise
            print('官方源下载失败，自动改用清华镜像。', flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--cpu', action='store_true')
    args = parser.parse_args()
    os.chdir(ROOT)
    if sys.version_info[:2] != (3, 12) or sys.maxsize <= 2**32:
        raise RuntimeError('需要 64 位 Python 3.12。请使用带运行环境的 Windows 下载包。')
    import tkinter  # noqa: F401
    if not args.check:
        cache = ROOT / '.install-tmp'
        cache.mkdir(exist_ok=True)
        os.environ.update(TMP=str(cache), TEMP=str(cache), PIP_CACHE_DIR=str(cache / 'pip'),
                          PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
        print('[1/4] 准备独立运行环境。首次安装请勿关闭窗口。', flush=True)
        if not PY.is_file():
            subprocess.run([sys.executable, '-I', '-B', '-m', 'venv', str(VENV)], check=True)
    if not PY.is_file():
        raise RuntimeError('未安装，请先双击 01_首次安装.bat（源码版 install.bat）。')
    run('-c', 'import sys,site,tkinter;sys.exit(int(sys.prefix==sys.base_prefix or site.ENABLE_USER_SITE or sys.version_info[:2]!=(3,12) or sys.maxsize<=2**32))')
    if not args.check:
        print('[2/4] 安装基础组件，下载速度取决于网络。', flush=True)
        pip_install('requirements.txt')
        if not args.cpu and shutil.which('nvidia-smi'):
            print('检测到 NVIDIA 工具，正在安装显卡组件（较大）。', flush=True)
            try:
                pip_install('requirements-gpu.txt')
            except subprocess.CalledProcessError:
                print('显卡组件未装全，继续验证 CPU 运行能力。', flush=True)
        print('[3/4] 检查并下载语音模型（约 3.1 GB，支持续传）。', flush=True)
        install_models(ROOT / 'models')
    print('[4/4] 检查依赖并在本机加载模型，请稍候……', flush=True)
    run('-m', 'pip', '--disable-pip-version-check', 'check')
    run('voice_input_check.py', '--load')
    if not args.check:
        READY.write_text('verified\n', encoding='ascii')
        print('安装完成！请双击 02_启动衔音令.bat（源码版 voice_input_launcher.bat）。')


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        sys.exit('安装已中断。重新运行可以继续下载。')
    except Exception as error:
        print(f'安装或检查未完成：{type(error).__name__}: {error}', file=sys.stderr)
        sys.exit('请截取本窗口最后的错误信息。确认完整解压、目录可写、网络可用后重试。')
