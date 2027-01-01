"""The lab PC version (server mode): sign-in, the teachers' site and the coordinator's side.

RISE.exe on a laptop (no RISE_SERVER) must stay exactly as before: no password, no teachers' site.
"""
import datetime as dt
import io
import json
import os

import openpyxl
import pytest

from test_flow import db, setup_full


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("RISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RISE_SERVER", "1")
    monkeypatch.setenv("RISE_BACKUP_DIR", str(tmp_path / "usb"))
    monkeypatch.delenv("RISE_DEMO", raising=False)
    from rise import create_app
    a = create_app()
    a.testing = True
    return a


def build_and_save(c):
    c.post("/timetable/make")
    conn = db(c)
    for _ in range(20):
        un = json.loads(conn.execute("SELECT unplaced FROM timetable_state").fetchone()[0])
        if not un:
            break
        c.post("/timetable/reduce" if un[0]["want"] > 1 else "/timetable/direct", data={"index": 0})
    c.post("/timetable/check")
    c.post("/timetable/save")
    assert conn.execute("SELECT status FROM timetable_state").fetchone()[0] == "saved"


def coordinator(app, full=True):
    c = app.test_client()
    r = c.get("/")
    assert r.status_code == 302 and "/setup" in r.headers["Location"]
    r = c.post("/setup", data={"password": "lab-pass-123", "again": "lab-pass-123"})
    assert r.status_code == 302
    if full:
        setup_full(c)
        build_and_save(c)
        from rise import db as rdb
        conn = db(c)
        rdb.set_setting("start_date", (dt.date.today() - dt.timedelta(days=10)).isoformat(), conn)
        conn.close()
    c.post("/settings/faculty-site", data={"what": "common_pin", "common_pin": "2468"})
    return c


def teacher_with_class(c):
    """A teacher with a remedial class, and a past date when it met (within the last week)."""
    conn = db(c)
    s = conn.execute("SELECT * FROM sessions ORDER BY id LIMIT 1").fetchone()
    day = dt.date.today() - dt.timedelta(days=1)
    while day.weekday() != s["day"]:
        day -= dt.timedelta(days=1)
    return s, day


def sign_in_teacher(app, name, pin="2468", new_pin="1357"):
    t = app.test_client()
    r = t.post("/signin", data={"as": "teacher", "name": name, "pin": pin})
    assert r.status_code == 302
    if r.headers["Location"].endswith("/t/new-pin"):
        assert t.get("/t/today").headers["Location"].endswith("/t/new-pin")  # must choose a PIN first
        r = t.post("/t/new-pin", data={"pin": new_pin, "again": new_pin})
        assert r.status_code == 302
    return t


def test_exe_mode_has_no_sign_in(tmp_path, monkeypatch):
    monkeypatch.setenv("RISE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("RISE_SERVER", raising=False)
    from rise import create_app
    c = create_app().test_client()
    assert c.get("/").status_code == 200
    assert c.get("/signin").status_code == 404
    assert c.get("/t/today").status_code == 404
    assert "Faculty site" not in c.get("/settings").get_data(as_text=True)


def test_setup_only_from_the_lab_pc(app):
    c = app.test_client()
    page = c.get("/setup", environ_base={"REMOTE_ADDR": "172.1.44.99"}).get_data(as_text=True)
    assert "cannot be chosen from here" in page and "--set-password" in page
    c.post("/setup", data={"password": "hacker-pass", "again": "hacker-pass"},
           environ_base={"REMOTE_ADDR": "172.1.44.99"})
    assert c.get("/").headers["Location"].endswith("/setup")  # still not set


def test_coordinator_password_and_lockout(app):
    c = coordinator(app, full=False)
    assert c.get("/").status_code == 200
    other = app.test_client()
    assert other.get("/uploads").headers["Location"].endswith("/signin")
    for _ in range(4):
        page = other.post("/signin", data={"as": "coord", "password": "wrong"}, follow_redirects=True).get_data(as_text=True)
        assert "Wrong password" in page
    page = other.post("/signin", data={"as": "coord", "password": "wrong"}).get_data(as_text=True)
    assert "locked for 15 minutes" in page
    # even the right password is refused while locked
    page = other.post("/signin", data={"as": "coord", "password": "lab-pass-123"}).get_data(as_text=True)
    assert "Too many wrong tries" in page
    # change password in Settings
    c.post("/settings/faculty-site", data={"what": "password", "old": "lab-pass-123", "new": "new-pass-456",
                                          "again": "new-pass-456"})
    conn = db(c)
    conn.execute("DELETE FROM signin_locks")
    conn.commit()
    fresh = app.test_client()
    assert fresh.post("/signin", data={"as": "coord", "password": "new-pass-456"}).headers["Location"].endswith("/")


def test_idle_sign_out(app):
    c = coordinator(app, full=False)
    with c.session_transaction() as s:
        s["seen"] -= 31 * 60
    assert c.get("/uploads").headers["Location"].endswith("/signin")


def test_teacher_first_pin_then_own_pin_and_no_coordinator_pages(app):
    c = coordinator(app)
    s, _ = teacher_with_class(c)
    name = s["teacher"]
    assert name in app.test_client().get("/signin").get_data(as_text=True)
    t = sign_in_teacher(app, name)
    for url in ["/", "/uploads", "/students", "/settings", "/report.xlsx", "/backup"]:
        assert t.get(url).headers["Location"].endswith("/t/today"), url
    # the common PIN no longer works for them; their own does
    t2 = app.test_client()
    assert "Wrong PIN" in t2.post("/signin", data={"as": "teacher", "name": name, "pin": "2468"}).get_data(as_text=True)
    assert t2.post("/signin", data={"as": "teacher", "name": name, "pin": "1357"}).headers["Location"].endswith("/t/today")
    # PIN rules
    page = t.post("/t/new-pin", data={"pin": "2468", "again": "2468"}, follow_redirects=True).get_data(as_text=True)
    assert "different from the common PIN" in page
    # Reset PIN in Settings: back to the common PIN
    page = c.get("/settings").get_data(as_text=True)
    assert "Own PIN set" in page and "Reset PIN" in page
    c.post("/settings/faculty-site", data={"what": "reset_pin", "name": name})
    r = app.test_client().post("/signin", data={"as": "teacher", "name": name, "pin": "2468"})
    assert r.headers["Location"].endswith("/t/new-pin")


def test_teacher_marks_attendance_locked_then_asks_to_change(app):
    c = coordinator(app)
    s, day = teacher_with_class(c)
    t = sign_in_teacher(app, s["teacher"])
    # the past class shows as not marked, for the teacher and the coordinator
    assert "Not marked yet" in t.get("/t/today").get_data(as_text=True)
    page = c.get("/attendance").get_data(as_text=True)
    assert "Mark it here" in page and s["teacher"] in page
    # the teacher never sees marks
    page = t.get(f"/t/today?date={day.isoformat()}").get_data(as_text=True)
    assert "CIE" not in page and "%" not in page.split("<main")[1].split("</main>")[0].replace("width:100%", "")
    studs = json.loads(s["students"])
    absent = studs[0]
    t.post("/t/mark", data={"session_id": s["id"], "date": day.isoformat(),
                            "present": [str(x) for x in studs[1:]]})
    conn = db(c)
    row = conn.execute("SELECT * FROM class_days WHERE session_id=? AND date=?", (s["id"], day.isoformat())).fetchone()
    assert row["status"] == "held" and row["marked_by"] == s["teacher"]
    # locked: saving again is refused
    page = t.post("/t/mark", data={"session_id": s["id"], "date": day.isoformat(), "present": [str(absent)]},
                  follow_redirects=True).get_data(as_text=True)
    assert "already saved" in page
    assert conn.execute("SELECT present FROM attendance WHERE session_id=? AND date=? AND student_id=?",
                        (s["id"], day.isoformat(), absent)).fetchone()[0] == 0
    # ask to change -> coordinator approves
    t.post("/t/ask", data={"session_id": s["id"], "date": day.isoformat(), "student_id": absent,
                           "reason": "came late"})
    page = c.get(f"/attendance?rec_date={day.isoformat()}").get_data(as_text=True)
    assert "Change request" in page and "absent → present" in page and "change asked" in page
    assert "Teacher ·" in page
    nid = conn.execute("SELECT id FROM notices WHERE kind='request'").fetchone()[0]
    c.post(f"/notices/{nid}", data={"action": "approve"})
    assert conn.execute("SELECT present FROM attendance WHERE session_id=? AND date=? AND student_id=?",
                        (s["id"], day.isoformat(), absent)).fetchone()[0] == 1
    assert "Changed" in t.get("/t/today").get_data(as_text=True)
    # a teacher cannot mark someone else's class
    other = conn.execute("SELECT * FROM sessions WHERE lower(teacher)<>lower(?) LIMIT 1", (s["teacher"],)).fetchone()
    if other:
        assert t.post("/t/mark", data={"session_id": other["id"], "date": day.isoformat()}).status_code == 404
    # Excel download has who marked it
    wb = openpyxl.load_workbook(io.BytesIO(c.get("/attendance/all.xlsx").data))
    rows = list(wb.active.values)
    assert rows[0][11] == "Marked by" and any(r[11] == s["teacher"] for r in rows[1:])


def test_class_not_held_needs_a_reason(app):
    c = coordinator(app)
    s, day = teacher_with_class(c)
    t = sign_in_teacher(app, s["teacher"])
    page = t.post("/t/mark", data={"session_id": s["id"], "date": day.isoformat(), "status": "not_held"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Type why" in page
    t.post("/t/mark", data={"session_id": s["id"], "date": day.isoformat(), "status": "not_held", "reason": "Fest"})
    conn = db(c)
    row = conn.execute("SELECT * FROM class_days WHERE session_id=? AND date=?", (s["id"], day.isoformat())).fetchone()
    assert row["status"] == "cancelled" and row["note"] == "Fest"


def test_teacher_changes_week_and_coordinator_is_told(app):
    c = coordinator(app)
    s, _ = teacher_with_class(c)
    t = sign_in_teacher(app, s["teacher"])
    page = t.get("/t/week").get_data(as_text=True)
    assert "My week (E / F / R)" in page
    import re
    grid = re.search(r'name="grid" value="([EFR]{48})"', page).group(1)
    slot = s["day"] * 8 + s["period"]
    new = grid[:slot] + "E" + grid[slot + 1:]
    t.post("/t/week", data={"grid": new})
    conn = db(c)
    n = conn.execute("SELECT * FROM notices WHERE kind='week'").fetchone()
    assert "now clash" in n["text"] and json.loads(n["data"])["clash"]
    assert "clashes with" in t.get("/t/week").get_data(as_text=True)
    assert conn.execute("SELECT status FROM timetable_state").fetchone()[0] == "saved"  # attendance keeps working
    c.post("/branch", data={"branch": json.loads(n["data"])["branch"]})
    page = c.get(f"/students?tab=faculty&sem={json.loads(n['data'])['sem']}").get_data(as_text=True)
    assert "Changed by teacher" in page
    page = c.get("/attendance").get_data(as_text=True)
    assert "Open timetable" in page
    # teacher uploads their own template back
    xl = t.get("/t/week/template")
    wb = openpyxl.load_workbook(io.BytesIO(xl.data))
    ws = next(w for w in wb.worksheets if w.title == f"Sem {s['sem']}")
    assert ws.cell(3, 1).value.lower() == s["teacher"].lower()
    ws.cell(3, 3 + slot).value = "R"
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    page = t.post("/t/week/upload", data={"file": (buf, "mine.xlsx")}, content_type="multipart/form-data",
                  follow_redirects=True).get_data(as_text=True)
    assert "Timetable uploaded" in page, re.findall(r"flash[^<]*", page)
    assert "uploaded a new timetable" in conn.execute("SELECT text FROM notices ORDER BY id DESC").fetchone()[0]


def test_add_yourself(app):
    c = coordinator(app)
    t = app.test_client()
    page = t.post("/add-yourself", data={"name": "Dr. New Person", "branch": "CSE (AI & ML)", "sem": "3",
                                         "subject": "Data Structures", "grid": "R" + "F" * 47, "pin": "0000"},
                  follow_redirects=True).get_data(as_text=True)
    assert "not the common PIN" in page
    r = t.post("/add-yourself", data={"name": "Dr. New Person", "branch": ["CSE (AI & ML)", "CSE (Cyber Security)", "CSE (AI & ML)"],
                                      "sem": ["3", "5", "1"], "subject": ["Data Structures", "Cryptography", ""],
                                      "grid": "R" + "F" * 47, "pin": "2468"})
    assert r.headers["Location"].endswith("/t/new-pin")
    t.post("/t/new-pin", data={"pin": "9999", "again": "9999"})
    assert t.get("/t/week").status_code == 200
    # a second sem: same week, coordinator told
    page = t.post("/t/week/add-subject", data={"branch": "CSE (AI & ML)", "sem": "1", "subject": "Mathematics I"},
                  follow_redirects=True).get_data(as_text=True)
    assert "Added Mathematics I" in page and "Sem 1 · Mathematics I" in page
    conn = db(c)
    grids = [r[0] for r in conn.execute("SELECT grid FROM faculty WHERE teacher='Dr. New Person'")]
    assert len(grids) == 3 and set(grids) == {"R" + "F" * 47}  # two from Add yourself, one from My week
    page = t.post("/t/week/add-subject", data={"branch": "CSE (AI & ML)", "sem": "1", "subject": "mathematics i"},
                  follow_redirects=True).get_data(as_text=True)
    assert "already have" in page
    assert "added another subject" in c.get("/attendance").get_data(as_text=True)
    page = c.get("/attendance").get_data(as_text=True)
    assert "CSE (AI &amp; ML) Sem 3 · Data Structures; CSE (Cyber Security) Sem 5 · Cryptography" in page
    page = c.get("/settings").get_data(as_text=True)
    assert "Dr. New Person" in page and "Added by the teacher" in page
    assert "added themselves" in c.get("/attendance").get_data(as_text=True)
    c.post("/branch", data={"branch": "CSE (AI & ML)"})
    assert "Added by the teacher" in c.get("/students?tab=faculty&sem=3").get_data(as_text=True)


def test_daily_backup_and_restore_keeps_password(app, tmp_path):
    c = coordinator(app, full=False)
    from rise import backup_task, db as rdb
    with app.app_context():
        path = backup_task.backup_now()
    assert os.path.exists(path) and rdb.is_rise_backup(path)
    assert backup_task.last_backup()[0].startswith("RISE_daily_")
    assert "Last one: RISE_daily_" in c.get("/settings").get_data(as_text=True)
    # restoring a laptop backup (no password in it) keeps the lab PC's password and PIN
    import sqlite3
    lap = tmp_path / "laptop.rise"
    conn = sqlite3.connect(lap)
    conn.executescript(rdb.SCHEMA)
    conn.close()
    with open(lap, "rb") as fh:
        c.post("/restore", data={"file": (fh, "laptop.rise")}, content_type="multipart/form-data")
    conn = db(c)
    keys = {r[0] for r in conn.execute("SELECT key FROM settings")}
    assert {"coord_pw", "common_pin"} <= keys


def test_first_page_of_the_day_makes_the_backup(app, tmp_path, monkeypatch):
    from rise import backup_task
    monkeypatch.setattr(backup_task, "_done_for", None)
    app.test_client().get("/signin")
    files = os.listdir(tmp_path / "usb")
    assert len(files) == 1 and files[0].startswith("RISE_daily_")


def test_online_test_copy_reset_only_for_coordinator_and_keeps_password(app, monkeypatch):
    monkeypatch.setenv("RISE_TEST_SITE", "1")
    c = coordinator(app)
    s, _ = teacher_with_class(c)
    t = sign_in_teacher(app, s["teacher"])
    assert t.post("/test/reset").headers["Location"].endswith("/t/today")  # a teacher cannot reset
    assert app.test_client().get("/test/reset").headers["Location"].endswith("/signin")  # nor a visitor
    assert db(c).execute("SELECT COUNT(*) FROM students").fetchone()[0] > 0
    assert "Reset (empty everything)" in c.get("/").get_data(as_text=True)
    c.post("/test/reset")
    conn = db(c)
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM teachers").fetchone()[0] == 0
    assert c.get("/uploads").status_code == 200  # still signed in
    fresh = app.test_client()
    assert fresh.post("/signin", data={"as": "coord", "password": "lab-pass-123"}).headers["Location"].endswith("/")
    assert "2468" in c.get("/settings").get_data(as_text=True)


def test_set_password_from_the_console(tmp_path, monkeypatch):
    """PythonAnywhere: the password is chosen in a console, because the setup page works only on the PC itself."""
    import getpass
    import importlib
    import sys
    monkeypatch.setenv("RISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RISE_SERVER", "1")  # run.py sets it; monkeypatch puts it back after the test
    answers = iter(["short", "good-pass-1", "good-pass-1"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(answers))
    monkeypatch.setattr(sys, "argv", ["run.py", "--set-password"])
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    run = importlib.import_module("run")
    importlib.reload(run)
    run.main()
    from rise import create_app
    c = create_app().test_client()
    assert c.get("/").headers["Location"].endswith("/signin")
    assert c.post("/signin", data={"as": "coord", "password": "good-pass-1"}).headers["Location"].endswith("/")


def test_link_uses_https_behind_pythonanywhere(app):
    c = coordinator(app, full=False)
    page = c.get("/settings", headers={"X-Forwarded-Proto": "https"})
    assert 'value="https://' in page.get_data(as_text=True)


def test_teacher_picks_branch_and_sem(app):
    c = coordinator(app)
    conn = db(c)
    row = conn.execute("SELECT teacher FROM sessions GROUP BY lower(teacher) "
                       "HAVING COUNT(DISTINCT branch || sem) > 1 LIMIT 1").fetchone()
    if row is None:  # give one teacher a class in a second sem
        a = conn.execute("SELECT * FROM sessions ORDER BY id LIMIT 1").fetchone()
        other = conn.execute("SELECT id FROM sessions WHERE sem<>? OR branch<>? LIMIT 1", (a["sem"], a["branch"])).fetchone()
        conn.execute("UPDATE sessions SET teacher=? WHERE id=?", (a["teacher"], other[0]))
        conn.execute("INSERT INTO faculty(branch, sem, teacher, subject, grid) SELECT branch, sem, ?, 'X', ? "
                     "FROM sessions WHERE id=?", (a["teacher"], "R" * 48, other[0]))
        conn.commit()
        row = (a["teacher"],)
    t = sign_in_teacher(app, row[0])
    rows = conn.execute("SELECT DISTINCT branch, sem FROM sessions WHERE lower(teacher)=lower(?)", (row[0],)).fetchall()
    page = t.get("/t/timetable").get_data(as_text=True)
    assert "All branches" in page
    b, sem = rows[0]
    page = t.get("/t/timetable", query_string={"branch": b, "sem": sem}).get_data(as_text=True)
    n_all = conn.execute("SELECT COUNT(*) FROM sessions WHERE lower(teacher)=lower(?)", (row[0],)).fetchone()[0]
    n_one = conn.execute("SELECT COUNT(*) FROM sessions WHERE lower(teacher)=lower(?) AND branch=? AND sem=?",
                         (row[0], b, sem)).fetchone()[0]
    assert f"{n_one} a week" in page and (n_one < n_all)
    assert t.get("/t/today", query_string={"branch": b, "sem": sem}).status_code == 200
