"""Sign-in and the teachers' site. Only on when RISE runs on the lab PC for everyone (server mode).

One link for everybody:
  * the coordinator signs in with the coordinator password and gets the whole of RISE;
  * a teacher picks their name, types the common PIN the first time, then chooses their own PIN,
    and sees only their own remedial classes (never marks).
"""
import datetime as dt
import json
import os
import re
import tempfile
import time

from flask import (Blueprint, abort, flash, redirect, render_template, request, send_file, session,
                   url_for)
from werkzeug.security import check_password_hash, generate_password_hash

from . import attendance, config, db, excel_import, scheduler

bp = Blueprint("fac", __name__)

IDLE_SECONDS = 30 * 60      # signed out after 30 minutes without use
MAX_TRIES = 5               # wrong PIN or password this many times ...
LOCK_SECONDS = 15 * 60      # ... locks that name for 15 minutes
PIN_RE = re.compile(r"^\d{4,8}$")
OPEN_PAGES = {"fac.signin", "fac.signout", "fac.setup", "fac.add_yourself", "static"}


# ------------------------------------------------------------------ helpers

def now_text():
    return dt.datetime.now().isoformat(timespec="minutes")


def clean(text):
    return " ".join((text or "").split())


def coord_hash(conn=None):
    return db.get_settings(conn).get("coord_pw") or ""


def common_pin(conn=None):
    return str(db.get_settings(conn).get("common_pin") or "")


def term_sems(conn=None):
    return config.term_sems(db.get_settings(conn)["term"])


def teacher_names(conn):
    """Everyone in this term's faculty lists (the sign-in list), one entry per person."""
    sems = term_sems(conn)
    q = ",".join("?" * len(sems))
    names = {}
    for r in conn.execute(f"SELECT teacher FROM faculty WHERE sem IN ({q}) ORDER BY teacher", sems):
        n = clean(r["teacher"])
        names.setdefault(n.lower(), n)
    return sorted(names.values(), key=str.lower)


def teacher_rows(conn, name):
    sems = term_sems(conn)
    q = ",".join("?" * len(sems))
    rows = conn.execute(f"SELECT * FROM faculty WHERE sem IN ({q}) ORDER BY branch, sem, subject", sems).fetchall()
    return [r for r in rows if attendance.same_teacher(r["teacher"], name)]


def teacher_record(conn, name):
    return conn.execute("SELECT * FROM teachers WHERE name=?", (name,)).fetchone()


def notify(conn, kind, teacher, text, data=None):
    conn.execute("INSERT INTO notices(at, kind, teacher, text, data) VALUES (?,?,?,?,?)",
                 (now_text(), kind, teacher, text, json.dumps(data or {})))
    conn.commit()


def locked(conn, who):
    row = conn.execute("SELECT * FROM signin_locks WHERE who=?", (who,)).fetchone()
    return row is not None and row["until"] > time.time()


def wrong_try(conn, who):
    row = conn.execute("SELECT * FROM signin_locks WHERE who=?", (who,)).fetchone()
    fails = (row["fails"] if row and row["until"] <= time.time() else 0) + 1
    until = time.time() + LOCK_SECONDS if fails >= MAX_TRIES else 0
    conn.execute("INSERT INTO signin_locks(who, fails, until) VALUES (?,?,?) ON CONFLICT(who) DO UPDATE SET "
                 "fails=excluded.fails, until=excluded.until", (who, 0 if until else fails, until))
    conn.commit()
    return MAX_TRIES - fails if not until else 0


def good_try(conn, who):
    conn.execute("DELETE FROM signin_locks WHERE who=?", (who,))
    conn.commit()


def start_session(role, name=None, new_pin=False):
    session.clear()
    session["role"] = role
    session["seen"] = time.time()
    if name:
        session["teacher"] = name
    if new_pin:
        session["new_pin"] = True


def me():
    return session.get("teacher", "")


def lan_ip():
    """This PC's address on the college network (only read; nothing is changed)."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))  # sends nothing: only picks the network card
            return sock.getsockname()[0]
    except OSError:
        return None


def site_link():
    """The link for teachers. Opened on the lab PC itself as localhost, show the PC's network address instead."""
    host = request.host
    name, _, port = host.partition(":")
    if name in ("localhost", "127.0.0.1", "[::1]") and lan_ip():
        host = f"{lan_ip()}:{port}" if port else lan_ip()
    scheme = request.headers.get("X-Forwarded-Proto", request.scheme).split(",")[0].strip()
    return f"{scheme}://{host}/"


def from_this_pc():
    return request.remote_addr in ("127.0.0.1", "::1")


# ------------------------------------------------------------------ the guard on every page

@bp.before_app_request
def guard():
    ep = request.endpoint or ""
    if not config.server_mode():
        if ep.startswith("fac."):
            abort(404)  # RISE.exe on a laptop: no sign-in, no teachers' site
        return None
    if session.get("role"):
        if time.time() - session.get("seen", 0) > IDLE_SECONDS:
            session.clear()
            flash("You were signed out after 30 minutes without use. Sign in again.", "warn")
        else:
            session["seen"] = time.time()
    if ep != "static":
        from . import backup_task
        backup_task.daily_if_needed()
    if ep in OPEN_PAGES:
        return None
    if not coord_hash():
        return redirect(url_for("fac.setup"))
    role = session.get("role")
    if ep.startswith("fac.t_"):
        if role != "teacher":
            return redirect(url_for("fac.signin"))
        if session.get("new_pin") and ep != "fac.t_new_pin":
            return redirect(url_for("fac.t_new_pin"))
        return None
    if role == "coord":
        return None
    if role == "teacher":
        return redirect(url_for("fac.t_today"))
    return redirect(url_for("fac.signin"))


@bp.app_context_processor
def site_globals():
    return {"server": config.server_mode(), "role": session.get("role"), "me": session.get("teacher")}


# ------------------------------------------------------------------ first run, sign in, sign out

@bp.route("/setup", methods=["GET", "POST"])
def setup():
    """First run on the lab PC: choose the coordinator password. Only from the lab PC itself."""
    conn = db.get_db()
    if coord_hash(conn):
        return redirect(url_for("fac.signin"))
    if request.method == "POST" and from_this_pc():
        pw, again = request.form.get("password") or "", request.form.get("again") or ""
        if len(pw) < 8:
            flash("Use at least 8 characters.", "error")
        elif pw != again:
            flash("The two passwords are not the same.", "error")
        else:
            db.set_setting("coord_pw", generate_password_hash(pw), conn)
            start_session("coord")
            flash("Coordinator password saved. Next: Settings → Faculty site, choose the common PIN.", "ok")
            return redirect(url_for("rise.settings_page") + "#faculty-site")
    return render_template("fac_setup.html", title="Set the coordinator password", here=from_this_pc())


@bp.route("/signin", methods=["GET", "POST"])
def signin():
    conn = db.get_db()
    if not coord_hash(conn):
        return redirect(url_for("fac.setup"))
    names = teacher_names(conn)
    who_tab = request.values.get("as", "teacher")
    if request.method == "POST":
        if who_tab == "coord":
            if locked(conn, "coord"):
                flash("Too many wrong tries. Wait 15 minutes and try again.", "error")
            elif check_password_hash(coord_hash(conn), request.form.get("password") or ""):
                good_try(conn, "coord")
                start_session("coord")
                return redirect(url_for("rise.home"))
            else:
                left = wrong_try(conn, "coord")
                flash(f"Wrong password. {left} tries left." if left else
                      "Wrong password 5 times: locked for 15 minutes.", "error")
        else:
            name = next((n for n in names if n == request.form.get("name")), None)
            pin = (request.form.get("pin") or "").strip()
            key = f"t:{(name or '').lower()}"
            rec = teacher_record(conn, name) if name else None
            if name is None:
                flash("Pick your name from the list.", "error")
            elif locked(conn, key):
                flash("Too many wrong tries. Wait 15 minutes, or ask the coordinator to reset your PIN.", "error")
            elif rec is not None and rec["pin_hash"]:
                if check_password_hash(rec["pin_hash"], pin):
                    good_try(conn, key)
                    start_session("teacher", name)
                    return redirect(url_for("fac.t_today"))
                left = wrong_try(conn, key)
                flash(f"Wrong PIN. {left} tries left." if left else "Wrong PIN 5 times: locked for 15 minutes.", "error")
            elif not common_pin(conn):
                flash("The coordinator has not set the common PIN yet. Ask them for it.", "error")
            elif pin == common_pin(conn):
                good_try(conn, key)
                start_session("teacher", name, new_pin=True)
                return redirect(url_for("fac.t_new_pin"))
            else:
                left = wrong_try(conn, key)
                flash((f"Wrong PIN. First time? Use the common PIN from the coordinator. {left} tries left.")
                      if left else "Wrong PIN 5 times: locked for 15 minutes.", "error")
    return render_template("fac_signin.html", title="Sign in", names=names, who_tab=who_tab,
                           picked=request.form.get("name", ""))


@bp.route("/signout", methods=["POST", "GET"])
def signout():
    session.clear()
    flash("Signed out.", "ok")
    return redirect(url_for("fac.signin"))


@bp.route("/add-yourself", methods=["GET", "POST"])
def add_yourself():
    """A teacher who is not in the faculty list adds their own row (the coordinator is told)."""
    conn = db.get_db()
    if not coord_hash(conn):
        return redirect(url_for("fac.setup"))
    s = db.get_settings(conn)
    sems = term_sems(conn)
    subjects = _subject_lists(conn)
    form = {"name": "", "grid": "F" * config.N_SLOTS,
            "rows": [{"branch": s["branches"][0], "sem": sems[0], "subject": ""}]}
    if request.method == "POST":
        form["name"] = clean(request.form.get("name"))
        rows, bad = [], False
        for b, sem, subj in zip(request.form.getlist("branch"), request.form.getlist("sem"),
                                request.form.getlist("subject")):
            b, subj = clean(b), clean(subj)
            sem = int(sem) if str(sem).isdigit() else None
            if not subj:
                continue
            if b not in s["branches"] or sem not in sems:
                bad = True
            elif not any(r["branch"] == b and r["sem"] == sem and r["subject"].lower() == subj.lower() for r in rows):
                rows.append({"branch": b, "sem": sem, "subject": subj})
        if rows:
            form["rows"] = rows
        grid = (request.form.get("grid") or "").upper()
        if len(grid) == config.N_SLOTS and not set(grid) - set("EFR"):
            form["grid"] = grid
        pin = (request.form.get("pin") or "").strip()
        key = f"t:{form['name'].lower()}"
        if locked(conn, key):
            flash("Too many wrong tries. Wait 15 minutes.", "error")
        elif not form["name"] or not rows or bad:
            flash("Fill in your name, and branch, sem and subject for each class you teach.", "error")
        elif any(n.lower() == form["name"].lower() for n in teacher_names(conn)):
            flash("Your name is already in the list. Go back and pick it there.", "warn")
        elif not common_pin(conn) or pin != common_pin(conn):
            left = wrong_try(conn, key)
            flash("That is not the common PIN. Ask the coordinator for it." + (f" {left} tries left." if left else ""),
                  "error")
        else:
            good_try(conn, key)
            conn.executemany("INSERT INTO faculty(branch, sem, teacher, subject, grid, source) VALUES (?,?,?,?,?, 'added')",
                             [(r["branch"], r["sem"], form["name"], r["subject"], form["grid"]) for r in rows])
            conn.execute("INSERT INTO teachers(name, pin_hash, added_by_teacher, added_at) VALUES (?, NULL, 1, ?) "
                         "ON CONFLICT(name) DO UPDATE SET added_by_teacher=1, added_at=excluded.added_at",
                         (form["name"], now_text()))
            conn.commit()
            what = "; ".join(f"{r['branch']} Sem {r['sem']} · {r['subject']}" for r in rows)
            notify(conn, "added", form["name"],
                   f"{form['name']} added themselves: {what} · {form['grid'].count('R')} R periods.",
                   {"branch": rows[0]["branch"], "sem": rows[0]["sem"]})
            start_session("teacher", form["name"], new_pin=True)
            return redirect(url_for("fac.t_new_pin"))
    return render_template("fac_add.html", title="Add yourself", form=form, subjects=subjects, sems=sems)


# ------------------------------------------------------------------ teacher pages (endpoints start with t_)

@bp.route("/t/new-pin", methods=["GET", "POST"])
def t_new_pin():
    conn = db.get_db()
    if request.method == "POST":
        pin, again = (request.form.get("pin") or "").strip(), (request.form.get("again") or "").strip()
        if not PIN_RE.match(pin):
            flash("Use 4 to 8 digits.", "error")
        elif pin != again:
            flash("The two PINs are not the same.", "error")
        elif pin == common_pin(conn):
            flash("Choose a PIN that is different from the common PIN.", "error")
        else:
            conn.execute("INSERT INTO teachers(name, pin_hash) VALUES (?,?) ON CONFLICT(name) DO UPDATE SET "
                         "pin_hash=excluded.pin_hash", (me(), generate_password_hash(pin)))
            conn.commit()
            was_new = session.pop("new_pin", False)
            flash("Your PIN is saved. Use it next time." if was_new else "PIN changed.", "ok")
            return redirect(url_for("fac.t_today") if was_new else url_for("fac.t_week"))
    return render_template("fac_new_pin.html", title="Choose your PIN", first=session.get("new_pin", False))


def _my_session(conn, sid):
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()
    if row is None or not attendance.same_teacher(row["teacher"], me()):
        abort(404)
    return row


def _class_day(conn, row, text):
    """The date of a mark: today or a past date (up to 30 days) when this class meets."""
    day = attendance.parse_date(text)
    today = dt.date.today()
    if day > today or day < today - dt.timedelta(days=31) or day.weekday() != row["day"]:
        abort(400)
    return day


def _is_marked(conn, sid, day):
    return conn.execute("SELECT 1 FROM class_days WHERE session_id=? AND date=?", (sid, day.isoformat())).fetchone()


def _my_classes_filter(conn):
    """Branch + sem pickers for a teacher with classes in more than one: ('', 0) means all."""
    combos = sorted({(r["branch"], r["sem"]) for r in teacher_rows(conn, me())})
    b = request.args.get("branch", "")
    sem = request.args.get("sem", type=int) or 0
    if b and b not in {c[0] for c in combos}:
        b = ""
    return combos, b, sem


def _keep(s, b, sem):
    return (not b or s["branch"] == b) and (not sem or s["sem"] == sem)


@bp.route("/t/today")
def t_today():
    conn = db.get_db()
    s = db.get_settings(conn)
    today = dt.date.today()
    day = attendance.parse_date(request.args.get("date")) if request.args.get("date") else today
    if day > today:
        day = today
    combos, fb, fsem = _my_classes_filter(conn)
    classes = [c for c in attendance.teacher_classes_on(conn, me(), day) if _keep(c, fb, fsem)]
    for c in classes:
        row = conn.execute("SELECT * FROM class_days WHERE session_id=? AND date=?", (c["id"], day.isoformat())).fetchone()
        c["day_row"] = row
    late = [x for x in attendance.not_marked(conn, s, teacher=me()) if x["date"] != day and _keep(x["session"], fb, fsem)]
    mine = conn.execute("SELECT * FROM notices WHERE kind='request' AND teacher=? ORDER BY id DESC LIMIT 5",
                        (me(),)).fetchall()
    return render_template("fac_today.html", title="Today", day=day, today=today, classes=classes, late=late,
                           requests=[dict(r, data=json.loads(r["data"])) for r in mine],
                           saved=attendance.timetable_saved(conn), combos=combos, fb=fb, fsem=fsem)


@bp.route("/t/mark", methods=["POST"])
def t_mark():
    conn = db.get_db()
    row = _my_session(conn, request.form.get("session_id", type=int))
    day = _class_day(conn, row, request.form.get("date"))
    back = url_for("fac.t_today", date=day.isoformat() if day != dt.date.today() else None)
    if _is_marked(conn, row["id"], day):
        flash("This class was already saved. Use Ask to change.", "warn")
        return redirect(back)
    if request.form.get("status") == "not_held":
        reason = clean(request.form.get("reason"))[:200]
        if not reason:
            flash("Type why the class was not held.", "error")
            return redirect(back)
        attendance.set_status(conn, [row["id"]], day, "cancelled", marked_by=me(), note=reason)
        flash("Saved: class not held.", "ok")
        return redirect(back)
    present = {int(x) for x in request.form.getlist("present") if x.isdigit()}
    all_ids = [i for r in attendance.siblings(conn, row["id"]) for i in json.loads(r["students"])]
    attendance.save_class(conn, row["id"], day, present, marked_by=me())
    flash(f"Attendance saved: {len(present & set(all_ids))} of {len(all_ids)} present.", "ok")
    return redirect(back)


@bp.route("/t/ask", methods=["POST"])
def t_ask():
    """Ask to change a saved mark: the coordinator approves or rejects it."""
    conn = db.get_db()
    row = _my_session(conn, request.form.get("session_id", type=int))
    day = _class_day(conn, row, request.form.get("date"))
    back = url_for("fac.t_today", date=day.isoformat() if day != dt.date.today() else None)
    sid_student = request.form.get("student_id", type=int)
    reason = clean(request.form.get("reason"))[:200]
    ids = [i for r in attendance.siblings(conn, row["id"]) for i in json.loads(r["students"])]
    if sid_student not in ids or not reason:
        flash("Pick the student and type a reason.", "error")
        return redirect(back)
    was = conn.execute("SELECT present FROM attendance WHERE date=? AND student_id=? AND session_id IN (%s)"
                       % ",".join("?" * len(attendance.siblings(conn, row["id"]))),
                       (day.isoformat(), sid_student, *[r["id"] for r in attendance.siblings(conn, row["id"])])).fetchone()
    if was is None:
        flash("This class has no saved attendance to change.", "warn")
        return redirect(back)
    st = conn.execute("SELECT name FROM students WHERE id=?", (sid_student,)).fetchone()
    subj = conn.execute("SELECT name FROM subjects WHERE id=?", (row["subject_id"],)).fetchone()["name"]
    to = 0 if was["present"] else 1
    words = ("absent", "present")
    notify(conn, "request", me(),
           f"{subj}, {day.strftime('%a %d %b')} {config.PERIODS[row['period']][0]}: {st['name']} "
           f"{words[was['present']]} → {words[to]}. “{reason}”",
           {"session_id": row["id"], "date": day.isoformat(), "student_id": sid_student, "to": to})
    flash("Request sent. The coordinator will change it.", "ok")
    return redirect(back)


@bp.route("/t/timetable")
def t_timetable():
    conn = db.get_db()
    combos, fb, fsem = _my_classes_filter(conn)
    rows = [s for s in attendance._one_per_class(scheduler.sessions(conn))
            if attendance.same_teacher(s["teacher"], me()) and _keep(s, fb, fsem)]
    by_slot = {}
    for s in rows:
        by_slot.setdefault(s["slot"], []).append(s)
    return render_template("fac_timetable.html", title="My timetable", rows=rows, by_slot=by_slot,
                           saved=attendance.timetable_saved(conn), combos=combos, fb=fb, fsem=fsem)


def _my_grid(rows):
    """One week for the person: E if any row has E, else R if any row has R, else F."""
    out = []
    for i in range(config.N_SLOTS):
        vals = {r["grid"][i] for r in rows}
        out.append("E" if "E" in vals else "R" if "R" in vals else "F")
    return "".join(out)


def _my_clashes(conn):
    probs = scheduler.clashes(conn)
    out = []
    for s in scheduler.sessions(conn):
        if attendance.same_teacher(s["teacher"], me()):
            for p in probs.get(s["id"], []):
                if p.startswith("Not an R period"):
                    out.append(f"{s['subject']} · {config.slot_label(s['day'], s['period'])}")
    return sorted(set(out))


def _save_week(conn, rows, new, how):
    old = _my_grid(rows)
    changed = [i for i in range(config.N_SLOTS) if old[i] != new[i]]
    if not changed:
        return 0
    for r in rows:
        g = list(r["grid"])
        for i in changed:
            g[i] = new[i]
        conn.execute("UPDATE faculty SET grid=?, source=CASE WHEN source='added' THEN 'added' ELSE 'changed' END "
                     "WHERE id=?", ("".join(g), r["id"]))
    conn.commit()
    clash = _my_clashes(conn)
    rows = teacher_rows(conn, me())
    text = (f"{me()} {how} ({len(changed)} period{'s' if len(changed) != 1 else ''} changed). "
            + (f"{len(clash)} remedial class{'es' if len(clash) != 1 else ''} now clash: {'; '.join(clash)}."
               if clash else "No clash."))
    notify(conn, "week", me(), text, {"branch": rows[0]["branch"], "sem": rows[0]["sem"], "clash": bool(clash)})
    return len(changed)


@bp.route("/t/week", methods=["GET", "POST"])
def t_week():
    conn = db.get_db()
    rows = teacher_rows(conn, me())
    if request.method == "POST" and rows:
        grid = (request.form.get("grid") or "").upper()
        if len(grid) != config.N_SLOTS or set(grid) - set("EFR"):
            abort(400)
        n = _save_week(conn, rows, grid, "changed their week")
        flash(f"Your week is saved: {n} period{'s' if n != 1 else ''} changed. The coordinator can see it now."
              if n else "Nothing changed.", "ok")
        return redirect(url_for("fac.t_week"))
    return render_template("fac_week.html", title="My week", rows=rows, grid=_my_grid(rows) if rows else "",
                           clash=_my_clashes(conn) if rows else [], subjects=_subject_lists(conn),
                           sems=term_sems(conn))


def _subject_lists(conn):
    out = {}
    for r in conn.execute("SELECT branch, sem, name FROM subjects ORDER BY name"):
        out.setdefault(f"{r['branch']}|{r['sem']}", []).append(r["name"])
    return out


@bp.route("/t/week/add-subject", methods=["POST"])
def t_add_subject():
    """A teacher who takes more than one sem or subject adds the next one (same week)."""
    conn = db.get_db()
    rows = teacher_rows(conn, me())
    s = db.get_settings(conn)
    b, sem, subject = clean(request.form.get("branch")), request.form.get("sem", type=int), clean(request.form.get("subject"))
    if not rows or b not in s["branches"] or sem not in term_sems(conn) or not subject:
        flash("Pick the branch and sem, and type the subject.", "error")
        return redirect(url_for("fac.t_week"))
    if any(r["branch"] == b and r["sem"] == sem and r["subject"].lower() == subject.lower() for r in rows):
        flash(f"You already have {subject} in {b} Sem {sem}.", "warn")
        return redirect(url_for("fac.t_week"))
    grid = _my_grid(rows)
    conn.execute("INSERT INTO faculty(branch, sem, teacher, subject, grid, source) VALUES (?,?,?,?,?, 'added')",
                 (b, sem, rows[0]["teacher"], subject, grid))
    conn.commit()
    notify(conn, "added", me(), f"{me()} added another subject: {b} Sem {sem} · {subject} "
           f"· {grid.count('R')} R periods (same week).", {"branch": b, "sem": sem})
    flash(f"Added {subject} ({b} Sem {sem}). Your week stays the same. The coordinator can see it now.", "ok")
    return redirect(url_for("fac.t_week"))


@bp.route("/t/week/template")
def t_week_template():
    """The faculty template with this teacher's own rows filled in."""
    import openpyxl
    from openpyxl.styles import Font
    conn = db.get_db()
    path = os.path.join(config.bundle_dir(), "xlsx_templates", "faculty_template.xlsx")
    wb = openpyxl.load_workbook(path)
    rows = teacher_rows(conn, me())
    for ws in wb.worksheets:
        m = excel_import.SEM_RE.match(ws.title)
        if not m:
            continue
        sem = int(m.group(1))
        for r in range(3, ws.max_row + 1):  # drop the grey sample rows
            for c in range(1, 3 + config.N_SLOTS):
                ws.cell(r, c).value = None
                if c <= 2:
                    ws.cell(r, c).font = Font()
        for k, row in enumerate([x for x in rows if x["sem"] == sem]):
            ws.cell(3 + k, 1).value = row["teacher"]
            ws.cell(3 + k, 2).value = row["subject"]
            for i, v in enumerate(row["grid"]):
                ws.cell(3 + k, 3 + i).value = v
    fd, tmp = tempfile.mkstemp(suffix=".xlsx")
    os.close(fd)
    wb.save(tmp)
    with open(tmp, "rb") as fh:
        data = fh.read()
    os.unlink(tmp)
    import io
    safe = re.sub(r"[^A-Za-z0-9]+", "_", me()).strip("_")
    return send_file(io.BytesIO(data), as_attachment=True, download_name=f"my_timetable_{safe}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/t/week/upload", methods=["POST"])
def t_week_upload():
    """Upload my timetable (faculty template, only my rows): it replaces my week."""
    conn = db.get_db()
    rows = teacher_rows(conn, me())
    f = request.files.get("file")
    if not rows or not f or not f.filename.lower().endswith((".xlsx", ".xlsm")):
        flash("Choose your timetable Excel file (faculty template).", "error")
        return redirect(url_for("fac.t_week"))
    fd, tmp = tempfile.mkstemp(suffix=".xlsx")
    os.close(fd)
    f.save(tmp)
    try:
        s = db.get_settings(conn)
        res = excel_import.read_faculty(tmp, term_sems(conn), f"{s['term'].title()} term")
    finally:
        os.unlink(tmp)
    mine = [r for rs in (res.get("data") or {}).get("sems", {}).values() for r in rs
            if attendance.same_teacher(r["teacher"], me())]
    fatal = [e for e in res.get("errors", []) if e["sheet"] == "File"]
    if fatal or not mine:
        first = fatal[0]["problem"] if fatal else f"No rows with your name ({me()}) in the file."
        flash(f"Could not read the file: {first}", "error")
        return redirect(url_for("fac.t_week"))
    n = _save_week(conn, rows, _my_grid(mine), "uploaded a new timetable (Excel)")
    flash(f"Timetable uploaded: {n} period{'s' if n != 1 else ''} changed. The coordinator can see it now.", "ok")
    return redirect(url_for("fac.t_week"))
