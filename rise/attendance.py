"""Marking remedial class attendance and working out each student's %."""
import datetime as dt
from collections import defaultdict

from . import scheduler


def parse_date(text):
    try:
        return dt.date.fromisoformat(text)
    except (TypeError, ValueError):
        return dt.date.today()


def timetable_saved(conn, branch):
    return scheduler.state(conn, branch)["status"] == "saved"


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
        q = ",".join("?" * len(s["students"])) or "NULL"
        studs = conn.execute(f"SELECT * FROM students WHERE id IN ({q}) ORDER BY section, roll",
                             s["students"]).fetchall()
        s["student_rows"] = studs
        s["status"] = status["status"] if status else "open"
        s["marked"] = bool(marks)
        s["present"] = marks
        out.append(s)
    out.sort(key=lambda s: (s["period"], s["sem"], s["group_label"]))
    return out


def save(conn, session_id, day, present_ids, all_ids):
    iso = day.isoformat()
    for sid in all_ids:
        conn.execute("INSERT INTO attendance(session_id, date, student_id, present) VALUES (?,?,?,?) "
                     "ON CONFLICT(session_id, date, student_id) DO UPDATE SET present=excluded.present",
                     (session_id, iso, sid, 1 if sid in present_ids else 0))
    conn.execute("INSERT INTO class_days(session_id, date, status) VALUES (?,?, 'held') "
                 "ON CONFLICT(session_id, date) DO UPDATE SET status='held'", (session_id, iso))
    conn.commit()


def set_status(conn, session_ids, day, status):
    """status: 'cancelled' or 'holiday' (no attendance counted) or 'open' to undo."""
    iso = day.isoformat()
    for sid in session_ids:
        if status == "open":
            conn.execute("DELETE FROM class_days WHERE session_id=? AND date=?", (sid, iso))
        else:
            conn.execute("INSERT INTO class_days(session_id, date, status) VALUES (?,?,?) "
                         "ON CONFLICT(session_id, date) DO UPDATE SET status=excluded.status", (sid, iso, status))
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
        "WHERE se.branch=?", (branch,)).fetchall()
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
