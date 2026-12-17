"""衔音令安装检查：不启动托盘、不采集音频、不写入用户配置。"""
import argparse
from importlib import metadata
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent


def check_model(folder):
    folder = Path(folder)
    weights = folder / 'model.bin'
    if weights.stat().st_size < 1_000_000:
        raise ValueError('模型权重不完整，请检查下载结果')
    for name in ('config.json', 'tokenizer.json'):
        if not json.loads((folder / name).read_text(encoding='utf-8-sig')):
            raise ValueError(f'{name} 内容为空')
    if not any((folder / name).is_file() and (folder / name).stat().st_size > 0
               for name in ('vocabulary.json', 'vocabulary.txt')):
        raise FileNotFoundError('缺少模型词表')


def check_packages():
    for line in (ROOT / 'requirements.txt').read_text(encoding='utf-8-sig').splitlines():
        if '==' not in line:
            continue
        name, expected = line.strip().split('==')
        if metadata.version(name) != expected:
            raise RuntimeError(f'{name} 版本不符，需要 {expected}')
    import tkinter, keyboard, sounddevice, pystray, zhconv, numpy, ctranslate2
    import voice_input_indicator, voice_input_recognition, voice_input_settings_pyside
    import voice_input_pipeline, voice_input_config, faster_whisper
    print('依赖及程序入口正常，CUDA 设备数：', ctranslate2.get_cuda_device_count())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--model', type=Path, default=ROOT / 'models')
    parser.add_argument('--load', action='store_true', help='用 CPU 离线加载权重验证模型')
    args = parser.parse_args()
    try:
        check_model(args.model)
        check_packages()
        if args.load:
            from faster_whisper import WhisperModel
            WhisperModel(str(args.model), device='cpu', compute_type='int8', local_files_only=True)
        print('本地模型检查通过。')
        return 0
    except Exception as exc:
        print('检查失败：', type(exc).__name__, str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
