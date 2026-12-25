"""Capped error/crash logging for AppTracker (%LOCALAPPDATA%/AppTracker)."""
import atexit
import faulthandler
import logging
import os
import sys
import threading
import time
from pathlib import Path

BASE_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "AppTracker"
LOG_FILE = BASE_DIR / "app.log"
MAX_BYTES = 512 * 1024
log = logging.getLogger("apptracker")
_fault_file = None


class _Handler(logging.Handler):
    """Opens per record, so two processes can share and rotate the file."""

    def __init__(self):
        super().__init__(logging.INFO)
        self._seen = {}

    def emit(self, record):
        try:
            key = (record.name, record.lineno, str(record.msg),
                   record.exc_info[0] if record.exc_info else None)
            now = time.monotonic()
            if record.levelno >= logging.WARNING:
                if now - self._seen.get(key, -1e9) < 600:  # no spam from 1 s loops
                    return
                self._seen[key] = now
            text = self.format(record) + "\n"
            try:
                if LOG_FILE.stat().st_size > MAX_BYTES:
                    os.replace(LOG_FILE, LOG_FILE.with_name("app.log.1"))
            except OSError:
                pass
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(text)
        except Exception:
            pass  # logging must never kill the app


def install(role):
    global _fault_file
    # without a console these are None, and any print would raise
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    BASE_DIR.mkdir(parents=True, exist_ok=True)
    handler = _Handler()
    handler.setFormatter(logging.Formatter(
        f"%(asctime)s [{role} %(process)d] %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()  # root also catches pystray's own errors
    root.addHandler(handler)
    root.setLevel(logging.INFO)

    sys.excepthook = lambda t, v, tb: log.critical("Unhandled", exc_info=(t, v, tb))
    threading.excepthook = lambda a: log.critical(
        "Unhandled in thread %s", getattr(a.thread, "name", "?"),
        exc_info=(a.exc_type, a.exc_value, a.exc_traceback))
    try:  # native crashes (access violation etc.) bypass Python hooks
        path = BASE_DIR / f"crash-{role}.log"
        big = path.exists() and path.stat().st_size > MAX_BYTES
        _fault_file = path.open("w" if big else "a", encoding="utf-8")
        faulthandler.enable(file=_fault_file, all_threads=True)
    except Exception:
        log.exception("faulthandler unavailable")


def session_start(role):
    """Call only after the single-instance check."""
    marker = BASE_DIR / f"{role}.running"
    if marker.exists():
        log.warning("Previous run did not exit cleanly (crash, kill or shutdown)")
    try:
        marker.write_text(str(os.getpid()), encoding="ascii")
    except OSError:
        pass
    log.info("Started: %s", sys.argv)

    def end():
        log.info("Process exiting")
        try:
            marker.unlink()
        except OSError:
            pass

    atexit.register(end)
