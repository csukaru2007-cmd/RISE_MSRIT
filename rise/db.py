"""SQLite storage: one file, rise.db, in the data folder."""
import copy
import json
import os
import sqlite3

from flask import g

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY,
    branch TEXT NOT NULL,
    sem INTEGER NOT NULL,
    usn TEXT NOT NULL,
    name TEXT NOT NULL,
    section TEXT NOT NULL,
    roll INTEGER,
    UNIQUE (branch, sem, usn)
);
CREATE TABLE IF NOT EXISTS subjects (
    id INTEGER PRIMARY KEY,
    branch TEXT NOT NULL,
    sem INTEGER NOT NULL,
    name TEXT NOT NULL,
    is_elective INTEGER NOT NULL DEFAULT 0,
    max1 REAL NOT NULL DEFAULT 50,
    max2 REAL NOT NULL DEFAULT 50,
    max3 REAL NOT NULL DEFAULT 50,
    UNIQUE (branch, sem, name)
);
CREATE TABLE IF NOT EXISTS marks (
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    cie1 REAL, cie2 REAL, cie3 REAL,
    PRIMARY KEY (student_id, subject_id)
);
CREATE TABLE IF NOT EXISTS faculty (
    id INTEGER PRIMARY KEY,
    branch TEXT NOT NULL,
    sem INTEGER NOT NULL,
    teacher TEXT NOT NULL,
    subject TEXT NOT NULL,
    grid TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY,
    branch TEXT NOT NULL,
    sem INTEGER NOT NULL,
    section TEXT NOT NULL,
    classroom TEXT NOT NULL,
    grid TEXT NOT NULL,
    UNIQUE (branch, sem, section)
);
-- The confirmed remedial list, with each student's score at that moment (the snapshot).
CREATE TABLE IF NOT EXISTS remedial (
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    source TEXT NOT NULL,
    snapshot REAL,
    confirmed_at TEXT NOT NULL,
    PRIMARY KEY (subject_id, student_id)
);
-- Students added by hand on the Students page before the list is confirmed.
CREATE TABLE IF NOT EXISTS remedial_draft (
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    PRIMARY KEY (subject_id, student_id)
);
-- One row per remedial class session in the weekly timetable.
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    branch TEXT NOT NULL,
    sem INTEGER NOT NULL,
    subject_id INTEGER NOT NULL REFERENCES subjects(id) ON DELETE CASCADE,
    group_key TEXT NOT NULL,
    group_label TEXT NOT NULL,
    teacher TEXT NOT NULL,
    students TEXT NOT NULL,
    sections TEXT NOT NULL,
    day INTEGER NOT NULL,
    period INTEGER NOT NULL,
    room TEXT NOT NULL,
    combo TEXT
);
CREATE TABLE IF NOT EXISTS timetable_state (
    branch TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    built_at TEXT,
    checked_at TEXT,
    saved_at TEXT,
    unplaced TEXT NOT NULL DEFAULT '[]',
    direct TEXT NOT NULL DEFAULT '[]',
    sessions_override TEXT NOT NULL DEFAULT '{}',
    check_result TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS attendance (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    student_id INTEGER NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    present INTEGER NOT NULL,
    PRIMARY KEY (session_id, date, student_id)
);
CREATE TABLE IF NOT EXISTS class_days (
    session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (session_id, date)
);
CREATE TABLE IF NOT EXISTS teachers (
    name TEXT PRIMARY KEY COLLATE NOCASE,
    pin_hash TEXT,
    added_by_teacher INTEGER NOT NULL DEFAULT 0,
    added_at TEXT
);
CREATE TABLE IF NOT EXISTS notices (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL,
    kind TEXT NOT NULL,
    teacher TEXT NOT NULL,
    text TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'new'
);
CREATE TABLE IF NOT EXISTS signin_locks (
    who TEXT PRIMARY KEY,
    fails INTEGER NOT NULL DEFAULT 0,
    until REAL NOT NULL DEFAULT 0
);
"""

EXPECTED_TABLES = {"settings", "students", "subjects", "marks", "faculty", "sections",
                   "remedial", "sessions", "timetable_state", "attendance", "class_days"}


def db_path():
    return os.path.join(config.data_dir(), "rise.db")


def connect(path=None):
    conn = sqlite3.connect(path or db_path())
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_exc=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_db():
    conn = connect()
    conn.executescript(SCHEMA)
    migrate(conn)
    conn.close()


def migrate(conn):
    """Bring a database (or a restored backup) from an older RISE up to date."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(sessions)")}
    if "combo" not in cols:
        conn.execute("ALTER TABLE sessions ADD COLUMN combo TEXT")
    # Who marked a class (coordinator or a teacher on the teachers' site), and why it was not held.
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(class_days)")}
    for col in ("marked_by", "marked_at", "note"):
        if col not in cols:
            conn.execute(f"ALTER TABLE class_days ADD COLUMN {col} TEXT")
    # A faculty row a teacher changed or added on the teachers' site: '', 'changed' or 'added'.
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(faculty)")}
    if "source" not in cols:
        conn.execute("ALTER TABLE faculty ADD COLUMN source TEXT NOT NULL DEFAULT ''")
    # Timetables used to be kept per branch; now one timetable covers every branch.
    conn.execute("DELETE FROM timetable_state WHERE branch <> 'ALL'")
    conn.commit()


def is_rise_backup(path):
    """True when the file is a SQLite database with RISE's tables."""
    conn = None
    try:
        conn = sqlite3.connect(path)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.DatabaseError:
        return False
    finally:
        if conn is not None:
            conn.close()  # Windows cannot delete a file that is still open
    return EXPECTED_TABLES.issubset(names)


# ---------- settings ----------

def get_settings(conn=None):
    conn = conn or get_db()
    s = copy.deepcopy(config.DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings"):
        s[row["key"]] = json.loads(row["value"])
    # fill in any semester that is missing a rule
    for sem in range(1, 9):
        s["rules"].setdefault(str(sem), copy.deepcopy(config.DEFAULT_SETTINGS["rules"][str(sem)]))
    return s


def set_setting(key, value, conn=None):
    conn = conn or get_db()
    conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, json.dumps(value)))
    conn.commit()


# ---------- deleting a term's data ----------

def delete_sems(sems, conn=None):
    """Remove everything stored for these semesters, in every branch."""
    conn = conn or get_db()
    marks = ",".join("?" * len(sems))
    conn.execute(f"DELETE FROM sessions WHERE sem IN ({marks})", sems)
    conn.execute(f"DELETE FROM subjects WHERE sem IN ({marks})", sems)
    conn.execute(f"DELETE FROM students WHERE sem IN ({marks})", sems)
    conn.execute(f"DELETE FROM faculty WHERE sem IN ({marks})", sems)
    conn.execute(f"DELETE FROM sections WHERE sem IN ({marks})", sems)
    conn.execute("DELETE FROM timetable_state")
    conn.commit()


def sems_with_data(conn=None):
    conn = conn or get_db()
    rows = conn.execute("SELECT DISTINCT sem FROM students UNION SELECT DISTINCT sem FROM faculty "
                        "UNION SELECT DISTINCT sem FROM sections ORDER BY 1").fetchall()
    return [r[0] for r in rows]


# ---------- removing a branch ----------

def branch_data(branch, conn=None):
    """What is stored for a branch: {'students': n, 'subjects': n, 'faculty': n, 'sections': n, 'sessions': n}."""
    conn = conn or get_db()
    out = {}
    for t in ("students", "subjects", "faculty", "sections", "sessions"):
        out[t] = conn.execute(f"SELECT COUNT(*) FROM {t} WHERE branch=?", (branch,)).fetchone()[0]
    return out


def delete_branch(branch, conn=None):
    """Remove a branch from Settings together with everything stored for it."""
    conn = conn or get_db()
    for t in ("sessions", "subjects", "students", "faculty", "sections"):
        conn.execute(f"DELETE FROM {t} WHERE branch=?", (branch,))
    if conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0:
        conn.execute("DELETE FROM timetable_state")
    s = get_settings(conn)
    set_setting("branches", [b for b in s["branches"] if b != branch], conn)
    # A changed timetable must be checked again before it can be saved.
    conn.execute("UPDATE timetable_state SET status='built', checked_at=NULL, saved_at=NULL, check_result='[]'")
    conn.commit()
