"""Online demo: fills an empty database with the FAKE sample files and walks the whole flow once,
so visitors see a finished example (lists confirmed, timetable saved, two weeks of attendance)."""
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
    settings = db.get_settings(conn)
    today = dt.date.today()
    start = today - dt.timedelta(days=14)
    db.set_setting("start_date", start.isoformat(), conn)
    settings = db.get_settings(conn)
    rng = random.Random(5)
    for branch, folder in FOLDERS.items():
        if not os.path.isdir(os.path.join(SAMPLE, folder)):
            continue
        # 1) marks after CIE 1 and 2, confirm the lists (snapshot)
        _load(conn, branch, folder, "student_marks_cie1_cie2.xlsx")
        sems = sorted({r[0] for r in conn.execute("SELECT DISTINCT sem FROM students WHERE branch=?", (branch,))})
        for sem in sems:
            for sub in selection.subjects(conn, branch, sem):
                rows, _ = selection.pick_list(conn, sub, settings)
                selection.confirm(conn, sub, settings, [r["student"]["id"] for r in rows if r["picked"]])
        # 2) timetable: build, fix what could not be placed, check, save
        scheduler.build(conn, branch, sems, settings, {}, seed=1)
        st = scheduler.state(conn, branch)
        if st["unplaced"]:
            ov = {str(u["subject_id"]): 1 for u in st["unplaced"]}
            scheduler.build(conn, branch, sems, settings, ov, seed=1)
            while scheduler.state(conn, branch)["unplaced"]:
                scheduler.move_to_direct(conn, branch, 0)
        scheduler.run_check(conn, branch, sems)
        scheduler.save(conn, branch)
        # 3) two weeks of attendance
        day = start
        while day < today:
            for c in attendance.classes_on(conn, branch, day):
                present = {s for s in c["students"] if rng.random() < 0.82}
                attendance.save(conn, c["id"], day, present, c["students"])
            day += dt.timedelta(days=1)
        # 4) CIE 3 marks arrive: upload the full marks file (the snapshot stays)
        _load(conn, branch, folder, "student_marks_all_cies.xlsx")


def seed_if_empty():
    conn = db.connect()
    try:
        if conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 0:
            seed(conn)
    finally:
        conn.close()


def reset():
    conn = db.get_db()
    for t in ("attendance", "class_days", "sessions", "timetable_state", "remedial", "remedial_draft",
              "marks", "subjects", "students", "faculty", "sections", "settings"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
    seed(conn)
