"""Daily backup on the lab PC (server mode only).

Once a day (at start and then every hour it checks) RISE copies everything into one .rise file in the
backup folder: RISE_BACKUP_DIR, best on another drive, a pen drive or a synced folder such as OneDrive.
The last 30 daily files are kept. Restore any of them in Settings → Backup.
"""
import datetime as dt
import glob
import os
import sqlite3
import threading
import time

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


def _loop():
    while True:
        today = os.path.join(config.backup_dir(), f"{PREFIX}{dt.date.today().isoformat()}.rise")
        if not os.path.exists(today):
            try:
                print("RISE daily backup saved:", backup_now())
            except OSError as exc:  # e.g. the pen drive is not plugged in: try again in an hour
                print("RISE daily backup FAILED:", exc)
        time.sleep(3600)


def start():
    threading.Thread(target=_loop, name="rise-daily-backup", daemon=True).start()
