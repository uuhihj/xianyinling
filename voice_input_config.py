"""
Voice Input — Configuration management.
JSON persist, defaults, validation.
"""

import json
import tempfile
import threading
import time
from pathlib import Path
from copy import deepcopy
import os
import sys

# Resolve base directory (works for both script and frozen exe)
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_PATH = os.path.join(BASE_DIR, "voice_input_config.json")

DEFAULT_CONFIG = {
    "hotkeys": {
        "record": "alt+num add",
        "retype": "alt+num -",   # 小键盘 -: 重打上次识别结果
        "exit": None,            # 默认不绑退出热键(托盘菜单里有退出)
        "settings": None,
    },
    "model": {
        "path": os.path.join(BASE_DIR, "models"),
        "device": "cuda",
        "compute_type": "float16",
        "language": "auto",   # auto / zh / en
        "hotwords": "",       # 专有名词词典, 顿号或逗号分隔
    },
    "audio": {
        "input_device": None,  # None = 系统默认输入设备
    },
    "appearance": {
        "indicator_color": "#F44336",
        "indicator_position": "top",
        "indicator_opacity": 0.88,
        "show_tray_notifications": True,
    },
    "general": {
        "autostart": False,
        "save_history": True,
        "protect_window": True,
    },
}


def load_config() -> dict:
    """Load config from JSON file. Do not overwrite unreadable files."""
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            # Merge with defaults to handle new keys added in updates
            merged = merge_settings(DEFAULT_CONFIG, cfg)
            return _resolve_model_path(merged)
        except (json.JSONDecodeError, OSError):
            return deepcopy(DEFAULT_CONFIG)
    # Create default config file
    save_config(DEFAULT_CONFIG)
    return deepcopy(DEFAULT_CONFIG)


def _resolve_model_path(config: dict) -> dict:
    """If the configured model path is gone (project moved), fall back to
    BASE_DIR/models. Keeps the app usable after moving the folder."""
    mc = config.get("model")
    if not isinstance(mc, dict):
        return config
    p = mc.get("path") or ""
    if p and os.path.isdir(p):
        return config
    fallback = os.path.join(BASE_DIR, "models")
    if os.path.isdir(fallback):
        mc["path"] = fallback
    return config


def _atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                       prefix=path.name + '.', suffix='.tmp', delete=False)
    try:
        with temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def save_config(config: dict) -> None:
    _atomic_write(CONFIG_PATH, json.dumps(config, ensure_ascii=False, indent=2))


def merge_settings(original, updates):
    return _deep_merge(deepcopy(original), updates)


class History:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def append(self, text, duration, *, enabled, limit=200):
        if not enabled:
            return
        with self.lock:
            lines = self.path.read_text(encoding='utf-8').splitlines() if self.path.exists() else []
            lines.append(json.dumps({'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
                                     'dur': round(duration, 1), 'text': text}, ensure_ascii=False))
            _atomic_write(self.path, '\n'.join(lines[-limit:]) + '\n')

    def clear(self):
        with self.lock:
            if self.path.exists():
                _atomic_write(self.path, '')


def _deep_merge(default: dict, override: dict) -> dict:
    """Recursively merge override into default, preserving default keys."""
    result = dict(default)
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result
