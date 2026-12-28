"""End-to-end test of RISE with the FAKE sample files: every page and button of the main flow."""
import datetime as dt
import io
import json
import os
import re

import openpyxl
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAMPLE = os.path.join(ROOT, "sample_data", "aiml")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RISE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("RISE_DEMO", raising=False)
    from rise import create_app
    app = create_app()
    app.testing = True
    with app.test_client() as c:
        yield c


def upload(c, kind, name):
    with open(os.path.join(SAMPLE, name), "rb") as fh:
        r = c.post(f"/uploads/{kind}", data={"file": (fh, name)}, content_type="multipart/form-data")
    assert r.status_code == 302
    page = c.get("/uploads").get_data(as_text=True)
    assert "check before saving" in page
    r = c.post(f"/uploads/{kind}/confirm")
    assert r.status_code == 302
    return page


def db(c):
    from rise import db as rdb
    return rdb.connect()


def confirm_all(c):
    conn = db(c)
    subs = conn.execute("SELECT id, sem, branch FROM subjects").fetchall()
    conn.close()
    for sid, sem, b in subs:
        c.post("/branch", data={"branch": b})
        page = c.get(f"/students?sem={sem}&subject={sid}").get_data(as_text=True)
        picks = re.findall(r'name="pick" value="(\d+)"[^>]*checked', page)
        r = c.post("/students/confirm", data={"subject_id": sid, "pick": picks})
        assert r.status_code == 302
    return len(subs)


def setup_full(c):
    upload(c, "marks", "student_marks_cie1_cie2.xlsx")
    upload(c, "faculty", "faculty.xlsx")
    upload(c, "classes", "class_timetable.xlsx")
    confirm_all(c)


def test_pages_open_empty(client):
    for url in ["/", "/uploads", "/students", "/timetable", "/attendance", "/settings"]:
        r = client.get(url)
        assert r.status_code == 200, url
        assert "RISE" in r.get_data(as_text=True)


def test_templates_download(client):
    for kind in ["marks", "faculty", "classes"]:
        r = client.get(f"/template/{kind}")
        assert r.status_code == 200
        openpyxl.load_workbook(io.BytesIO(r.data))


def test_upload_errors_are_listed_and_good_rows_saved(client):
    with open(os.path.join(SAMPLE, "student_marks_with_mistakes.xlsx"), "rb") as fh:
        client.post("/uploads/marks", data={"file": (fh, "m.xlsx")}, content_type="multipart/form-data")
    page = client.get("/uploads").get_data(as_text=True)
    assert "62 is more than the max of 50" in page
    assert "letter O instead of zero" in page
    assert "is repeated" in page
    assert "Name is blank" in page
    conn = db(client)
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 0  # nothing saved yet
    client.post("/uploads/marks/confirm")
    n = conn.execute("SELECT COUNT(*) FROM students WHERE sem=1").fetchone()[0]
    assert n == 60 - 4  # the 4 rows with errors are left out, every other row is saved
    conn.close()


def test_wrong_file_in_wrong_box(client):
    with open(os.path.join(SAMPLE, "faculty.xlsx"), "rb") as fh:
        client.post("/uploads/classes", data={"file": (fh, "f.xlsx")}, content_type="multipart/form-data")
    page = client.get("/uploads").get_data(as_text=True)
    assert "Is this the class timetable template?" in page


def test_rolls_are_alphabetical(client):
    upload(client, "marks", "student_marks_cie1_cie2.xlsx")
    conn = db(client)
    rows = conn.execute("SELECT name, roll FROM students WHERE sem=3 ORDER BY roll").fetchall()
    names = [r[0] for r in rows]
    assert names == sorted(names, key=str.lower)
    assert [r[1] for r in rows] == list(range(1, len(rows) + 1))
    conn.close()


def test_scores_and_rules():
    from rise import selection
    assert selection.score([40, None, 60], "avg3") == 50          # blank skipped, not zero
    assert selection.score([20, 80, 60], "best2") == 70
    assert selection.score([20, None, None], "best2") == 20
    assert selection.score([20, 30, None], "cie3") is None          # CIE 3 not happened
    assert selection.rule_warning("cie3", {1, 2}).startswith("CIE 3 has not happened")


def test_full_flow(client):
    setup_full(client)
    conn = db(client)
    n_rem = conn.execute("SELECT COUNT(*) FROM remedial").fetchone()[0]
    assert n_rem > 0
    # snapshot saved for every auto-picked student
    assert conn.execute("SELECT COUNT(*) FROM remedial WHERE snapshot IS NULL").fetchone()[0] == 0

    # make timetable
    r = client.post("/timetable/make")
    assert r.status_code == 302
    page = client.get("/timetable").get_data(as_text=True)
    assert "Sem 3" in page
    st = json.loads(conn.execute("SELECT unplaced FROM timetable_state").fetchone()[0])
    # the sample data has one teacher with a single R period for 2 sessions: must be reported
    assert st and st[0]["want"] == 2 and "1 day" in st[0]["why"]

    # every placed class respects the rules
    from rise import config
    sessions = conn.execute("SELECT * FROM sessions").fetchall()
    assert sessions
    for s in sessions:
        slot = config.slot_index(s["day"], s["period"])
        grids = [g[0] for g in conn.execute("SELECT grid FROM faculty WHERE sem=? AND teacher=?", (s["sem"], s["teacher"]))]
        assert any(g[slot] == "R" for g in grids)
        for sec in json.loads(s["sections"]):
            g = conn.execute("SELECT grid FROM sections WHERE sem=? AND section=?", (s["sem"], sec)).fetchone()[0]
            assert g[slot] == "F"
    seen_t, seen_s, seen_r = set(), set(), set()
    for s in sessions:
        slot = (s["day"], s["period"])
        assert (s["teacher"], slot) not in seen_t
        seen_t.add((s["teacher"], slot))
        assert (s["room"], slot) not in seen_r
        seen_r.add((s["room"], slot))
        for sid in json.loads(s["students"]):
            assert (sid, slot) not in seen_s
            seen_s.add((sid, slot))
    # a group never meets twice on one day
    days = {}
    for s in sessions:
        key = (s["group_key"], s["day"])
        assert key not in days
        days[key] = True

    # save is refused before the check
    client.post("/timetable/save")
    assert conn.execute("SELECT status FROM timetable_state").fetchone()[0] != "saved"

    # fix anything that could not be placed: Reduce to 1, else give to the teacher directly
    for _ in range(20):
        un = json.loads(conn.execute("SELECT unplaced FROM timetable_state").fetchone()[0])
        if not un:
            break
        if un[0]["want"] > 1:
            client.post("/timetable/reduce", data={"index": 0})
        else:
            client.post("/timetable/direct", data={"index": 0})
    client.post("/timetable/check")
    checks = json.loads(conn.execute("SELECT check_result FROM timetable_state").fetchone()[0])
    assert all(c["ok"] for c in checks), checks
    page = client.get("/timetable").get_data(as_text=True)
    assert "All timetables checked and perfect" in page

    # moving a class onto a clash turns the check red and turns Save off
    s0, s1 = conn.execute("SELECT id, day, period FROM sessions WHERE sem=3 LIMIT 2").fetchall()
    teacher_clash = conn.execute("SELECT id FROM sessions WHERE id=?", (s0[0],)).fetchone()
    client.post("/timetable/move", data={"session_id": s1[0], "day": s0[1], "period": s0[2], "room": "Room 301"})
    client.post("/timetable/check")
    checks = json.loads(conn.execute("SELECT check_result FROM timetable_state").fetchone()[0])
    assert not all(c["ok"] for c in checks)
    assert "clash" in client.get("/timetable?sem=3").get_data(as_text=True)
    # move it back with a fresh build, check, save
    _ = teacher_clash
    client.post("/timetable/make")
    for _ in range(20):
        un = json.loads(conn.execute("SELECT unplaced FROM timetable_state").fetchone()[0])
        if not un:
            break
        client.post("/timetable/reduce" if un[0]["want"] > 1 else "/timetable/direct", data={"index": 0})
    client.post("/timetable/check")
    client.post("/timetable/save")
    assert conn.execute("SELECT status FROM timetable_state").fetchone()[0] == "saved"

    # downloads
    for url in ["/timetable/all.xlsx", "/timetable/sem/3.xlsx", "/timetable/lists/3.xlsx"]:
        r = client.get(url)
        assert r.status_code == 200, url
        wb = openpyxl.load_workbook(io.BytesIO(r.data))
        assert wb.sheetnames
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/timetable/lists/3.xlsx").data))
    assert wb.sheetnames == ["By subject", "By teacher", "By section", "Whole semester", "Each student"]

    # attendance on the next date that has classes
    day = dt.date.today()
    for _ in range(7):
        page = client.get(f"/attendance?date={day.isoformat()}").get_data(as_text=True)
        if "Save attendance" in page:
            break
        day += dt.timedelta(days=1)
    assert "Save attendance" in page
    sid = int(re.search(r'name="session_id" value="(\d+)"', page).group(1))
    studs = json.loads(conn.execute("SELECT students FROM sessions WHERE id=?", (sid,)).fetchone()[0])
    client.post("/attendance/save", data={"date": day.isoformat(), "session_id": sid, "present": studs[1:]})
    marked = conn.execute("SELECT COUNT(*), SUM(present) FROM attendance WHERE session_id=?", (sid,)).fetchone()
    assert marked[0] == len(studs) and marked[1] == len(studs) - 1
    client.post("/attendance/status", data={"date": day.isoformat(), "session_id": sid, "status": "cancelled"})
    assert conn.execute("SELECT status FROM class_days WHERE session_id=?", (sid,)).fetchone()[0] == "cancelled"
    client.post("/attendance/status", data={"date": day.isoformat(), "session_id": sid, "status": "open"})
    client.post("/attendance/save", data={"date": day.isoformat(), "session_id": sid, "present": studs})

    # CIE 3 arrives: upload the full file, snapshot stays, improvement check fills in
    snap_before = conn.execute("SELECT SUM(snapshot) FROM remedial").fetchone()[0]
    upload(client, "marks", "student_marks_all_cies.xlsx")
    assert conn.execute("SELECT SUM(snapshot) FROM remedial").fetchone()[0] == snap_before
    page = client.get("/").get_data(as_text=True)
    assert "Pick a semester to see the improvement check" in page
    assert "Improvement check" not in page.split("Pick a semester")[0]
    page = client.get("/?sem=3").get_data(as_text=True)
    assert "Below cutoff by section" in page and "Weakest subjects" in page
    assert "Improvement check · CIE 3 · Sem 3" in page and "students in Sem 3" in page
    from rise import reports, db as rdb
    rows = reports.gather(conn, "CSE (AI & ML)", [1, 3, 5, 7], rdb.get_settings(conn))
    imp = reports.improvement(rows, 75)
    assert imp["total"] > 0 and imp["waiting"] == 0
    assert imp["table"]["crossed"]["good"] + imp["table"]["crossed"]["low"] > 0

    # report: All = one sheet per sem, one sem = one sheet
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/report.xlsx").data))
    assert wb.sheetnames == ["Sem 1", "Sem 3", "Sem 5", "Sem 7"]
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/report.xlsx?sem=5").data))
    assert wb.sheetnames == ["Sem 5"]
    conn.close()


def test_min_and_max_class_size(client):
    setup_full(client)
    conn = db(client)
    from rise import db as rdb
    rdb.set_setting("min_size", 6, conn)
    rdb.set_setting("max_size", 8, conn)
    client.post("/timetable/make")
    direct = json.loads(conn.execute("SELECT direct FROM timetable_state").fetchone()[0])
    assert all(d["students"] < 6 for d in direct)
    for s in conn.execute("SELECT students, sections, group_label FROM sessions"):
        secs = json.loads(s[1])
        n = len(json.loads(s[0]))
        assert n <= 8 or len(secs) == 1  # only a single big section can be over the max
    conn.close()


def test_hand_added_student_and_subject(client):
    setup_full(client)
    conn = db(client)
    sub = conn.execute("SELECT id FROM subjects WHERE sem=3 ORDER BY name LIMIT 1").fetchone()[0]
    in_list = {r[0] for r in conn.execute("SELECT student_id FROM remedial WHERE subject_id=?", (sub,))}
    page = client.get(f"/students?sem=3&subject={sub}").get_data(as_text=True)
    assert "Add students to" in page and 'data-section="A"' in page
    other = conn.execute("SELECT id FROM students WHERE sem=3").fetchall()
    others = [r[0] for r in other if r[0] not in in_list][:3]
    client.post("/students/add", data={"subject_id": sub, "student_id": others})
    added = {r[0] for r in conn.execute("SELECT student_id FROM remedial WHERE subject_id=?", (sub,))}
    assert set(others) <= added  # list was confirmed, so ticked students join it with a snapshot
    page = client.get(f"/students?sem=3&subject={sub}").get_data(as_text=True)
    assert "Added by hand" in page
    client.post("/students/add_subject", data={"sem": 3, "name": "Extra Lab", "max1": 25})
    assert conn.execute("SELECT max1 FROM subjects WHERE name='Extra Lab'").fetchone()[0] == 25
    conn.close()


def test_settings_term_switch_backup_restore(client):
    setup_full(client)
    conn = db(client)
    r = client.post("/settings", data={"rule_3": "cie3", "cutoff_3": "45", "min_size": "3", "max_size": "40",
                                        "two_sessions_from": "16", "good_attendance": "75", "start_date": "2026-12-01"})
    assert r.status_code == 302
    page = client.get("/settings").get_data(as_text=True)
    assert "CIE 3 has not happened yet" in page

    backup = client.get("/backup")
    assert backup.status_code == 200 and backup.data[:15] == b"SQLite format 3"

    page = client.post("/settings/term", data={"term": "even"}).get_data(as_text=True)
    assert "Switch and delete" in page
    client.post("/settings/term", data={"term": "even", "action": "delete"})
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 0
    assert "Even term" in client.get("/").get_data(as_text=True)

    r = client.post("/restore", data={"file": (io.BytesIO(backup.data), "b.rise")}, content_type="multipart/form-data")
    assert r.status_code == 302
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] > 0
    assert "Odd term" in client.get("/").get_data(as_text=True)

    r = client.post("/restore", data={"file": (io.BytesIO(b"not a db"), "x.rise")}, content_type="multipart/form-data")
    assert "not a RISE backup" in client.get("/settings").get_data(as_text=True)

    client.post("/settings/branch", data={"name": "CSE"})
    assert "CSE" in json.dumps(json.loads(conn.execute("SELECT value FROM settings WHERE key='branches'").fetchone()[0]))
    conn.close()


def test_branches_are_separate(client):
    setup_full(client)
    client.post("/branch", data={"branch": "CSE (Cyber Security)"})
    page = client.get("/students").get_data(as_text=True)
    assert "No students yet" in page


def test_demo_mode(tmp_path, monkeypatch):
    monkeypatch.setenv("RISE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("RISE_DEMO", "1")
    from rise import create_app
    app = create_app()
    c = app.test_client()
    page = c.get("/").get_data(as_text=True)
    assert "Demo" in page
    from rise import db as rdb
    conn = rdb.connect()
    assert conn.execute("SELECT COUNT(*) FROM attendance").fetchone()[0] > 0
    assert conn.execute("SELECT COUNT(*) FROM timetable_state WHERE status='saved'").fetchone()[0] == 1
    c.post("/demo/reset")
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] > 0
    conn.close()


# ------------------------------------------------------------------ both branches

AIML, CYBER = "CSE (AI & ML)", "CSE (Cyber Security)"


def setup_both(c):
    global SAMPLE
    keep = SAMPLE
    try:
        for b, folder in ((AIML, "aiml"), (CYBER, "cyber")):
            SAMPLE = os.path.join(ROOT, "sample_data", folder)
            c.post("/branch", data={"branch": b})
            upload(c, "marks", "student_marks_cie1_cie2.xlsx")
            upload(c, "faculty", "faculty.xlsx")
            upload(c, "classes", "class_timetable.xlsx")
        confirm_all(c)
    finally:
        SAMPLE = keep


def flashes(page):
    return " ".join(re.findall(r'class="flash[^"]*"[^>]*>([^<]*)', page))


def test_combine_shared_subjects(client):
    setup_both(client)
    assert "⇄ Combine" not in client.get("/").get_data(as_text=True)          # only on the Timetable page
    assert 'class="seg-combine"' in client.get("/timetable").get_data(as_text=True)
    page = client.get("/combine?sem=5").get_data(as_text=True)
    assert "Back to Timetable" in page and 'name="branch"' not in page   # no branch buttons on Combine
    assert "Operating Systems" in page and "Can combine · pick 1 teacher" in page
    page = client.get("/combine?sem=3").get_data(as_text=True)
    assert "Too many: 41 is over 40" in page          # Data Structures: 22 + 19
    assert 'value="data structures"' not in page      # no tick box when it cannot be combined
    assert "Only in one branch" in page

    # she ticks one subject and picks one teacher; both branches are rebuilt together
    r = client.post("/combine", data={"sem": 5, "combine": "operating systems",
                                      "teacher_operating systems": "Prof. Test Zubin"}, follow_redirects=True)
    assert "1 combined across branches" in flashes(r.get_data(as_text=True))
    conn = db(client)
    rows = conn.execute("SELECT branch, day, period, room, teacher, students FROM sessions WHERE combo IS NOT NULL").fetchall()
    assert {r["branch"] for r in rows} == {AIML, CYBER}
    assert len({(r["day"], r["period"], r["room"], r["teacher"]) for r in rows}) == 1
    assert sum(len(json.loads(r["students"])) for r in rows) == 35
    for b in (AIML, CYBER):
        client.post("/branch", data={"branch": b})
        assert "tag-combined" in client.get("/timetable?sem=5").get_data(as_text=True)

    # the limit in Settings: lower than 35 means it is no longer offered or combined
    from rise import db as rdb
    rdb.set_setting("combine_limit", 30, conn)
    assert "Too many: 35 is over 30" in client.get("/combine?sem=5").get_data(as_text=True)
    client.post("/timetable/make")
    assert conn.execute("SELECT COUNT(*) FROM sessions WHERE combo IS NOT NULL").fetchone()[0] == 0
    rdb.set_setting("combine_limit", 40, conn)
    client.post("/timetable/make")

    # moving a combined class moves it in both branches
    sid = conn.execute("SELECT id FROM sessions WHERE combo IS NOT NULL LIMIT 1").fetchone()[0]
    client.post("/timetable/move", data={"session_id": sid, "day": 0, "period": 0, "room": "Hall 1"})
    assert {tuple(r) for r in conn.execute("SELECT day, period, room FROM sessions WHERE combo IS NOT NULL")} == {(0, 0, "Hall 1")}
    client.post("/timetable/make")

    # downloads have a Branch column and list both branches' students
    client.post("/branch", data={"branch": CYBER})
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/timetable/lists/5.xlsx").data))
    text = " ".join(str(v) for row in wb["By subject"].iter_rows(values_only=True) for v in row if v)
    assert "Branch" in text and "AI & ML" in text and "Combined" in text
    wb = openpyxl.load_workbook(io.BytesIO(client.get("/timetable/sem/5.xlsx").data))
    text = " ".join(str(v) for row in wb["Sem 5"].iter_rows(values_only=True) for v in row if v)
    assert "[Combined]" in text and "Branch" in text

    # attendance: one card with both branches' students, saved to both rows
    client.post("/timetable/check")
    st = conn.execute("SELECT status FROM timetable_state").fetchone()[0]
    if st == "checked":
        client.post("/timetable/save")
        day, _ = conn.execute("SELECT day, period FROM sessions WHERE combo IS NOT NULL").fetchone()
        date = dt.date(2026, 12, 21) + dt.timedelta(days=day)  # 21 Dec 2026 is a Monday
        sid = conn.execute("SELECT id FROM sessions WHERE combo IS NOT NULL AND branch=?", (CYBER,)).fetchone()[0]
        page = client.get(f"/attendance?date={date}").get_data(as_text=True)
        assert "Combined" in page and "both branches" in page
        client.post("/attendance/save", data={"date": date.isoformat(), "session_id": sid})
        assert conn.execute("SELECT COUNT(DISTINCT session_id) FROM attendance").fetchone()[0] == 2
    conn.close()


def test_one_week_per_teacher_across_branches(client):
    """The same teacher in both branches is never booked twice, and E in one file blocks R in the other."""
    setup_both(client)
    conn = db(client)
    # make the AI & ML Sem 3 Data Structures teacher also teach Cyber Sem 3 Data Structures
    t = conn.execute("SELECT teacher, grid FROM faculty WHERE branch=? AND sem=3 AND subject='Data Structures'",
                     (AIML,)).fetchone()
    other = conn.execute("SELECT teacher, grid FROM faculty WHERE branch=? AND sem=3 AND subject='Data Structures'",
                         (CYBER,)).fetchone()
    # her week in the Cyber file: R where she is R in either file, E where she has E in the AI & ML file
    merged = "".join("E" if a == "E" else ("R" if "R" in (a, b) else "F") for a, b in zip(t["grid"], other["grid"]))
    conn.execute("UPDATE faculty SET teacher=?, grid=? WHERE branch=? AND sem=3 AND subject='Data Structures'",
                 (t["teacher"], merged, CYBER))
    conn.commit()
    client.post("/timetable/make")
    mine = conn.execute("SELECT day, period FROM sessions WHERE teacher=?", (t["teacher"],)).fetchall()
    assert len(mine) >= 2
    assert len(set(map(tuple, mine))) == len(mine)          # never two classes at once
    for d, p in mine:
        assert t["grid"][d * 8 + p] != "E"                  # never in a period she is engaged in any file
    from rise import scheduler
    assert not any(" also has " in p for ps in scheduler.clashes(conn).values() for p in ps)
    page = client.get("/combine?sem=3").get_data(as_text=True)
    assert "Teachers in more than one branch" in page and t["teacher"] in page
    conn.close()


def test_remove_branch(client):
    setup_both(client)
    client.post("/settings/branch", data={"name": "CSE (Data Science)"})
    # no data: removed at once
    client.post("/settings/branch/remove", data={"name": "CSE (Data Science)"})
    conn = db(client)
    branches = lambda: json.loads(conn.execute("SELECT value FROM settings WHERE key='branches'").fetchone()[0])  # noqa: E731
    assert "CSE (Data Science)" not in branches()
    # with data: a warning naming what will go, and DELETE must be typed
    page = client.post("/settings/branch/remove", data={"name": CYBER}).get_data(as_text=True)
    assert "Type DELETE" in page and "student record" in page
    assert CYBER in branches()
    client.post("/settings/branch/remove", data={"name": CYBER, "confirm": "delete"})
    assert CYBER in branches()
    client.post("/settings/branch/remove", data={"name": CYBER, "confirm": "DELETE"})
    assert CYBER not in branches()
    assert conn.execute("SELECT COUNT(*) FROM students WHERE branch=?", (CYBER,)).fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM students WHERE branch=?", (AIML,)).fetchone()[0] > 0
    # the last branch cannot be removed
    r = client.post("/settings/branch/remove", data={"name": AIML, "confirm": "DELETE"}, follow_redirects=True)
    assert "last branch cannot be removed" in r.get_data(as_text=True)
    assert branches() == [AIML]
    conn.close()


def test_cutoff_typed_in_marks(client):
    from rise import selection
    assert selection.rule_text("best2", 40, 30) == "Best 2 of 3 CIEs below 12 of 30 (40%)"
    setup_full(client)
    page = client.get("/settings").get_data(as_text=True)
    assert 'name="out_of_3" value="50"' in page             # most used max in the Sem 3 file
    assert 'name="cutoff_marks_3" value="20"' in page       # 40% of 50
    client.post("/settings", data={"rule_3": "best2", "cutoff_marks_3": "12", "out_of_3": "30",
                                   "min_size": "3", "max_size": "40", "two_sessions_from": "16",
                                   "good_attendance": "75", "combine_limit": "40"})
    conn = db(client)
    rules = json.loads(conn.execute("SELECT value FROM settings WHERE key='rules'").fetchone()[0])
    assert rules["3"]["cutoff"] == 40 and rules["3"]["out_of"] == 30
    page = client.get("/settings").get_data(as_text=True)
    assert 'name="out_of_3" value="30"' in page and 'data-maxes="50,30"' in page
    sid = conn.execute("SELECT id FROM subjects WHERE sem=3 LIMIT 1").fetchone()[0]
    assert "below 12 of 30 (40%)" in client.get(f"/students?sem=3&subject={sid}").get_data(as_text=True)
    conn.close()


def test_online_copy_starts_empty():
    """The PythonAnywhere file must not switch on demo data: the website starts empty, like the real app."""
    with open(os.path.join(ROOT, "deploy", "pythonanywhere_wsgi.py"), encoding="utf-8") as fh:
        code = fh.read()
    assert "RISE_DATA_DIR" in code and 'environ["RISE_TEST_SITE"] = "1"' in code
    assert 'environ["RISE_DEMO"]' not in code and "environ['RISE_DEMO']" not in code


def test_type_in_new_student(client):
    setup_full(client)
    conn = db(client)
    sub = conn.execute("SELECT * FROM subjects WHERE sem=3 AND is_elective=0 ORDER BY name LIMIT 1").fetchone()
    page = client.get(f"/students?sem=3&subject={sub['id']}").get_data(as_text=True)
    assert "Type a new student" in page
    r = client.post("/students/new", data={"subject_id": sub["id"], "name": "Test Newcomer", "usn": "1ms25ci999",
                                           "section": "b", "cie1": "10"}, follow_redirects=True)
    assert "New student Test Newcomer (1MS25CI999, Sec B) added" in r.get_data(as_text=True)
    st = conn.execute("SELECT * FROM students WHERE usn='1MS25CI999'").fetchone()
    assert st["sem"] == 3 and st["section"] == "B" and st["roll"]
    assert conn.execute("SELECT cie1 FROM marks WHERE student_id=? AND subject_id=?", (st["id"], sub["id"])).fetchone()[0] == 10
    page = client.get(f"/students?sem=3&subject={sub['id']}").get_data(as_text=True)
    picks = re.findall(r'name="pick" value="(\d+)"[^>]*checked', page)
    assert str(st["id"]) in picks
    client.post("/students/confirm", data={"subject_id": sub["id"], "pick": picks})
    assert conn.execute("SELECT 1 FROM remedial WHERE student_id=?", (st["id"],)).fetchone()
    # mistakes are refused
    r = client.post("/students/new", data={"subject_id": sub["id"], "name": "X", "usn": "1MS25CI0O1", "section": "A"},
                    follow_redirects=True)
    assert "not a valid USN" in r.get_data(as_text=True)
    r = client.post("/students/new", data={"subject_id": sub["id"], "name": "X", "usn": "1MS25CI998", "section": "A",
                                           "cie1": "500"}, follow_redirects=True)
    assert "more than the max" in r.get_data(as_text=True)
    assert conn.execute("SELECT COUNT(*) FROM students WHERE usn='1MS25CI998'").fetchone()[0] == 0
    conn.close()


def test_edit_faculty_week(client):
    setup_full(client)
    conn = db(client)
    f = conn.execute("SELECT * FROM faculty WHERE sem=3 ORDER BY id LIMIT 1").fetchone()
    page = client.get("/students?sem=3&tab=faculty").get_data(as_text=True)
    assert "Tap a period to change it" in page and 'class="fac-cell' in page
    grid = "R" + f["grid"][1:] if f["grid"][0] != "R" else "F" + f["grid"][1:]
    r = client.post("/students/faculty/save", data={"faculty_id": f["id"], "grid": grid}, follow_redirects=True)
    assert "week saved: 1 period changed" in r.get_data(as_text=True)
    assert conn.execute("SELECT grid FROM faculty WHERE id=?", (f["id"],)).fetchone()[0] == grid
    assert client.post("/students/faculty/save", data={"faculty_id": f["id"], "grid": "X" * 48}).status_code == 400
    # the same teacher in another row: E carries over when asked
    conn.execute("INSERT INTO faculty(branch, sem, teacher, subject, grid) VALUES (?,?,?,?,?)",
                 (f["branch"], 5, f["teacher"], "Other Subject", "R" * 48))
    conn.commit()
    grid2 = "E" + grid[1:]
    client.post("/students/faculty/save", data={"faculty_id": f["id"], "grid": grid2, "all_rows": "1"})
    other = conn.execute("SELECT grid FROM faculty WHERE subject='Other Subject'").fetchone()[0]
    assert other[0] == "E" and other[1:] == "R" * 47
    conn.close()


def test_branch_button_on_combine_page_opens_branch(client):
    r = client.post("/branch", data={"branch": "CSE (Cyber Security)"}, headers={"Referer": "http://localhost/combine?sem=3"})
    assert r.status_code == 302 and r.headers["Location"].endswith("/timetable")
    page = client.get("/timetable").get_data(as_text=True)
    assert 'value="CSE (Cyber Security)" aria-pressed="true"' in page


def test_lists_confirmed_on_upload(client):
    r = None
    with open(os.path.join(SAMPLE, "student_marks_cie1_cie2.xlsx"), "rb") as fh:
        client.post("/uploads/marks", data={"file": (fh, "m.xlsx")}, content_type="multipart/form-data")
    r = client.post("/uploads/marks/confirm", follow_redirects=True)
    assert "Remedial lists confirmed for" in r.get_data(as_text=True)
    conn = db(client)
    n = conn.execute("SELECT COUNT(*) FROM remedial").fetchone()[0]
    assert n > 0
    snap = dict(conn.execute("SELECT student_id || '-' || subject_id, snapshot FROM remedial").fetchall())
    sub = conn.execute("SELECT subject_id FROM remedial LIMIT 1").fetchone()[0]
    sem = conn.execute("SELECT sem FROM subjects WHERE id=?", (sub,)).fetchone()[0]
    page = client.get(f"/students?sem={sem}&subject={sub}").get_data(as_text=True)
    assert "Save changes" in page and "data-save-changes disabled" in page and "Confirm remedial list" not in page
    # the CIE 3 upload keeps every confirmed list and previous %
    upload(client, "marks", "student_marks_all_cies.xlsx")
    assert dict(conn.execute("SELECT student_id || '-' || subject_id, snapshot FROM remedial").fetchall()) == snap
    conn.close()


def test_test_site_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("RISE_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("RISE_DEMO", raising=False)
    monkeypatch.setenv("RISE_TEST_SITE", "1")
    from rise import create_app
    c = create_app().test_client()
    page = c.get("/").get_data(as_text=True)
    assert "Test website" in page and "Reset (empty everything)" in page
    setup_full(c)
    conn = db(c)
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] > 0
    assert "Yes, empty everything" in c.get("/test/reset").get_data(as_text=True)
    c.post("/test/reset")
    for t in ("students", "subjects", "faculty", "sections", "remedial", "settings"):
        assert conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0, t
    conn.close()


def test_no_reset_bar_in_laptop_app(client):
    assert "Test website" not in client.get("/").get_data(as_text=True)
    assert client.get("/test/reset").status_code == 404


def test_save_allowed_when_only_optional_checks_fail(client):
    """Couldn't place / teacher-directly are optional: no clashes means Save works."""
    setup_full(client)
    client.post("/timetable/make")
    conn = db(client)
    un = json.loads(conn.execute("SELECT unplaced FROM timetable_state").fetchone()[0])
    assert un, "the sample data has a class that can't be placed"
    r = client.post("/timetable/check", follow_redirects=True).get_data(as_text=True)
    assert "the yellow items are optional" in r
    checks = json.loads(conn.execute("SELECT check_result FROM timetable_state").fetchone()[0])
    assert [c["ok"] for c in checks if c["required"]] == [True] * 4
    assert not all(c["ok"] for c in checks)
    client.post("/timetable/save")
    assert conn.execute("SELECT status FROM timetable_state").fetchone()[0] == "saved"
    conn.close()


def test_add_edit_remove_teacher_by_hand(client):
    setup_full(client)
    conn = db(client)
    page = client.get("/students?sem=3&tab=faculty").get_data(as_text=True)
    assert "+ Add teacher" in page and "Class timetable" in page and 'id="known-teachers"' in page
    # a sem with no faculty file still opens, so a teacher can be typed in
    assert "+ Add teacher" in client.get("/students?sem=7&tab=faculty").get_data(as_text=True)
    grid = "R" * 48
    r = client.post("/students/faculty/add", data={"sem": 3, "teacher": "  Dr.  New Teacher ", "subject": "Data Structures",
                                                   "grid": grid}, follow_redirects=True).get_data(as_text=True)
    assert "Dr. New Teacher added for Data Structures with 48 R periods" in r
    row = conn.execute("SELECT * FROM faculty WHERE teacher='Dr. New Teacher'").fetchone()
    assert row["sem"] == 3 and row["grid"] == grid
    # the same teacher + subject twice is refused
    r = client.post("/students/faculty/add", data={"sem": 3, "teacher": "dr. new teacher", "subject": "data structures",
                                                   "grid": grid}, follow_redirects=True).get_data(as_text=True)
    assert "already teaches" in r
    assert conn.execute("SELECT COUNT(*) FROM faculty WHERE lower(teacher)='dr. new teacher'").fetchone()[0] == 1
    assert client.post("/students/faculty/add", data={"sem": 3, "teacher": "X", "subject": "Y",
                                                      "grid": "Q" * 48}).status_code == 400
    assert "Type the teacher" in client.post("/students/faculty/add", data={"sem": 3, "teacher": "", "subject": "Y",
                                             "grid": grid}, follow_redirects=True).get_data(as_text=True)
    # known teachers carry their E periods for the dialog
    page = client.get("/students?sem=5&tab=faculty").get_data(as_text=True)
    assert "dr. new teacher" in page
    # edit name / subject
    client.post("/students/faculty/edit", data={"faculty_id": row["id"], "teacher": "Dr. Renamed", "subject": "Maths"})
    assert conn.execute("SELECT teacher, subject FROM faculty WHERE id=?", (row["id"],)).fetchone()[:] == ("Dr. Renamed", "Maths")
    # remove
    r = client.post("/students/faculty/remove", data={"faculty_id": row["id"]}, follow_redirects=True).get_data(as_text=True)
    assert "removed from Sem 3" in r
    assert conn.execute("SELECT 1 FROM faculty WHERE id=?", (row["id"],)).fetchone() is None
    # another branch's row can't be touched
    client.post("/branch", data={"branch": "CSE (Cyber Security)"})
    f = conn.execute("SELECT id FROM faculty LIMIT 1").fetchone()[0]
    assert client.post("/students/faculty/remove", data={"faculty_id": f}).status_code == 404
    conn.close()


def test_class_timetable_by_hand(client):
    setup_full(client)
    client.post("/timetable/make")
    client.post("/timetable/check")
    conn = db(client)
    sec = conn.execute("SELECT * FROM sections WHERE sem=3 ORDER BY section LIMIT 1").fetchone()
    page = client.get("/students?sem=3&tab=classes").get_data(as_text=True)
    assert f"Section {sec['section']}" in page and "+ Add section" in page and "Remove section" in page
    g = ("E" if sec["grid"][0] == "F" else "F") + sec["grid"][1:]
    r = client.post("/students/classes/save", data={"section_id": sec["id"], "grid": g, "classroom": "NEW-1"},
                    follow_redirects=True).get_data(as_text=True)
    assert "1 period changed, classroom NEW-1" in r and "Submit for check again" in r
    assert conn.execute("SELECT grid, classroom FROM sections WHERE id=?", (sec["id"],)).fetchone()[:] == (g, "NEW-1")
    assert conn.execute("SELECT status FROM timetable_state").fetchone()[0] == "built"
    assert client.post("/students/classes/save", data={"section_id": sec["id"], "grid": "R" * 48}).status_code == 400
    # add a section, then a duplicate
    r = client.post("/students/classes/add", data={"sem": 3, "section": "z", "classroom": "AI-399", "grid": "F" * 48},
                    follow_redirects=True).get_data(as_text=True)
    assert "Section Z added" in r
    assert "already in Sem 3" in client.post("/students/classes/add", data={"sem": 3, "section": "Z", "classroom": "X",
                                             "grid": "F" * 48}, follow_redirects=True).get_data(as_text=True)
    z = conn.execute("SELECT id FROM sections WHERE section='Z'").fetchone()[0]
    client.post("/students/classes/remove", data={"section_id": z})
    assert conn.execute("SELECT 1 FROM sections WHERE id=?", (z,)).fetchone() is None
    # a section with students needs DELETE
    r = client.post("/students/classes/remove", data={"section_id": sec["id"]}, follow_redirects=True).get_data(as_text=True)
    assert "Type DELETE" in r
    assert conn.execute("SELECT 1 FROM sections WHERE id=?", (sec["id"],)).fetchone() is not None
    client.post("/students/classes/remove", data={"section_id": sec["id"], "confirm": "DELETE"})
    assert conn.execute("SELECT 1 FROM sections WHERE id=?", (sec["id"],)).fetchone() is None
    assert conn.execute("SELECT COUNT(*) FROM students WHERE sem=3 AND section=?", (sec["section"],)).fetchone()[0] > 0
    # the upload card warns that a re-upload replaces hand edits
    with open(os.path.join(SAMPLE, "class_timetable.xlsx"), "rb") as fh:
        client.post("/uploads/classes", data={"file": (fh, "c.xlsx")}, content_type="multipart/form-data")
    assert "including anything added or changed by hand" in client.get("/uploads").get_data(as_text=True)
    conn.close()


def test_add_class_in_empty_box(client):
    from rise import scheduler
    setup_full(client)
    client.post("/timetable/make")
    conn = db(client)
    page = client.get("/timetable?sem=3").get_data(as_text=True)
    assert "data-add-slot" in page and 'id="add-class-form"' in page
    sub = conn.execute("SELECT s.* FROM subjects s JOIN remedial r ON r.subject_id=s.id WHERE s.sem=3 LIMIT 1").fetchone()
    fac = conn.execute("SELECT * FROM faculty WHERE sem=3 AND lower(subject)=lower(?)", (sub["name"],)).fetchone()
    secs = {r[0] for r in conn.execute("SELECT DISTINCT st.section FROM remedial r JOIN students st ON st.id=r.student_id "
                                       "WHERE r.subject_id=?", (sub["id"],))}
    sec_grids = {r["section"]: r["grid"] for r in conn.execute("SELECT * FROM sections WHERE sem=3")}
    engaged = scheduler.teacher_engaged(conn, [1, 3, 5, 7]).get(fac["teacher"].lower(), set())
    busy = {se["slot"] for se in scheduler.sessions(conn) if se["teacher"].lower() == fac["teacher"].lower()
            or set(se["students"]) & {r[0] for r in conn.execute("SELECT student_id FROM remedial WHERE subject_id=?", (sub["id"],))}}
    rooms_used = {}
    for se in scheduler.sessions(conn):
        rooms_used.setdefault(se["slot"], set()).add(se["room"].lower())
    good = next(i for i in range(48) if fac["grid"][i] == "R" and i not in engaged and i not in busy
                and all(sec_grids[x][i] == "F" for x in secs))
    bad = next(i for i in range(48) if fac["grid"][i] != "R")
    room = "HAND-ROOM"
    # live check: a good slot is all green, a bad one says why
    items = client.post("/timetable/add_check", data={"subject_id": sub["id"], "teacher": fac["teacher"],
                                                      "day": good // 8, "period": good % 8, "room": room}).get_json()["items"]
    assert items and all(i["ok"] for i in items), items
    items = client.post("/timetable/add_check", data={"subject_id": sub["id"], "teacher": fac["teacher"],
                                                      "day": bad // 8, "period": bad % 8, "room": room}).get_json()["items"]
    assert items[0]["text"].startswith("Not an R period") and not items[0]["ok"]
    n0 = len(scheduler.sessions(conn))
    r = client.post("/timetable/add", data={"subject_id": sub["id"], "teacher": fac["teacher"], "day": good // 8,
                                            "period": good % 8, "room": room, "sem": 3}, follow_redirects=True).get_data(as_text=True)
    assert "No clash" in r
    added = [se for se in scheduler.sessions(conn) if se["room"] == room]
    assert len(scheduler.sessions(conn)) == n0 + 1 and len(added) == 1 and not scheduler.clashes(conn).get(added[0]["id"])
    # room now taken at that time
    items = client.post("/timetable/add_check", data={"subject_id": sub["id"], "teacher": fac["teacher"],
                                                      "day": good // 8, "period": good % 8, "room": room}).get_json()["items"]
    assert any("is taken by" in i["text"] and not i["ok"] for i in items)
    # add anyway at a bad slot: red, and Submit for check fails
    r = client.post("/timetable/add", data={"subject_id": sub["id"], "teacher": fac["teacher"], "day": bad // 8,
                                            "period": bad % 8, "room": "R2", "sem": 3}, follow_redirects=True).get_data(as_text=True)
    assert "It shows red" in r
    red = [se for se in scheduler.sessions(conn) if se["room"] == "R2"][0]
    assert scheduler.clashes(conn).get(red["id"])
    ok, _ = scheduler.run_check(conn, [1, 3, 5])
    assert not ok
    # delete it again
    r = client.post("/timetable/delete", data={"session_id": red["id"], "sem": 3}, follow_redirects=True).get_data(as_text=True)
    assert "deleted" in r
    assert not [se for se in scheduler.sessions(conn) if se["room"] == "R2"]
    # another branch's subject can't be added from this branch
    client.post("/branch", data={"branch": "CSE (Cyber Security)"})
    r = client.post("/timetable/add", data={"subject_id": sub["id"], "teacher": fac["teacher"], "day": 0, "period": 0,
                                            "room": "X", "sem": 3}, follow_redirects=True).get_data(as_text=True)
    assert "Pick the subject" in r
    conn.close()


PDFS = os.path.join(ROOT, "sample_data", "college_pdf")


def upload_pdfs(c, names, test_max="50"):
    files = [(open(os.path.join(PDFS, n), "rb"), n) for n in names]
    r = c.post("/uploads/marks", data={"file": files, "test_max": test_max}, content_type="multipart/form-data")
    for fh, _ in files:
        fh.close()
    assert r.status_code == 302
    return c.get("/uploads").get_data(as_text=True)


def test_college_cie_pdf_upload(client):
    upload(client, "marks", "student_marks_cie1_cie2.xlsx")
    conn = db(client)
    ds = conn.execute("SELECT id FROM subjects WHERE sem=3 AND name='Data Structures'").fetchone()[0]
    n_students = conn.execute("SELECT COUNT(*) FROM students").fetchone()[0]
    other_before = conn.execute("SELECT SUM(cie1) FROM marks m JOIN subjects s ON s.id=m.subject_id "
                                "WHERE s.name<>'Data Structures'").fetchone()[0]
    page = upload_pdfs(client, ["CIE_Sem3_SecA_Data_Structures.pdf", "CIE_Sem3_SecB_Data_Structures.pdf"])
    assert "2 PDF files" in page and "Section A · Data Structures (25CI31) · 20 students" in page
    assert "T 3 → CIE 3" in page and "each test out of 50" in page
    client.post("/uploads/marks/confirm")
    # same students (USN without -T), CIE 3 filled for section A only, B keeps its CIE 3, other subjects untouched
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == n_students
    a = conn.execute("SELECT m.* FROM marks m JOIN students st ON st.id=m.student_id WHERE m.subject_id=? AND st.section='A'",
                     (ds,)).fetchall()
    b = conn.execute("SELECT m.* FROM marks m JOIN students st ON st.id=m.student_id WHERE m.subject_id=? AND st.section='B'",
                     (ds,)).fetchall()
    assert len(a) == 20 and sum(1 for r in a if r["cie3"] is not None) >= 15
    assert all(r["cie3"] is None for r in b) and all(r["cie1"] is not None for r in b)
    assert conn.execute("SELECT SUM(cie1) FROM marks m JOIN subjects s ON s.id=m.subject_id "
                        "WHERE s.name<>'Data Structures'").fetchone()[0] == other_before
    assert conn.execute("SELECT name FROM students WHERE usn='1MS25CI001'").fetchone()[0] == "Lakshmi Naik"
    # tests out of 30: marks above 30 are errors, the rest are kept
    page = upload_pdfs(client, ["CIE_Sem3_SecA_Data_Structures.pdf"], "30")
    assert "is more than the max of 30" in page
    client.post("/uploads/marks/cancel")
    # PDF in the wrong box, and a file that is not a CIE report
    with open(os.path.join(PDFS, "CIE_Sem3_SecA_Data_Structures.pdf"), "rb") as fh:
        r = client.post("/uploads/faculty", data={"file": (fh, "x.pdf")}, content_type="multipart/form-data",
                        follow_redirects=True).get_data(as_text=True)
    assert "Only student marks can be read from the college PDF" in r
    conn.close()


def test_college_pdf_into_empty_app(client):
    page = upload_pdfs(client, ["CIE_Sem3_SecB_Data_Structures.pdf"])
    assert "Sem 3: 20 students, 1 subject" in page
    client.post("/uploads/marks/confirm")
    conn = db(client)
    assert conn.execute("SELECT COUNT(*) FROM students WHERE sem=3 AND section='B'").fetchone()[0] == 20
    sub = conn.execute("SELECT * FROM subjects WHERE name='Data Structures'").fetchone()
    assert sub["max1"] == 50 and sub["max2"] == 50
    assert "Data Structures" in client.get("/students?sem=3").get_data(as_text=True)
    conn.close()


def test_pdf_subject_matched_by_name_and_rooms_by_hand(client):
    from rise import scheduler
    setup_full(client)
    conn = db(client)
    conn.execute("UPDATE subjects SET name='DATA  structures' WHERE name='Data Structures' AND sem=3")
    conn.commit()
    n_sub = conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
    upload_pdfs(client, ["CIE_Sem3_SecA_Data_Structures.pdf"])
    client.post("/uploads/marks/confirm")
    assert conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0] == n_sub  # same subject, not a new one
    client.post("/timetable/make")
    se = scheduler.sessions(conn)
    a, b = se[0], next(x for x in se if x["slot"] != se[0]["slot"])
    # a class with no classroom is red and fails the room check
    conn.execute("UPDATE sessions SET room=? WHERE id=?", (scheduler.NO_ROOM, a["id"]))
    conn.commit()
    assert any("No classroom yet" in p for p in scheduler.clashes(conn)[a["id"]])
    ok, checks = scheduler.run_check(conn, [1, 3, 5])
    assert not checks[3]["ok"]
    # live check in the Move dialog: the other class's room at the other class's time is taken
    items = client.post("/timetable/move_check", data={"session_id": a["id"], "day": b["day"], "period": b["period"],
                                                       "room": b["room"]}).get_json()["items"]
    assert any("is taken by" in i["text"] and not i["ok"] for i in items)
    items = client.post("/timetable/move_check", data={"session_id": a["id"], "day": a["day"], "period": a["period"],
                                                       "room": ""}).get_json()["items"]
    assert any(i["text"].startswith("No classroom yet") for i in items)
    client.post("/timetable/move", data={"session_id": a["id"], "day": a["day"], "period": a["period"],
                                         "room": "LAB-9", "sem": a["sem"]})
    assert conn.execute("SELECT room FROM sessions WHERE id=?", (a["id"],)).fetchone()[0] == "LAB-9"
    assert not any("No classroom" in p for p in scheduler.clashes(conn).get(a["id"], []))
    conn.close()
