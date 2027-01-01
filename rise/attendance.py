"""Marking remedial class attendance and working out each student's %."""
import datetime as dt
import json
from collections import defaultdict

from . import scheduler


def parse_date(text):
    try:
        return dt.date.fromisoformat(text)
    except (TypeError, ValueError):
        return dt.date.today()


def timetable_saved(conn, branch=None):
    return scheduler.state(conn)["status"] == "saved"


def siblings(conn, session_id):
    """The session rows of one class: one row, or one per branch for a combined class."""
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        return []
    if not row["combo"]:
        return [row]
    return conn.execute("SELECT * FROM sessions WHERE combo=? AND day=? AND period=? ORDER BY branch",
                        (row["combo"], row["day"], row["period"])).fetchall()


def classes_on(conn, branch, day):
    """Saved remedial classes that meet on this date (Mon-Sat)."""
    if day.weekday() > 5 or not timetable_saved(conn, branch):
        return []
    iso = day.isoformat()
    out = []
    for s in scheduler.sessions(conn, branch):
        if s["day"] != day.weekday():
            continue
        status = conn.execute("SELECT status FROM class_days WHERE session_id=? AND date=?",
                              (s["id"], iso)).fetchone()
        marks = {r["student_id"]: r["present"] for r in conn.execute(
            "SELECT student_id, present FROM attendance WHERE session_id=? AND date=?", (s["id"], iso))}
        ids = list(s["students"])
        s["partners"] = []
        if s["combined"]:  # a combined class: one card with every branch's students
            for p in siblings(conn, s["id"]):
                if p["id"] != s["id"]:
                    s["partners"].append(p["branch"])
                    ids += json.loads(p["students"])
                    marks.update({r["student_id"]: r["present"] for r in conn.execute(
                        "SELECT student_id, present FROM attendance WHERE session_id=? AND date=?", (p["id"], iso))})
        q = ",".join("?" * len(ids)) or "NULL"
        studs = conn.execute(f"SELECT * FROM students WHERE id IN ({q}) ORDER BY branch, section, roll",
                             ids).fetchall()
        s["student_rows"] = studs
        s["all_students"] = ids
        s["status"] = status["status"] if status else "open"
        s["marked"] = bool(marks)
        s["present"] = marks
        out.append(s)
    out.sort(key=lambda s: (s["period"], s["sem"], s["group_label"]))
    return out


def save_class(conn, session_id, day, present_ids, marked_by="Coordinator"):
    """Save one class's attendance; a combined class is marked once and saved to each branch's row."""
    for row in siblings(conn, session_id):
        save(conn, row["id"], day, present_ids, json.loads(row["students"]), marked_by)


def save(conn, session_id, day, present_ids, all_ids, marked_by="Coordinator"):
    iso = day.isoformat()
    for sid in all_ids:
        conn.execute("INSERT INTO attendance(session_id, date, student_id, present) VALUES (?,?,?,?) "
                     "ON CONFLICT(session_id, date, student_id) DO UPDATE SET present=excluded.present",
                     (session_id, iso, sid, 1 if sid in present_ids else 0))
    conn.execute("INSERT INTO class_days(session_id, date, status, marked_by, marked_at, note) "
                 "VALUES (?,?, 'held', ?, ?, NULL) ON CONFLICT(session_id, date) DO UPDATE SET status='held', "
                 "marked_by=excluded.marked_by, marked_at=excluded.marked_at, note=NULL",
                 (session_id, iso, marked_by, dt.datetime.now().isoformat(timespec="minutes")))
    conn.commit()


def set_status(conn, session_ids, day, status, marked_by="Coordinator", note=None):
    """status: 'cancelled' or 'holiday' (no attendance counted) or 'open' to undo."""
    iso = day.isoformat()
    session_ids = {r["id"] for x in session_ids for r in siblings(conn, x)}
    for sid in session_ids:
        if status == "open":
            conn.execute("DELETE FROM class_days WHERE session_id=? AND date=?", (sid, iso))
        else:
            conn.execute("INSERT INTO class_days(session_id, date, status, marked_by, marked_at, note) "
                         "VALUES (?,?,?,?,?,?) ON CONFLICT(session_id, date) DO UPDATE SET status=excluded.status, "
                         "marked_by=excluded.marked_by, marked_at=excluded.marked_at, note=excluded.note",
                         (sid, iso, status, marked_by, dt.datetime.now().isoformat(timespec="minutes"), note))
            conn.execute("DELETE FROM attendance WHERE session_id=? AND date=?", (sid, iso))
    conn.commit()


def percentages(conn, branch, start_date=""):
    """{(student_id, subject_id): (present, held)} and {student_id: (present, held)}.

    Only classes that were held on or after the remedial start date count.
    """
    rows = conn.execute(
        "SELECT a.student_id, a.present, a.date, se.subject_id FROM attendance a "
        "JOIN sessions se ON se.id = a.session_id "
        "JOIN class_days cd ON cd.session_id = a.session_id AND cd.date = a.date AND cd.status = 'held' "
        "WHERE ? IS NULL OR se.branch=?", (branch, branch)).fetchall()
    per_subject = defaultdict(lambda: [0, 0])
    per_student = defaultdict(lambda: [0, 0])
    for r in rows:
        if start_date and r["date"] < start_date:
            continue
        for d, k in ((per_subject, (r["student_id"], r["subject_id"])), (per_student, r["student_id"])):
            d[k][0] += r["present"]
            d[k][1] += 1
    return dict(per_subject), dict(per_student)


def pct(pair):
    if not pair or not pair[1]:
        return None
    return round(100.0 * pair[0] / pair[1])


def _one_per_class(rows):
    """A combined class has a row per branch: keep one."""
    seen, out = set(), []
    for s in rows:
        key = (s["combo"], s["slot"]) if s["combo"] else ("id", s["id"])
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def same_teacher(a, b):
    return " ".join(a.split()).lower() == " ".join(b.split()).lower()


def teacher_classes_on(conn, teacher, day):
    """One teacher's remedial classes on a date (a combined class once)."""
    return _one_per_class([c for c in classes_on(conn, None, day) if same_teacher(c["teacher"], teacher)])


def first_day(conn, settings):
    """Classes count from the remedial start date, else from the day the timetable was saved."""
    if settings.get("start_date"):
        return parse_date(settings["start_date"])
    saved = scheduler.state(conn)["saved_at"]
    return dt.date.fromisoformat(saved[:10]) if saved else dt.date.today()


def not_marked(conn, settings, teacher=None, days=30, today=None):
    """Past classes (up to `days` back, before today) with no attendance and not marked as not held."""
    if not timetable_saved(conn):
        return []
    today = today or dt.date.today()
    start = max(first_day(conn, settings), today - dt.timedelta(days=days))
    rows = _one_per_class(scheduler.sessions(conn))
    if teacher:
        rows = [s for s in rows if same_teacher(s["teacher"], teacher)]
    done = {(r["session_id"], r["date"]) for r in conn.execute("SELECT session_id, date FROM class_days")}
    out = []
    day = start
    while day < today:
        for s in rows:
            if s["day"] == day.weekday() and (s["id"], day.isoformat()) not in done:
                out.append({"date": day, "session": s})
        day += dt.timedelta(days=1)
    out.sort(key=lambda x: (x["date"], x["session"]["period"]))
    return out


def records(conn, day):
    """Every class on a date, marked or not: for the coordinator's attendance-by-date list."""
    out = []
    for c in _one_per_class(classes_on(conn, None, day)):
        row = conn.execute("SELECT * FROM class_days WHERE session_id=? AND date=?",
                           (c["id"], day.isoformat())).fetchone()
        n_present = sum(1 for v in c["present"].values() if v)
        out.append({"c": c, "row": row, "present": n_present, "total": len(c["all_students"])})
    return out
