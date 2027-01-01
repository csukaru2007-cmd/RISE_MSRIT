"""Fixed facts about the college day and where RISE keeps its data."""
import os
import sys

APP_NAME = "RISE"
APP_LONG_NAME = "RISE · Remedial Classes · RIT"

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
DAY_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]

# 55-minute periods, 9:00 to 4:30, snacks break 10:50-11:05, lunch is P4 or P5.
PERIODS = [
    ("P1", "9:00", "9:55"),
    ("P2", "9:55", "10:50"),
    ("P3", "11:05", "12:00"),
    ("P4", "12:00", "12:50"),
    ("P5", "12:50", "1:45"),
    ("P6", "1:45", "2:40"),
    ("P7", "2:40", "3:35"),
    ("P8", "3:35", "4:30"),
]
N_DAYS = len(DAYS)
N_PERIODS = len(PERIODS)
N_SLOTS = N_DAYS * N_PERIODS  # 48 cells in every weekly grid

ODD_SEMS = [1, 3, 5, 7]
EVEN_SEMS = [2, 4, 6, 8]

DEFAULT_BRANCHES = ["CSE (AI & ML)", "CSE (Cyber Security)"]

RULES = {
    "avg3": "Average of all 3 CIEs",
    "best2": "Best 2 of 3 CIEs",
    "cie1": "CIE 1 only",
    "cie2": "CIE 2 only",
    "cie3": "CIE 3 only",
}

DEFAULT_SETTINGS = {
    "term": "odd",
    "branches": DEFAULT_BRANCHES,
    "rules": {str(s): {"rule": "avg3" if s == 1 else "best2", "cutoff": 40, "out_of": 0} for s in range(1, 9)},
    "min_size": 3,
    "max_size": 40,
    "two_sessions_from": 16,
    "start_date": "",
    "good_attendance": 75,
    "combine_limit": 40,  # a shared subject is combined only if both branches together fit
    "combined": [],       # [{sem, subject, teacher}] ticked on the Combine page
}


def slot_index(day, period):
    return day * N_PERIODS + period


def slot_label(day, period):
    name, start, _ = PERIODS[period]
    return f"{DAY_SHORT[day]} {name} ({start})"


def term_sems(term):
    return ODD_SEMS if term == "odd" else EVEN_SEMS


def bundle_dir():
    """Folder holding templates/static, also inside a PyInstaller .exe."""
    if getattr(sys, "frozen", False):
        return os.path.join(sys._MEIPASS, "rise")  # type: ignore[attr-defined]
    return os.path.dirname(os.path.abspath(__file__))


def data_dir():
    """Where the database lives. Never inside the code folder, so it never reaches GitHub."""
    path = os.environ.get("RISE_DATA_DIR") or os.path.join(os.path.expanduser("~"), "RISE_data")
    os.makedirs(path, exist_ok=True)
    return path


def test_site():
    """The online test copy (RISE_TEST_SITE=1): starts empty and has a Reset bar at the top."""
    return os.environ.get("RISE_TEST_SITE", "").lower() in ("1", "true", "yes")


def demo_mode():
    return os.environ.get("RISE_DEMO", "").lower() in ("1", "true", "yes")


def server_mode():
    """RISE on the lab PC for everyone (python run.py --server): sign-in, teachers' site, daily backup.

    Off in RISE.exe on a laptop, which stays exactly as before: no password.
    """
    return os.environ.get("RISE_SERVER", "").lower() in ("1", "true", "yes")


def backup_dir():
    """Where the daily backup goes (server only). Best on another drive, a pen drive or a synced folder."""
    return os.environ.get("RISE_BACKUP_DIR") or os.path.join(data_dir(), "backups")
