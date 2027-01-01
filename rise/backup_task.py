"""Daily backup (server mode only: the lab PC or the online copy).

RISE does not run all day, so there is no fixed backup time: the first time anyone opens RISE on a day,
it copies everything into one .rise file in the backup folder (RISE_BACKUP_DIR, default <data>/backups).
The last 30 daily files are kept. Restore any of them in Settings → Backup. Also download a backup
by hand once a week and keep it off the server.
"""
import datetime as dt
import glob
import os
import sqlite3
import threading

from . import config, db

KEEP = 30
PREFIX = "RISE_daily_"


def backup_now(folder=None):
    folder = folder or config.backup_dir()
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
    files = sorted(glob.glob(os.path.join(folder or config.backup_dir(), f"{PREFIX}*.rise")))
    if not files:
        return None
    t = dt.datetime.fromtimestamp(os.path.getmtime(files[-1]))
    return os.path.basename(files[-1]), t.strftime("%d %b %Y, %I:%M %p")


_done_for = None
_lock = threading.Lock()
problems = []  # why today's backup failed, if it did: shown in Settings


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
        folder = config.backup_dir()
        if not os.path.exists(os.path.join(folder, f"{PREFIX}{today.isoformat()}.rise")):
            try:
                backup_now(folder)
            except (OSError, sqlite3.Error) as exc:
                problems.append(f"{folder}: {exc}")
        _done_for = today
