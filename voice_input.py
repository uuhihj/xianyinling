#!/usr/bin/env python3
"""
Voice Input — Alt+Numpad+ to record, system tray app.
中英混合 · CUDA · 无窗口 · 托盘运行 · 可配置快捷键
"""

import os
import sys
import wave
import time
import tempfile
import threading
import ctypes
import json
import signal
import logging
from logging.handlers import RotatingFileHandler

import numpy as np
import sounddevice as sd
import keyboard
from PIL import Image, ImageDraw
import pystray
import zhconv
import tkinter as tk

from voice_input_config import load_config, save_config, BASE_DIR
from voice_input_indicator import FloatingIndicator
from voice_input_settings_pyside import GlassSettingsWindow
from voice_input_clean import clean_transcription
import voice_input_autostart as autostart

# ═══════════════════════════════════════════════════════════
# Logging to file (since pythonw has no console)
# ═══════════════════════════════════════════════════════════
LOG_FILE = os.path.join(tempfile.gettempdir(), "voice_input.log")
# 轮转日志: 单文件上限 2MB, 保留 2 个历史 → 最多约 6MB
# (旧版无限增长, 实测涨到 16.5MB / 25.4 万行, 其中 75% 是无意义心跳)
_log_handler = RotatingFileHandler(
    LOG_FILE, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8")
logging.basicConfig(
    handlers=[_log_handler],
    level=logging.DEBUG,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
# PIL 在 import 时会打几十行 "Importing XxxImagePlugin"，对排查毫无用处
logging.getLogger("PIL").setLevel(logging.WARNING)
log = logging.getLogger("voice_input")

# ═══════════════════════════════════════════════════════════
# Configuration (loaded from JSON at startup)
# ═══════════════════════════════════════════════════════════
_config = load_config()
MODEL_PATH = _config["model"]["path"]
COMPUTE_TYPE = _config["model"]["compute_type"]
DEVICE = _config["model"]["device"]
SAMPLE_RATE = 16000

# ═══════════════════════════════════════════════════════════
# CUDA DLL pre-loading
# ═══════════════════════════════════════════════════════════
def _preload_cuda_dlls():
    site = os.path.join(sys.prefix, "Lib", "site-packages", "nvidia")
    cookies = []
    for pkg in ["cublas\\bin", "cudnn\\bin", "cuda_runtime\\bin",
                "cufft\\bin", "curand\\bin", "cusolver\\bin",
                "cusparse\\bin", "nvjitlink\\bin", "cuda_nvrtc\\bin"]:
        d = os.path.join(site, pkg)
        if os.path.isdir(d):
            try:
                cookies.append(os.add_dll_directory(d))
            except OSError:
                pass
    load_order = [
        "cuda_runtime\\bin\\cudart64_12.dll",
        "cublas\\bin\\cublas64_12.dll",
        "cublas\\bin\\cublasLt64_12.dll",
        "curand\\bin\\curand64_10.dll",
        "cufft\\bin\\cufft64_11.dll",
        "cusparse\\bin\\cusparse64_12.dll",
        "nvjitlink\\bin\\nvJitLink_120.dll",
    ]
    for dll_rel in load_order:
        dll_path = os.path.join(site, dll_rel)
        if os.path.exists(dll_path):
            try:
                ctypes.CDLL(dll_path)
            except Exception:
                pass
    return cookies

_cuda_cookies = _preload_cuda_dlls()
log.info("CUDA DLLs preloaded")

from faster_whisper import WhisperModel

# ═══════════════════════════════════════════════════════════
# Global state
# ═══════════════════════════════════════════════════════════
model: WhisperModel | None = None
recording = False
audio_chunks: list = []
_lock = threading.Lock()
tray_icon: pystray.Icon | None = None
_tk_root: tk.Tk | None = None
_indicator: FloatingIndicator | None = None

# ═══════════════════════════════════════════════════════════
# Clipboard & history  (不依赖 pywin32: pythonw 没有消息循环也能用)
# ═══════════════════════════════════════════════════════════
HISTORY_PATH = os.path.join(BASE_DIR, "history.jsonl")
_HISTORY_LIMIT = 200
_last_text = ""


def _set_clipboard(text: str) -> bool:
    """把文本写进 Windows 剪贴板。64 位下句柄必须显式声明 restype, 否则被截断。"""
    try:
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        k32, u32 = ctypes.windll.kernel32, ctypes.windll.user32
        k32.GlobalAlloc.restype = ctypes.c_void_p
        k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        k32.GlobalLock.restype = ctypes.c_void_p
        k32.GlobalLock.argtypes = [ctypes.c_void_p]
        k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        u32.SetClipboardData.restype = ctypes.c_void_p

        data = text.encode("utf-16-le") + b"\x00\x00"
        if not u32.OpenClipboard(None):
            return False
        try:
            u32.EmptyClipboard()
            h = k32.GlobalAlloc(GMEM_MOVEABLE, len(data))
            if not h:
                return False
            p = k32.GlobalLock(h)
            if not p:
                k32.GlobalFree(h)
                return False
            ctypes.memmove(p, data, len(data))
            k32.GlobalUnlock(h)
            if not u32.SetClipboardData(CF_UNICODETEXT, h):
                k32.GlobalFree(h)
                return False
        finally:
            u32.CloseClipboard()
        return True
    except Exception as e:
        log.warning("Clipboard write failed: %s", e)
        return False


def _save_history(text: str, duration: float) -> None:
    """最近 200 条结果落盘; 设置里关掉 save_history 就不写。"""
    if not _config.get("general", {}).get("save_history", True):
        return
    try:
        rows = []
        if os.path.exists(HISTORY_PATH):
            with open(HISTORY_PATH, "r", encoding="utf-8") as f:
                rows = [json.loads(line) for line in f if line.strip()]
        rows.append({"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "dur": round(duration, 1), "text": text})
        rows = rows[-_HISTORY_LIMIT:]
        tmp = HISTORY_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, HISTORY_PATH)
    except Exception as e:
        log.warning("Save history failed: %s", e)


def _copy_last():
    if not _last_text:
        _toast_async("还没有可复制的识别结果")
        return
    _toast_async("已复制到剪贴板" if _set_clipboard(_last_text) else "复制失败，剪贴板被占用")


def _retype_last():
    if not _last_text:
        _toast_async("还没有可重打的结果")
        return
    threading.Thread(target=_output_text, args=(_last_text,), daemon=True).start()


def _toast_async(msg: str):
    """Any-thread safe toast: tk widgets may only be touched from the main thread."""
    try:
        if _tk_root:
            _tk_root.after(0, lambda: _show_toast("衔音令", msg))
    except Exception:
        pass


def _output_text(text: str):
    """Type text directly at cursor — no clipboard."""
    def _do_type():
        for _ in range(50):
            if not keyboard.is_pressed("alt") and not keyboard.is_pressed("ctrl"):
                break
            time.sleep(0.02)
        time.sleep(0.1)
        keyboard.write(text)
        log.info("Typed: %s", text[:80])
    threading.Thread(target=_do_type, daemon=True).start()

# ═══════════════════════════════════════════════════════════
# Model
# ═══════════════════════════════════════════════════════════
def load_model():
    global model, DEVICE, COMPUTE_TYPE
    model_path = _config["model"]["path"]
    if not os.path.exists(model_path):
        log.error("Model not found: %s", model_path)
        _notify("Model not found", f"Path: {model_path}")
        sys.exit(1)

    device_cfg = _config["model"].get("device", "cuda")
    compute_cfg = _config["model"].get("compute_type", "float16")
    for device, compute in [(device_cfg, compute_cfg), ("cpu", "int8")]:
        try:
            log.info("Loading WhisperModel: device=%s compute=%s", device, compute)
            model = WhisperModel(model_path, device=device, compute_type=compute)
            DEVICE = device
            COMPUTE_TYPE = compute
            log.info("Model loaded successfully on %s/%s", device, compute)
            _set_tray_state("idle")
            if _config["appearance"].get("show_tray_notifications", True) and tray_icon:
                tray_icon.notify(f"衔音令 就绪 ({DEVICE})", "衔音令")
            return
        except Exception as e:
            log.error("%s/%s failed: %s", device, compute, e)

    log.critical("Cannot load model on any device")
    _notify("Error", "Cannot load model")
    sys.exit(1)

# ═══════════════════════════════════════════════════════════
# Audio
# ═══════════════════════════════════════════════════════════
def _audio_callback(indata, frames, time_info, status):
    if recording:
        audio_chunks.append(indata.copy())

def _input_device():
    """配置里指定的麦克风索引; 未指定/无效时返回 None(系统默认设备)。"""
    dev = _config.get("audio", {}).get("input_device")
    if dev is None or dev == "":
        return None
    try:
        return int(dev)
    except (TypeError, ValueError):
        return None


def record_loop():
    global recording
    try:
        stream_kwargs = {"samplerate": SAMPLE_RATE, "channels": 1,
                         "dtype": "float32", "callback": _audio_callback}
        dev = _input_device()
        if dev is not None:
            stream_kwargs["device"] = dev
        max_s = float(_config.get("audio", {}).get("max_seconds", 600) or 600)
        started = time.time()
        with sd.InputStream(**stream_kwargs):
            while recording:
                sd.sleep(50)
                if recording and time.time() - started >= max_s:
                    log.warning("Hit max recording length (%.0fs) — auto stopping", max_s)
                    stop_recording_and_transcribe()
                    break
    except Exception as e:
        # 打不开麦克风时把状态复位, 否则会卡在"录音中"再也按不动
        log.error("Audio stream error: %s", e)
        recording = False
        try:
            _set_tray_state("idle")
            # tk 窗口只能在主线程建: 这里在录音线程里, 必须 after 调度
            if _tk_root:
                _tk_root.after(0, lambda: _show_toast(
                    "衔音令", "麦克风打不开，检查设置里的输入设备"))
        except Exception:
            pass

def start_recording():
    global recording, audio_chunks
    with _lock:
        if recording:
            return
        audio_chunks = []
        recording = True
    log.info("Recording started")
    threading.Thread(target=record_loop, daemon=True).start()
    _set_tray_state("recording")

def stop_recording_and_transcribe():
    """停止录音并把转录移到后台线程。

    必须在钩子回调线程里快速返回(<300ms), 否则 Windows 会因
    WH_KEYBOARD_LL 超时静默移除键盘钩子, 导致热键全部失效。
    转录(1-3s)移入独立线程执行。"""
    global recording, audio_chunks
    with _lock:
        if not recording:
            return
        recording = False
        chunks = audio_chunks
        audio_chunks = []

    log.info("Recording stopped")
    _set_tray_state("processing")
    threading.Thread(target=_transcribe_chunks, args=(chunks,), daemon=True).start()

def _transcribe_chunks(chunks):
    """转录线程: 写 wav → GPU 转录 → 打字 → 恢复 idle。"""
    global _last_text
    time.sleep(0.2)
    if not chunks:
        log.info("No audio captured")
        if not recording:
            _set_tray_state("idle")
        return

    audio = np.concatenate(chunks, axis=0)
    duration = len(audio) / SAMPLE_RATE
    log.info("Audio: %.1fs, transcribing...", duration)

    tmp_path = os.path.join(tempfile.gettempdir(), "voice_input_tmp.wav")
    try:
        audio_int16 = (audio * 32767).astype(np.int16)
        with wave.open(tmp_path, "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(SAMPLE_RATE)
            wf.writeframes(audio_int16.tobytes())

        text = _transcribe_with_fallback(tmp_path, duration)
        # 剥掉 Whisper 中文训练集污染造成的片尾幻觉(如"请不吝点赞…明镜与点点栏目")
        text = clean_transcription(text, log)
        log.info("Transcription: %s", text[:100])
        if text.strip():
            _last_text = text
            _save_history(text, duration)
            threading.Thread(target=_output_text, args=(text,), daemon=True).start()
        elif duration >= 1.5:
            # 有话没识别出来: 静默是最难受的体验, 必须让用户知道
            _toast_async("这句没识别出来，再试一次")

    except Exception as exc:
        log.error("Transcription error: %s", exc)
        _toast_async("识别出错，请重试（细节见日志）")
    finally:
        if not recording:
            _set_tray_state("idle")
        try:
            os.remove(tmp_path)
        except OSError:
            pass

# ═══════════════════════════════════════════════════════════
# Transcription
# ═══════════════════════════════════════════════════════════
def _build_transcribe_kwargs(duration: float) -> dict:
    """组装转录参数: 语言锁定 + 专名热词 + 长音频防复读。

    全部读自配置, 因此改配置无需改代码。任何一项为空都不会传给模型。
    """
    mc = _config.get("model", {})
    kwargs = {"beam_size": 5, "vad_filter": True}

    lang = str(mc.get("language") or "auto").strip().lower()
    kwargs["language"] = None if lang in ("", "auto", "none") else lang

    hotwords = str(mc.get("hotwords") or "").strip()
    if hotwords:
        kwargs["hotwords"] = hotwords[:300]

    if duration >= 30.0:
        # 长音频用 condition_on_previous_text 容易整段复读,
        # 关掉并启用静音幻觉抑制
        kwargs["condition_on_previous_text"] = False
        kwargs["hallucination_silence_threshold"] = 2.0
    return kwargs


def _transcribe_once(wav_path: str, duration: float):
    """带可选参数转录; 可选参数不被接受时退回基础参数, 不因此降级到 CPU。"""
    kwargs = _build_transcribe_kwargs(duration)
    try:
        return model.transcribe(wav_path, **kwargs)
    except Exception as e:
        extras = {"hotwords", "condition_on_previous_text",
                  "hallucination_silence_threshold"} & set(kwargs)
        if not extras:
            raise
        log.warning("Transcribe reject optional args %s (%s) — retrying basic",
                    sorted(extras), e)
        for k in extras:
            kwargs.pop(k, None)
        return model.transcribe(wav_path, **kwargs)


def _transcribe_with_fallback(wav_path: str, duration: float = 0.0) -> str:
    global model, DEVICE, COMPUTE_TYPE
    try:
        segments, info = _transcribe_once(wav_path, duration)
        text = " ".join(seg.text.strip() for seg in segments)
        return _fix_chinese(text, info.language)
    except Exception as e:
        if DEVICE == "cuda":
            log.warning("CUDA transcribe failed: %s, switching to CPU", e)
            model = WhisperModel(_config["model"]["path"],
                                 device="cpu", compute_type="int8")
            DEVICE = "cpu"; COMPUTE_TYPE = "int8"
            try:
                segments, info = _transcribe_once(wav_path, duration)
            except Exception as e2:
                log.error("CPU transcribe failed too: %s", e2)
                return ""
            text = " ".join(seg.text.strip() for seg in segments)
            return _fix_chinese(text, info.language)
        log.error("Transcribe failed: %s", e)
        return ""


def _fix_chinese(text: str, lang: str) -> str:
    """Convert Traditional → Simplified when language is Chinese."""
    if lang == "zh":
        return zhconv.convert(text, "zh-cn")
    return text

# ═══════════════════════════════════════════════════════════
# Hotkeys
# ═══════════════════════════════════════════════════════════
def _register_hotkeys():
    """Register hotkeys from current config. Unhooks existing first."""
    keyboard.unhook_all()

    hk = _config.get("hotkeys", {})
    failed = []

    # 退出热键用户明确不要(托盘还有"退出"); 小键盘 - 改给"重打上次结果"
    for action, default_key in [("record", "alt+num add"),
                                 ("retype", "alt+num -")]:
        key = hk.get(action, default_key)
        if key and not _try_register_hotkey(key, action):
            failed.append(key)

    settings_key = hk.get("settings")
    if settings_key and settings_key != "点击录制":
        try:
            keyboard.add_hotkey(settings_key, open_settings, suppress=False)
            log.info("Settings hotkey: %s", settings_key)
        except Exception as e:
            log.warning("Settings hotkey '%s' failed: %s", settings_key, e)
            failed.append(settings_key)

    return failed


def _try_register_hotkey(hotkey_str: str, action: str):
    """Register a hotkey, trying alternative key name formats for numpad."""
    if action == "record":
        target = toggle_recording
    elif action == "retype":
        target = _retype_last
    else:
        target = exit_app

    # Parse modifier + key
    if "+" in hotkey_str:
        parts = hotkey_str.rsplit("+", 1)
        modifier = parts[0].strip().lower()
        key_name = parts[1].strip()
    else:
        modifier = ""
        key_name = hotkey_str.strip()

    # Try key name as-is, then common alternatives
    key_aliases = [key_name]
    KNOWN_ALIASES = {
        "num +":          ["num add", "add"],
        "num add":        ["num add", "num +", "add"],
        "add":            ["add", "num add", "num +"],
        "num subtract":   ["num -", "subtract"],
        "subtract":       ["subtract", "num -", "num subtract"],
        "num multiply":   ["num *", "num multiply", "multiply"],
        "num divide":     ["num /", "num divide", "divide"],
    }
    if key_name.lower() in KNOWN_ALIASES:
        key_aliases = KNOWN_ALIASES[key_name.lower()]

    for alias in key_aliases:
        combo = f"{modifier}+{alias}" if modifier else alias
        try:
            keyboard.add_hotkey(combo, target, suppress=False)
            log.info("%s hotkey: %s", action.capitalize(), combo)
            return True
        except Exception:
            continue

    log.warning("%s hotkey failed for all aliases of '%s'", action, hotkey_str)
    return False

def _force_restart_keyboard(kb):
    """强制重启 keyboard 钩子: 干净停线程 → 换全新 listener(清掉所有累积状态) → 重注册。

    keyboard 的监听线程阻塞在 GetMessage 里, 光设 listening=False 它看不到;
    必须 PostThreadMessageW(WM_QUIT) 唤醒它, 它才会退出 GetMessage 循环干净收尾。

    手动"修复热键"专用, 必须真正恢复:
    - keyboard.unhook_all_hotkeys() 不清理模块级 _hotkeys(每次重注册+3 条), 这里手动清空;
    - 换全新 _KeyboardListener: 旧监听线程已停, 旧僵尸处理线程会无害地卡死在旧队列上,
      不再累积; 新 listener 从零开始安装系统钩子;
    - 清空按下状态, 避免卡住的修饰键(如 Alt)破坏热键匹配。"""
    global _last_activity_ts
    try:
        listener = getattr(kb, "_listener", None)
        if listener is not None:
            listener.listening = False
            lt = getattr(listener, "listening_thread", None)
            if lt is not None and lt.is_alive():
                # WM_QUIT (0x0012) 唤醒阻塞在 GetMessage 的监听线程
                ctypes.windll.user32.PostThreadMessageW(lt.ident, 0x0012, 0, 0)
                lt.join(timeout=2.0)
        # 清累积状态: _hotkeys(注册表)、按下状态(可能卡住的修饰键)
        for _d in ("_hotkeys", "_pressed_events", "_logically_pressed_keys"):
            try:
                getattr(kb, _d).clear()
            except Exception:
                pass
        # 换全新 listener, 从零安装钩子(等效新进程)
        try:
            kb._listener = kb._KeyboardListener()
        except Exception as e:
            log.warning("Listener recreate failed (%s), reusing old", e)
        kb.unhook_all()                 # 对新 listener: 清热键表并 start_if_necessary
        kb._listener.start_if_necessary()  # 确保监听/处理线程就绪(重新 SetWindowsHookEx)
        _register_hotkeys()
        _last_activity_ts = time.time()
        log.info("Keyboard hook force-restarted OK")
    except Exception as e:
        log.error("Force restart keyboard failed: %s", e)

_wd_ticks = [0]


def _keyboard_watchdog():
    """Every 30s verify the keyboard hook thread is alive; revive if dead.

    The keyboard lib leaves `listening=True` behind when its hook thread
    dies (WM_QUIT from UAC secure desktop / lock screen / sleep etc.), so
    start_if_necessary() refuses to restart the thread and hotkeys stop
    working silently until the whole app restarts. We detect the dead
    thread and force-restart cleanly — hotkeys self-heal.

    注意: 这里不做"5 分钟无热键活动就强制重启"的兜底 — 长跑进程会被反复重启
    搞到状态累积劣化(_hotkeys 越涨越多、僵尸处理线程累积), 最终钩子彻底失效,
    连手动修复都救不回, 只能重启进程。钩子真失效时用托盘"修复热键"手动恢复。"""
    import keyboard as kb
    global _last_activity_ts
    log.info("Keyboard watchdog started")
    while True:
        time.sleep(30)
        try:
            listener = getattr(kb, "_listener", None)
            lt = getattr(listener, "listening_thread", None) if listener else None
            pt = getattr(listener, "processing_thread", None) if listener else None
            lt_alive = lt is not None and lt.is_alive()
            pt_alive = pt is not None and pt.is_alive()
            n_hotkeys = len(getattr(kb, "_hotkeys", {}))
            if not lt_alive or not pt_alive:
                log.warning("Keyboard hook problem: listening=%s processing=%s hotkeys=%d — force-restarting",
                            "alive" if lt_alive else "DEAD",
                            "alive" if pt_alive else "DEAD", n_hotkeys)
                _force_restart_keyboard(kb)
            elif n_hotkeys == 0:
                log.warning("Keyboard hook alive but no hotkeys — re-registering")
                _register_hotkeys()
            else:
                # 每 30 秒一次的心跳只在第 1 次和每 20 次(约 10 分钟)记一条,
                # 旧版每 30 秒写一行 → 实测占了 52.7% 的日志量
                _wd_ticks[0] += 1
                if _wd_ticks[0] % 20 == 1:
                    log.debug("Keyboard hook OK: listening=%s processing=%s hotkeys=%d",
                              "alive" if lt_alive else "dead",
                              "alive" if pt_alive else "dead", n_hotkeys)
        except Exception as e:
            log.error("Keyboard watchdog error: %s", e)


_last_toggle_ts = time.time()  # 防抖计时
_last_activity_ts = time.time()  # 看门狗活动检测计时: 任何热键回调触发都刷新
_TOGGLE_DEBOUNCE_S = 0.5  # 防抖: Alt 键 repeat 会在 31ms 间隔内重复触发热键
_debounced_count = 0   # 被防抖拦掉的次数(实测每次按键约重复触发 21 次, 只按百次记一条日志)

def toggle_recording():
    """热键回调。防抖: 500ms 内的重复触发(Windows key repeat)只响应第一次。"""
    global _last_toggle_ts, _last_activity_ts, _debounced_count
    now = time.time()
    _last_activity_ts = now  # 回调被触发本身就证明钩子在工作, 刷新活动计时
    if now - _last_toggle_ts < _TOGGLE_DEBOUNCE_S:
        _debounced_count += 1
        if _debounced_count % 100 == 1:
            log.debug("toggle debounced x%d (last %.0fms)",
                      _debounced_count, (now - _last_toggle_ts) * 1000)
        return
    _last_toggle_ts = now
    try:
        if recording:
            stop_recording_and_transcribe()
        else:
            start_recording()
    except Exception as e:
        log.error("toggle_recording error: %s", e)

def exit_app():
    log.info("Exit requested")
    if tray_icon:
        tray_icon.stop()
    if _tk_root:
        _tk_root.quit()
    os._exit(0)

def open_settings():
    """Open settings window (from hotkey or tray menu)."""
    log.info("open_settings() called — scheduling on tk thread")
    _tk_root.after(0, _do_open_settings)

def _do_open_settings():
    """Actually open settings — must run on tk main thread.
    Launches PySide6 glass settings window (modal: blocks tkinter while open)."""
    global _config
    log.info("_do_open_settings() — launching PySide6 settings")
    try:
        GlassSettingsWindow.show_settings(_config, on_settings_saved)
        log.info("PySide6 settings window closed")
    except Exception as e:
        log.error("Settings window crash: %s", e, exc_info=True)

def on_settings_saved(new_config: dict):
    """Called after user saves settings."""
    global _config, DEVICE, COMPUTE_TYPE
    _config = new_config
    save_config(_config)

    # Apply autostart setting (create/remove startup shortcut)
    try:
        autostart_enabled = _config.get("general", {}).get("autostart", False)
        autostart.set_enabled(autostart_enabled)
        log.info("Autostart: %s", "on" if autostart_enabled else "off")
    except Exception as e:
        log.error("Autostart update failed: %s", e)

    # Re-register hotkeys; 注册失败必须让用户看见(旧版只写日志, 界面上显示"保存成功")
    failed = _register_hotkeys()
    if failed:
        _toast_async("这些快捷键没注册成功：" + "、".join(failed))

    # Update indicator style
    if _indicator:
        a = _config.get("appearance", {})
        _indicator.update_style(
            color=a.get("indicator_color"),
            position=a.get("indicator_position"),
            opacity=a.get("indicator_opacity"),
        )

    # 设备/精度不会热重载模型: DEVICE/COMPUTE_TYPE 保持真实运行值不变,
    # 只在用户改了它们时提示需要重启(旧版静默无效, 用户会以为设置坏了)
    mc = _config.get("model", {})
    if (mc.get("device", "cuda"), mc.get("compute_type", "float16")) != (DEVICE, COMPUTE_TYPE):
        log.info("Model device/precision changed — restart required to take effect")
        if _tk_root:
            _tk_root.after(0, lambda: _show_toast(
                "衔音令", "设备/精度已保存，重启程序后生效"))

    log.info("Settings applied: hotkeys=%s", _config["hotkeys"])

# ═══════════════════════════════════════════════════════════
# System Tray
# ═══════════════════════════════════════════════════════════
def _create_tray_image(color="#4CAF50"):
    """Draw a simple circle icon."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([10, 10, 54, 54], fill=color)
    return img

_ICON_IDLE = _create_tray_image("#4CAF50")
_ICON_RECORDING = _create_tray_image("#F44336")
_ICON_PROCESSING = _create_tray_image("#FF9800")

def _set_tray_state(state: str):
    """Update tray icon + title + floating indicator."""
    if tray_icon:
        if state == "idle":
            tray_icon.icon = _ICON_IDLE
            tray_icon.title = "衔音令 — 就绪"
        elif state == "recording":
            tray_icon.icon = _ICON_RECORDING
            tray_icon.title = "● 录音中... (快捷键停止)"
        elif state == "processing":
            tray_icon.icon = _ICON_PROCESSING
            tray_icon.title = "⟳ 识别中..."
    # Floating indicator
    if _indicator:
        if state == "recording":
            _indicator.show()
        else:
            _indicator.hide()


def _notify(title: str, msg: str):
    try:
        ctypes.windll.user32.MessageBoxW(0, msg, title, 0x40)
    except Exception:
        pass

_toast_win = None  # 当前悬浮提示窗口(重复点击时先关旧的, 避免叠一堆)

def _show_toast(title: str, msg: str):
    """程序自绘悬浮提示(右下角, 2.5s 自动消失, 必定可见)。

    之前用 tray_icon.notify(Shell_NotifyIcon NIF_INFO 旧式气泡), 在 Win10/11 上
    经常被系统静默吞掉(专注助手/通知设置), 用户点了"修复热键"毫无反馈;
    也不用 _notify(MessageBoxW) — 模态弹窗在托盘菜单回调线程里会卡死关不掉。

    必须在 tk 主线程创建窗口; 从托盘回调线程调用时用 _tk_root.after(0, ...) 调度。"""
    global _toast_win
    if _tk_root is None:
        return
    try:
        import tkinter as tk
        from ctypes import wintypes
        if _toast_win is not None:
            try:
                _toast_win.destroy()
            except Exception:
                pass
        win = tk.Toplevel(_tk_root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.92)
        bg, fg = "#1f1f1f", "#e8e8e8"
        tk.Label(win, text=f"{title}\n{msg}", bg=bg, fg=fg,
                 font=("Microsoft YaHei", 10), padx=18, pady=10,
                 justify="left", anchor="w", wraplength=320).pack()
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        # 工作区 = 屏幕去掉任务栏, 与程序 DPI 坐标系一致
        rect = wintypes.RECT()
        ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        x = rect.right - w - 24
        y = rect.bottom - h - 24
        win.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        win.after(2500, win.destroy)
        _toast_win = win  # 防止局部变量被 GC 导致窗口闪现后消失
        log.info("Toast shown at (%d,%d)", x, y)
    except Exception as e:
        log.error("Toast failed: %s", e)

def repair_hotkeys():
    """托盘菜单: 立即修复键盘钩子(游戏/锁屏后热键失效时用)。

    _force_restart_keyboard 会换全新 listener + 清空累积状态, 等效于新进程,
    保证手动恢复真的有效; 完成后验证钩子线程存活, 失败会提示重启程序。"""
    try:
        import keyboard as kb
        _force_restart_keyboard(kb)
        # 验证新钩子监听线程确实活着
        ok = False
        try:
            lt = getattr(kb._listener, "listening_thread", None)
            ok = lt is not None and lt.is_alive()
        except Exception:
            pass
        log.info("Repair hotkeys done — hook thread alive=%s", ok)
        msg = "热键已修复，可以正常使用了" if ok else "修复失败：钩子未恢复，请重启程序"
        if _tk_root:
            _tk_root.after(0, lambda: _show_toast("衔音令", msg))
    except Exception as e:
        log.error("repair_hotkeys error: %s", e)
        if _tk_root:
            _tk_root.after(0, lambda: _show_toast("衔音令", "修复出错：%s" % e))

def _setup_tray():
    global tray_icon
    img = _create_tray_image()
    menu = pystray.Menu(
        pystray.MenuItem("🎤 衔音令", lambda: None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("🕘 重打上次结果", lambda: _retype_last()),
        pystray.MenuItem("📋 复制上次结果", lambda: _copy_last()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("⚙️ 设置", open_settings),
        pystray.MenuItem("🔧 修复热键", lambda: repair_hotkeys()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("退出", lambda: exit_app()),
    )
    tray_icon = pystray.Icon("voice_input", img, "衔音令", menu)
    return tray_icon

# ═══════════════════════════════════════════════════════════
# Entry point
# ═══════════════════════════════════════════════════════════
def _set_dpi_awareness():
    """Unify process DPI mode to per-monitor aware BEFORE any GUI is created.

    Without this, the PySide6 settings window flips the process to
    physical-pixel mode mid-run, while tkinter keeps its startup-cached
    logical screen size — the indicator bar then lands off-center with
    the wrong size. Setting it once at startup keeps every window in the
    same (physical) coordinate space for the whole process lifetime.

    Note: -4 must be passed as a full-width pointer (c_void_p), not a
    plain int — ctypes would truncate it to 32 bits and the call fails.
    """
    ok = False
    try:
        fn = ctypes.windll.user32.SetProcessDpiAwarenessContext
        fn.argtypes = [ctypes.c_void_p]  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        fn.restype = ctypes.c_bool
        ok = fn(ctypes.c_void_p(-4))
    except Exception:
        pass
    if not ok:
        # Fallback: legacy API DPI_AWARENESS_PER_MONITOR_AWARE = 2
        try:
            fn2 = ctypes.windll.shcore.SetProcessDpiAwareness
            fn2.argtypes = [ctypes.c_int]
            fn2.restype = ctypes.c_long
            ok = fn2(2) == 0  # S_OK
        except Exception:
            ok = False
    # Report the resulting awareness (0=unaware, 1=system, 2=per-monitor)
    try:
        cur = ctypes.c_int(-1)
        ctypes.windll.shcore.GetProcessDpiAwareness(0, ctypes.byref(cur))
        name = {0: "unaware", 1: "system", 2: "per-monitor"}.get(cur.value, cur.value)
        log.info("DPI awareness set: %s", name)
    except Exception:
        log.info("DPI awareness set: %s", "per-monitor" if ok else "failed")


# ═══════════════════════════════════════════════════════════
# Single instance guard
# ═══════════════════════════════════════════════════════════
_inst_mutex = None  # 句柄必须存模块级, 被 GC 回收互斥体就失效了


def _acquire_single_instance() -> bool:
    """命名互斥体防重复启动(双击两次会抢麦克风/热键, 显存也会翻倍)。

    任何异常都放行 —— 宁可多开一个, 也不能因为这里出错导致程序打不开。
    """
    global _inst_mutex
    try:
        k32 = ctypes.windll.kernel32
        _inst_mutex = k32.CreateMutexW(None, False, "Local\\XianYinLing_SingleInstance")
        if not _inst_mutex:
            return True
        return k32.GetLastError() != 183  # ERROR_ALREADY_EXISTS
    except Exception as e:
        log.warning("Single-instance check failed, allowing start: %s", e)
        return True


def main():
    global _tk_root, _indicator

    signal.signal(signal.SIGINT, signal.SIG_IGN)
    _set_dpi_awareness()
    log.info("=== Voice Input starting ===")

    if not _acquire_single_instance():
        log.info("Another instance is already running - exiting")
        return

    # 0. Self-heal: config wants autostart but shortcut is missing → re-create.
    #    (Never removes an existing shortcut here — only settings save disables.)
    try:
        if _config.get("general", {}).get("autostart"):
            autostart.set_enabled(True)
            log.info("Autostart shortcut ensured")
    except Exception as e:
        log.error("Autostart sync failed: %s", e)

    # 1. Load model on main thread (avoids tkinter thread conflicts)
    load_model()

    # 2. Create tk root on main thread (Python 3.12 requirement)
    _tk_root = tk.Tk()
    _tk_root.withdraw()

    # 3. Create floating indicator
    _indicator = FloatingIndicator(_tk_root, _config.get("appearance", {}))

    # 4. Setup system tray (with async open_settings)
    tray = _setup_tray()

    # 5. Register hotkeys from config
    _register_hotkeys()

    # 5.1 Keyboard hook watchdog — diagnoses hotkey death after settings window
    threading.Thread(target=_keyboard_watchdog, daemon=True).start()

    # 6. Run pystray in background thread
    tray.run_detached()
    log.info("Tray running (detached)")

    # 7. Tk main loop on MAIN thread
    log.info("Entering tk main loop")
    _tk_root.mainloop()

    log.info("=== Voice Input exiting ===")


if __name__ == "__main__":
    main()
