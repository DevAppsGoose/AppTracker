"""Компактний віджет статистики екранного часу для Windows 11.

Витягує реальні іконки .exe, читає людські назви програм із властивостей файлу
(FileDescription через version.dll), об'єднує пов'язані процеси, підтримує
режими «День» / «Тиждень», міні-календар, плавний скрол і керування схованими програмами.
"""

import calendar
import ctypes
import json
import os
import queue
import sys
import time
import tkinter as tk
import tkinter.font as tkfont
from ctypes import wintypes
from datetime import date, timedelta
from pathlib import Path

import psutil
import pystray
from PIL import Image, ImageDraw, ImageTk

BASE_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AppTracker"
BASE_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = BASE_DIR / "time_log.json"
PATHS_PATH = BASE_DIR / "app_paths.json"
EXCLUDED_PATH = BASE_DIR / "excluded.json"
ICON_PATH = BASE_DIR / "Edit Goose.png"
ALT_ICON_PATH = BASE_DIR / "icon.png"

REFRESH_MS = 1000
SLOW_EVERY = 5
POLL_MS = 150
CLOCK_DRIFT_LIMIT = 5.0
ERROR_ALREADY_EXISTS = 183

WM_SETICON = 0x0080
ICON_SMALL = 0
ICON_BIG = 1

BG = "#18181f"
FG = "#ececf1"
MUTED = "#9a9aab"
DIM = "#55555f"
CARD = "#22222b"
CARD_HOVER = "#2a2a36"
CARD_BORDER = "#2e2e3a"
TRACK = "#353542"
ACCENT = "#a594f9"
ACCENT_SOFT = "#6e62ad"

UA_WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд")
UA_MONTHS = (
    "", "Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень",
    "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень",
)

BROWSERS = {
    "msedge.exe", "chrome.exe", "firefox.exe",
    "opera.exe", "brave.exe", "vivaldi.exe",
}

BASE_EXCLUDED = {
    "explorer.exe", "taskmgr.exe", "pythonw.exe", "python.exe",
    "openwith.exe", "wallpaperui.exe", "wallpaper32.exe", "wallpaper64.exe",
    "steamwebhelper.exe", "snippingtool.exe", "windowsterminal.exe",
    "vscodium.exe",
    "searchhost.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    "dwm.exe", "lockapp.exe", "applicationframehost.exe",
    "searchapp.exe", "searchui.exe", "textinputhost.exe", "sihost.exe",
    "logonui.exe", "winlogon.exe", "csrss.exe", "consent.exe",
    "runtimebroker.exe", "backgroundtaskhost.exe", "widgets.exe",
    "widgetservice.exe", "fontdrvhost.exe", "taskhostw.exe",
}

CUSTOM_NAMES = {
    "virtualboxvm.exe": "VirtualBox",
    "virtualbox.exe": "VirtualBox",
    "msedge.exe": "Microsoft Edge",
    "chrome.exe": "Google Chrome",
    "telegram.exe": "Telegram",
    "capcut.exe": "CapCut",
    "claude.exe": "Claude",
    "notepad.exe": "Блокнот",
}


def load_user_excluded() -> set[str]:
    try:
        with EXCLUDED_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, list):
            return {str(x).lower() for x in raw if x}
    except Exception:
        pass
    return set()


def save_user_excluded(items: set[str]) -> None:
    tmp = EXCLUDED_PATH.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(sorted(items), f, ensure_ascii=False, indent=2)
    os.replace(tmp, EXCLUDED_PATH)


def is_visible(exe: str, user_excluded: set[str]) -> bool:
    lname = exe.lower()
    if lname in user_excluded:
        return False
    if lname in BROWSERS:
        return True
    return lname not in BASE_EXCLUDED


# ---------- Win32 API: іконки та FileDescription із .exe ----------
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
version_dll = ctypes.WinDLL("version", use_last_error=True)


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", ctypes.c_long),
        ("bmWidth", ctypes.c_long),
        ("bmHeight", ctypes.c_long),
        ("bmWidthBytes", ctypes.c_long),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


shell32.ExtractIconExW.argtypes = [
    wintypes.LPCWSTR, ctypes.c_int,
    ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.HICON), wintypes.UINT
]
shell32.ExtractIconExW.restype = wintypes.UINT
shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [wintypes.LPCWSTR]
shell32.SetCurrentProcessExplicitAppUserModelID.restype = ctypes.HRESULT

user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.DestroyIcon.restype = wintypes.BOOL
user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]
user32.CreateIconIndirect.restype = wintypes.HICON
user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.POINTER(ICONINFO)]
user32.GetIconInfo.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
gdi32.GetObjectW.restype = ctypes.c_int
gdi32.CreateDIBSection.argtypes = [
    wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
    ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD
]
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.UINT, wintypes.UINT, ctypes.c_void_p]
gdi32.CreateBitmap.restype = wintypes.HBITMAP
gdi32.GetDIBits.argtypes = [
    wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
    ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT
]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL

version_dll.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
version_dll.GetFileVersionInfoSizeW.restype = wintypes.DWORD
version_dll.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
version_dll.GetFileVersionInfoW.restype = wintypes.BOOL
version_dll.VerQueryValueW.argtypes = [
    ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)
]
version_dll.VerQueryValueW.restype = wintypes.BOOL


def set_app_user_model_id() -> None:
    try:
        shell32.SetCurrentProcessExplicitAppUserModelID("AppTracker.LocalScreenTime.UI")
    except Exception:
        pass


def pil_to_hicon(pil_img: Image.Image, size: int) -> wintypes.HICON | None:
    """Конвертує PIL.Image напряму у нативний Win32 HICON (32-bit BGRA з альфою)."""
    img = pil_img.convert("RGBA").resize((size, size), Image.LANCZOS)
    bgra = img.tobytes("raw", "BGRA")

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = size
    bmi.biHeight = -size
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0

    bits = ctypes.c_void_p()
    hdc = user32.GetDC(None)
    hbm_color = gdi32.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    user32.ReleaseDC(None, hdc)
    if not hbm_color or not bits.value:
        return None

    ctypes.memmove(bits.value, bgra, len(bgra))
    hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, None)

    ii = ICONINFO()
    ii.fIcon = True
    ii.hbmMask = hbm_mask
    ii.hbmColor = hbm_color

    hicon = user32.CreateIconIndirect(ctypes.byref(ii))
    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)
    return hicon or None


def read_exe_description(exe_path: str) -> str | None:
    if not exe_path or not os.path.isfile(exe_path):
        return None
    handle = wintypes.DWORD(0)
    size = version_dll.GetFileVersionInfoSizeW(exe_path, ctypes.byref(handle))
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not version_dll.GetFileVersionInfoW(exe_path, 0, size, buf):
        return None

    trans_ptr = ctypes.c_void_p()
    trans_len = wintypes.UINT(0)
    if not version_dll.VerQueryValueW(
        buf, r"\VarFileInfo\Translation", ctypes.byref(trans_ptr), ctypes.byref(trans_len)
    ) or trans_len.value < 4:
        return None

    lang, codepage = ctypes.cast(trans_ptr, ctypes.POINTER(wintypes.WORD * 2)).contents
    sub_block = f"\\StringFileInfo\\{lang:04x}{codepage:04x}\\FileDescription"

    desc_ptr = ctypes.c_void_p()
    desc_len = wintypes.UINT(0)
    if version_dll.VerQueryValueW(buf, sub_block, ctypes.byref(desc_ptr), ctypes.byref(desc_len)) and desc_len.value > 0:
        desc = ctypes.wstring_at(desc_ptr).strip()
        if desc and not desc.lower().endswith(".exe"):
            return desc
    return None


def extract_exe_icon(exe_path: str, size: int) -> Image.Image | None:
    if not exe_path or not os.path.isfile(exe_path):
        return None

    large = wintypes.HICON()
    small = wintypes.HICON()
    count = shell32.ExtractIconExW(exe_path, 0, ctypes.byref(large), ctypes.byref(small), 1)
    if count == 0:
        return None

    hicon = large.value or small.value
    if not hicon:
        return None

    info = ICONINFO()
    if not user32.GetIconInfo(hicon, ctypes.byref(info)):
        if large.value:
            user32.DestroyIcon(large.value)
        if small.value:
            user32.DestroyIcon(small.value)
        return None

    img = None
    try:
        hbmp = info.hbmColor or info.hbmMask
        bm = BITMAP()
        if gdi32.GetObjectW(hbmp, ctypes.sizeof(bm), ctypes.byref(bm)) != 0:
            w, h = bm.bmWidth, bm.bmHeight
            if not info.hbmColor:
                h //= 2
            if w > 0 and h > 0:
                bmi = BITMAPINFOHEADER()
                bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
                bmi.biWidth = w
                bmi.biHeight = -h
                bmi.biPlanes = 1
                bmi.biBitCount = 32
                bmi.biCompression = 0

                buf = ctypes.create_string_buffer(w * h * 4)
                hdc = user32.GetDC(None)
                try:
                    if info.hbmColor:
                        gdi32.GetDIBits(hdc, info.hbmColor, 0, h, buf, ctypes.byref(bmi), 0)
                        img = Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1).copy()
                        if img.getextrema()[3] == (0, 0) and info.hbmMask:
                            mbuf = ctypes.create_string_buffer(w * h * 4)
                            gdi32.GetDIBits(hdc, info.hbmMask, 0, h, mbuf, ctypes.byref(bmi), 0)
                            mask = Image.frombuffer("RGBA", (w, h), mbuf.raw, "raw", "BGRA", 0, 1)
                            alpha = mask.getchannel("R").point(lambda p: 0 if p > 128 else 255)
                            img.putalpha(alpha)
                finally:
                    user32.ReleaseDC(None, hdc)
    finally:
        if info.hbmColor:
            gdi32.DeleteObject(info.hbmColor)
        if info.hbmMask:
            gdi32.DeleteObject(info.hbmMask)
        if large.value:
            user32.DestroyIcon(large.value)
        if small.value:
            user32.DestroyIcon(small.value)

    if img is None:
        return None
    return img.resize((size, size), Image.LANCZOS)


def make_fallback_icon(size: int) -> Image.Image:
    big = size * 4
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = big // 4
    d.rounded_rectangle((0, 0, big - 1, big - 1), radius=r, fill=(53, 53, 66, 255))
    d.ellipse((big * 0.28, big * 0.28, big * 0.72, big * 0.72), fill=(165, 148, 249, 255))
    return img.resize((size, size), Image.LANCZOS)


_mutex_handle = None


def already_running() -> bool:
    global _mutex_handle
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    _mutex_handle = kernel32.CreateMutexW(None, False, "Local\\LocalScreenTimeUI")
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        hwnd = user32.FindWindowW("TkTopLevel", "Екранний час")
        if hwnd:
            user32.ShowWindow(hwnd, 9)
            user32.SetForegroundWindow(hwnd)
        return True
    return False


def enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def make_tray_image(size: int = 64) -> Image.Image:
    for p in (ICON_PATH, ALT_ICON_PATH):
        if p.is_file():
            try:
                return Image.open(p).convert("RGBA").resize((size, size), Image.LANCZOS)
            except Exception:
                pass

    big = 256
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    accent = (165, 148, 249, 255)
    track = (150, 150, 165, 120)
    box = (26, 26, big - 26, big - 26)
    ring = 24

    d.ellipse(box, outline=track, width=ring)
    d.arc(box, start=-90, end=170, fill=accent, width=ring)

    cx = cy = big // 2
    hand = 14
    for end in ((cx, cy - 66), (cx + 48, cy)):
        d.line([(cx, cy), end], fill=accent, width=hand)
        d.ellipse((end[0] - hand // 2, end[1] - hand // 2,
                   end[0] + hand // 2, end[1] + hand // 2), fill=accent)
    d.ellipse((cx - hand // 2, cy - hand // 2, cx + hand // 2, cy + hand // 2), fill=accent)

    return img.resize((size, size), Image.LANCZOS)


def fmt_time(seconds: int) -> str:
    h, rem = divmod(max(0, int(seconds)), 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def fmt_short_hm(seconds: int) -> str:
    mins = round(max(0, int(seconds)) / 60)
    if mins == 0:
        return "0 хв"
    h, m = divmod(mins, 60)
    if h == 0:
        return f"{m} хв"
    return f"{h} г {m:02d} хв"


def fmt_percent(part: int, total: int) -> str:
    if total <= 0 or part <= 0:
        return "0%"
    pct = part * 100 / total
    return "<1%" if pct < 1 else f"{round(pct)}%"


def fallback_name(exe: str) -> str:
    name = exe[:-4] if exe.lower().endswith(".exe") else exe
    return name[:1].upper() + name[1:] if name.islower() else name


def file_signature(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def read_log(user_excluded: set[str]) -> dict | None:
    try:
        with LOG_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        return None
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, dict[str, int]] = {}
    for day, apps in raw.items():
        if not isinstance(apps, dict):
            continue
        clean[day] = {str(k): int(v) for k, v in apps.items()
                      if isinstance(v, (int, float)) and v > 0 and is_visible(str(k), user_excluded)}
    return clean


def read_paths() -> dict[str, str]:
    try:
        with PATHS_PATH.open("r", encoding="utf-8") as f:
            raw = json.load(f)
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items()}
    except Exception:
        pass
    return {}


def draw_rounded_poly(cv: tk.Canvas, x0: float, y0: float, x1: float, y1: float,
                      r: float, **kwargs) -> int:
    pts = [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]
    return cv.create_polygon(pts, smooth=True, **kwargs)


class App:
    def __init__(self) -> None:
        set_app_user_model_id()
        enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Екранний час")
        self.root.configure(bg=BG)
        self.s = self.root.winfo_fpixels("1i") / 96.0

        base_icon = make_tray_image(128)
        self._win_icon = ImageTk.PhotoImage(base_icon.resize((32, 32), Image.LANCZOS))
        self.root.iconphoto(True, self._win_icon)
        self._hicon_small = pil_to_hicon(base_icon, 32)
        self._hicon_big = pil_to_hicon(base_icon, 64)

        self.root.geometry(f"{int(380 * self.s)}x{int(620 * self.s)}")
        self.root.minsize(int(330 * self.s), int(400 * self.s))

        self.f_total = tkfont.Font(family="Segoe UI Light", size=26)
        self.f_sub = tkfont.Font(family="Segoe UI", size=9)
        self.f_name = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.f_time = tkfont.Font(family="Segoe UI", size=9)
        self.f_pct = tkfont.Font(family="Segoe UI", size=8)
        self.f_nav = tkfont.Font(family="Segoe UI Semibold", size=10)
        self.f_arrow = tkfont.Font(family="Segoe UI", size=14)
        self.f_chart = tkfont.Font(family="Segoe UI", size=8)

        self.data: dict[str, dict[str, int]] = {}
        self.app_paths: dict[str, str] = read_paths()
        self.user_excluded: set[str] = load_user_excluded()
        self.icon_cache: dict[str, ImageTk.PhotoImage] = {}
        self.name_cache: dict[str, str] = {}

        self.data_version = 0
        self.file_sig = None
        self.paths_sig = None
        self.excl_sig = None
        self.options_stamp = None

        self.mode = "day"
        self.selected = "today"
        self.week_offset = 0
        self.hovered_bar: int | None = None
        self.bar_hitboxes: list[tuple[float, float, date, int]] = []

        self.options: list[tuple[str, str]] = [("Сьогодні", "today")]
        self.items: list[tuple[str, int, str, set[str]]] = []
        self.week_days: list[tuple[date, int]] = []
        self.total = 0
        self.daily_avg = 0
        self.tick_count = 0

        self._poll_after_id: str | None = None
        self._tick_after_id: str | None = None
        self._win_anim_id: str | None = None
        self._last_poll_wall = time.time()
        self._last_tick_wall = time.time()

        self.struct_sig = None
        self.rows: list[dict] = []
        self.card_hitboxes: list[tuple[float, float, str, set[str]]] = []

        # Плавний скрол списку
        self.scroll_current = 0.0
        self.scroll_target = 0.0
        self.scroll_max = 0.0
        self.scroll_anim_id: str | None = None

        self.ctx_menu: tk.Toplevel | None = None
        self.cal_popup: tk.Toplevel | None = None
        self.excl_popup: tk.Toplevel | None = None

        self.cal_btn_box: tuple[float, float, float, float] | None = None
        self.cal_hovered = False
        self.excl_btn_hovered = False
        self.excl_btn_visible = False

        self.last_mode_sig = None
        self.last_switch_sig = None
        self.last_chart_sig = None
        self.last_excl_bar_sig = None

        self.commands: queue.Queue[str] = queue.Queue()
        self.tray: pystray.Icon | None = None

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

        self._start_tray()
        self._schedule_poll(POLL_MS)
        self._schedule_tick(REFRESH_MS)

    def _schedule_poll(self, delay_ms: int) -> None:
        if self._poll_after_id is not None:
            try:
                self.root.after_cancel(self._poll_after_id)
            except Exception:
                pass
            self._poll_after_id = None
        self._last_poll_wall = time.time()
        self._poll_after_id = self.root.after(delay_ms, self._poll)

    def _schedule_tick(self, delay_ms: int) -> None:
        if self._tick_after_id is not None:
            try:
                self.root.after_cancel(self._tick_after_id)
            except Exception:
                pass
            self._tick_after_id = None
        self._last_tick_wall = time.time()
        self._tick_after_id = self.root.after(delay_ms, self._tick)

    def _cancel_win_anim(self) -> None:
        if self._win_anim_id is not None:
            try:
                self.root.after_cancel(self._win_anim_id)
            except Exception:
                pass
            self._win_anim_id = None

    def _animate_popup_open(self, popup: tk.Toplevel, target_x: int, target_y: int,
                            offset_y: int = 8) -> None:
        """Плавна поява попапу з легким зсувом та fade-in."""
        start_y = target_y + offset_y
        try:
            popup.attributes("-alpha", 0.0)
            popup.geometry(f"+{target_x}+{start_y}")
        except tk.TclError:
            return

        steps = 8
        state = {"step": 0}

        def tick() -> None:
            if not popup.winfo_exists():
                return
            state["step"] += 1
            t = state["step"] / steps
            eased = 1.0 - (1.0 - t) ** 3
            cur_y = round(start_y + (target_y - start_y) * eased)
            try:
                popup.attributes("-alpha", min(1.0, eased))
                popup.geometry(f"+{target_x}+{cur_y}")
            except tk.TclError:
                return
            if state["step"] < steps:
                popup.after(14, tick)

        popup.after(10, tick)

    def _apply_win32_icon(self) -> None:
        """Призначає Win32 HICON безпосередньо зовнішньому вікну Tkinter (заголовок + панель завдань)."""
        try:
            self.root.update_idletasks()
            hwnd = self.root.winfo_id()
            parent = user32.GetParent(hwnd)
            if parent:
                hwnd = parent
            if self._hicon_small:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, self._hicon_small)
            if self._hicon_big:
                user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, self._hicon_big)
        except Exception:
            pass

    def _resolve_exe_path(self, exe: str) -> str | None:
        p = self.app_paths.get(exe)
        if p and os.path.isfile(p):
            return p
        for k, v in self.app_paths.items():
            if k.lower() == exe.lower() and os.path.isfile(v):
                return v
        target = exe.lower()
        for proc in psutil.process_iter(["name", "exe"]):
            try:
                if (proc.info["name"] or "").lower() == target and proc.info["exe"]:
                    self.app_paths[exe] = proc.info["exe"]
                    return proc.info["exe"]
            except (psutil.Error, OSError):
                continue
        return None

    def _get_display_name(self, exe: str) -> str:
        lname = exe.lower()
        if lname in CUSTOM_NAMES:
            return CUSTOM_NAMES[lname]
        if exe in self.name_cache:
            return self.name_cache[exe]

        exe_path = self._resolve_exe_path(exe)
        desc = read_exe_description(exe_path) if exe_path else None
        result = desc if desc else fallback_name(exe)
        self.name_cache[exe] = result
        return result

    def _get_icon(self, exe: str) -> ImageTk.PhotoImage:
        if exe in self.icon_cache:
            return self.icon_cache[exe]

        icon_size = max(20, int(24 * self.s))
        exe_path = self._resolve_exe_path(exe)
        pil_img = extract_exe_icon(exe_path, icon_size) if exe_path else None
        if pil_img is None:
            pil_img = make_fallback_icon(icon_size)

        tk_img = ImageTk.PhotoImage(pil_img)
        self.icon_cache[exe] = tk_img
        return tk_img

    # ---------- трей ----------
    def _start_tray(self) -> None:
        try:
            menu = pystray.Menu(
                pystray.MenuItem("Відкрити статистику", self._tray_open, default=True),
                pystray.MenuItem("Сховані програми", self._tray_excluded),
                pystray.MenuItem("Вихід", self._tray_quit),
            )
            self.tray = pystray.Icon("screen_time", make_tray_image(), "Екранний час", menu)
            self.tray.run_detached()
        except Exception:
            self.tray = None
            self.show_window()

    def _tray_open(self, _icon=None, _item=None) -> None:
        self.commands.put("show")

    def _tray_excluded(self, _icon=None, _item=None) -> None:
        self.commands.put("excluded")

    def _tray_quit(self, _icon=None, _item=None) -> None:
        self.commands.put("quit")

    def _poll(self) -> None:
        try:
            while True:
                cmd = self.commands.get_nowait()
                if cmd == "show":
                    self.show_window()
                elif cmd == "excluded":
                    self.show_window()
                    self.root.after(60, self._open_excluded_popup)
                elif cmd == "quit":
                    self.quit_app()
                    return
        except queue.Empty:
            pass
        finally:
            if self.root.winfo_exists():
                self._schedule_poll(POLL_MS)

    def show_window(self) -> None:
        self._cancel_win_anim()
        self._schedule_poll(POLL_MS)
        self._schedule_tick(REFRESH_MS)
        try:
            self.root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.root.deiconify()
        self._apply_win32_icon()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(200, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()
        self.root.update_idletasks()
        self.options_stamp = None
        self.file_sig = None
        self._refresh_data()

        steps = 7
        state = {"step": 0}

        def fade_in() -> None:
            self._win_anim_id = None
            if not self.root.winfo_exists():
                return
            state["step"] += 1
            alpha = min(1.0, (state["step"] / steps) ** 0.7)
            try:
                self.root.attributes("-alpha", alpha)
            except tk.TclError:
                return
            if state["step"] < steps:
                self._win_anim_id = self.root.after(14, fade_in)

        self._win_anim_id = self.root.after(10, fade_in)

    def hide_window(self) -> None:
        self._close_popups()
        self._cancel_win_anim()
        try:
            cur_alpha = float(self.root.attributes("-alpha"))
        except Exception:
            cur_alpha = 1.0

        if cur_alpha <= 0.05 or self.root.state() == "withdrawn":
            self.root.withdraw()
            return

        steps = 5
        state = {"step": 0}

        def fade_out() -> None:
            self._win_anim_id = None
            if not self.root.winfo_exists():
                return
            state["step"] += 1
            alpha = max(0.0, cur_alpha * (1.0 - state["step"] / steps))
            try:
                self.root.attributes("-alpha", alpha)
            except tk.TclError:
                self.root.withdraw()
                return
            if state["step"] < steps:
                self._win_anim_id = self.root.after(12, fade_out)
            else:
                self.root.withdraw()
                try:
                    self.root.attributes("-alpha", 1.0)
                except tk.TclError:
                    pass

        self._win_anim_id = self.root.after(10, fade_out)

    def on_close(self) -> None:
        if self.tray is not None:
            self.hide_window()
        else:
            self.quit_app()

    def quit_app(self) -> None:
        self._close_popups()
        self._cancel_win_anim()
        for aid in (self._poll_after_id, self._tick_after_id, self.scroll_anim_id):
            if aid is not None:
                try:
                    self.root.after_cancel(aid)
                except Exception:
                    pass
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
            self.tray = None
        if self._hicon_small:
            user32.DestroyIcon(self._hicon_small)
            self._hicon_small = None
        if self._hicon_big:
            user32.DestroyIcon(self._hicon_big)
            self._hicon_big = None
        self.root.destroy()

    # ---------- побудова інтерфейсу ----------
    def _build_ui(self) -> None:
        s = self.s
        pad = int(14 * s)

        self.mode_bar = tk.Canvas(self.root, bg=BG, highlightthickness=0, bd=0,
                                  height=int(30 * s))
        self.mode_bar.pack(fill="x", padx=pad, pady=(pad, int(6 * s)))
        self.mode_bar.bind("<Configure>", lambda _e: self._draw_mode_bar())
        self.mode_bar.bind("<Button-1>", self._on_mode_click)
        self.mode_bar.bind("<Motion>", self._on_mode_motion)

        self.switcher = tk.Canvas(self.root, bg=BG, highlightthickness=0, bd=0,
                                  height=int(32 * s))
        self.switcher.pack(fill="x", padx=pad, pady=(0, int(4 * s)))
        self.switcher.bind("<Configure>", lambda _e: self._draw_switcher())
        self.switcher.bind("<Button-1>", self._on_switcher_click)
        self.switcher.bind("<Motion>", self._on_switcher_motion)
        self.switcher.bind("<Leave>", self._on_switcher_leave)

        self.total_label = tk.Label(self.root, text="00:00:00", bg=BG, fg=FG,
                                    font=self.f_total, anchor="w")
        self.total_label.pack(fill="x", padx=pad + int(2 * s), pady=(int(2 * s), 0))

        self.sub_label = tk.Label(self.root, text="", bg=BG, fg=MUTED,
                                  font=self.f_sub, anchor="w")
        self.sub_label.pack(fill="x", padx=pad + int(2 * s), pady=(0, int(6 * s)))
        self.sub_label.pack_forget()

        self.chart_wrap = tk.Frame(self.root, bg=BG)
        self.chart_canvas = tk.Canvas(self.chart_wrap, bg=BG, highlightthickness=0, bd=0,
                                      height=int(136 * s))
        self.chart_canvas.pack(fill="x")
        self.chart_canvas.bind("<Configure>", lambda _e: self._draw_chart(force=True))
        self.chart_canvas.bind("<Motion>", self._on_chart_motion)
        self.chart_canvas.bind("<Leave>", self._on_chart_leave)
        self.chart_canvas.bind("<Button-1>", self._on_chart_click)

        self.excl_bar = tk.Canvas(self.root, bg=BG, highlightthickness=0, bd=0,
                                  height=int(26 * s))
        self.excl_bar.bind("<Configure>", lambda _e: self._draw_excl_bar(force=True))
        self.excl_bar.bind("<Button-1>", lambda _e: self._open_excluded_popup())
        self.excl_bar.bind("<Enter>", self._on_excl_enter)
        self.excl_bar.bind("<Leave>", self._on_excl_leave)

        self.body = tk.Frame(self.root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=pad, pady=(0, pad))

        self.canvas = tk.Canvas(self.body, bg=BG, highlightthickness=0, bd=0,
                                yscrollincrement=1)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _e: self._render())
        self.canvas.bind("<Button-3>", self._on_card_right_click)
        self.root.bind_all("<MouseWheel>", self._on_wheel)

    def _close_popups(self) -> None:
        self._close_ctx_menu()
        self._close_calendar()
        self._close_excluded_popup()

    # ---------- плавний скрол ----------
    def _reset_scroll(self) -> None:
        if self.scroll_anim_id is not None:
            try:
                self.root.after_cancel(self.scroll_anim_id)
            except Exception:
                pass
            self.scroll_anim_id = None
        self.scroll_current = 0.0
        self.scroll_target = 0.0
        self.canvas.yview_moveto(0)

    def _on_wheel(self, event) -> None:
        if self.excl_popup is not None or self.cal_popup is not None:
            return
        if self.scroll_max <= 0:
            return

        self._close_ctx_menu()
        steps = -event.delta / 120.0
        impulse = steps * (68.0 * self.s)
        self.scroll_target = max(0.0, min(self.scroll_max, self.scroll_target + impulse))

        if self.scroll_anim_id is None:
            self._animate_scroll()

    def _animate_scroll(self) -> None:
        diff = self.scroll_target - self.scroll_current
        if abs(diff) < 0.35:
            self.scroll_current = self.scroll_target
            self.scroll_anim_id = None
        else:
            self.scroll_current += diff * 0.26
            self.scroll_anim_id = self.root.after(16, self._animate_scroll)

        total_h = self.scroll_max + max(1, self.canvas.winfo_height())
        if total_h > 0:
            self.canvas.yview_moveto(self.scroll_current / total_h)

    # ---------- кнопка-око та керування схованими програмами ----------
    def _sync_excl_bar(self) -> None:
        s = self.s
        pad = int(14 * s)
        should_show = len(self.user_excluded) > 0
        if should_show != self.excl_btn_visible:
            self.excl_btn_visible = should_show
            if should_show:
                self.excl_bar.pack(side="bottom", fill="x", padx=pad, pady=(0, pad))
                self.body.pack_configure(pady=(0, int(6 * s)))
            else:
                self.excl_bar.pack_forget()
                self.body.pack_configure(pady=(0, pad))
        if should_show:
            self._draw_excl_bar()

    def _draw_eye_glyph(self, c: tk.Canvas, cx: float, cy: float, color: str) -> None:
        s = self.s
        rx = int(7.5 * s)
        ry = int(4.5 * s)
        c.create_arc(cx - rx, cy - ry * 1.4, cx + rx, cy + ry * 1.4,
                     start=15, extent=150, style="arc", outline=color, width=max(1, int(1.3 * s)))
        c.create_arc(cx - rx, cy - ry * 1.4, cx + rx, cy + ry * 1.4,
                     start=195, extent=150, style="arc", outline=color, width=max(1, int(1.3 * s)))
        pr = max(1.5, 2.0 * s)
        c.create_oval(cx - pr, cy - pr, cx + pr, cy + pr, fill=color, width=0)

    def _draw_excl_bar(self, force: bool = False) -> None:
        c = self.excl_bar
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        count = len(self.user_excluded)
        sig = (w, h, count, self.excl_btn_hovered)
        if not force and sig == self.last_excl_bar_sig:
            return
        self.last_excl_bar_sig = sig

        s = self.s
        c.delete("all")
        fill_col = CARD_HOVER if self.excl_btn_hovered else CARD
        out_col = ACCENT_SOFT if self.excl_btn_hovered else CARD_BORDER
        draw_rounded_poly(c, 0, 0, w - 1, h - 1, int(7 * s),
                          fill=fill_col, outline=out_col, width=1)

        label = f"Сховані програми ({count})"
        txt_w = self.f_pct.measure(label)
        icon_w = int(16 * s)
        gap = int(6 * s)
        start_x = (w - (icon_w + gap + txt_w)) / 2

        col = ACCENT if self.excl_btn_hovered else MUTED
        self._draw_eye_glyph(c, start_x + icon_w / 2, h / 2, col)
        c.create_text(start_x + icon_w + gap, h / 2, anchor="w",
                      text=label, font=self.f_pct, fill=FG if self.excl_btn_hovered else MUTED)

    def _on_excl_enter(self, _event) -> None:
        self.excl_btn_hovered = True
        self.excl_bar.configure(cursor="hand2")
        self._draw_excl_bar(force=True)

    def _on_excl_leave(self, _event) -> None:
        self.excl_btn_hovered = False
        self.excl_bar.configure(cursor="")
        self._draw_excl_bar(force=True)

    def _close_excluded_popup(self) -> None:
        if self.excl_popup is not None:
            try:
                self.excl_popup.destroy()
            except Exception:
                pass
            self.excl_popup = None

    def _restore_excluded_app(self, exe: str) -> None:
        self.user_excluded.discard(exe.lower())
        save_user_excluded(self.user_excluded)
        self.excl_sig = file_signature(EXCLUDED_PATH)
        self.file_sig = None
        self.struct_sig = None
        self._refresh_data()

    def _open_excluded_popup(self) -> None:
        if self.excl_popup is not None:
            self._close_excluded_popup()
            return

        self._close_popups()
        s = self.s
        pw = int(310 * s)
        row_h = int(42 * s)
        hdr_h = int(36 * s)
        pad = int(12 * s)

        items_list = sorted(self.user_excluded)
        visible_rows = max(1, min(len(items_list), 6))
        body_h = visible_rows * row_h if items_list else int(52 * s)
        ph = hdr_h + body_h + pad

        r = int(10 * s)
        chroma = "#010203"

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass

        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0)
        cv.pack()

        state = {
            "scroll_cur": 0.0,
            "scroll_tgt": 0.0,
            "scroll_max": 0.0,
            "anim_id": None,
            "hov_exe": None,
            "hov_close": False,
        }
        btn_boxes: list[tuple[float, float, float, float, str]] = []
        close_box = (pw - int(32 * s), int(6 * s), pw - int(8 * s), int(30 * s))
        clip_top = hdr_h + int(2 * s)
        clip_bot = ph - int(6 * s)

        def render_popup() -> None:
            cv.delete("all")
            btn_boxes.clear()

            cur_items = sorted(self.user_excluded)
            total_content_h = len(cur_items) * row_h
            view_h = clip_bot - clip_top
            max_scroll = max(0.0, float(total_content_h - view_h))
            state["scroll_max"] = max_scroll
            state["scroll_tgt"] = max(0.0, min(max_scroll, state["scroll_tgt"]))
            state["scroll_cur"] = max(0.0, min(max_scroll, state["scroll_cur"]))

            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill=CARD, outline=CARD_BORDER, width=1)

            if not cur_items:
                cv.create_text(pw / 2, hdr_h + body_h / 2,
                               text="Список порожній", font=self.f_time, fill=MUTED)
            else:
                scr = state["scroll_cur"]
                btn_w = int(84 * s)
                btn_h = int(24 * s)

                for i, exe in enumerate(cur_items):
                    ry0 = clip_top + int(2 * s) + i * row_h - scr
                    ry1 = ry0 + row_h - int(4 * s)
                    if ry1 < clip_top or ry0 > clip_bot:
                        continue

                    ry_mid = (ry0 + ry1) / 2
                    dname = self._get_display_name(exe)
                    max_name_w = pw - pad * 2 - btn_w - int(10 * s)
                    fit_name = self._fit(dname, max_name_w)

                    if ry_mid - int(12 * s) >= clip_top - int(6 * s) and ry_mid + int(12 * s) <= clip_bot + int(6 * s):
                        if dname.lower() != exe.lower():
                            cv.create_text(pad, ry_mid - int(7 * s), anchor="w",
                                           text=fit_name, font=self.f_name, fill=FG)
                            cv.create_text(pad, ry_mid + int(8 * s), anchor="w",
                                           text=exe, font=self.f_pct, fill=MUTED)
                        else:
                            cv.create_text(pad, ry_mid, anchor="w",
                                           text=fit_name, font=self.f_name, fill=FG)

                        bx1 = pw - pad
                        bx0 = bx1 - btn_w
                        by0 = ry_mid - btn_h / 2
                        by1 = ry_mid + btn_h / 2
                        btn_boxes.append((bx0, by0, bx1, by1, exe))

                        is_hov = (state["hov_exe"] == exe)
                        draw_rounded_poly(cv, bx0, by0, bx1, by1, int(6 * s),
                                          fill=ACCENT if is_hov else TRACK, width=0)
                        cv.create_text((bx0 + bx1) / 2, (by0 + by1) / 2,
                                       text="Повернути", font=self.f_pct,
                                       fill=BG if is_hov else FG)

            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill="", outline=CARD, width=int(2 * s))
            cv.create_rectangle(1, 1, pw - 2, hdr_h, fill=CARD, width=0)
            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill="", outline=CARD_BORDER, width=1)

            cv.create_text(pad, hdr_h / 2, anchor="w",
                           text=f"Сховані з трекінгу ({len(cur_items)})",
                           font=self.f_nav, fill=FG)

            if state["hov_close"]:
                draw_rounded_poly(cv, *close_box, int(6 * s), fill=CARD_HOVER, width=0)
            cv.create_text((close_box[0] + close_box[2]) / 2, (close_box[1] + close_box[3]) / 2,
                           text="✕", font=self.f_time,
                           fill=FG if state["hov_close"] else MUTED)

            cv.create_line(pad, hdr_h, pw - pad, hdr_h, fill=CARD_BORDER)

        def step_anim() -> None:
            state["anim_id"] = None
            diff = state["scroll_tgt"] - state["scroll_cur"]
            if abs(diff) < 0.35:
                state["scroll_cur"] = state["scroll_tgt"]
            else:
                state["scroll_cur"] += diff * 0.26
                if popup.winfo_exists():
                    state["anim_id"] = popup.after(16, step_anim)
            if popup.winfo_exists():
                render_popup()

        def on_motion(ev) -> None:
            cx0, cy0, cx1, cy1 = close_box
            new_close = (cx0 <= ev.x <= cx1 and cy0 <= ev.y <= cy1)
            new_exe = None
            if not new_close and clip_top <= ev.y <= clip_bot:
                for x0, y0, x1, y1, exe in btn_boxes:
                    if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                        new_exe = exe
                        break
            if new_close != state["hov_close"] or new_exe != state["hov_exe"]:
                state["hov_close"] = new_close
                state["hov_exe"] = new_exe
                cv.configure(cursor="hand2" if (new_close or new_exe) else "")
                render_popup()

        def on_leave(_ev) -> None:
            if state["hov_close"] or state["hov_exe"] is not None:
                state["hov_close"] = False
                state["hov_exe"] = None
                cv.configure(cursor="")
                render_popup()

        def on_click(ev) -> None:
            cx0, cy0, cx1, cy1 = close_box
            if cx0 <= ev.x <= cx1 and cy0 <= ev.y <= cy1:
                self._close_excluded_popup()
                return
            if clip_top <= ev.y <= clip_bot:
                for x0, y0, x1, y1, exe in btn_boxes:
                    if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                        self._restore_excluded_app(exe)
                        if not self.user_excluded:
                            self._close_excluded_popup()
                        else:
                            state["hov_exe"] = None
                            render_popup()
                        return

        def on_wheel(ev) -> None:
            if state["scroll_max"] <= 0:
                return
            steps = -ev.delta / 120.0
            impulse = steps * (54.0 * s)
            state["scroll_tgt"] = max(0.0, min(state["scroll_max"], state["scroll_tgt"] + impulse))
            if state["anim_id"] is None and popup.winfo_exists():
                state["anim_id"] = popup.after(16, step_anim)

        render_popup()
        cv.bind("<Motion>", on_motion)
        cv.bind("<Leave>", on_leave)
        cv.bind("<Button-1>", on_click)
        cv.bind("<MouseWheel>", on_wheel)
        popup.bind("<FocusOut>", lambda _e: self._close_excluded_popup())
        popup.bind("<Escape>", lambda _e: self._close_excluded_popup())

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        if self.excl_btn_visible and self.excl_bar.winfo_ismapped():
            sx = self.excl_bar.winfo_rootx() + (self.excl_bar.winfo_width() - pw) // 2
            sy = self.excl_bar.winfo_rooty() - ph - int(6 * s)
        else:
            sx = self.root.winfo_rootx() + (self.root.winfo_width() - pw) // 2
            sy = self.root.winfo_rooty() + (self.root.winfo_height() - ph) // 2

        sx = max(int(8 * s), min(sx, sw - pw - int(8 * s)))
        sy = max(int(8 * s), min(sy, sh - ph - int(8 * s)))

        popup.geometry(f"{pw}x{ph}+{sx}+{sy}")
        popup.focus_force()
        self._animate_popup_open(popup, sx, sy, offset_y=int(8 * s))
        self.excl_popup = popup

    # ---------- контекстне меню картки (правий клік) ----------
    def _close_ctx_menu(self) -> None:
        if self.ctx_menu is not None:
            try:
                self.ctx_menu.destroy()
            except Exception:
                pass
            self.ctx_menu = None

    def _on_card_right_click(self, event) -> None:
        self._close_popups()
        cy = self.canvas.canvasy(event.y)
        target = None
        for y0, y1, dname, exes in self.card_hitboxes:
            if y0 <= cy <= y1:
                target = (dname, exes)
                break
        if target is None:
            return

        dname, exes = target
        s = self.s
        text = f"Сховати «{dname}» з трекінгу"
        pad_x = int(14 * s)
        pad_y = int(8 * s)
        pw = self.f_time.measure(text) + pad_x * 2
        ph = self.f_time.metrics("linespace") + pad_y * 2
        r = int(8 * s)

        chroma = "#010203"
        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass

        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0, cursor="hand2")
        cv.pack()

        def draw_pill(hovered: bool) -> None:
            cv.delete("all")
            fill = ACCENT if hovered else CARD
            outline = ACCENT if hovered else CARD_BORDER
            txt_col = BG if hovered else FG
            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill=fill, outline=outline, width=1)
            cv.create_text(pw / 2, ph / 2, text=text, font=self.f_time, fill=txt_col)

        draw_pill(False)

        cv.bind("<Enter>", lambda _e: draw_pill(True))
        cv.bind("<Leave>", lambda _e: draw_pill(False))
        cv.bind("<Button-1>", lambda _e: (self._close_ctx_menu(), self._hide_app_from_tracking(exes)))
        popup.bind("<FocusOut>", lambda _e: self._close_ctx_menu())
        popup.bind("<Escape>", lambda _e: self._close_ctx_menu())

        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = min(event.x_root, sw - pw - int(8 * s))
        y = min(event.y_root, sh - ph - int(8 * s))
        popup.geometry(f"{pw}x{ph}+{x}+{y}")
        popup.focus_force()
        self._animate_popup_open(popup, x, y, offset_y=int(5 * s))

        self.ctx_menu = popup

    def _hide_app_from_tracking(self, exes: set[str]) -> None:
        self.user_excluded.update(e.lower() for e in exes)
        save_user_excluded(self.user_excluded)
        self.excl_sig = file_signature(EXCLUDED_PATH)
        self.file_sig = None
        self.struct_sig = None
        self._refresh_data()

    # ---------- міні-календар ----------
    def _close_calendar(self) -> None:
        if self.cal_popup is not None:
            try:
                self.cal_popup.destroy()
            except Exception:
                pass
            self.cal_popup = None

    def _min_available_date(self) -> date:
        today_d = date.today()
        candidates = [today_d]
        for k in self.data:
            try:
                candidates.append(date.fromisoformat(k))
            except ValueError:
                continue
        for p in (LOG_PATH, Path(__file__)):
            try:
                if p.exists():
                    candidates.append(date.fromtimestamp(p.stat().st_ctime))
            except OSError:
                pass
        return min(candidates)

    def _current_active_date(self) -> date:
        if self.mode == "day":
            return date.fromisoformat(self._key_for(self.selected))
        return date.today() - timedelta(days=self.week_offset * 7)

    def _jump_to_date(self, target_d: date) -> None:
        self._close_calendar()
        today_d = date.today()
        if target_d > today_d:
            target_d = today_d

        if self.mode == "day":
            if target_d == today_d:
                self.selected = "today"
            elif target_d == today_d - timedelta(days=1) and any(k == "yesterday" for _, k in self.options):
                self.selected = "yesterday"
            else:
                iso = target_d.isoformat()
                if iso not in [k for _, k in self.options]:
                    self.options.append((target_d.strftime("%d.%m.%Y"), iso))
                self.selected = iso
            self._reset_scroll()
            self._update_data_view()
        else:
            diff_days = max(0, (today_d - target_d).days)
            self.week_offset = diff_days // 7
            self.hovered_bar = None
            self._reset_scroll()
            self._update_data_view()

    def _open_calendar(self) -> None:
        if self.cal_popup is not None:
            self._close_calendar()
            return

        self._close_popups()
        s = self.s
        active_d = self._current_active_date()
        today_d = date.today()
        min_d = self._min_available_date()
        state = {"year": active_d.year, "month": active_d.month}

        pw = int(258 * s)
        ph = int(268 * s)
        r = int(10 * s)
        chroma = "#010203"

        popup = tk.Toplevel(self.root)
        popup.overrideredirect(True)
        popup.attributes("-topmost", True)
        popup.configure(bg=chroma)
        try:
            popup.attributes("-transparentcolor", chroma)
        except tk.TclError:
            pass

        cv = tk.Canvas(popup, width=pw, height=ph, bg=chroma,
                       highlightthickness=0, bd=0)
        cv.pack()

        day_cells: list[tuple[float, float, float, float, date]] = []
        nav_boxes: dict[str, tuple[float, float, float, float]] = {}
        hov_item: dict[str, object] = {"val": None}

        def render_cal() -> None:
            cv.delete("all")
            day_cells.clear()
            nav_boxes.clear()

            draw_rounded_poly(cv, 0, 0, pw - 1, ph - 1, r,
                              fill=CARD, outline=CARD_BORDER, width=1)

            y_cur, m_cur = state["year"], state["month"]
            can_prev = (y_cur, m_cur) > (min_d.year, min_d.month)
            can_next = (y_cur, m_cur) < (today_d.year, today_d.month)

            hdr_y = int(20 * s)
            prev_box = (int(10 * s), int(6 * s), int(38 * s), int(34 * s))
            next_box = (pw - int(38 * s), int(6 * s), pw - int(10 * s), int(34 * s))

            if can_prev:
                nav_boxes["prev"] = prev_box
                if hov_item["val"] == "prev":
                    draw_rounded_poly(cv, *prev_box, int(6 * s), fill=CARD_HOVER, width=0)
                cv.create_text((prev_box[0] + prev_box[2]) / 2, hdr_y - 1,
                               text="‹", font=self.f_arrow, fill=FG)
            else:
                cv.create_text((prev_box[0] + prev_box[2]) / 2, hdr_y - 1,
                               text="‹", font=self.f_arrow, fill=DIM)

            if can_next:
                nav_boxes["next"] = next_box
                if hov_item["val"] == "next":
                    draw_rounded_poly(cv, *next_box, int(6 * s), fill=CARD_HOVER, width=0)
                cv.create_text((next_box[0] + next_box[2]) / 2, hdr_y - 1,
                               text="›", font=self.f_arrow, fill=FG)
            else:
                cv.create_text((next_box[0] + next_box[2]) / 2, hdr_y - 1,
                               text="›", font=self.f_arrow, fill=DIM)

            cv.create_text(pw / 2, hdr_y,
                           text=f"{UA_MONTHS[m_cur]} {y_cur}",
                           font=self.f_nav, fill=FG)

            pad_x = int(12 * s)
            cell_w = (pw - pad_x * 2) / 7
            wd_y = int(46 * s)
            for idx, wd in enumerate(UA_WEEKDAYS):
                cx = pad_x + cell_w * (idx + 0.5)
                cv.create_text(cx, wd_y, text=wd, font=self.f_chart, fill=MUTED)

            weeks = calendar.monthcalendar(y_cur, m_cur)
            grid_top = int(60 * s)
            cell_h = int(28 * s)

            for r_idx, week in enumerate(weeks):
                for c_idx, day_num in enumerate(week):
                    if day_num == 0:
                        continue
                    d_obj = date(y_cur, m_cur, day_num)
                    is_disabled = (d_obj < min_d) or (d_obj > today_d)
                    is_sel = (d_obj == active_d)
                    is_today = (d_obj == today_d)
                    has_data = bool(self.data.get(d_obj.isoformat()))

                    x0 = pad_x + c_idx * cell_w + int(2 * s)
                    y0 = grid_top + r_idx * cell_h + int(2 * s)
                    x1 = pad_x + (c_idx + 1) * cell_w - int(2 * s)
                    y1 = grid_top + (r_idx + 1) * cell_h - int(2 * s)

                    if not is_disabled:
                        day_cells.append((x0, y0, x1, y1, d_obj))

                    is_hov = (hov_item["val"] == d_obj)
                    if is_sel and not is_disabled:
                        draw_rounded_poly(cv, x0, y0, x1, y1, int(6 * s),
                                          fill=ACCENT, width=0)
                        txt_col = BG
                    elif is_hov and not is_disabled:
                        draw_rounded_poly(cv, x0, y0, x1, y1, int(6 * s),
                                          fill=CARD_HOVER, width=0)
                        txt_col = FG
                    elif is_today:
                        draw_rounded_poly(cv, x0, y0, x1, y1, int(6 * s),
                                          fill="", outline=ACCENT, width=1)
                        txt_col = FG
                    else:
                        txt_col = DIM if is_disabled else (FG if has_data else MUTED)

                    cv.create_text((x0 + x1) / 2, (y0 + y1) / 2 - (int(1 * s) if (has_data and not is_disabled) else 0),
                                   text=str(day_num), font=self.f_time, fill=txt_col)

                    if has_data and not is_disabled:
                        dot_r = max(1.5, 1.8 * s)
                        dot_col = BG if is_sel else ACCENT
                        cx = (x0 + x1) / 2
                        dy = y1 - int(4 * s)
                        cv.create_oval(cx - dot_r, dy - dot_r, cx + dot_r, dy + dot_r,
                                       fill=dot_col, width=0)

            foot_box = (pad_x, ph - int(32 * s), pw - pad_x, ph - int(8 * s))
            nav_boxes["today"] = foot_box
            foot_fill = CARD_HOVER if hov_item["val"] == "today" else TRACK
            draw_rounded_poly(cv, *foot_box, int(6 * s), fill=foot_fill, width=0)
            cv.create_text(pw / 2, (foot_box[1] + foot_box[3]) / 2,
                           text="Сьогодні", font=self.f_time, fill=ACCENT)

        def on_motion(ev) -> None:
            found = None
            for key, (x0, y0, x1, y1) in nav_boxes.items():
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    found = key
                    break
            if found is None:
                for x0, y0, x1, y1, d_obj in day_cells:
                    if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                        found = d_obj
                        break
            if found != hov_item["val"]:
                hov_item["val"] = found
                cv.configure(cursor="hand2" if found is not None else "")
                render_cal()

        def on_leave(_ev) -> None:
            if hov_item["val"] is not None:
                hov_item["val"] = None
                cv.configure(cursor="")
                render_cal()

        def on_click(ev) -> None:
            for key, (x0, y0, x1, y1) in nav_boxes.items():
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    if key == "prev":
                        if state["month"] == 1:
                            state["month"] = 12
                            state["year"] -= 1
                        else:
                            state["month"] -= 1
                        hov_item["val"] = None
                        render_cal()
                    elif key == "next":
                        if state["month"] == 12:
                            state["month"] = 1
                            state["year"] += 1
                        else:
                            state["month"] += 1
                        hov_item["val"] = None
                        render_cal()
                    elif key == "today":
                        self._jump_to_date(today_d)
                    return

            for x0, y0, x1, y1, d_obj in day_cells:
                if x0 <= ev.x <= x1 and y0 <= ev.y <= y1:
                    self._jump_to_date(d_obj)
                    return

        render_cal()
        cv.bind("<Motion>", on_motion)
        cv.bind("<Leave>", on_leave)
        cv.bind("<Button-1>", on_click)
        popup.bind("<FocusOut>", lambda _e: self._close_calendar())
        popup.bind("<Escape>", lambda _e: self._close_calendar())

        sx = self.switcher.winfo_rootx() + (self.switcher.winfo_width() - pw) // 2
        sy = self.switcher.winfo_rooty() + self.switcher.winfo_height() + int(4 * s)
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        sx = max(int(8 * s), min(sx, sw - pw - int(8 * s)))
        sy = min(sy, sh - ph - int(8 * s))

        popup.geometry(f"{pw}x{ph}+{sx}+{sy}")
        popup.focus_force()
        self._animate_popup_open(popup, sx, sy, offset_y=int(8 * s))
        self.cal_popup = popup

    # ---------- вкладки День / Тиждень ----------
    def _draw_mode_bar(self) -> None:
        c = self.mode_bar
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        sig = (w, h, self.mode)
        if sig == self.last_mode_sig:
            return
        self.last_mode_sig = sig

        c.delete("all")
        c.create_rectangle(0, 0, w - 1, h - 1, fill=CARD, outline=CARD_BORDER)

        mid = w / 2
        pad_in = int(3 * self.s)
        if self.mode == "day":
            c.create_rectangle(pad_in, pad_in, mid - 1, h - pad_in - 1, fill=ACCENT, width=0)
        else:
            c.create_rectangle(mid + 1, pad_in, w - pad_in - 1, h - pad_in - 1, fill=ACCENT, width=0)

        c.create_text(w * 0.25, h / 2, text="День", font=self.f_nav,
                      fill=BG if self.mode == "day" else MUTED)
        c.create_text(w * 0.75, h / 2, text="Тиждень", font=self.f_nav,
                      fill=BG if self.mode == "week" else MUTED)

    def _on_mode_click(self, event) -> None:
        self._close_popups()
        new_mode = "day" if event.x < self.mode_bar.winfo_width() / 2 else "week"
        if new_mode != self.mode:
            self._set_mode(new_mode)

    def _on_mode_motion(self, _event) -> None:
        self.mode_bar.configure(cursor="hand2")

    def _set_mode(self, new_mode: str) -> None:
        self.mode = new_mode
        self.hovered_bar = None
        self._reset_scroll()
        pad = int(14 * self.s)

        if self.mode == "week":
            self.sub_label.pack(fill="x", padx=pad + int(2 * self.s), pady=(0, int(6 * self.s)),
                                after=self.total_label)
            self.chart_wrap.pack(fill="x", padx=pad, pady=(0, int(8 * self.s)),
                                 after=self.sub_label)
        else:
            self.sub_label.pack_forget()
            self.chart_wrap.pack_forget()

        self._draw_mode_bar()
        self.last_switch_sig = None
        self.struct_sig = None
        self._update_data_view()

    # ---------- перемикач дати / тижня + іконка календаря ----------
    def _selected_index(self) -> int:
        keys = [k for _, k in self.options]
        return keys.index(self.selected) if self.selected in keys else 0

    def _max_week_offset(self) -> int:
        if not self.data:
            return 0
        try:
            oldest = min(date.fromisoformat(k) for k, v in self.data.items() if v)
        except ValueError:
            return 0
        days_ago = max(0, (date.today() - oldest).days)
        return days_ago // 7

    def _week_range_label(self) -> str:
        end_d = date.today() - timedelta(days=self.week_offset * 7)
        start_d = end_d - timedelta(days=6)
        if self.week_offset == 0:
            return f"Останні 7 днів ({start_d.strftime('%d.%m')} – {end_d.strftime('%d.%m')})"
        return f"{start_d.strftime('%d.%m')} – {end_d.strftime('%d.%m.%Y')}"

    def _draw_calendar_glyph(self, c: tk.Canvas, cx: float, cy: float, color: str) -> None:
        s = self.s
        hw = int(6.5 * s)
        hh = int(6 * s)
        x0, y0, x1, y1 = cx - hw, cy - hh + int(1 * s), cx + hw, cy + hh + int(1 * s)

        c.create_rectangle(x0, y0, x1, y1, outline=color, width=max(1, int(1.2 * s)))
        top_bar = y0 + int(3.5 * s)
        c.create_line(x0, top_bar, x1, top_bar, fill=color, width=max(1, int(1.2 * s)))
        for dx in (-int(3 * s), int(3 * s)):
            c.create_line(cx + dx, y0 - int(2 * s), cx + dx, y0 + int(1.5 * s),
                          fill=color, width=max(1, int(1.3 * s)))
        dot = max(1, int(1.2 * s))
        c.create_rectangle(cx - dot, top_bar + int(3 * s), cx + dot, top_bar + int(3 * s) + dot * 2,
                           fill=color, width=0)

    def _draw_switcher(self, force: bool = False) -> None:
        c = self.switcher
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        if self.mode == "day":
            idx = self._selected_index()
            can_older = idx < len(self.options) - 1
            can_newer = idx > 0
            label = self.options[idx][0]
        else:
            can_older = self.week_offset < self._max_week_offset()
            can_newer = self.week_offset > 0
            label = self._week_range_label()

        sig = (self.mode, w, h, label, can_older, can_newer, self.cal_hovered)
        if not force and sig == self.last_switch_sig:
            return
        self.last_switch_sig = sig

        s = self.s
        c.delete("all")
        c.create_rectangle(0, 0, w - 1, h - 1, fill=CARD, outline=CARD_BORDER)
        c.create_text(int(18 * s), h / 2 - 1, text="‹", font=self.f_arrow,
                      fill=FG if can_older else DIM)
        c.create_text(w - int(18 * s), h / 2 - 1, text="›", font=self.f_arrow,
                      fill=FG if can_newer else DIM)

        txt_w = self.f_nav.measure(label)
        gap = int(8 * s)
        icon_w = int(16 * s)
        total_w = txt_w + gap + icon_w
        start_x = (w - total_w) / 2

        c.create_text(start_x, h / 2, anchor="w", text=label, font=self.f_nav, fill=FG)

        ic_cx = start_x + txt_w + gap + icon_w / 2
        ic_cy = h / 2
        pad_btn = int(11 * s)
        bx0, by0, bx1, by1 = ic_cx - pad_btn, ic_cy - pad_btn, ic_cx + pad_btn, ic_cy + pad_btn
        self.cal_btn_box = (bx0, by0, bx1, by1)

        if self.cal_hovered:
            draw_rounded_poly(c, bx0, by0, bx1, by1, int(5 * s), fill=TRACK, width=0)
        self._draw_calendar_glyph(c, ic_cx, ic_cy, ACCENT if self.cal_hovered else MUTED)

    def _in_cal_btn(self, x: float, y: float) -> bool:
        if not self.cal_btn_box:
            return False
        x0, y0, x1, y1 = self.cal_btn_box
        return x0 <= x <= x1 and y0 <= y <= y1

    def _on_switcher_click(self, event) -> None:
        if self._in_cal_btn(event.x, event.y):
            self._open_calendar()
            return

        zone = int(38 * self.s)
        w = self.switcher.winfo_width()
        if event.x < zone:
            self._close_popups()
            self._shift_period(+1)
        elif event.x > w - zone:
            self._close_popups()
            self._shift_period(-1)

    def _on_switcher_motion(self, event) -> None:
        on_cal = self._in_cal_btn(event.x, event.y)
        if on_cal != self.cal_hovered:
            self.cal_hovered = on_cal
            self._draw_switcher(force=True)

        zone = int(38 * self.s)
        w = self.switcher.winfo_width()
        if self.mode == "day":
            idx = self._selected_index()
            can_older = idx < len(self.options) - 1
            can_newer = idx > 0
        else:
            can_older = self.week_offset < self._max_week_offset()
            can_newer = self.week_offset > 0

        on_older = event.x < zone and can_older
        on_newer = event.x > w - zone and can_newer
        self.switcher.configure(cursor="hand2" if (on_cal or on_older or on_newer) else "")

    def _on_switcher_leave(self, _event) -> None:
        if self.cal_hovered:
            self.cal_hovered = False
            self._draw_switcher(force=True)
        self.switcher.configure(cursor="")

    def _shift_period(self, delta: int) -> None:
        if self.mode == "day":
            idx = self._selected_index() + delta
            if 0 <= idx < len(self.options):
                self.selected = self.options[idx][1]
                self._reset_scroll()
                self._update_data_view()
        else:
            new_off = self.week_offset + delta
            if 0 <= new_off <= self._max_week_offset():
                self.week_offset = new_off
                self.hovered_bar = None
                self._reset_scroll()
                self._update_data_view()

    # ---------- тижневий графік ----------
    def _draw_chart(self, force: bool = False) -> None:
        if self.mode != "week":
            return
        c = self.chart_canvas
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1 or h <= 1:
            return

        sig = (w, h, tuple((d.isoformat(), sec) for d, sec in self.week_days),
               self.daily_avg, self.hovered_bar)
        if not force and sig == self.last_chart_sig:
            return
        self.last_chart_sig = sig

        s = self.s
        c.delete("all")
        self.bar_hitboxes = []

        c.create_rectangle(0, 0, w - 1, h - 1, fill=CARD, outline=CARD_BORDER)

        pad_x = int(14 * s)
        top_y = int(24 * s)
        bot_y = h - int(22 * s)
        plot_h = max(20, bot_y - top_y)
        plot_w = max(40, w - pad_x * 2)

        max_sec = max([sec for _, sec in self.week_days] + [self.daily_avg, 60])

        if self.daily_avg > 0:
            avg_y = bot_y - (self.daily_avg / max_sec) * plot_h
            c.create_line(pad_x, avg_y, w - pad_x, avg_y, fill=DIM, dash=(3, 3))
            c.create_text(pad_x, int(5 * s), anchor="nw",
                          text=f"сер. {fmt_short_hm(self.daily_avg)}",
                          fill=MUTED, font=self.f_chart)

        n = len(self.week_days)
        if n == 0:
            return

        slot_w = plot_w / n
        bar_w = min(int(26 * s), max(int(12 * s), slot_w * 0.52))
        today_d = date.today()

        for i, (day_d, secs) in enumerate(self.week_days):
            cx = pad_x + slot_w * (i + 0.5)
            x0 = cx - bar_w / 2
            x1 = cx + bar_w / 2

            bar_h = (secs / max_sec) * plot_h if secs > 0 else max(2, int(2 * s))
            y0 = bot_y - bar_h

            is_hov = (self.hovered_bar == i)
            is_today = (day_d == today_d)

            if secs == 0:
                fill_col = TRACK
            elif is_hov:
                fill_col = FG
            elif is_today:
                fill_col = ACCENT
            else:
                fill_col = ACCENT_SOFT

            c.create_rectangle(x0, y0, x1, bot_y, fill=fill_col, width=0)

            wd_label = UA_WEEKDAYS[day_d.weekday()]
            c.create_text(cx, h - int(11 * s), text=wd_label, font=self.f_chart,
                          fill=FG if (is_today or is_hov) else MUTED)

            if is_hov:
                tip = f"{day_d.strftime('%d.%m')} • {fmt_short_hm(secs)}"
                tx = min(max(cx, pad_x + int(45 * s)), w - pad_x - int(45 * s))
                c.create_text(tx, int(11 * s), text=tip, font=self.f_chart, fill=FG)

            self.bar_hitboxes.append((pad_x + slot_w * i, pad_x + slot_w * (i + 1), day_d, secs))

    def _on_chart_motion(self, event) -> None:
        new_hov = None
        for i, (x0, x1, _d, _s) in enumerate(self.bar_hitboxes):
            if x0 <= event.x <= x1:
                new_hov = i
                break
        if new_hov != self.hovered_bar:
            self.hovered_bar = new_hov
            self.chart_canvas.configure(cursor="hand2" if new_hov is not None else "")
            self._draw_chart(force=True)

    def _on_chart_leave(self, _event) -> None:
        if self.hovered_bar is not None:
            self.hovered_bar = None
            self.chart_canvas.configure(cursor="")
            self._draw_chart(force=True)

    def _on_chart_click(self, event) -> None:
        for x0, x1, day_d, _secs in self.bar_hitboxes:
            if x0 <= event.x <= x1:
                today_d = date.today()
                if day_d == today_d:
                    self.selected = "today"
                elif day_d == today_d - timedelta(days=1) and any(k == "yesterday" for _, k in self.options):
                    self.selected = "yesterday"
                else:
                    self.selected = day_d.isoformat()
                self._set_mode("day")
                return

    # ---------- дані ----------
    def _key_for(self, selected: str) -> str:
        today = date.today()
        if selected == "today":
            return today.isoformat()
        if selected == "yesterday":
            return (today - timedelta(days=1)).isoformat()
        return selected

    def _sync_options(self) -> None:
        today = date.today()
        today_iso = today.isoformat()

        stamp = (self.data_version, today_iso)
        if stamp == self.options_stamp:
            return
        self.options_stamp = stamp

        yest_iso = (today - timedelta(days=1)).isoformat()
        past_keys = [k for k in sorted(self.data, reverse=True) if k < today_iso and self.data[k]]

        options = [("Сьогодні", "today")]
        if past_keys:
            options.append(("Вчора", "yesterday"))

        for key in past_keys:
            if key == yest_iso:
                continue
            try:
                label = date.fromisoformat(key).strftime("%d.%m.%Y")
            except ValueError:
                continue
            options.append((label, key))

        if self.selected == today_iso:
            self.selected = "today"
        elif self.selected == yest_iso and past_keys:
            self.selected = "yesterday"
        elif self.selected not in [k for _, k in options]:
            if self.selected == "yesterday" and not past_keys:
                self.selected = "today"
            else:
                try:
                    d = date.fromisoformat(self.selected)
                    options.append((d.strftime("%d.%m.%Y"), self.selected))
                except ValueError:
                    self.selected = "today"

        self.options = options

    def _group_apps(self, apps: dict[str, int]) -> list[tuple[str, int, str, set[str]]]:
        grouped: dict[str, dict] = {}
        for exe, secs in apps.items():
            dname = self._get_display_name(exe)
            if dname not in grouped:
                grouped[dname] = {"secs": 0, "exe": exe, "exes": set()}
            grouped[dname]["secs"] += secs
            grouped[dname]["exes"].add(exe)
            if exe.lower() == "virtualbox.exe" or (
                exe in self.app_paths and grouped[dname]["exe"] not in self.app_paths
            ):
                grouped[dname]["exe"] = exe

        return sorted(
            [(dname, info["secs"], info["exe"], info["exes"]) for dname, info in grouped.items()],
            key=lambda kv: kv[1],
            reverse=True,
        )

    def _update_data_view(self) -> None:
        if self.mode == "day":
            apps = self.data.get(self._key_for(self.selected), {})
            self.items = self._group_apps(apps)
            self.total = sum(apps.values())

            text = fmt_time(self.total)
            if self.total_label.cget("text") != text:
                self.total_label.config(text=text)
        else:
            end_d = date.today() - timedelta(days=self.week_offset * 7)
            days_list = [end_d - timedelta(days=offset) for offset in range(6, -1, -1)]

            week_days: list[tuple[date, int]] = []
            merged_apps: dict[str, int] = {}
            active_days = 0

            for d in days_list:
                day_apps = self.data.get(d.isoformat(), {})
                day_sum = sum(day_apps.values())
                week_days.append((d, day_sum))
                if day_sum > 0:
                    active_days += 1
                for exe, secs in day_apps.items():
                    merged_apps[exe] = merged_apps.get(exe, 0) + secs

            self.week_days = week_days
            self.items = self._group_apps(merged_apps)
            self.total = sum(merged_apps.values())
            denom = active_days if active_days > 0 else 7
            self.daily_avg = round(self.total / denom)

            avg_text = fmt_time(self.daily_avg)
            if self.total_label.cget("text") != avg_text:
                self.total_label.config(text=avg_text)

            sub_text = f"Середнє за добу  •  Усього за тиждень: {fmt_time(self.total)}"
            if self.sub_label.cget("text") != sub_text:
                self.sub_label.config(text=sub_text)

            self._draw_chart()

        self._draw_switcher()
        self._sync_excl_bar()
        self._render()

    # ---------- відмальовування карток ----------
    def _fit(self, text: str, max_px: int) -> str:
        if self.f_name.measure(text) <= max_px:
            return text
        while text and self.f_name.measure(text + "…") > max_px:
            text = text[:-1]
        return text + "…"

    def _fill_width(self, secs: int, span: int) -> int:
        share = secs / self.total if self.total else 0
        return min(span, max(2, round(span * share)))

    def _render(self) -> None:
        c = self.canvas
        w = c.winfo_width()
        h = c.winfo_height()
        if w <= 1:
            return

        period_key = self._key_for(self.selected) if self.mode == "day" else f"week:{self.week_offset}"
        struct = (self.mode, period_key,
                  tuple(dname for dname, _, _, _ in self.items), w, h)
        if struct != self.struct_sig or len(self.rows) != len(self.items):
            self.struct_sig = struct
            self._rebuild(w, h)
        else:
            self._light_update()

    def _rebuild(self, w: int, h: int) -> None:
        c = self.canvas
        s = self.s
        c.delete("all")
        self.rows = []
        self.card_hitboxes = []

        if not self.items:
            msg = "Немає даних за цей день" if self.mode == "day" else "Немає даних за цей тиждень"
            c.create_text(w / 2, int(48 * s), text=msg, fill=MUTED, font=self.f_time)
            self.scroll_max = 0.0
            self.scroll_current = 0.0
            self.scroll_target = 0.0
            c.configure(scrollregion=(0, 0, w, h))
            return

        card_h = int(48 * s)
        step = int(54 * s)
        pad_x = int(12 * s)
        icon_size = max(20, int(24 * s))
        content_x = pad_x + icon_size + int(10 * s)

        bar_h = max(3, int(4 * s))
        time_w = self.f_time.measure("00:00:00") + int(10 * s)
        pct_w = self.f_pct.measure("100%") + int(8 * s)
        x0 = content_x
        x1 = w - pad_x - pct_w
        span = max(20, x1 - x0)

        for i, (dname, secs, exe, exes) in enumerate(self.items):
            y = i * step
            c.create_rectangle(0, y, w - 1, y + card_h, fill=CARD, outline=CARD_BORDER)
            self.card_hitboxes.append((y, y + card_h, dname, exes))

            icon_img = self._get_icon(exe)
            c.create_image(pad_x + icon_size // 2, y + card_h // 2, image=icon_img)

            name = self._fit(dname, w - content_x - pad_x - time_w)
            c.create_text(content_x, y + int(16 * s), anchor="w", text=name,
                          fill=FG, font=self.f_name)
            time_id = c.create_text(w - pad_x, y + int(16 * s), anchor="e",
                                    text=fmt_time(secs), fill=MUTED, font=self.f_time)

            by = y + int(34 * s)
            top = by - bar_h // 2
            bottom = top + bar_h
            c.create_rectangle(x0, top, x1, bottom, fill=TRACK, width=0)
            fill_w = self._fill_width(secs, span)
            fill_id = c.create_rectangle(x0, top, x0 + fill_w, bottom, fill=ACCENT, width=0)
            pct_text = fmt_percent(secs, self.total)
            pct_id = c.create_text(w - pad_x, by, anchor="e", text=pct_text,
                                   fill=MUTED, font=self.f_pct)

            self.rows.append({
                "secs": secs, "pct": pct_text, "fill_w": fill_w,
                "time_id": time_id, "pct_id": pct_id, "fill_id": fill_id,
                "x0": x0, "top": top, "bottom": bottom, "span": span,
            })

        total_h = max(len(self.items) * step - int(6 * s), h)
        self.scroll_max = max(0.0, float(total_h - h))
        self.scroll_current = min(self.scroll_current, self.scroll_max)
        self.scroll_target = min(self.scroll_target, self.scroll_max)
        c.configure(scrollregion=(0, 0, w, total_h))
        if total_h > 0:
            c.yview_moveto(self.scroll_current / total_h)

    def _light_update(self) -> None:
        c = self.canvas
        for row, (_dname, secs, _exe, _exes) in zip(self.rows, self.items):
            if secs != row["secs"]:
                c.itemconfigure(row["time_id"], text=fmt_time(secs))
                row["secs"] = secs

            pct_text = fmt_percent(secs, self.total)
            if pct_text != row["pct"]:
                c.itemconfigure(row["pct_id"], text=pct_text)
                row["pct"] = pct_text

            fill_w = self._fill_width(secs, row["span"])
            if fill_w != row["fill_w"]:
                c.coords(row["fill_id"], row["x0"], row["top"],
                         row["x0"] + fill_w, row["bottom"])
                row["fill_w"] = fill_w

    # ---------- автооновлення ----------
    def _refresh_data(self) -> None:
        esig = file_signature(EXCLUDED_PATH)
        if esig != self.excl_sig:
            self.user_excluded = load_user_excluded()
            self.excl_sig = esig
            self.file_sig = None
            self.struct_sig = None

        psig = file_signature(PATHS_PATH)
        if psig != self.paths_sig:
            self.app_paths.update(read_paths())
            self.paths_sig = psig
            self.icon_cache.clear()
            self.name_cache.clear()
            self.struct_sig = None

        sig = file_signature(LOG_PATH)
        if sig != self.file_sig or self.data_version == 0:
            data = read_log(self.user_excluded)
            if data is not None:
                self.data = data
                self.file_sig = sig
                self.data_version += 1
        self._sync_options()
        self._update_data_view()

    def _poll_tick_safe(self) -> None:
        now_wall = time.time()
        if now_wall - self._last_poll_wall < -CLOCK_DRIFT_LIMIT or now_wall - self._last_poll_wall > 5.0:
            self._schedule_poll(POLL_MS)

    def _tick(self) -> None:
        self._tick_after_id = None
        now_wall = time.time()
        drifted = (now_wall - self._last_tick_wall < -CLOCK_DRIFT_LIMIT)
        try:
            if drifted:
                self.options_stamp = None
                self.file_sig = None
            if self.root.state() not in ("withdrawn", "iconic"):
                self.tick_count += 1
                is_live = (self.mode == "day" and self.selected == "today") or (
                    self.mode == "week" and self.week_offset == 0
                )
                if is_live or drifted or self.tick_count % SLOW_EVERY == 0:
                    self._refresh_data()
        finally:
            if self.root.winfo_exists():
                self._schedule_tick(REFRESH_MS)

    def run(self) -> None:
        if "--tray" not in sys.argv:
            self.root.after(80, self.show_window)
        self.root.mainloop()


if __name__ == "__main__":
    if not already_running():
        App().run()