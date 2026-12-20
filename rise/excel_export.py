"""Excel downloads: timetables, student lists and the results report."""
import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import attendance, config, reports, scheduler

NAVY = "10264D"
BLUE = "2457D6"
PALE = "DCEBFF"
YELLOW = "FFD24A"
THIN = Side(style="thin", color="B9D2FF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FONT = Font(bold=True, color="FFFFFF", name="Calibri", size=11)
HEAD_FILL = PatternFill("solid", fgColor=NAVY)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _title(ws, text, sub=""):
    ws["A1"] = text
    ws["A1"].font = Font(bold=True, size=14, color=NAVY)
    if sub:
        ws["A2"] = sub
        ws["A2"].font = Font(italic=True, color="4A5F86")
    return 4


def _table(ws, top, headers, rows, widths=None):
    for c, h in enumerate(headers, 1):
        cell = ws.cell(top, c, h)
        cell.font, cell.fill, cell.alignment, cell.border = HEAD_FONT, HEAD_FILL, CENTER, BOX
    for r, row in enumerate(rows, top + 1):
        for c, v in enumerate(row, 1):
            cell = ws.cell(r, c, v)
            cell.border = BOX
            cell.alignment = WRAP
            if (r - top) % 2 == 0:
                cell.fill = PatternFill("solid", fgColor="F3F8FF")
    for c, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(c)].width = w
    return top + len(rows) + 2


def _bytes(wb):
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _student_map(conn, ids):
    if not ids:
        return {}
    q = ",".join("?" * len(ids))
    return {r["id"]: r for r in conn.execute(f"SELECT * FROM students WHERE id IN ({q})", list(ids))}


# ------------------------------------------------------------------ timetable

def _grid_sheet(ws, conn, branch, sem):
    rows = scheduler.sessions(conn, branch, sem)
    top = _title(ws, f"{branch} · Sem {sem} · Remedial timetable",
                 "Each box: subject, teacher, room, sections")
    ws.cell(top, 1, "Day").font = HEAD_FONT
    ws.cell(top, 1).fill = HEAD_FILL
    ws.cell(top, 1).border = BOX
    for p, (name, start, end) in enumerate(config.PERIODS):
        cell = ws.cell(top, p + 2, f"{name}\n{start}-{end}")
        cell.font, cell.fill, cell.alignment, cell.border = HEAD_FONT, HEAD_FILL, CENTER, BOX
        ws.column_dimensions[get_column_letter(p + 2)].width = 24
    ws.column_dimensions["A"].width = 12
    ws.row_dimensions[top].height = 32
    by_slot = defaultdict(list)
    for s in rows:
        by_slot[(s["day"], s["period"])].append(s)
    for d, day in enumerate(config.DAYS):
        r = top + 1 + d
        c0 = ws.cell(r, 1, day)
        c0.font, c0.border, c0.alignment = Font(bold=True, color=NAVY), BOX, CENTER
        ws.row_dimensions[r].height = 64
        for p in range(config.N_PERIODS):
            items = by_slot.get((d, p), [])
            text = "\n\n".join(f"{s['group_label']}\n{s['teacher']} · {s['room']}\nSec {', '.join(s['sections'])}"
                               for s in items)
            cell = ws.cell(r, p + 2, text)
            cell.border, cell.alignment = BOX, CENTER
            if items:
                cell.fill = PatternFill("solid", fgColor=PALE)
    ws.freeze_panes = ws.cell(top + 1, 2)
    st = scheduler.state(conn, branch)
    direct = [d for d in st["direct"] if d["sem"] == sem]
    if direct:
        top = top + 8
        ws.cell(top, 1, "Teacher to handle directly").font = Font(bold=True, color=NAVY, size=12)
        _table(ws, top + 1, ["Subject", "Teacher", "Students", "Why"],
               [[d["subject"], d["teacher"], d["students"], d["why"]] for d in direct])


def timetable_workbook(conn, branch, sems):
    wb = Workbook()
    wb.remove(wb.active)
    for sem in sems:
        if scheduler.sessions(conn, branch, sem) or any(d["sem"] == sem for d in scheduler.state(conn, branch)["direct"]):
            _grid_sheet(wb.create_sheet(f"Sem {sem}"), conn, branch, sem)
    if not wb.sheetnames:
        ws = wb.create_sheet("Timetable")
        ws["A1"] = "No remedial timetable yet."
    return _bytes(wb)


# ------------------------------------------------------------------ student lists

def student_lists_workbook(conn, branch, sem):
    rows = scheduler.sessions(conn, branch, sem)
    ids = {sid for s in rows for sid in s["students"]}
    st = _student_map(conn, ids)
    _, per_student = attendance.percentages(conn, branch)

    def when(s):
        return f"{config.DAYS[s['day']]} {config.PERIODS[s['period']][0]} ({config.PERIODS[s['period']][1]})"

    wb = Workbook()
    wb.remove(wb.active)
    headers = ["Roll", "USN", "Name", "Section"]
    widths = [7, 14, 28, 9, 30, 22, 26, 14]

    # By subject
    ws = wb.create_sheet("By subject")
    top = _title(ws, f"{branch} · Sem {sem} · Students by subject")
    by_group = defaultdict(list)
    for s in rows:
        by_group[s["group_label"]].append(s)
    for label in sorted(by_group):
        ss = by_group[label]
        ws.cell(top, 1, label).font = Font(bold=True, size=12, color=BLUE)
        ws.cell(top + 1, 1, f"Teacher: {ss[0]['teacher']} · " + " and ".join(f"{when(s)} in {s['room']}" for s in ss))
        people = sorted((st[i] for i in ss[0]["students"] if i in st), key=lambda x: (x["section"], x["roll"]))
        top = _table(ws, top + 2, headers, [[p["roll"], p["usn"], p["name"], p["section"]] for p in people], widths)

    # By teacher
    ws = wb.create_sheet("By teacher")
    top = _title(ws, f"{branch} · Sem {sem} · Classes by teacher")
    out = []
    for s in sorted(rows, key=lambda s: (s["teacher"], s["day"], s["period"])):
        out.append([s["teacher"], s["group_label"], when(s), s["room"], ", ".join(s["sections"]), len(s["students"])])
    _table(ws, top, ["Teacher", "Class", "When", "Room", "Sections", "Students"], out, [24, 30, 26, 14, 12, 10])

    # By section
    ws = wb.create_sheet("By section")
    top = _title(ws, f"{branch} · Sem {sem} · Students by section")
    by_sec = defaultdict(list)
    for s in rows:
        for i in s["students"]:
            if i in st:
                by_sec[st[i]["section"]].append((st[i], s))
    for sec in sorted(by_sec):
        ws.cell(top, 1, f"Section {sec}").font = Font(bold=True, size=12, color=BLUE)
        items = sorted(by_sec[sec], key=lambda x: (x[0]["roll"], x[1]["day"], x[1]["period"]))
        top = _table(ws, top + 1, headers + ["Class", "When", "Room"],
                     [[p["roll"], p["usn"], p["name"], p["section"], s["group_label"], when(s), s["room"]]
                      for p, s in items], widths)

    # Whole semester
    ws = wb.create_sheet("Whole semester")
    top = _title(ws, f"{branch} · Sem {sem} · Every remedial student")
    count = defaultdict(int)
    for s in rows:
        for i in s["students"]:
            count[i] += 1
    people = sorted((st[i] for i in count), key=lambda x: x["roll"] or 0)
    _table(ws, top, headers + ["Classes a week", "Attendance %"],
           [[p["roll"], p["usn"], p["name"], p["section"], count[p["id"]],
             attendance.pct(per_student.get(p["id"])) if per_student.get(p["id"]) else "—"] for p in people],
           [7, 14, 28, 9, 15, 14])

    # Each student
    ws = wb.create_sheet("Each student")
    top = _title(ws, f"{branch} · Sem {sem} · Each student's remedial week")
    per = defaultdict(list)
    for s in rows:
        for i in s["students"]:
            per[i].append(s)
    out = []
    for p in people:
        for s in sorted(per[p["id"]], key=lambda s: (s["day"], s["period"])):
            out.append([p["roll"], p["usn"], p["name"], p["section"], s["group_label"], when(s), s["room"], s["teacher"]])
    _table(ws, top, headers + ["Class", "When", "Room", "Teacher"], out, widths + [22])
    return _bytes(wb)


# ------------------------------------------------------------------ report

def report_workbook(conn, branch, sems, settings, section=None, subject=None):
    wb = Workbook()
    wb.remove(wb.active)
    good = settings["good_attendance"]
    for sem in sems:
        rows = reports.gather(conn, branch, [sem], settings, section, subject)
        if not rows:
            continue
        imp = reports.improvement(rows, good)
        stt = reports.stats(rows, imp)
        ws = wb.create_sheet(f"Sem {sem}")
        rule = settings["rules"][str(sem)]
        filt = " · ".join(x for x in [f"Section {section}" if section else "", subject or ""] if x)
        top = _title(ws, f"{branch} · Sem {sem} · Results report",
                     f"Rule: {config.RULES[rule['rule']]} below {rule['cutoff']:g}%" + (f" · {filt}" if filt else ""))
        top = _table(ws, top, ["Students", "Below cutoff", "In remedial", "Attendance %", "Improved (CIE 3)"],
                     [[stt["students"], stt["below"], stt["remedial"],
                       stt["attendance"] if stt["attendance"] is not None else "—",
                       f"{stt['improved']} of {stt['improved_of']}"]], [16, 16, 16, 16, 18])
        t = imp["table"]
        ws.cell(top, 1, "Improvement check (CIE 3 compared with the score when the list was confirmed)").font = \
            Font(bold=True, color=NAVY, size=12)
        top = _table(ws, top + 1, ["Result", f"Attendance ≥ {good}%", f"Attendance < {good}%"], [
            ["Crossed the cutoff", t["crossed"]["good"], t["crossed"]["low"]],
            ["Improved, still below", t["improved"]["good"], t["improved"]["low"]],
            ["No change or dropped", t["same"]["good"], t["same"]["low"]],
            ["Waiting for CIE 3", imp["waiting"], ""],
        ])
        ch = reports.charts(rows)
        ws.cell(top, 1, "By section").font = Font(bold=True, color=NAVY, size=12)
        top = _table(ws, top + 1, ["Section", "Below cutoff %", "CIE 1 avg %", "CIE 2 avg %", "CIE 3 avg %"],
                     [[f["section"], f["pct"], *[c if c is not None else "—" for c in a["cies"]]]
                      for f, a in zip(ch["fail"], ch["avg"])])
        ws.cell(top, 1, "Weakest subjects").font = Font(bold=True, color=NAVY, size=12)
        top = _table(ws, top + 1, ["Subject", "Below cutoff", "Of", "% below", "Average score %"],
                     [[w["subject"], w["below"], w["of"], w["pct"], w["avg"]] for w in reports.weakest_subjects(rows, 50)])
        ws.cell(top, 1, "Every student and subject").font = Font(bold=True, color=NAVY, size=12)
        cat_name = {"crossed": "Crossed the cutoff", "improved": "Improved, still below", "same": "No change or dropped"}
        cats = {(d["student_id"], d["subject_id"]): cat_name[d["cat"]] for d in imp["detail"]}

        def v(x):
            return "—" if x is None else x
        _table(ws, top + 1, ["Roll", "USN", "Name", "Section", "Subject", "CIE 1 %", "CIE 2 %", "CIE 3 %",
                             "Score %", "Below cutoff", "In remedial", "Snapshot %", "Attendance %", "CIE 3 result"],
               [[r["roll"], r["usn"], r["name"], r["section"], r["subject"], v(r["pcts"][0]), v(r["pcts"][1]),
                 v(r["pcts"][2]), v(r["score"]), "Yes" if r["weak"] else "", "Yes" if r["remedial"] else "",
                 v(r["snapshot"]), v(r["att"]) if r["remedial"] else "",
                 cats.get((r["student_id"], r["subject_id"]), "Waiting for CIE 3" if r["remedial"] else "")]
                for r in sorted(rows, key=lambda r: (r["roll"] or 0, r["subject"]))])
        ws.column_dimensions["A"].width = 18
        ws.column_dimensions["E"].width = 26
    if not wb.sheetnames:
        ws = wb.create_sheet("Report")
        ws["A1"] = "No data for this filter yet."
    return _bytes(wb)
