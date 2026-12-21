"""Demo mode (RISE_DEMO=1, off by default): fills an empty database with the FAKE sample files and walks
the whole flow once (lists confirmed, timetable saved, two weeks of attendance). The online test copy does
NOT use it: it starts empty, like the real app."""
import datetime as dt
import os
import random

from . import attendance, config, db, excel_import, scheduler, selection

SAMPLE = os.path.join(os.path.dirname(config.bundle_dir()), "sample_data")
FOLDERS = {"CSE (AI & ML)": "aiml", "CSE (Cyber Security)": "cyber"}


def _load(conn, branch, folder, marks_file):
    sems = config.term_sems("odd")
    path = lambda name: os.path.join(SAMPLE, folder, name)  # noqa: E731
    res = excel_import.read_student_marks(path(marks_file), sems, "Odd term")
    excel_import.save_marks(conn, branch, res["data"])
    res = excel_import.read_faculty(path("faculty.xlsx"), sems, "Odd term")
    excel_import.save_faculty(conn, branch, res["data"])
    res = excel_import.read_class_timetable(path("class_timetable.xlsx"), sems, "Odd term")
    excel_import.save_classes(conn, branch, res["data"])


def seed(conn):
    today = dt.date.today()
    start = today - dt.timedelta(days=14)
    db.set_setting("start_date", start.isoformat(), conn)
    settings = db.get_settings(conn)
    rng = random.Random(5)
    branches = [b for b, f in FOLDERS.items() if os.path.isdir(os.path.join(SAMPLE, f))]
    # 1) marks after CIE 1 and 2, confirm the lists (snapshot)
    for branch in branches:
        _load(conn, branch, FOLDERS[branch], "student_marks_cie1_cie2.xlsx")
        for sem in sorted({r[0] for r in conn.execute("SELECT DISTINCT sem FROM students WHERE branch=?", (branch,))}):
            for sub in selection.subjects(conn, branch, sem):
                rows, _ = selection.pick_list(conn, sub, settings)
                selection.confirm(conn, sub, settings, [r["student"]["id"] for r in rows if r["picked"]])
    # 2) one timetable for every branch: build, fix what could not be placed, check, save
    sems = sorted({r[0] for r in conn.execute("SELECT DISTINCT sem FROM students")})
    scheduler.build(conn, branches, sems, settings, {}, seed=1)
    st = scheduler.state(conn)
    if st["unplaced"]:
        ov = {str(i): 1 for u in st["unplaced"] for i in u["subject_ids"]}
        scheduler.build(conn, branches, sems, settings, ov, seed=1)
        while scheduler.state(conn)["unplaced"]:
            scheduler.move_to_direct(conn, 0)
    scheduler.run_check(conn, sems)
    scheduler.save(conn)
    # 3) two weeks of attendance
    for branch in branches:
        day = start
        while day < today:
            for c in attendance.classes_on(conn, branch, day):
                present = {s for s in c["all_students"] if rng.random() < 0.82}
                attendance.save_class(conn, c["id"], day, present)
            day += dt.timedelta(days=1)
    # 4) CIE 3 marks arrive: upload the full marks file (the snapshot stays)
    for branch in branches:
        _load(conn, branch, FOLDERS[branch], "student_marks_all_cies.xlsx")


def seed_if_empty():
    conn = db.connect()
    try:
        if conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 0:
            seed(conn)
    finally:
        conn.close()


def empty_all(conn):
    """Delete every upload, list, timetable, attendance and setting."""
    for t in ("attendance", "class_days", "sessions", "timetable_state", "remedial", "remedial_draft",
              "marks", "subjects", "students", "faculty", "sections", "settings"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()


def reset():
    conn = db.get_db()
    empty_all(conn)
    seed(conn)
