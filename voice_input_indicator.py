"""
Voice Input — Floating recording indicator overlay.
Creates a topmost tkinter bar at screen top/bottom during recording.
"""

import tkinter as tk
import logging
import ctypes
import ctypes.wintypes

log = logging.getLogger("voice_input")

# SPI_GETWORKAREA: work area = screen minus taskbar (primary monitor)
_SPI_GETWORKAREA = 0x0030


class FloatingIndicator:
    """A topmost colored bar that appears while recording."""

    def __init__(self, tk_root: tk.Tk, config: dict):
        self._root = tk_root
        self._win: tk.Toplevel | None = None
        self._config = config  # appearance config dict

    # ── Public API ──────────────────────────────────────

    def show(self):
        """Show the indicator. Safe to call from any thread."""
        if self._root is None:
            return
        self._root.after(0, self._create)

    def hide(self):
        """Hide the indicator. Safe to call from any thread."""
        if self._root is None:
            return
        self._root.after(0, self._destroy)

    def update_style(self, color: str | None = None,
                     position: str | None = None,
                     opacity: float | None = None):
        """Update appearance without recreating. Call after config change."""
        if color is not None:
            self._config["indicator_color"] = color
        if position is not None:
            self._config["indicator_position"] = position
        if opacity is not None:
            self._config["indicator_opacity"] = opacity
        # Apply to existing window if visible
        self._root.after(0, self._restyle)

    # ── Internal ────────────────────────────────────────

    def _work_height(self, fallback: int) -> int:
        """Screen height minus taskbar (work area). Fallback to full height."""
        try:
            rect = ctypes.wintypes.RECT()
            ctypes.windll.user32.SystemParametersInfoW(
                _SPI_GETWORKAREA, 0, ctypes.byref(rect), 0)
            return rect.bottom - rect.top
        except Exception:
            return fallback

    def _dpi_scale(self) -> float:
        """Current DPI scaling factor (1.0 = 100%, 1.5 = 150%)."""
        try:
            dpi = ctypes.windll.user32.GetDpiForSystem()
            if dpi:
                return dpi / 96.0
        except Exception:
            pass
        return 1.0

    def _bar_size(self):
        """Bar size in the current coordinate space, scaled by DPI."""
        s = self._dpi_scale()
        return max(1, round(280 * s)), max(1, round(36 * s))

    def _create(self):
        if self._win is not None:
            return
        color = self._config.get("indicator_color", "#F44336")
        opacity = self._config.get("indicator_opacity", 0.88)
        position = self._config.get("indicator_position", "top")

        win = tk.Toplevel(self._root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.attributes("-alpha", opacity)
        win.configure(bg=color)

        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        work_h = self._work_height(sh)
        w, h = self._bar_size()
        x = (sw - w) // 2
        y = 0 if position == "top" else work_h - h
        geo = f"{w}x{h}+{x}+{y}"
        log.info("Indicator pos=%s screen=%sx%s work_h=%s dpi_scale=%s geometry=%s",
                 position, sw, sh, work_h, self._dpi_scale(), geo)
        win.geometry(geo)
        win.update_idletasks()
        win.update()
        log.info("Indicator actual position: x=%s y=%s size=%s", win.winfo_x(), win.winfo_y(), win.winfo_geometry())

        tk.Label(win, text="● 正在录音中...  按快捷键停止",
                 fg="white", bg=color,
                 font=("Microsoft YaHei", 11, "bold")).pack(expand=True)
        self._win = win
        log.debug("Indicator shown")

    def _destroy(self):
        if self._win is not None:
            try:
                self._win.destroy()
            except Exception:
                pass
            self._win = None
            log.debug("Indicator hidden")

    def _restyle(self):
        """Apply current style to existing window."""
        if self._win is None:
            return
        color = self._config.get("indicator_color", "#F44336")
        opacity = self._config.get("indicator_opacity", 0.88)
        position = self._config.get("indicator_position", "top")
        self._win.configure(bg=color)
        self._win.attributes("-alpha", opacity)
        sw = self._win.winfo_screenwidth()
        w, h = self._bar_size()
        x = (sw - w) // 2
        y = 0 if position == "top" else self._work_height(self._win.winfo_screenheight()) - h
        self._win.geometry(f"{w}x{h}+{x}+{y}")
        # Update label background
        for child in self._win.winfo_children():
            if isinstance(child, tk.Label):
                child.configure(bg=color)
