"""Every page and button of RISE."""
import datetime as dt
import hashlib
import json
import os
import sqlite3
import tempfile

from flask import (Blueprint, abort, flash, redirect, render_template, request, send_file, session,
                   url_for)

from . import attendance, config, db, excel_export, excel_import, faculty_site, reports, scheduler, selection

bp = Blueprint("rise", __name__)

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
KINDS = {
    "marks": {"title": "Student marks", "file": "student_marks_template.xlsx",
              "hint": "USN, name, section and CIE 1 to 3 marks for every subject. Or the college CIE report PDFs (one per subject and section)."},
    "faculty": {"title": "Faculty", "file": "faculty_template.xlsx",
                "hint": "Each teacher, their subject and their week: E engaged, F free, R free for remedial."},
    "classes": {"title": "Class timetable", "file": "class_timetable_template.xlsx",
                "hint": "Each section's classroom and week: E has a class, F free."},
}


# ------------------------------------------------------------------ helpers

def S():
    return db.get_settings()


def branch():
    branches = S()["branches"]
    if request.args.get("branch") in branches:  # links from notifications open the right branch
        session["branch"] = request.args["branch"]
    b = session.get("branch")
    if b not in branches:
        b = branches[0]
        session["branch"] = b
    return b


def term_sems():
    return config.term_sems(S()["term"])


def term_label():
    t = S()["term"]
    sems = ", ".join(str(s) for s in config.term_sems(t))
    return f"{'Odd' if t == 'odd' else 'Even'} term · Sem {sems}"


def sems_present(conn, b):
    rows = conn.execute("SELECT DISTINCT sem FROM students WHERE branch=? UNION "
                        "SELECT DISTINCT sem FROM subjects WHERE branch=? ORDER BY 1", (b, b)).fetchall()
    have = {r[0] for r in rows}
    return [s for s in term_sems() if s in have]


def build_sems(conn):
    """Semesters of this term that have data in any branch: one timetable covers them all."""
    have = set(db.sems_with_data(conn))
    return [x for x in term_sems() if x in have]


def int_arg(name, default=None):
    try:
        return int(request.values.get(name))
    except (TypeError, ValueError):
        return default


def back(default="rise.home"):
    return redirect(request.referrer or url_for(default))


@bp.app_context_processor
def page_globals():
    try:
        b = branch()
        s = S()
    except sqlite3.Error:
        return {}
    return {"branch": b, "branches": s["branches"], "term_label": term_label(), "settings": s,
            "endpoint": request.endpoint or ""}


@bp.app_template_filter("nice_time")
def nice_time(iso):
    if not iso:
        return ""
    try:
        t = dt.datetime.fromisoformat(iso)
    except ValueError:
        return iso
    return t.strftime("%d %b, %I:%M %p").replace(" 0", " ")


@bp.app_template_filter("num")
def num(v):
    if v is None:
        return "—"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return f"{v:g}" if isinstance(v, float) else str(v)


@bp.route("/branch", methods=["POST"])
def set_branch():
    b = request.form.get("branch")
    if b in S()["branches"]:
        session["branch"] = b
    # On the Combine page (which covers every branch) a branch button opens that branch's timetable.
    if "/combine" in (request.referrer or ""):
        return redirect(url_for("rise.timetable"))
    return back()


@bp.route("/static-check")
def static_check():
    return {"ok": True, "data_dir": config.data_dir() if not config.demo_mode() else "demo"}


# ------------------------------------------------------------------ home

def next_step(conn, b):
    sems = term_sems()
    q = ",".join("?" * len(sems))
    n_students = conn.execute(f"SELECT COUNT(*) FROM students WHERE branch=? AND sem IN ({q})", (b, *sems)).fetchone()[0]
    n_fac = conn.execute(f"SELECT COUNT(*) FROM faculty WHERE branch=? AND sem IN ({q})", (b, *sems)).fetchone()[0]
    n_sec = conn.execute(f"SELECT COUNT(*) FROM sections WHERE branch=? AND sem IN ({q})", (b, *sems)).fetchone()[0]
    if not (n_students and n_fac and n_sec):
        missing = [n for n, v in (("student marks", n_students), ("faculty", n_fac), ("class timetable", n_sec)) if not v]
        return {"title": "Upload the Excel files", "text": f"Still needed: {', '.join(missing)}.",
                "button": "Go to Uploads", "url": url_for("rise.uploads")}
    n_conf = conn.execute(f"SELECT COUNT(*) FROM remedial r JOIN subjects s ON s.id=r.subject_id "
                          f"WHERE s.branch=? AND s.sem IN ({q})", (b, *sems)).fetchone()[0]
    if not n_conf:
        return {"title": "Confirm the remedial list", "text": "Check who the rule picked, add or remove students, then confirm.",
                "button": "Go to Students", "url": url_for("rise.students")}
    st = scheduler.state(conn, b)
    if st["status"] != "saved":
        text = {"none": "Make the remedial timetable for all semesters of this term.",
                "built": "Check the timetable, then press Submit for check.",
                "checked": "All checks passed. Save the timetable."}[st["status"]]
        return {"title": "Make the timetable" if st["status"] == "none" else "Finish the timetable",
                "text": text, "button": "Go to Timetable", "url": url_for("rise.timetable")}
    return {"title": "Mark today's attendance", "text": "Tick who came to each remedial class today.",
            "button": "Go to Attendance", "url": url_for("rise.attendance_page")}


@bp.route("/")
def home():
    conn = db.get_db()
    b = branch()
    s = S()
    today = dt.date.today()
    classes = attendance.classes_on(conn, b, today)
    sems = sems_present(conn, b)
    sem = int_arg("sem")
    sem = sem if sem in sems else None
    section = request.args.get("section") or None
    subject = request.args.get("subject") or None
    pick = [sem] if sem else sems
    sections, subjects = set(), set()
    for x in pick:
        sections |= {r[0] for r in conn.execute("SELECT DISTINCT section FROM students WHERE branch=? AND sem=?", (b, x))}
        subjects |= {r["name"] for r in selection.subjects(conn, b, x)}
    if section not in sections:
        section = None
    if subject not in subjects:
        subject = None
    rows = reports.gather(conn, b, pick, s, section, subject)
    imp = reports.improvement(rows, s["good_attendance"])
    stats = reports.stats(rows, imp)
    charts = reports.charts(rows) if sem else None
    weakest = reports.weakest_subjects(rows) if sem else None
    return render_template("home.html", title="Home", step=next_step(conn, b), classes=classes, today=today,
                           sems=sems, sem=sem, section=section, subject=subject, sections=sorted(sections),
                           subjects=sorted(subjects), stats=stats, imp=imp, charts=charts, weakest=weakest)


@bp.route("/report.xlsx")
def report_download():
    conn = db.get_db()
    b = branch()
    sems = sems_present(conn, b)
    sem = int_arg("sem")
    pick = [sem] if sem in sems else sems
    buf = excel_export.report_workbook(conn, b, pick, S(), request.args.get("section") or None,
                                       request.args.get("subject") or None)
    name = f"RISE report {b} {'Sem ' + str(sem) if sem in sems else 'all sems'}.xlsx"
    return send_file(buf, mimetype=XLSX, as_attachment=True, download_name=name)


# ------------------------------------------------------------------ uploads

def pending_path(b, kind):
    key = hashlib.sha1(f"{b}|{kind}".encode()).hexdigest()[:16]
    folder = os.path.join(config.data_dir(), "pending")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, f"{key}.json")


def load_pending(b, kind):
    p = pending_path(b, kind)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    return None


def upload_status(conn, b, kind):
    sems = term_sems()
    q = ",".join("?" * len(sems))
    if kind == "marks":
        rows = conn.execute(f"SELECT sem, COUNT(*) n FROM students WHERE branch=? AND sem IN ({q}) GROUP BY sem",
                            (b, *sems)).fetchall()
        return ", ".join(f"Sem {r['sem']}: {r['n']} students" for r in rows)
    if kind == "faculty":
        rows = conn.execute(f"SELECT sem, COUNT(DISTINCT teacher) n FROM faculty WHERE branch=? AND sem IN ({q}) "
                            f"GROUP BY sem", (b, *sems)).fetchall()
        return ", ".join(f"Sem {r['sem']}: {r['n']} teachers" for r in rows)
    rows = conn.execute(f"SELECT sem, COUNT(*) n FROM sections WHERE branch=? AND sem IN ({q}) GROUP BY sem",
                        (b, *sems)).fetchall()
    return ", ".join(f"Sem {r['sem']}: {r['n']} sections" for r in rows)


@bp.route("/uploads")
def uploads():
    conn = db.get_db()
    b = branch()
    cards = []
    for kind, info in KINDS.items():
        cards.append({"kind": kind, **info, "status": upload_status(conn, b, kind), "pending": load_pending(b, kind)})
    return render_template("uploads.html", title="Uploads", cards=cards)


@bp.route("/uploads/<kind>", methods=["POST"])
def upload(kind):
    if kind not in KINDS:
        abort(404)
    files = [x for x in request.files.getlist("file") if x and x.filename]
    if not files:
        flash("Choose an Excel file first.", "warn")
        return redirect(url_for("rise.uploads"))
    pdfs = [x for x in files if x.filename.lower().endswith(".pdf")]
    if pdfs and kind == "marks":
        return _upload_pdfs(pdfs, [x for x in files if x not in pdfs])
    f = files[0]
    if pdfs:
        flash("Only student marks can be read from the college PDF. Use the Excel template here.", "error")
        return redirect(url_for("rise.uploads") + f"#card-{kind}")
    if not f.filename.lower().endswith((".xlsx", ".xlsm")):
        flash("RISE reads .xlsx files. Save the file as Excel Workbook (.xlsx) and try again.", "error")
        return redirect(url_for("rise.uploads"))
    conn = db.get_db()
    b = branch()
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        f.save(tmp.name)
        path = tmp.name
    try:
        sems = term_sems()
        if kind == "marks":
            known = {s: {r[0] for r in conn.execute("SELECT usn FROM students WHERE branch=? AND sem=?", (b, s))}
                     for s in sems}
            res = excel_import.read_student_marks(path, sems, term_label(), known)
        elif kind == "faculty":
            known = {s: {r["name"] for r in selection.subjects(conn, b, s)} for s in sems}
            res = excel_import.read_faculty(path, sems, term_label(), known)
        else:
            res = excel_import.read_class_timetable(path, sems, term_label())
    finally:
        os.unlink(path)
    res["filename"] = f.filename
    res["branch"] = b
    with open(pending_path(b, kind), "w", encoding="utf-8") as fh:
        json.dump(res, fh)
    return redirect(url_for("rise.uploads") + f"#card-{kind}")


def _upload_pdfs(pdfs, others):
    """Student marks from the college CIE PDFs (one subject and section each; many at once)."""
    b = branch()
    try:
        test_max = float(request.form.get("test_max") or 30)
    except ValueError:
        test_max = 30.0
    if test_max <= 0:
        test_max = 30.0
    tmpdir = tempfile.mkdtemp()
    try:
        files = []
        for i, x in enumerate(pdfs):
            path = os.path.join(tmpdir, f"{i}.pdf")
            x.save(path)
            files.append((path, x.filename))
        res = excel_import.read_cie_pdfs(files, term_sems(), term_label(), test_max)
    finally:
        for name in os.listdir(tmpdir):
            os.unlink(os.path.join(tmpdir, name))
        os.rmdir(tmpdir)
    if others:
        res["notes"].insert(0, f"{len(others)} non-PDF file(s) left out: upload Excel and PDFs separately.")
    res["filename"] = pdfs[0].filename if len(pdfs) == 1 else f"{len(pdfs)} PDF files"
    res["branch"] = b
    with open(pending_path(b, "marks"), "w", encoding="utf-8") as fh:
        json.dump(res, fh)
    return redirect(url_for("rise.uploads") + "#card-marks")


@bp.route("/uploads/<kind>/confirm", methods=["POST"])
def upload_confirm(kind):
    b = branch()
    res = load_pending(b, kind)
    if not res:
        return redirect(url_for("rise.uploads"))
    conn = db.get_db()
    if res["data"].get("sems"):
        {"marks": excel_import.save_marks, "faculty": excel_import.save_faculty,
         "classes": excel_import.save_classes}[kind](conn, b, res["data"])
        skipped = len(res["errors"])
        flash(f"{KINDS[kind]['title']} saved." + (f" {skipped} row(s) with errors were left out." if skipped else ""), "ok")
        if kind == "marks":
            n_sub, n_st = selection.confirm_new_lists(conn, b, [int(x) for x in res["data"]["sems"]], S())
            if n_sub:
                flash(f"Remedial lists confirmed for {n_sub} subject{'s' if n_sub != 1 else ''} "
                      f"({n_st} student places) using each semester's rule. Change any of them on the Students "
                      f"page and press Save changes.", "ok")
                if scheduler.state(conn)["status"] != "none":
                    scheduler.mark_edited(conn)
                    flash("New remedial lists: press Make timetable again so the timetable includes them.", "warn")
        if kind != "marks" and scheduler.state(conn, b)["status"] in ("checked", "saved"):
            scheduler.mark_edited(conn)
            flash("The timetable needs a new check because the teachers' or classes' weeks changed.", "warn")
    os.unlink(pending_path(b, kind))
    return redirect(url_for("rise.uploads") + f"#card-{kind}")


@bp.route("/uploads/<kind>/cancel", methods=["POST"])
def upload_cancel(kind):
    p = pending_path(branch(), kind)
    if os.path.exists(p):
        os.unlink(p)
    return redirect(url_for("rise.uploads") + f"#card-{kind}")


@bp.route("/template/<kind>")
def template_download(kind):
    if kind not in KINDS:
        abort(404)
    path = os.path.join(config.bundle_dir(), "xlsx_templates", KINDS[kind]["file"])
    return send_file(path, mimetype=XLSX, as_attachment=True, download_name=KINDS[kind]["file"])


# ------------------------------------------------------------------ students

@bp.route("/students")
def students():
    conn = db.get_db()
    b = branch()
    s = S()
    tab = request.args.get("tab", "remedial")
    # faculty and class weeks can be typed in for any semester of the term, even before a file is uploaded
    sems = list(term_sems()) if tab in ("faculty", "classes") else sems_present(conn, b)
    sem = int_arg("sem")
    if sem not in sems:
        sem = sems[0] if sems else None
    ctx = {"title": "Students", "sems": sems, "sem": sem, "tab": tab}
    if sem is None:
        return render_template("students.html", **ctx, subjects=[], subject=None)
    subs = selection.subjects(conn, b, sem)
    counts = selection.confirmed_counts(conn, b, [sem])
    if tab == "faculty":
        fac = conn.execute("SELECT * FROM faculty WHERE branch=? AND sem=? ORDER BY teacher, subject",
                           (b, sem)).fetchall()
        tq = ",".join("?" * len(term_sems()))
        others = {}
        for f in fac:
            others[f["id"]] = [f"{r['branch']} Sem {r['sem']} {r['subject']}" for r in conn.execute(
                f"SELECT * FROM faculty WHERE lower(trim(teacher))=lower(trim(?)) AND id<>? AND sem IN ({tq}) "
                f"ORDER BY branch, sem", (f["teacher"], f["id"], *term_sems()))]
        # for + Add teacher: names and E periods already known from any faculty file of the term
        known = {}
        for r in conn.execute(f"SELECT teacher, grid, branch, sem, subject FROM faculty WHERE sem IN ({tq}) "
                              f"ORDER BY teacher", term_sems()):
            k = r["teacher"].strip().lower()
            e = known.setdefault(k, {"name": r["teacher"].strip(), "e": set(), "where": []})
            e["e"].update(i for i, v in enumerate(r["grid"]) if v == "E")
            e["where"].append(f"{r['branch']} Sem {r['sem']} ({r['subject']})")
        known = {k: {"name": v["name"], "e": sorted(v["e"]), "where": "; ".join(v["where"])} for k, v in known.items()}
        return render_template("students.html", **ctx, subjects=subs, subject=None, faculty=fac, counts=counts,
                               fac_others=others, known_teachers=known)
    if tab == "classes":
        secs = conn.execute("SELECT * FROM sections WHERE branch=? AND sem=? ORDER BY section", (b, sem)).fetchall()
        n_st = {r[0]: r[1] for r in conn.execute(
            "SELECT section, COUNT(*) FROM students WHERE branch=? AND sem=? GROUP BY section", (b, sem))}
        return render_template("students.html", **ctx, subjects=subs, subject=None, sections=secs, n_st=n_st)
    sid = int_arg("subject")
    subject = next((x for x in subs if x["id"] == sid), subs[0] if subs else None)
    rule = s["rules"][str(sem)]
    done = selection.cies_done(conn, b, sem)
    ctx.update(subjects=subs, subject=subject, counts=counts, rule=rule,
               rule_text=selection.rule_text(rule["rule"], rule["cutoff"], selection.out_of(conn, sem, rule)),
               warning=selection.rule_warning(rule["rule"], done))
    if subject is None:
        return render_template("students.html", **ctx)
    rows, is_confirmed = selection.pick_list(conn, subject, s)
    shown = {r["student"]["id"] for r in rows}
    # everyone not on the list yet, for + Add student (grouped by section, with their score)
    others = sorted((r for r in selection.subject_table(conn, subject, s) if r["student"]["id"] not in shown),
                    key=lambda r: (r["student"]["section"], r["student"]["roll"] or 0))
    other_sections = sorted({r["student"]["section"] for r in others})
    conf = selection.confirmed(conn, subject["id"])
    confirmed_at = max((c["confirmed_at"] for c in conf.values()), default=None)
    all_sections = sorted({r[0] for r in conn.execute(
        "SELECT section FROM sections WHERE branch=? AND sem=? UNION SELECT section FROM students "
        "WHERE branch=? AND sem=?", (b, sem, b, sem))})
    return render_template("students.html", **ctx, rows=rows, is_confirmed=is_confirmed, others=others,
                           other_sections=other_sections, confirmed_at=confirmed_at, all_sections=all_sections)


def _subject_or_404(conn, subject_id):
    sub = conn.execute("SELECT * FROM subjects WHERE id=? AND branch=?", (subject_id, branch())).fetchone()
    if sub is None:
        abort(404)
    return sub


@bp.route("/students/confirm", methods=["POST"])
def students_confirm():
    conn = db.get_db()
    sub = _subject_or_404(conn, int_arg("subject_id"))
    ids = [int(x) for x in request.form.getlist("pick")]
    selection.confirm(conn, sub, S(), ids)
    conn.execute("DELETE FROM remedial_draft WHERE subject_id=?", (sub["id"],))
    conn.commit()
    if scheduler.state(conn)["status"] != "none":
        scheduler.mark_edited(conn)
        flash("Remedial list changed: press Make timetable again so the timetable includes it.", "warn")
    flash(f"Remedial list for {sub['name']} saved: {len(ids)} student{'s' if len(ids) != 1 else ''}. "
          f"Newly added students' scores right now are saved as their previous % for the CIE 3 check.", "ok")
    return redirect(url_for("rise.students", sem=sub["sem"], subject=sub["id"]))


@bp.route("/students/add", methods=["POST"])
def students_add():
    """+ Add student: add every ticked student to this subject's list."""
    conn = db.get_db()
    sub = _subject_or_404(conn, int_arg("subject_id"))
    allowed = {st["id"] for st in selection.students_of_subject(conn, sub)}
    ids = [int(x) for x in request.form.getlist("student_id") if x.isdigit() and int(x) in allowed]
    if not ids:
        flash("Tick at least one student to add.", "warn")
        return redirect(url_for("rise.students", sem=sub["sem"], subject=sub["id"]))
    for sid in ids:
        conn.execute("INSERT OR IGNORE INTO remedial_draft(subject_id, student_id) VALUES (?,?)", (sub["id"], sid))
    conf = selection.confirmed(conn, sub["id"])
    if conf:  # list already confirmed: add straight to it, with a snapshot
        selection.confirm(conn, sub, S(), list(conf) + ids)
    conn.commit()
    flash(f"{len(ids)} student{'s' if len(ids) != 1 else ''} added to {sub['name']}."
          + ("" if conf else " Press Confirm remedial list to save the list."), "ok")
    return redirect(url_for("rise.students", sem=sub["sem"], subject=sub["id"]))


@bp.route("/students/new", methods=["POST"])
def students_new():
    """+ Add student → Type a new student: someone who is not in the marks file."""
    conn = db.get_db()
    sub = _subject_or_404(conn, int_arg("subject_id"))
    b, sem = sub["branch"], sub["sem"]
    go = redirect(url_for("rise.students", sem=sem, subject=sub["id"]))
    name = " ".join((request.form.get("name") or "").split())
    usn = (request.form.get("usn") or "").strip().upper().replace(" ", "")
    section = (request.form.get("section") or "").strip().upper()
    if not name or not usn or not section:
        flash("Type the student's name, USN and section.", "warn")
        return go
    if not excel_import.USN_RE.match(usn):
        hint = " (the letter O is used instead of zero?)" if "O" in usn[5:] or "O" in usn[-3:] else ""
        flash(f"{usn} is not a valid USN{hint}. Example: 1MS25CI001.", "error")
        return go
    marks = []
    for i in (1, 2, 3):
        v = (request.form.get(f"cie{i}") or "").strip()
        if not v:
            marks.append(None)
            continue
        try:
            x = float(v)
        except ValueError:
            flash(f"CIE {i} must be a number (or left blank).", "error")
            return go
        if x < 0 or x > (sub[f"max{i}"] or 50):
            flash(f"CIE {i}: {v} is more than the max of {sub[f'max{i}']:g}.", "error")
            return go
        marks.append(x)
    old = conn.execute("SELECT * FROM students WHERE branch=? AND sem=? AND usn=?", (b, sem, usn)).fetchone()
    if old is None:
        conn.execute("INSERT INTO students(branch, sem, usn, name, section) VALUES (?,?,?,?,?)",
                     (b, sem, usn, name, section))
        excel_import.renumber_rolls(conn, b, sem)
    sid = conn.execute("SELECT id FROM students WHERE branch=? AND sem=? AND usn=?", (b, sem, usn)).fetchone()[0]
    if any(m is not None for m in marks):
        conn.execute("INSERT INTO marks(student_id, subject_id, cie1, cie2, cie3) VALUES (?,?,?,?,?) "
                     "ON CONFLICT(student_id, subject_id) DO UPDATE SET cie1=excluded.cie1, cie2=excluded.cie2, "
                     "cie3=excluded.cie3", (sid, sub["id"], *marks))
    else:  # a row with no marks, so an elective also counts them as its student
        conn.execute("INSERT OR IGNORE INTO marks(student_id, subject_id) VALUES (?,?)", (sid, sub["id"]))
    conn.execute("INSERT OR IGNORE INTO remedial_draft(subject_id, student_id) VALUES (?,?)", (sub["id"], sid))
    conf = selection.confirmed(conn, sub["id"])
    if conf:
        selection.confirm(conn, sub, S(), list(conf) + [sid])
    conn.commit()
    sections = {r[0] for r in conn.execute("SELECT section FROM sections WHERE branch=? AND sem=?", (b, sem))}
    note = "" if section in sections or not sections else \
        f" Section {section} is not in the class timetable file, so the timetable can't place this student yet."
    flash(("Already in the marks file: " if old else "New student ") + f"{name} ({usn}, Sec {section}) added to "
          f"{sub['name']}." + ("" if conf else " Press Confirm remedial list to save the list.") + note,
          "warn" if note else "ok")
    return go


@bp.route("/students/faculty/save", methods=["POST"])
def faculty_save():
    """Faculty preview: change a teacher's E / F / R cells by hand."""
    conn = db.get_db()
    row = conn.execute("SELECT * FROM faculty WHERE id=? AND branch=?", (int_arg("faculty_id"), branch())).fetchone()
    if row is None:
        abort(404)
    old, grid = row["grid"], (request.form.get("grid") or "").upper()
    if len(grid) != config.N_SLOTS or set(grid) - set("EFR"):
        abort(400)
    conn.execute("UPDATE faculty SET grid=? WHERE id=?", (grid, row["id"]))
    n = 1
    if request.form.get("all_rows"):
        # The same teacher is one person: E and F carry over to the teacher's other rows; R stays per subject
        # except where the teacher is now engaged.
        tq = ",".join("?" * len(term_sems()))
        for other in conn.execute(f"SELECT * FROM faculty WHERE lower(trim(teacher))=lower(trim(?)) AND id<>? "
                                  f"AND sem IN ({tq})", (row["teacher"], row["id"], *term_sems())).fetchall():
            g = list(other["grid"])
            for i, (was, now) in enumerate(zip(old, grid)):
                if was != now:
                    g[i] = "E" if now == "E" else ("F" if g[i] == "E" else g[i])
            conn.execute("UPDATE faculty SET grid=? WHERE id=?", ("".join(g), other["id"]))
            n += 1
    conn.commit()
    changed = sum(1 for a, c in zip(old, grid) if a != c)
    flash(f"{row['teacher']}'s week saved: {changed} period{'s' if changed != 1 else ''} changed"
          + (f", in {n} rows" if n > 1 else "") + ".", "ok")
    if changed and scheduler.state(conn)["status"] != "none":
        scheduler.mark_edited(conn)
        flash("Press Make timetable again so the timetable uses the new week.", "warn")
    return redirect(url_for("rise.students", sem=row["sem"], tab="faculty") + f"#fac-{row['id']}")


def _hand_edit_note(conn):
    """A change by hand in the faculty or class weeks: the timetable needs a new check."""
    if scheduler.state(conn)["status"] != "none":
        scheduler.mark_edited(conn)
        flash("The timetable now shows any clash this causes in red. Press Submit for check again.", "warn")


def _grid_or_400(allowed):
    grid = (request.form.get("grid") or "").upper()
    if len(grid) != config.N_SLOTS or set(grid) - set(allowed):
        abort(400)
    return grid


@bp.route("/students/faculty/add", methods=["POST"])
def faculty_add():
    """+ Add teacher: one row (teacher, subject, week) without uploading the faculty file again."""
    conn = db.get_db()
    sem = int_arg("sem")
    teacher = " ".join((request.form.get("teacher") or "").split())
    subject = " ".join((request.form.get("subject") or "").split())
    if sem not in term_sems() or not teacher or not subject:
        flash("Type the teacher's name and the subject.", "warn")
        return redirect(url_for("rise.students", sem=sem, tab="faculty"))
    grid = _grid_or_400("EFR")
    if conn.execute("SELECT 1 FROM faculty WHERE branch=? AND sem=? AND lower(teacher)=lower(?) AND lower(subject)=lower(?)",
                    (branch(), sem, teacher, subject)).fetchone():
        flash(f"{teacher} already teaches {subject} in Sem {sem}. Change their week in the list below.", "warn")
        return redirect(url_for("rise.students", sem=sem, tab="faculty"))
    cur = conn.execute("INSERT INTO faculty(branch, sem, teacher, subject, grid) VALUES (?,?,?,?,?)",
                       (branch(), sem, teacher, subject, grid))
    conn.commit()
    flash(f"{teacher} added for {subject} with {grid.count('R')} R periods.", "ok")
    _hand_edit_note(conn)
    return redirect(url_for("rise.students", sem=sem, tab="faculty") + f"#fac-{cur.lastrowid}")


@bp.route("/students/faculty/edit", methods=["POST"])
def faculty_edit():
    """Edit: change a teacher row's name or subject."""
    conn = db.get_db()
    row = conn.execute("SELECT * FROM faculty WHERE id=? AND branch=?", (int_arg("faculty_id"), branch())).fetchone()
    if row is None:
        abort(404)
    teacher = " ".join((request.form.get("teacher") or "").split())
    subject = " ".join((request.form.get("subject") or "").split())
    if not teacher or not subject:
        flash("Type the teacher's name and the subject.", "warn")
    else:
        conn.execute("UPDATE faculty SET teacher=?, subject=? WHERE id=?", (teacher, subject, row["id"]))
        conn.commit()
        flash(f"Saved: {teacher} · {subject}.", "ok")
        if (teacher, subject) != (row["teacher"], row["subject"]):
            _hand_edit_note(conn)
    return redirect(url_for("rise.students", sem=row["sem"], tab="faculty") + f"#fac-{row['id']}")


@bp.route("/students/faculty/remove", methods=["POST"])
def faculty_remove():
    conn = db.get_db()
    row = conn.execute("SELECT * FROM faculty WHERE id=? AND branch=?", (int_arg("faculty_id"), branch())).fetchone()
    if row is None:
        abort(404)
    conn.execute("DELETE FROM faculty WHERE id=?", (row["id"],))
    conn.commit()
    flash(f"{row['teacher']} ({row['subject']}) removed from Sem {row['sem']}.", "ok")
    if scheduler.state(conn)["status"] != "none":
        scheduler.mark_edited(conn)
        n = conn.execute("SELECT COUNT(*) FROM sessions WHERE lower(teacher)=lower(?) AND sem=?",
                         (row["teacher"], row["sem"])).fetchone()[0]
        flash((f"{row['teacher']} still has {n} remedial class(es) in the timetable: they show red now. Change "
               f"the teacher there or press Make timetable again." if n else
               "Press Submit for check again."), "warn")
    return redirect(url_for("rise.students", sem=row["sem"], tab="faculty"))


@bp.route("/students/classes/save", methods=["POST"])
def classes_save():
    """Class timetable tab: change a section's E / F week or its classroom by hand."""
    conn = db.get_db()
    row = conn.execute("SELECT * FROM sections WHERE id=? AND branch=?", (int_arg("section_id"), branch())).fetchone()
    if row is None:
        abort(404)
    grid = _grid_or_400("EF")
    room = " ".join((request.form.get("classroom") or "").split()) or row["classroom"]
    conn.execute("UPDATE sections SET grid=?, classroom=? WHERE id=?", (grid, room, row["id"]))
    conn.commit()
    changed = sum(1 for a, c in zip(row["grid"], grid) if a != c)
    flash(f"Section {row['section']} saved: {changed} period{'s' if changed != 1 else ''} changed"
          + (f", classroom {room}" if room != row["classroom"] else "") + ".", "ok")
    if changed:
        _hand_edit_note(conn)
    return redirect(url_for("rise.students", sem=row["sem"], tab="classes") + f"#sec-{row['id']}")


@bp.route("/students/classes/add", methods=["POST"])
def classes_add():
    conn = db.get_db()
    sem = int_arg("sem")
    sec = " ".join((request.form.get("section") or "").split()).upper()
    room = " ".join((request.form.get("classroom") or "").split())
    if sem not in term_sems() or not sec or not room:
        flash("Type the section and its classroom.", "warn")
        return redirect(url_for("rise.students", sem=sem, tab="classes"))
    grid = _grid_or_400("EF")
    try:
        cur = conn.execute("INSERT INTO sections(branch, sem, section, classroom, grid) VALUES (?,?,?,?,?)",
                           (branch(), sem, sec, room, grid))
    except sqlite3.IntegrityError:
        flash(f"Section {sec} is already in Sem {sem}.", "warn")
        return redirect(url_for("rise.students", sem=sem, tab="classes"))
    conn.commit()
    flash(f"Section {sec} added (classroom {room}).", "ok")
    _hand_edit_note(conn)
    return redirect(url_for("rise.students", sem=sem, tab="classes") + f"#sec-{cur.lastrowid}")


@bp.route("/students/classes/remove", methods=["POST"])
def classes_remove():
    conn = db.get_db()
    row = conn.execute("SELECT * FROM sections WHERE id=? AND branch=?", (int_arg("section_id"), branch())).fetchone()
    if row is None:
        abort(404)
    n = conn.execute("SELECT COUNT(*) FROM students WHERE branch=? AND sem=? AND section=?",
                     (row["branch"], row["sem"], row["section"])).fetchone()[0]
    if n and request.form.get("confirm", "").strip() != "DELETE":
        flash(f"Section {row['section']} has {n} students. Type DELETE to remove it.", "warn")
        return redirect(url_for("rise.students", sem=row["sem"], tab="classes") + f"#sec-{row['id']}")
    conn.execute("DELETE FROM sections WHERE id=?", (row["id"],))
    conn.commit()
    flash(f"Section {row['section']} removed from Sem {row['sem']}'s class timetable"
          + (f". Its {n} students stay in the student list." if n else "."), "ok")
    _hand_edit_note(conn)
    return redirect(url_for("rise.students", sem=row["sem"], tab="classes"))


@bp.route("/students/add_subject", methods=["POST"])
def students_add_subject():
    conn = db.get_db()
    sem = int_arg("sem")
    name = (request.form.get("name") or "").strip()
    if not name or sem not in term_sems():
        flash("Type the subject name.", "warn")
        return back("rise.students")
    maxes = []
    for i in (1, 2, 3):
        try:
            maxes.append(max(1.0, float(request.form.get(f"max{i}") or 50)))
        except ValueError:
            maxes.append(50.0)
    conn.execute("INSERT OR IGNORE INTO subjects(branch, sem, name, is_elective, max1, max2, max3) "
                 "VALUES (?,?,?,0,?,?,?)", (branch(), sem, name, *maxes))
    conn.commit()
    sid = conn.execute("SELECT id FROM subjects WHERE branch=? AND sem=? AND name=?", (branch(), sem, name)).fetchone()[0]
    flash(f"Subject {name} added to Sem {sem}. Use + Add student to pick students for it.", "ok")
    return redirect(url_for("rise.students", sem=sem, subject=sid))


# ------------------------------------------------------------------ timetable

def ask_teacher_text(conn, b, u):
    """A ready message asking the teacher for R periods when the sections are free."""
    keys = u.get("section_keys") or []
    if not keys:
        return ""
    grids = [r["grid"] for bk, sec in keys for r in conn.execute(
        "SELECT grid FROM sections WHERE branch=? AND sem=? AND section=?", (bk, u["sem"], sec))]
    free = [i for i in range(config.N_SLOTS) if all(g[i] == "F" for g in grids)]
    when = ", ".join(config.slot_label(i // config.N_PERIODS, i % config.N_PERIODS) for i in free[:8]) or "none"
    who = " / ".join(u["teachers"]) or "Teacher"
    kind = "combined " if u.get("combined") else ""
    return (f"Dear {who}, for the {u['label']} {kind}remedial class (Sem {u['sem']}, sections "
            f"{', '.join(u['sections'])}) I could not find a free period. The sections are free at: {when}. "
            f"Could you mark one of these as R (free for remedial) in your timetable?")


@bp.route("/timetable")
def timetable():
    conn = db.get_db()
    b = branch()
    s = S()
    sems = sems_present(conn, b)
    st = scheduler.state(conn, b)
    all_sessions = scheduler.sessions(conn, b)
    tab_sems = [x for x in sems if any(se["sem"] == x for se in all_sessions)
                or any(u["sem"] == x for u in st["unplaced"]) or any(d["sem"] == x for d in st["direct"])]
    sem = int_arg("sem")
    if sem not in tab_sems:
        sem = tab_sems[0] if tab_sems else None
    clash = scheduler.clashes(conn) if all_sessions else {}
    grid = {}
    for se in all_sessions:
        if se["sem"] == sem:
            grid.setdefault((se["day"], se["period"]), []).append(se)
    # sessions per week panel: one line per subject with a confirmed list
    q = ",".join("?" * len(sems)) or "NULL"
    panel = []
    for r in conn.execute(f"SELECT s.id, s.name, s.sem, COUNT(*) n FROM remedial r JOIN subjects s ON s.id=r.subject_id "
                          f"WHERE s.branch=? AND s.sem IN ({q}) GROUP BY s.id ORDER BY s.sem, s.name", (b, *sems)):
        auto = 2 if r["n"] >= s["two_sessions_from"] else 1
        cur = st["overrides"].get(str(r["id"]), auto)
        panel.append({"id": r["id"], "name": r["name"], "sem": r["sem"], "n": r["n"], "count": cur, "auto": auto})
    rooms = sorted({x["classroom"] for x in conn.execute("SELECT classroom FROM sections")})
    unplaced = [dict(u, ask=ask_teacher_text(conn, b, u)) for u in st["unplaced"]]
    has_attendance = conn.execute("SELECT 1 FROM attendance LIMIT 1").fetchone() is not None
    add_subjects, add_teachers = [], {}
    if sem is not None:
        for r in conn.execute("SELECT s.id, s.name, COUNT(*) n, GROUP_CONCAT(DISTINCT st.section) secs "
                              "FROM remedial r JOIN subjects s ON s.id=r.subject_id JOIN students st ON st.id=r.student_id "
                              "WHERE s.branch=? AND s.sem=? GROUP BY s.id ORDER BY s.name", (b, sem)):
            secs = ", ".join(sorted((r["secs"] or "").split(",")))
            add_subjects.append({"id": r["id"], "label": f"{r['name']} · {r['n']} students · Sec {secs}"})
            add_teachers[r["id"]] = [f["teacher"] for f in conn.execute(
                "SELECT DISTINCT teacher FROM faculty WHERE branch=? AND sem=? AND lower(subject)=lower(?) "
                "ORDER BY teacher", (b, sem, r["name"]))]
        all_teachers = [r[0] for r in conn.execute("SELECT DISTINCT teacher FROM faculty WHERE sem=? ORDER BY teacher",
                                                   (sem,))]
    else:
        all_teachers = []
    return render_template("timetable.html", title="Timetable", st=st, sems=sems, tab_sems=tab_sems, sem=sem,
                           grid=grid, clash=clash, panel=panel, rooms=rooms, unplaced=unplaced,
                           direct=st["direct"], n_sessions=len(all_sessions), has_attendance=has_attendance,
                           sem_sessions=[se for se in all_sessions if se["sem"] == sem],
                           n_combined=len({se["combo"] for se in all_sessions if se["combo"]}),
                           other_branches=[x for x in s["branches"] if x != b],
                           add_subjects=add_subjects, add_teachers=add_teachers, all_teachers=all_teachers,
                           no_room=scheduler.NO_ROOM)


def _rebuild(overrides=None):
    """Build the timetable of every branch and semester of the term together."""
    conn = db.get_db()
    sems = build_sems(conn)
    if overrides is None:
        overrides = scheduler.state(conn)["overrides"]
    if not sems:
        flash("Upload the student marks first.", "warn")
        return False
    res = scheduler.build(conn, S()["branches"], sems, S(), overrides)
    if res["groups"] == 0 and res["direct"] == 0 and res["unplaced"] == 0:
        flash("No confirmed remedial lists yet. Confirm them on the Students page first.", "warn")
        return False
    comb = f", {res['combined']} combined across branches" if res["combined"] else ""
    flash(f"Timetable made for every branch, Sem {', '.join(map(str, sems))}: {res['placed']} classes placed{comb}, "
          f"{res['unplaced']} couldn't be placed, {res['direct']} for the teacher to handle directly.",
          "ok" if not res["unplaced"] else "warn")
    return True


@bp.route("/timetable/make", methods=["POST"])
def timetable_make():
    _rebuild()
    return redirect(url_for("rise.timetable"))


@bp.route("/timetable/reschedule", methods=["POST"])
def timetable_reschedule():
    overrides = dict(scheduler.state(db.get_db())["overrides"])
    for k, v in request.form.items():
        if k.startswith("n_"):
            try:
                overrides[k[2:]] = min(2, max(1, int(v)))
            except ValueError:
                pass
    _rebuild(overrides)
    return redirect(url_for("rise.timetable", sem=int_arg("sem")))


@bp.route("/timetable/move", methods=["POST"])
def timetable_move():
    conn = db.get_db()
    day, period = int_arg("day", 0), int_arg("period", 0)
    if not (0 <= day < config.N_DAYS and 0 <= period < config.N_PERIODS):
        abort(400)
    room = " ".join((request.form.get("room") or "").split()) or scheduler.NO_ROOM
    scheduler.move_session(conn, int_arg("session_id"), day, period, room)
    flash("Class moved (a combined class moves in both branches). Press Submit for check again.", "ok")
    return redirect(url_for("rise.timetable", sem=int_arg("sem")))


@bp.route("/timetable/place", methods=["POST"])
def timetable_place():
    conn = db.get_db()
    day, period = int_arg("day", 0), int_arg("period", 0)
    room = " ".join((request.form.get("room") or "").split()) or scheduler.NO_ROOM
    if scheduler.place_unplaced(conn, int_arg("index", -1), day, period, room):
        flash("Class placed by hand. Red means it clashes; Submit for check shows what is wrong.", "ok")
    return redirect(url_for("rise.timetable", sem=int_arg("sem")))


def _add_form():
    day, period = int_arg("day", -1), int_arg("period", -1)
    if not (0 <= day < config.N_DAYS and 0 <= period < config.N_PERIODS):
        abort(400)
    return (int_arg("subject_id"), (request.form.get("teacher") or "").strip(), day, period,
            " ".join((request.form.get("room") or "").split()))


@bp.route("/timetable/add_check", methods=["POST"])
def timetable_add_check():
    """Live warnings for Add class (the dialog asks while she picks)."""
    conn = db.get_db()
    sid, teacher, day, period, room = _add_form()
    sub = conn.execute("SELECT * FROM subjects WHERE id=? AND branch=?", (sid, branch())).fetchone()
    if sub is None or not teacher:
        return {"items": []}
    return {"items": [{"ok": ok, "text": t} for ok, t in
                      scheduler.slot_problems(conn, branch(), sub["sem"], sid, teacher, day, period, room)]}


@bp.route("/timetable/move_check", methods=["POST"])
def timetable_move_check():
    """Live warnings in the Move class dialog (room, teacher, sections, students) before saving."""
    conn = db.get_db()
    day, period = int_arg("day", -1), int_arg("period", -1)
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (int_arg("session_id"),)).fetchone()
    if row is None or not (0 <= day < config.N_DAYS and 0 <= period < config.N_PERIODS):
        return {"items": []}
    room = " ".join((request.form.get("room") or "").split()) or scheduler.NO_ROOM
    items = scheduler.slot_problems(conn, row["branch"], row["sem"], row["subject_id"], row["teacher"], day, period,
                                    room, ignore={row["id"], row["combo"]} - {None},
                                    group=(json.loads(row["students"]), json.loads(row["sections"])))
    return {"items": [{"ok": ok, "text": t} for ok, t in items]}


@bp.route("/timetable/add", methods=["POST"])
def timetable_add():
    conn = db.get_db()
    sid, teacher, day, period, room = _add_form()
    sub = conn.execute("SELECT * FROM subjects WHERE id=? AND branch=?", (sid, branch())).fetchone()
    if sub is None or not teacher:
        flash("Pick the subject and the teacher.", "warn")
        return redirect(url_for("rise.timetable", sem=int_arg("sem")))
    bad = [t for ok, t in scheduler.slot_problems(conn, branch(), sub["sem"], sid, teacher, day, period, room) if not ok]
    scheduler.add_class(conn, branch(), sub["sem"], sid, teacher, day, period, room)
    if bad:
        flash(f"{sub['name']} added at {config.slot_label(day, period)}. It shows red: {'; '.join(bad)}. "
              f"Submit for check won't pass until it is fixed.", "warn")
    else:
        flash(f"{sub['name']} added at {config.slot_label(day, period)}. No clash. Press Submit for check again.", "ok")
    return redirect(url_for("rise.timetable", sem=sub["sem"]))


@bp.route("/timetable/delete", methods=["POST"])
def timetable_delete():
    conn = db.get_db()
    row = scheduler.delete_class(conn, int_arg("session_id"))
    if row is not None:
        flash(f"{row['group_label']} on {config.slot_label(row['day'], row['period'])} deleted"
              + (" (in both branches)" if row["combo"] else "") + ". Press Submit for check again.", "ok")
    return redirect(url_for("rise.timetable", sem=int_arg("sem")))


@bp.route("/timetable/reduce", methods=["POST"])
def timetable_reduce():
    conn = db.get_db()
    st = scheduler.state(conn)
    i = int_arg("index", -1)
    if 0 <= i < len(st["unplaced"]):
        ov = dict(st["overrides"])
        for sid in st["unplaced"][i]["subject_ids"]:
            ov[str(sid)] = 1
        _rebuild(ov)
    return redirect(url_for("rise.timetable", sem=int_arg("sem")))


@bp.route("/timetable/direct", methods=["POST"])
def timetable_direct():
    scheduler.move_to_direct(db.get_db(), int_arg("index", -1))
    flash("Moved to Teacher to handle directly.", "ok")
    return redirect(url_for("rise.timetable", sem=int_arg("sem")))


@bp.route("/timetable/check", methods=["POST"])
def timetable_check():
    conn = db.get_db()
    ok, checks = scheduler.run_check(conn, build_sems(conn))
    optional = [c for c in checks if not c["ok"]] if ok else []
    if ok and optional:
        flash("No clashes in any branch. You can save the timetable now; the yellow items are optional "
              "(those classes are for the teacher to handle directly).", "warn")
    else:
        flash("All checks passed for every branch. You can save the timetable now." if ok else
              "Some checks failed. Fix the red items, then Submit for check again.", "ok" if ok else "error")
    return redirect(url_for("rise.timetable", sem=int_arg("sem")) + "#check")


@bp.route("/timetable/save", methods=["POST"])
def timetable_save():
    if scheduler.save(db.get_db()):
        flash("Timetable saved for every branch. Attendance can be marked from today.", "ok")
    else:
        flash("Submit for check first. Save works only after every check is green.", "error")
    return redirect(url_for("rise.timetable", sem=int_arg("sem")))


# ------------------------------------------------------------------ combine branches

@bp.route("/combine")
def combine():
    conn = db.get_db()
    s = S()
    sems = build_sems(conn)
    sem = int_arg("sem")
    if sem not in sems:
        sem = sems[0] if sems else None
    rows = scheduler.combine_candidates(conn, s["branches"], sem, s) if sem else []
    shared = [r for r in rows if len(r["branches"]) > 1]
    single = [r for r in rows if len(r["branches"]) == 1]
    return render_template("combine.html", title="Combine branches", sems=sems, sem=sem, shared=shared,
                           single=single, weeks=scheduler.teacher_weeks(conn, sems) if sems else [],
                           st=scheduler.state(conn))


@bp.route("/combine", methods=["POST"])
def combine_save():
    conn = db.get_db()
    s = S()
    sem = int_arg("sem")
    if sem not in build_sems(conn):
        abort(400)
    keep = [c for c in s.get("combined", []) if int(c["sem"]) != sem]
    rows = {r["key"]: r for r in scheduler.combine_candidates(conn, s["branches"], sem, s)}
    picked = []
    for key in request.form.getlist("combine"):
        r = rows.get(key)
        if not r or not r["ok"]:
            continue
        teacher = request.form.get(f"teacher_{key}") or ""
        if teacher not in r["all_teachers"]:
            teacher = r["all_teachers"][0] if len(r["all_teachers"]) == 1 else ""
        if not teacher:
            flash(f"Pick one teacher for {r['name']}: it was not combined.", "warn")
            continue
        picked.append({"sem": sem, "subject": key, "teacher": teacher})
    db.set_setting("combined", keep + picked, conn)
    names = ", ".join(rows[p["subject"]]["name"] for p in picked)
    flash(f"Sem {sem}: combining {names}." if picked else f"Sem {sem}: no subjects combined.", "ok")
    _rebuild()
    return redirect(url_for("rise.combine", sem=sem))


@bp.route("/timetable/all.xlsx")
def timetable_all():
    conn = db.get_db()
    b = branch()
    buf = excel_export.timetable_workbook(conn, b, sems_present(conn, b))
    return send_file(buf, mimetype=XLSX, as_attachment=True, download_name=f"RISE timetable {b} all sems.xlsx")


@bp.route("/timetable/sem/<int:sem>.xlsx")
def timetable_sem(sem):
    buf = excel_export.timetable_workbook(db.get_db(), branch(), [sem])
    return send_file(buf, mimetype=XLSX, as_attachment=True, download_name=f"RISE timetable {branch()} Sem {sem}.xlsx")


@bp.route("/timetable/lists/<int:sem>.xlsx")
def timetable_lists(sem):
    buf = excel_export.student_lists_workbook(db.get_db(), branch(), sem)
    return send_file(buf, mimetype=XLSX, as_attachment=True,
                     download_name=f"RISE student lists {branch()} Sem {sem}.xlsx")


# ------------------------------------------------------------------ attendance

@bp.route("/attendance")
def attendance_page():
    conn = db.get_db()
    b = branch()
    s = S()
    day = attendance.parse_date(request.args.get("date"))
    classes = attendance.classes_on(conn, b, day)
    _, per_student = attendance.percentages(conn, None, s["start_date"])
    before_start = bool(s["start_date"]) and day.isoformat() < s["start_date"]
    site = {}
    if config.server_mode():  # the teachers' site: what came in, what is missing, who marked what
        rec_day = attendance.parse_date(request.args.get("rec_date") or request.args.get("date"))
        site = {"notices": [dict(n, data=json.loads(n["data"])) for n in conn.execute(
                    "SELECT * FROM notices WHERE status='new' ORDER BY id DESC")],
                "late": attendance.not_marked(conn, s),
                "rec_day": rec_day, "records": attendance.records(conn, rec_day),
                "asked": {(n["data"]["session_id"], n["data"]["date"]) for n in (
                    dict(x, data=json.loads(x["data"])) for x in conn.execute(
                        "SELECT * FROM notices WHERE kind='request' AND status='new'"))}}
    return render_template("attendance.html", title="Attendance", day=day, classes=classes,
                           per_student={k: attendance.pct(v) for k, v in per_student.items()},
                           saved=attendance.timetable_saved(conn, b), before_start=before_start,
                           today=dt.date.today(), site=site)


@bp.route("/notices/<int:nid>", methods=["POST"])
def notice_action(nid):
    """Approve / Reject a change request, or OK (seen) any other notification."""
    conn = db.get_db()
    n = conn.execute("SELECT * FROM notices WHERE id=? AND status='new'", (nid,)).fetchone()
    if n is None:
        return redirect(url_for("rise.attendance_page"))
    action = request.form.get("action")
    data = json.loads(n["data"])
    if n["kind"] == "request" and action == "approve":
        rows = attendance.siblings(conn, data["session_id"])
        for r in rows:
            conn.execute("UPDATE attendance SET present=? WHERE session_id=? AND date=? AND student_id=?",
                         (data["to"], r["id"], data["date"], data["student_id"]))
        conn.execute("UPDATE class_days SET marked_at=? WHERE session_id IN (%s) AND date=?" % ",".join("?" * len(rows)),
                     (dt.datetime.now().isoformat(timespec="minutes"), *[r["id"] for r in rows], data["date"]))
        status, msg = "approved", "Change approved: the attendance is updated."
    elif n["kind"] == "request" and action == "reject":
        status, msg = "rejected", "Change request rejected: nothing changed."
    else:
        status, msg = "seen", None
    conn.execute("UPDATE notices SET status=? WHERE id=?", (status, nid))
    conn.commit()
    if msg:
        flash(msg, "ok")
    return redirect(url_for("rise.attendance_page") + "#notices")


@bp.route("/attendance/all.xlsx")
def attendance_all_xlsx():
    """Every saved class with who marked it: one row per class per date."""
    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    conn = db.get_db()
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Attendance"
    head = ["Date", "Day", "Period", "Subject", "Group", "Branch", "Sem", "Teacher", "Present", "Students",
            "Status", "Marked by", "Marked at", "Reason (not held)"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="10264D")
    rows = conn.execute(
        "SELECT cd.*, se.day, se.period, se.group_label, se.branch, se.sem, se.teacher, se.students, se.combo, "
        "su.name AS subject FROM class_days cd JOIN sessions se ON se.id = cd.session_id "
        "JOIN subjects su ON su.id = se.subject_id ORDER BY cd.date, se.period, se.branch").fetchall()
    for r in rows:
        n = len(json.loads(r["students"]))
        p = conn.execute("SELECT COALESCE(SUM(present), 0) FROM attendance WHERE session_id=? AND date=?",
                         (r["session_id"], r["date"])).fetchone()[0]
        d = dt.date.fromisoformat(r["date"])
        ws.append([r["date"], d.strftime("%a"), config.PERIODS[r["period"]][0], r["subject"], r["group_label"],
                   r["branch"], r["sem"], r["teacher"], p if r["status"] == "held" else "", n,
                   {"held": "Held", "cancelled": "Not held", "holiday": "Holiday"}.get(r["status"], r["status"]),
                   r["marked_by"] or "", (r["marked_at"] or "").replace("T", " "), r["note"] or ""])
    for col, w in zip("ABCDEFGHIJKLMN", (12, 6, 7, 26, 22, 20, 5, 22, 8, 9, 10, 20, 17, 30)):
        ws.column_dimensions[col].width = w
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, mimetype=XLSX, as_attachment=True,
                     download_name=f"RISE_attendance_{dt.date.today().isoformat()}.xlsx")


@bp.route("/attendance/save", methods=["POST"])
def attendance_save():
    conn = db.get_db()
    day = attendance.parse_date(request.form.get("date"))
    sid = int_arg("session_id")
    se = conn.execute("SELECT * FROM sessions WHERE id=? AND branch=?", (sid, branch())).fetchone()
    if se is None:
        abort(404)
    all_ids = [i for r in attendance.siblings(conn, sid) for i in json.loads(r["students"])]
    present = {int(x) for x in request.form.getlist("present")}
    attendance.save_class(conn, sid, day, present)
    flash(f"Attendance saved: {len(present & set(all_ids))} of {len(all_ids)} present.", "ok")
    return redirect(url_for("rise.attendance_page", date=day.isoformat()) + f"#class-{sid}")


@bp.route("/attendance/status", methods=["POST"])
def attendance_status():
    conn = db.get_db()
    day = attendance.parse_date(request.form.get("date"))
    status = request.form.get("status")
    if status not in ("cancelled", "holiday", "open"):
        abort(400)
    if request.form.get("all"):
        ids = [c["id"] for c in attendance.classes_on(conn, branch(), day)]
    else:
        ids = [int_arg("session_id")]
    attendance.set_status(conn, ids, day, status)
    flash({"cancelled": "Class marked as cancelled.", "holiday": "Marked as holiday: no classes counted.",
           "open": "Class is back on."}[status], "ok")
    return redirect(url_for("rise.attendance_page", date=day.isoformat()))


# ------------------------------------------------------------------ settings

@bp.route("/settings")
def settings_page():
    conn = db.get_db()
    b = branch()
    s = S()
    warnings = {}
    for sem in config.term_sems(s["term"]):
        warnings[sem] = selection.rule_warning(s["rules"][str(sem)]["rule"], selection.cies_done(conn, b, sem))
    other = config.term_sems("even" if s["term"] == "odd" else "odd")
    old_data = [x for x in db.sems_with_data(conn) if x in other]
    cut = {}
    for sem in config.term_sems(s["term"]):
        r = s["rules"][str(sem)]
        o = selection.out_of(conn, sem, r)
        cut[sem] = {"out_of": o, "marks": selection.marks_for(r["cutoff"], o),
                    "maxes": selection.sem_maxes(conn, sem), "auto": not r.get("out_of")}
    branch_info = {x: db.branch_data(x, conn) for x in s["branches"]}
    site = {}
    if config.server_mode():
        from . import backup_task
        teachers = []
        for name in faculty_site.teacher_names(conn):
            rec = faculty_site.teacher_record(conn, name)
            teachers.append({"name": name, "own_pin": bool(rec and rec["pin_hash"]),
                             "added": rec["added_at"] if rec and rec["added_by_teacher"] else None,
                             "locked": faculty_site.locked(conn, f"t:{name.lower()}")})
        site = {"link": faculty_site.site_link(), "common_pin": faculty_site.common_pin(conn), "teachers": teachers,
                "backup_dirs": backup_task.folders(), "last_backup": backup_task.last_backup(),
                "backup_problems": list(backup_task.problems)}
    return render_template("settings.html", title="Settings", warnings=warnings, old_data=old_data,
                           data_dir=config.data_dir(), cut=cut, branch_info=branch_info, site=site)


@bp.route("/settings/faculty-site", methods=["POST"])
def settings_site():
    """Server only: common PIN, Reset PIN for a teacher, new coordinator password."""
    if not config.server_mode():
        abort(404)
    from werkzeug.security import check_password_hash, generate_password_hash
    conn = db.get_db()
    what = request.form.get("what")
    if what == "common_pin":
        pin = (request.form.get("common_pin") or "").strip()
        if not faculty_site.PIN_RE.match(pin):
            flash("The common PIN must be 4 to 8 digits.", "error")
        else:
            db.set_setting("common_pin", pin, conn)
            flash("Common PIN saved. Teachers use it the first time, then choose their own.", "ok")
    elif what == "reset_pin":
        name = request.form.get("name") or ""
        conn.execute("UPDATE teachers SET pin_hash=NULL WHERE name=?", (name,))
        conn.execute("DELETE FROM signin_locks WHERE who=?", (f"t:{name.lower()}",))
        conn.commit()
        flash(f"{name}'s PIN is reset: they sign in with the common PIN and choose a new one.", "ok")
    elif what == "password":
        old, new, again = (request.form.get(k) or "" for k in ("old", "new", "again"))
        if not check_password_hash(faculty_site.coord_hash(conn), old):
            flash("The current password is wrong. Nothing changed.", "error")
        elif len(new) < 8:
            flash("Use at least 8 characters for the new password.", "error")
        elif new != again:
            flash("The two new passwords are not the same.", "error")
        else:
            db.set_setting("coord_pw", generate_password_hash(new), conn)
            flash("Coordinator password changed.", "ok")
    return redirect(url_for("rise.settings_page") + "#faculty-site")


@bp.route("/settings", methods=["POST"])
def settings_save():
    s = S()
    conn = db.get_db()
    rules = s["rules"]
    for sem in range(1, 9):
        r = request.form.get(f"rule_{sem}")
        if r in config.RULES:
            rules[str(sem)]["rule"] = r
        try:  # the cutoff is typed in marks out of a max, and stored as a %
            m = request.form.get(f"cutoff_marks_{sem}")
            o = request.form.get(f"out_of_{sem}")
            if m is not None and o is not None:
                o = float(o)
                if o > 0:
                    rules[str(sem)]["cutoff"] = round(min(100.0, max(0.0, 100.0 * float(m) / o)), 2)
                    auto = selection.sem_maxes(conn, sem)
                    rules[str(sem)]["out_of"] = 0 if auto and o == auto[0] else o
            elif request.form.get(f"cutoff_{sem}") is not None:
                rules[str(sem)]["cutoff"] = min(100.0, max(0.0, float(request.form.get(f"cutoff_{sem}"))))
        except ValueError:
            pass
    db.set_setting("rules", rules, conn)

    def number(name, lo, hi, default):
        try:
            return min(hi, max(lo, int(request.form.get(name))))
        except (TypeError, ValueError):
            return default
    min_size = number("min_size", 1, 100, s["min_size"])
    max_size = number("max_size", 2, 200, s["max_size"])
    if max_size < min_size:
        max_size = min_size
    db.set_setting("min_size", min_size, conn)
    db.set_setting("max_size", max_size, conn)
    db.set_setting("two_sessions_from", number("two_sessions_from", 1, 500, s["two_sessions_from"]), conn)
    db.set_setting("good_attendance", number("good_attendance", 1, 100, s["good_attendance"]), conn)
    db.set_setting("combine_limit", number("combine_limit", 2, 500, s["combine_limit"]), conn)
    start = request.form.get("start_date", "")
    if start:
        try:
            dt.date.fromisoformat(start)
        except ValueError:
            start = s["start_date"]
    db.set_setting("start_date", start, conn)
    flash("Settings saved.", "ok")
    return redirect(url_for("rise.settings_page"))


@bp.route("/settings/term", methods=["POST"])
def settings_term():
    term = request.form.get("term")
    if term not in ("odd", "even"):
        abort(400)
    s = S()
    conn = db.get_db()
    action = request.form.get("action")
    if term == s["term"]:
        return redirect(url_for("rise.settings_page"))
    if action is None:
        old = [x for x in db.sems_with_data(conn) if x in config.term_sems(s["term"])]
        return render_template("confirm_term.html", title="Settings", term=term, old=old)
    if action == "delete":
        db.delete_sems(config.term_sems(s["term"]), conn)
    db.set_setting("term", term, conn)
    flash(f"Current term is now {'Odd' if term == 'odd' else 'Even'}."
          + (" Last term's data was deleted." if action == "delete" else " Last term's data was kept."), "ok")
    return redirect(url_for("rise.settings_page"))


@bp.route("/settings/branch", methods=["POST"])
def settings_branch():
    name = " ".join((request.form.get("name") or "").split())
    s = S()
    if name and name not in s["branches"]:
        db.set_setting("branches", s["branches"] + [name])
        flash(f"Branch {name} added. Pick it in the branch switch at the top.", "ok")
    return redirect(url_for("rise.settings_page"))


@bp.route("/settings/branch/remove", methods=["POST"])
def settings_branch_remove():
    """Remove a branch: at once when it has no data, else after a warning and typing DELETE."""
    conn = db.get_db()
    s = S()
    name = request.form.get("name")
    if name not in s["branches"]:
        return redirect(url_for("rise.settings_page"))
    if len(s["branches"]) == 1:
        flash("RISE needs at least one branch, so the last branch cannot be removed.", "error")
        return redirect(url_for("rise.settings_page"))
    info = db.branch_data(name, conn)
    has_data = any(info.values())
    if has_data and request.form.get("confirm") != "DELETE":
        if request.form.get("confirm") is not None:
            flash("Type DELETE in the box to confirm.", "error")
        return render_template("confirm_branch.html", title="Settings", name=name, info=info)
    db.delete_branch(name, conn)
    if session.get("branch") == name:
        session.pop("branch", None)
    flash(f"Branch {name} removed" + (" with all its data." if has_data else "."), "ok")
    if has_data and scheduler.state(conn)["status"] != "none":
        flash("Press Make timetable again so the other branches' timetable is rebuilt without it.", "warn")
    return redirect(url_for("rise.settings_page"))


@bp.route("/settings/delete_old", methods=["POST"])
def settings_delete_old():
    if request.form.get("confirm") != "DELETE":
        flash("Type DELETE in the box to confirm.", "error")
        return redirect(url_for("rise.settings_page"))
    s = S()
    other = config.term_sems("even" if s["term"] == "odd" else "odd")
    db.delete_sems(other)
    flash(f"Deleted all data for Sem {', '.join(map(str, other))}.", "ok")
    return redirect(url_for("rise.settings_page"))


@bp.route("/backup")
def backup():
    conn = db.get_db()
    fd, path = tempfile.mkstemp(suffix=".rise")
    os.close(fd)
    out = sqlite3.connect(path)
    conn.backup(out)
    out.close()
    with open(path, "rb") as fh:
        data = fh.read()
    os.unlink(path)
    import io
    stamp = dt.datetime.now().strftime("%Y-%m-%d_%H%M")
    return send_file(io.BytesIO(data), mimetype="application/octet-stream", as_attachment=True,
                     download_name=f"RISE_backup_{stamp}.rise")


@bp.route("/restore", methods=["POST"])
def restore():
    f = request.files.get("file")
    if not f or not f.filename:
        flash("Choose a RISE backup file first.", "warn")
        return redirect(url_for("rise.settings_page"))
    fd, path = tempfile.mkstemp(suffix=".rise")
    os.close(fd)
    f.save(path)
    try:
        if not db.is_rise_backup(path):
            flash("That file is not a RISE backup. Nothing was changed.", "error")
            return redirect(url_for("rise.settings_page"))
        keep = {k: v for k, v in S().items() if k in ("coord_pw", "common_pin")}
        src = sqlite3.connect(path)
        try:
            src.backup(db.get_db())
        finally:
            src.close()
        db.init_db()
        for k, v in keep.items():  # a backup from a laptop must not remove the password on the lab PC
            if not S().get(k):
                db.set_setting(k, v)
    finally:
        os.unlink(path)
    flash("Backup restored. Everything is back as it was when the backup was made.", "ok")
    return redirect(url_for("rise.settings_page"))


@bp.route("/test/reset", methods=["GET", "POST"])
def test_reset():
    """Online test copy only: empty everything so the next test starts fresh."""
    if not config.test_site():
        abort(404)
    if request.method == "GET":
        return render_template("confirm_reset.html", title="Reset test website")
    from . import demo
    conn = db.get_db()
    keep = {k: v for k, v in S().items() if k in ("coord_pw", "common_pin")}
    demo.empty_all(conn)
    for t in ("notices", "teachers", "signin_locks"):  # the teachers' site starts fresh too
        conn.execute(f"DELETE FROM {t}")
    conn.commit()
    for k, v in keep.items():  # the coordinator stays signed in with the same password and common PIN
        db.set_setting(k, v, conn)
    pending = os.path.join(config.data_dir(), "pending")  # uploads waiting for Confirm and save
    if os.path.isdir(pending):
        for name in os.listdir(pending):
            os.unlink(os.path.join(pending, name))
    session.pop("branch", None)
    flash("Test website reset: everything is empty again, like a new install.", "ok")
    return redirect(url_for("rise.home"))


@bp.route("/demo/reset", methods=["POST"])
def demo_reset():
    if not config.demo_mode():
        abort(404)
    from . import demo
    demo.reset()
    flash("Demo data reset to the start.", "ok")
    return redirect(url_for("rise.home"))
