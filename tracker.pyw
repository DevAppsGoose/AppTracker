"""Тихий фоновий трекер екранного часу (Windows 11, повністю офлайн).

Щосекунди визначає всі видимі на екрані вікна програм (які не перекриті повністю
іншими вікнами) і записує по +1 секунді кожній у time_log.json поруч із цим файлом.
Також зберігає шляхи до .exe у app_paths.json та враховує винятки з excluded.json.
"""

import applog

applog.install("tracker")

import ctypes
import json
import os
import time
from ctypes import wintypes
from datetime import date
from pathlib import Path

import psutil

BASE_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AppTracker"
BASE_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = BASE_DIR / "time_log.json"
PATHS_PATH = BASE_DIR / "app_paths.json"
EXCLUDED_PATH = BASE_DIR / "excluded.json"

INTERVAL = 1              # секунд між вимірюваннями
FLUSH_EVERY = 1           # записуємо на диск щосекунди
IDLE_LIMIT = 180          # секунд бездіяльності для звичайних програм (3 хв)
FLUSH_HIDDEN = 10         # step2: інтервал запису, коли вікна статистики не видно
SLEEP_GAP = 10            # розрив більший за це — сон/гібернація, не рахуємо
MIN_VISIBLE_RATIO = 0.25  # мінімум 25% площі вікна має бути не перекрито
ERROR_ALREADY_EXISTS = 183
# [patch:exit-stops-tracker]
STOP_EVENT = "Local\\LocalScreenTimeTracker.stop"
WAIT_OBJECT_0 = 0

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
SYSTEM_EXECUTION_STATE = 16
ES_DISPLAY_REQUIRED = 0x00000002

BROWSERS = {
    "msedge.exe", "chrome.exe", "firefox.exe",
    "opera.exe", "brave.exe", "vivaldi.exe",
}

MEDIA_PLAYERS = {
    "vlc.exe", "mpv.exe", "mpc-hc64.exe", "mpc-be64.exe",
    "potplayermini64.exe", "video.ui.exe",
}

EXCLUDED = {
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
    "apptrackerui.exe", "apptracker.exe",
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


def file_signature(path: Path) -> tuple[int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _norm_dir(path: str) -> str:
    return os.path.normcase(os.path.normpath(path)) + os.sep


SYSTEM_DIRS = tuple({
    _norm_dir(r"C:\Windows"),
    _norm_dir(os.environ.get("SystemRoot", r"C:\Windows")),
})


def is_trackable(name: str, path: str | None, user_excluded: set[str]) -> bool:
    lname = name.lower()
    if lname in user_excluded:
        return False
    if lname in BROWSERS or lname in MEDIA_PLAYERS:
        return True
    if lname in EXCLUDED:
        return False
    if path and os.path.normcase(os.path.normpath(path)).startswith(SYSTEM_DIRS):
        return False
    return True


user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwmapi = ctypes.WinDLL("dwmapi")
powrprof = ctypes.WinDLL("powrprof")


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
user32.GetLastInputInfo.restype = wintypes.BOOL
user32.EnumWindows.argtypes = [ENUM_WINDOWS_PROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.EnumChildWindows.argtypes = [wintypes.HWND, ENUM_WINDOWS_PROC, wintypes.LPARAM]
user32.EnumChildWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = [wintypes.HWND]
user32.IsIconic.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int

dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
]
dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

powrprof.CallNtPowerInformation.argtypes = [
    ctypes.c_int, ctypes.c_void_p, wintypes.ULONG, ctypes.c_void_p, wintypes.ULONG
]
powrprof.CallNtPowerInformation.restype = ctypes.c_long

kernel32.GetTickCount.argtypes = []
kernel32.GetTickCount.restype = wintypes.DWORD
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = wintypes.HANDLE
kernel32.CreateEventW.argtypes = [
    ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR
]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD

_mutex_handle = None

# step2: назви вікна UI всіма мовами інтерфейсу
UI_TITLES = ("Екранний час", "Screen Time", "Czas ekranowy", "Bildschirmzeit",
             "Tempo di utilizzo", "Temps d’écran", "Tiempo de pantalla",
             "Tempo de tela")

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND

_proc_cache: dict[tuple[int, int], tuple[str, str]] = {}  # (hwnd, pid)
_log_cache: tuple | None = None  # (signature, data)


def ui_on_screen() -> bool:
    for title in UI_TITLES:
        hwnd = user32.FindWindowW("TkTopLevel", title)
        if hwnd and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
            return True
    return False


def already_running() -> bool:
    global _mutex_handle
    _mutex_handle = kernel32.CreateMutexW(None, False, "Local\\LocalScreenTimeTracker")
    return ctypes.get_last_error() == ERROR_ALREADY_EXISTS


def idle_seconds() -> float:
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    elapsed_ms = (kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def is_watching_video() -> bool:
    state = wintypes.ULONG(0)
    status = powrprof.CallNtPowerInformation(
        SYSTEM_EXECUTION_STATE, None, 0, ctypes.byref(state), ctypes.sizeof(state)
    )
    if status != 0:
        return False
    return bool(state.value & ES_DISPLAY_REQUIRED)


def window_title(hwnd) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_class(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def _is_cloaked(hwnd) -> bool:
    cloaked = ctypes.c_int(0)
    try:
        hr = dwmapi.DwmGetWindowAttribute(
            hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
    except OSError:
        return False
    return hr == 0 and cloaked.value != 0


def window_rect(hwnd) -> tuple[int, int, int, int] | None:
    rect = RECT()
    hr = dwmapi.DwmGetWindowAttribute(
        hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
    )
    if hr != 0:
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
    if rect.right - rect.left < 120 or rect.bottom - rect.top < 120:
        return None
    return (rect.left, rect.top, rect.right, rect.bottom)


def _is_candidate_window(hwnd) -> bool:
    if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return False
    title = window_title(hwnd)
    if not title or title in UI_TITLES:
        return False

    cls = window_class(hwnd)
    if cls in ("Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"):
        return False

    ex_style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    if (ex_style & WS_EX_TOOLWINDOW) and not (ex_style & WS_EX_APPWINDOW):
        return False
    if ex_style & WS_EX_NOACTIVATE:
        return False

    return not _is_cloaked(hwnd)


def _uwp_real_pid(hwnd, frame_pid: int) -> int:
    found: list[int] = []

    def callback(child, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(child, ctypes.byref(pid))
        if pid.value and pid.value != frame_pid:
            found.append(pid.value)
            return False
        return True

    user32.EnumChildWindows(hwnd, ENUM_WINDOWS_PROC(callback), 0)
    return found[0] if found else frame_pid


def process_for_window(hwnd) -> tuple[str, str | None] | None:
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    key = (hwnd, pid.value)
    cached = _proc_cache.get(key)
    if cached:
        return cached
    try:
        proc = psutil.Process(pid.value)
        name = proc.name()
        framed = name.lower() == "applicationframehost.exe"
        if name.lower() == "applicationframehost.exe":
            real_pid = _uwp_real_pid(hwnd, pid.value)
            if real_pid != pid.value:
                proc = psutil.Process(real_pid)
                name = proc.name()
        try:
            path = proc.exe()
        except (psutil.Error, OSError):
            path = None
    except (psutil.Error, OSError):
        return None
    if not name:
        return None
    if path and not framed:  # UWP-вікно може змінити дочірній процес
        if len(_proc_cache) > 512:
            _proc_cache.clear()
        _proc_cache[key] = (name, path)
    return (name, path)


def visible_apps(user_excluded: set[str]) -> dict[str, str | None]:
    """Повертає {exe_name: full_path} для всіх видимих неперекритих вікон."""
    vx = user32.GetSystemMetrics(76)
    vy = user32.GetSystemMetrics(77)
    vw = user32.GetSystemMetrics(78)
    vh = user32.GetSystemMetrics(79)
    screen = (vx, vy, vx + vw, vy + vh)

    ordered_hwnds: list[int] = []

    def enum_cb(hwnd, _lparam):
        if _is_candidate_window(hwnd):
            ordered_hwnds.append(hwnd)
        return True

    user32.EnumWindows(ENUM_WINDOWS_PROC(enum_cb), 0)

    occluders: list[tuple[int, int, int, int]] = []
    apps: dict[str, str | None] = {}

    for hwnd in ordered_hwnds:
        rect = window_rect(hwnd)
        if not rect:
            continue

        l = max(rect[0], screen[0])
        t = max(rect[1], screen[1])
        r = min(rect[2], screen[2])
        b = min(rect[3], screen[3])
        if r - l < 120 or b - t < 120:
            continue

        visible_pts = 0
        total_pts = 25
        for gx in range(5):
            px = l + int((r - l) * (gx + 0.5) / 5)
            for gy in range(5):
                py = t + int((b - t) * (gy + 0.5) / 5)
                covered = False
                for ol, ot, or_, ob in occluders:
                    if ol <= px <= or_ and ot <= py <= ob:
                        covered = True
                        break
                if not covered:
                    visible_pts += 1

        proc = process_for_window(hwnd)
        if proc:
            exe, path = proc
            if is_trackable(exe, path, user_excluded):
                occluders.append((l, t, r, b))
                if visible_pts / total_pts >= MIN_VISIBLE_RATIO:
                    if exe not in apps or path:
                        apps[exe] = path

    return apps


def load_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except (json.JSONDecodeError, OSError, UnicodeDecodeError):
        pass
    return {}


def save_json(path: Path, data: dict) -> tuple[int, int] | None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    sig = file_signature(tmp) or (0, 0)  # rename зберігає mtime і розмір
    for _ in range(5):
        try:
            os.replace(tmp, path)
            return sig
        except PermissionError:
            time.sleep(0.05)
    return None


def read_log_strict() -> dict | None:
    """None: the file is busy, try later. Never treat that as an empty history."""
    try:
        with LOG_PATH.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except FileNotFoundError:
        return {}
    except OSError:
        applog.log.warning("time_log.json is busy", exc_info=True)
        return None
    except ValueError:
        applog.log.error("time_log.json is corrupted", exc_info=True)
    backup = LOG_PATH.with_name(f"time_log.corrupt-{int(time.time())}.json")
    os.replace(LOG_PATH, backup)  # keep it for recovery
    applog.log.error("Damaged log moved to %s", backup.name)
    return {}


def flush(pending: dict[tuple[str, str], int]) -> None:
    global _log_cache
    if not pending:
        return
    try:
        sig = file_signature(LOG_PATH)
        if _log_cache and sig == _log_cache[0]:
            data = _log_cache[1]
        else:
            data = read_log_strict()
        _log_cache = None  # відновлюється лише після успішного запису
        if data is None:
            return
        for (day, exe), secs in pending.items():
            apps = data.setdefault(day, {})
            apps[exe] = int(apps.get(exe, 0)) + secs
        written = save_json(LOG_PATH, data)
        if written:
            pending.clear()
            _log_cache = (written, data)
        else:
            applog.log.warning("time_log.json is locked, will retry")
    except Exception:
        applog.log.exception("Saving statistics failed")


def main() -> None:
    if already_running():
        return
    applog.session_start("tracker")
    stop_event = kernel32.CreateEventW(None, True, False, STOP_EVENT)
    if not stop_event:
        raise ctypes.WinError(ctypes.get_last_error())

    known_paths: dict[str, str] = load_json(PATHS_PATH)
    user_excluded: set[str] = load_user_excluded()
    excl_sig = file_signature(EXCLUDED_PATH)

    pending: dict[tuple[str, str], int] = {}
    last = time.monotonic()
    last_flush = last

    while kernel32.WaitForSingleObject(stop_event, INTERVAL * 1000) != WAIT_OBJECT_0:
        now = time.monotonic()
        elapsed = now - last
        last = now

        try:
            esig = file_signature(EXCLUDED_PATH)
            if esig != excl_sig:
                user_excluded = load_user_excluded()
                excl_sig = esig

            if elapsed <= SLEEP_GAP:
                is_afk = idle_seconds() > IDLE_LIMIT
                watching = is_watching_video()

                if not is_afk or watching:
                    today = date.today().isoformat()
                    step = max(1, round(elapsed))
                    paths_dirty = False

                    for exe, path in visible_apps(user_excluded).items():
                        if is_afk and exe.lower() not in (BROWSERS | MEDIA_PLAYERS):
                            continue
                        key = (today, exe)
                        pending[key] = pending.get(key, 0) + step

                        if path and known_paths.get(exe) != path:
                            known_paths[exe] = path
                            paths_dirty = True

                    if paths_dirty:
                        save_json(PATHS_PATH, known_paths)
        except Exception:
            applog.log.exception("Tracking step failed")

        if pending and now - last_flush >= (
                FLUSH_EVERY if ui_on_screen() else FLUSH_HIDDEN):
            flush(pending)
            last_flush = now

    for _ in range(3):  # stop requested: save what is still in memory
        flush(pending)
        if not pending:
            break
        time.sleep(0.1)
    applog.log.info("Tracker stopped on request")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        applog.log.critical("Tracker crashed", exc_info=True)
        raise
