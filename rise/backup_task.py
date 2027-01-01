"""Daily backup (server mode only: the lab PC or the online copy).

RISE does not run all day, so there is no fixed backup time: the first time anyone opens RISE on a day,
it copies everything into one .rise file in each backup folder. RISE_BACKUP_DIR can hold several folders
separated by ";" (Windows) or ":" (Linux), e.g. one on the PC and one in OneDrive or on a pen drive.
The last 30 daily files are kept in each. Restore any of them in Settings → Backup.
"""
import datetime as dt
import glob
import os
import sqlite3
import threading

from . import config, db

KEEP = 30
PREFIX = "RISE_daily_"


def folders():
    return [f for f in config.backup_dir().split(os.pathsep) if f.strip()]


def backup_now(folder=None):
    folder = folder or folders()[0]
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{PREFIX}{dt.date.today().isoformat()}.rise")
    tmp = path + ".part"
    src = db.connect()
    out = sqlite3.connect(tmp)
    try:
        src.backup(out)
    finally:
        out.close()
        src.close()
    os.replace(tmp, path)
    for old in sorted(glob.glob(os.path.join(folder, f"{PREFIX}*.rise")))[:-KEEP]:
        os.unlink(old)
    return path


def last_backup(folder=None):
    """(file name, time) of the newest daily backup, or None."""
    files = sorted(glob.glob(os.path.join(folder or folders()[0], f"{PREFIX}*.rise")))
    if not files:
        return None
    t = dt.datetime.fromtimestamp(os.path.getmtime(files[-1]))
    return os.path.basename(files[-1]), t.strftime("%d %b %Y, %I:%M %p")


_done_for = None
_lock = threading.Lock()
problems = []  # folders that failed today (e.g. pen drive not plugged in), shown in Settings


def daily_if_needed():
    """Called on every page: makes today's backup once, the first time RISE is opened that day."""
    global _done_for
    today = dt.date.today()
    if _done_for == today:
        return
    with _lock:
        if _done_for == today:
            return
        problems.clear()
        for folder in folders():
            if os.path.exists(os.path.join(folder, f"{PREFIX}{today.isoformat()}.rise")):
                continue
            try:
                backup_now(folder)
            except (OSError, sqlite3.Error) as exc:
                problems.append(f"{folder}: {exc}")
        _done_for = today
