"""Excel downloads: timetables, student lists and the results report.

Every sheet uses the same look as the RISE upload templates: Arial, a title
block (Ramaiah purple, orange subtitle, grey info line), dark navy table
headers with white text, blue section bands, thin grey borders, no gridlines,
fixed column widths so every table on a sheet lines up.
"""
import datetime as dt
import io
import math
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import attendance, config, db, reports, scheduler, selection

# colours from the upload templates
PURPLE = "361C6B"
ORANGE = "E54A21"
GREY = "7F7F7F"
NAVY = "1F3864"
BLUE = "2E75B6"
PALE_BLUE = "DDEBF7"
PALE_YELLOW = "FFF2CC"
PALE_GREEN = "E2EFDA"
PALE_RED = "F8CBAD"
LINE = "BFBFBF"

FONT = "Arial"
GRID = Side(style="thin", color=LINE)
WHITE_LINE = Side(style="thin", color="FFFFFF")
BOX = Border(left=GRID, right=GRID, top=GRID, bottom=GRID)
HEAD_BOX = Border(left=WHITE_LINE, right=WHITE_LINE, top=WHITE_LINE, bottom=WHITE_LINE)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1)


def _fill(color):
    return PatternFill("solid", fgColor=color)


class Sheet:
    """Writes one sheet top to bottom with fixed columns."""

    def __init__(self, wb, name, widths, title, info):
        self.ws = wb.create_sheet(name[:31])
        self.ws.sheet_view.showGridLines = False
        # prints on A4 landscape, one page wide
        self.ws.page_setup.orientation = "landscape"
        self.ws.page_setup.paperSize = self.ws.PAPERSIZE_A4
        self.ws.page_setup.fitToWidth = 1
        self.ws.page_setup.fitToHeight = 0
        self.ws.sheet_properties.pageSetUpPr.fitToPage = True
        self.ws.print_options.horizontalCentered = True
        self.n = len(widths)
        for i, w in enumerate(widths, 1):
            self.ws.column_dimensions[get_column_letter(i)].width = w
        self.row = 1
        self._line("Ramaiah Institute of Technology", Font(name=FONT, size=16, bold=True, color=PURPLE), 26)
        self._line(f"RISE · Remedial Classes · {title}", Font(name=FONT, size=12, bold=True, color=ORANGE), 20)
        stamp = dt.datetime.now().strftime("%d %b %Y, %I:%M %p")
        self._line(f"{info}  |  Downloaded {stamp}", Font(name=FONT, size=10, color=GREY), 18)
        self.row += 1

    def _line(self, text, font, height):
        ws = self.ws
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=self.n)
        c = ws.cell(self.row, 1, text)
        c.font = font
        c.alignment = Alignment(horizontal="left", vertical="center")
        ws.row_dimensions[self.row].height = height
        self.row += 1

    def width(self, first, last):
        return sum(self.ws.column_dimensions[get_column_letter(c)].width or 10 for c in range(first, last + 1))

    def fit(self, row, cells, minimum=18, per_line=14):
        """Row height so wrapped text is never cut: cells = [(text, first_col, last_col)]."""
        lines = 1
        for text, a, b in cells:
            chars = max(4, self.width(a, b) * 1.05 - 2)
            n = sum(max(1, math.ceil(len(part) / chars)) for part in str(text).split("\n"))
            lines = max(lines, n)
        self.ws.row_dimensions[row].height = max(minimum, per_line * lines + 4)

    def band(self, text, color=BLUE, cols=None):
        """A coloured heading across the table below it (or the whole sheet)."""
        ws = self.ws
        cols = cols or self.n
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=cols)
        for col in range(1, cols + 1):
            ws.cell(self.row, col).fill = _fill(color)
            ws.cell(self.row, col).border = HEAD_BOX
        c = ws.cell(self.row, 1, text)
        c.font = Font(name=FONT, size=11, bold=True, color="FFFFFF")
        c.alignment = LEFT
        ws.row_dimensions[self.row].height = 22
        self.row += 1

    def note(self, text, cols=None):
        ws = self.ws
        cols = cols or self.n
        ws.merge_cells(start_row=self.row, start_column=1, end_row=self.row, end_column=cols)
        c = ws.cell(self.row, 1, text)
        c.font = Font(name=FONT, size=10, italic=True, color=GREY)
        c.alignment = LEFT
        self.fit(self.row, [(text, 1, cols)])
        self.row += 1

    def table(self, headers, rows, left=(), fills=None, freeze=False, row_height=None, span_last=False):
        """headers: list of str. left: column indexes (0-based) aligned left.
        fills: optional function(row_values) -> colour for the row.
        span_last: the last header/value spans to the sheet's last column."""
        ws = self.ws
        last_end = self.n if span_last else len(headers)
        for i, h in enumerate(headers):
            col = i + 1
            c = ws.cell(self.row, col, h)
            c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
            c.fill = _fill(NAVY)
            c.alignment = CENTER
            c.border = HEAD_BOX
        if span_last and last_end > len(headers):
            ws.merge_cells(start_row=self.row, start_column=len(headers), end_row=self.row, end_column=last_end)
            for col in range(len(headers), last_end + 1):
                ws.cell(self.row, col).fill = _fill(NAVY)
        self.fit(self.row, [(h, i + 1, i + 1) for i, h in enumerate(headers)], minimum=30)
        if freeze:
            ws.freeze_panes = ws.cell(self.row + 1, 1)
        self.row += 1
        if not rows:
            self.note("Nothing to show yet.", cols=last_end)
        for values in rows:
            color = fills(values) if fills else None
            for i, v in enumerate(values):
                col = i + 1
                c = ws.cell(self.row, col, "—" if v is None else v)
                c.font = Font(name=FONT, size=10)
                c.alignment = LEFT if i in left else CENTER
                c.border = BOX
                if isinstance(v, float):
                    c.number_format = "0.0"
                if color:
                    c.fill = _fill(color)
            if span_last and last_end > len(values):
                ws.merge_cells(start_row=self.row, start_column=len(values), end_row=self.row, end_column=last_end)
                for col in range(len(values), last_end + 1):
                    ws.cell(self.row, col).border = BOX
            cells = [(v if v is not None else "", i + 1, i + 1) for i, v in enumerate(values)]
            if span_last and last_end > len(values):
                cells[-1] = (cells[-1][0], len(values), last_end)
            if row_height:
                ws.row_dimensions[self.row].height = row_height
            else:
                self.fit(self.row, cells)
            self.row += 1
        self.row += 1

    def pairs(self, items):
        """Label / value rows (for summaries)."""
        ws = self.ws
        for label, value in items:
            a = ws.cell(self.row, 1, label)
            a.font = Font(name=FONT, size=10, bold=True, color=NAVY)
            a.fill = _fill(PALE_BLUE)
            a.alignment = LEFT
            a.border = BOX
            b = ws.cell(self.row, 2, "—" if value is None else value)
            b.font = Font(name=FONT, size=11, bold=True)
            b.alignment = CENTER
            b.border = BOX
            self.fit(self.row, [(label, 1, 1)], minimum=20)
            self.row += 1
        self.row += 1


def _bytes(wb):
    if not wb.sheetnames:
        Sheet(wb, "RISE", [60], "Nothing yet", "No data for this download yet").note(
            "There is nothing to download yet.")
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def _student_map(conn, ids):
    if not ids:
        return {}
    q = ",".join("?" * len(ids))
    return {r["id"]: r for r in conn.execute(f"SELECT * FROM students WHERE id IN ({q})", list(ids))}


def _when(s):
    name, start, end = config.PERIODS[s["period"]]
    return f"{config.DAYS[s['day']]} · {name} ({start}–{end})"


def _with_partners(conn, rows):
    """A combined class lists the students of every branch in it; 'branches' names them."""
    everyone = scheduler.sessions(conn)
    out = []
    for s in rows:
        s = dict(s)
        s["branches"] = [s["branch"]]
        if s["combined"]:
            for p in everyone:
                if p["combo"] == s["combo"] and p["slot"] == s["slot"] and p["id"] != s["id"]:
                    s["students"] = s["students"] + p["students"]
                    s["sections"] = [f"{scheduler.short_branch(s['branch'])} {x}" for x in s["sections"]] + \
                                    [f"{scheduler.short_branch(p['branch'])} {x}" for x in p["sections"]]
                    s["branches"].append(p["branch"])
        out.append(s)
    return out


def _branch_text(s):
    return " + ".join(scheduler.short_branch(b) for b in s["branches"]) + (" (combined)" if s["combined"] else "")


def _status_text(conn, branch):
    st = scheduler.state(conn)["status"]
    return {"saved": "Saved timetable", "checked": "Checked, not saved yet",
            "built": "Draft: not checked yet", "none": "No timetable yet"}[st]


# ------------------------------------------------------------------ timetable

TT_WIDTHS = [16] + [22] * config.N_PERIODS  # Day + P1..P8; the class list below uses the same columns


def _timetable_sheet(wb, conn, branch, sem):
    rows = _with_partners(conn, scheduler.sessions(conn, branch, sem))
    sh = Sheet(wb, f"Sem {sem}", TT_WIDTHS, f"Remedial timetable · Sem {sem}",
               f"{branch}  |  Sem {sem}  |  {_status_text(conn, branch)}")
    ws = sh.ws
    sh.band("Weekly grid · each box shows subject, teacher, room and sections")
    # header: Day | P1 9:00-9:55 | ...
    heads = ["Day"] + [f"{n}\n{a}–{b}" for n, a, b in config.PERIODS]
    for i, h in enumerate(heads, 1):
        c = ws.cell(sh.row, i, h)
        c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF" if i == 1 else NAVY)
        c.fill = _fill(NAVY if i == 1 else PALE_BLUE)
        c.alignment = CENTER
        c.border = HEAD_BOX
    ws.row_dimensions[sh.row].height = 32
    ws.freeze_panes = ws.cell(sh.row + 1, 2)
    sh.row += 1
    by_slot = defaultdict(list)
    for s in rows:
        by_slot[(s["day"], s["period"])].append(s)
    for d, day in enumerate(config.DAYS):
        c = ws.cell(sh.row, 1, day)
        c.font = Font(name=FONT, size=10, bold=True, color="FFFFFF")
        c.fill = _fill(NAVY)
        c.alignment = CENTER
        c.border = HEAD_BOX
        lines = 2
        for p in range(config.N_PERIODS):
            items = by_slot.get((d, p), [])
            text = "\n\n".join(f"{'[Combined] ' if s['combined'] else ''}{s['group_label']}\n{s['teacher']}\n"
                                 f"{s['room']} · Sec {', '.join(s['sections'])}" for s in items)
            cell = ws.cell(sh.row, p + 2, text or None)
            cell.font = Font(name=FONT, size=9, bold=False, color=NAVY)
            cell.alignment = CENTER
            cell.border = BOX
            if items:
                cell.fill = _fill(PALE_GREEN)
                lines = max(lines, 4 * len(items) + (len(items) - 1) + sum(1 for s in items if s["combined"]))
        ws.row_dimensions[sh.row].height = max(46, 13 * lines)
        sh.row += 1
    sh.row += 1

    sh.band("Class list")
    sh.table(["Day", "Period", "Subject", "Teacher", "Room", "Branch", "Sections", "Students", "Sessions a week"],
             [[config.DAYS[s["day"]],
               f"{config.PERIODS[s['period']][0]}  {config.PERIODS[s['period']][1]}–{config.PERIODS[s['period']][2]}",
               s["group_label"], s["teacher"], s["room"], _branch_text(s), ", ".join(s["sections"]),
               len(s["students"]), sum(1 for x in rows if x["group_key"] == s["group_key"])] for s in rows],
             left=(2, 3, 5, 6))

    direct = [d for d in scheduler.state(conn, branch)["direct"] if d["sem"] == sem]
    sh.band("Teacher to handle directly (too few students for a class)")
    sh.table(["Subject", "Teacher", "Students", "Branch", "Why"],
             [[d["subject"], d["teacher"], d["students"],
               " + ".join(scheduler.short_branch(b) for b in d["branches"]), d["why"]] for d in direct],
             left=(0, 1, 3, 4), span_last=True)
    return sh


def timetable_workbook(conn, branch, sems):
    wb = Workbook()
    wb.remove(wb.active)
    st = scheduler.state(conn, branch)
    for sem in sems:
        if scheduler.sessions(conn, branch, sem) or any(d["sem"] == sem for d in st["direct"]):
            _timetable_sheet(wb, conn, branch, sem)
    return _bytes(wb)


# ------------------------------------------------------------------ student lists

LIST_WIDTHS = [8, 15, 28, 16, 10, 30, 30, 14, 24]  # Roll, USN, Name, Branch, Section, Class, When, Room, Teacher


def student_lists_workbook(conn, branch, sem):
    rows = _with_partners(conn, scheduler.sessions(conn, branch, sem))
    ids = {sid for s in rows for sid in s["students"]}
    st = _student_map(conn, ids)
    _, per_student = attendance.percentages(conn, None, db.get_settings(conn)["start_date"])
    br = lambda p: scheduler.short_branch(p["branch"])  # noqa: E731
    info = f"{branch}  |  Sem {sem}  |  {_status_text(conn, branch)}"
    wb = Workbook()
    wb.remove(wb.active)
    people_of = lambda s: sorted((st[i] for i in s["students"] if i in st),  # noqa: E731
                                 key=lambda p: (p["branch"] != branch, p["section"], p["roll"] or 0))

    # 1. By subject: one block per class
    sh = Sheet(wb, "By subject", [10, 18, 36, 16, 12], f"Student lists by subject · Sem {sem}", info)
    by_group = defaultdict(list)
    for s in rows:
        by_group[s["group_label"]].append(s)
    if not by_group:
        sh.note("No remedial classes in the timetable for this semester yet.")
    for label in sorted(by_group):
        ss = sorted(by_group[label], key=lambda s: (s["day"], s["period"]))
        comb = "   ·   Combined: " + _branch_text(ss[0]).replace(" (combined)", "") if ss[0]["combined"] else ""
        sh.band(f"{label}   ·   {ss[0]['teacher']}   ·   {len(ss[0]['students'])} students{comb}")
        sh.note("When: " + "   and   ".join(f"{_when(s)} in {s['room']}" for s in ss))
        sh.table(["Roll", "USN", "Name", "Branch", "Section"],
                 [[p["roll"], p["usn"], p["name"], br(p), p["section"]] for p in people_of(ss[0])], left=(2, 3))

    # 2. By teacher: one table
    sh = Sheet(wb, "By teacher", [26, 30, 30, 14, 20, 18, 12], f"Classes by teacher · Sem {sem}", info)
    sh.table(["Teacher", "Class", "When", "Room", "Branch", "Sections", "Students"],
             [[s["teacher"], s["group_label"], _when(s), s["room"], _branch_text(s), ", ".join(s["sections"]),
               len(s["students"])] for s in sorted(rows, key=lambda s: (s["teacher"], s["day"], s["period"]))],
             left=(0, 1, 2, 4, 5), freeze=True)

    # 3. By section: one block per section
    sh = Sheet(wb, "By section", LIST_WIDTHS, f"Students by section · Sem {sem}", info)
    by_sec = defaultdict(list)
    for s in rows:
        for i in s["students"]:
            if i in st:
                by_sec[(st[i]["branch"] != branch, st[i]["branch"], st[i]["section"])].append((st[i], s))
    if not by_sec:
        sh.note("No remedial classes in the timetable for this semester yet.")
    for key in sorted(by_sec):
        _, b, sec = key
        items = sorted(by_sec[key], key=lambda x: (x[0]["roll"] or 0, x[1]["day"], x[1]["period"]))
        other = f"{b} " if b != branch else ""
        sh.band(f"{other}Section {sec}   ·   {len({p['id'] for p, _ in items})} students")
        sh.table(["Roll", "USN", "Name", "Branch", "Section", "Class", "When", "Room", "Teacher"],
                 [[p["roll"], p["usn"], p["name"], br(p), p["section"], s["group_label"], _when(s), s["room"],
                   s["teacher"]] for p, s in items], left=(2, 3, 5, 6, 8))

    # 4. Whole semester: one row per student
    count = defaultdict(int)
    for s in rows:
        for i in s["students"]:
            count[i] += 1
    people = sorted((st[i] for i in count), key=lambda x: (x["branch"] != branch, x["branch"], x["roll"] or 0))
    sh = Sheet(wb, "Whole semester", [8, 15, 28, 16, 10, 16, 16], f"Every remedial student · Sem {sem}", info)
    sh.table(["Roll", "USN", "Name", "Branch", "Section", "Classes a week", "Attendance %"],
             [[p["roll"], p["usn"], p["name"], br(p), p["section"], count[p["id"]],
               attendance.pct(per_student.get(p["id"]))] for p in people], left=(2,), freeze=True)

    # 5. Each student: their remedial week
    per = defaultdict(list)
    for s in rows:
        for i in s["students"]:
            per[i].append(s)
    sh = Sheet(wb, "Each student", LIST_WIDTHS, f"Each student's remedial week · Sem {sem}", info)
    out = []
    for p in people:
        for s in sorted(per[p["id"]], key=lambda s: (s["day"], s["period"])):
            out.append([p["roll"], p["usn"], p["name"], br(p), p["section"], s["group_label"], _when(s), s["room"],
                        s["teacher"]])
    sh.table(["Roll", "USN", "Name", "Branch", "Section", "Class", "When", "Room", "Teacher"], out,
             left=(2, 3, 5, 6, 8), freeze=True)
    return _bytes(wb)


# ------------------------------------------------------------------ report

# Column A is wide for labels; the student table at the bottom sets the other widths.
REPORT_WIDTHS = [28, 18, 18, 18, 30, 10, 10, 10, 10, 12, 12, 12, 13, 24]
CAT_NAME = {"crossed": "Crossed the cutoff", "improved": "Improved, still below", "same": "No change or dropped"}
CAT_FILL = {"Crossed the cutoff": PALE_GREEN, "Improved, still below": PALE_YELLOW, "No change or dropped": PALE_RED}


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
        rule = settings["rules"][str(sem)]
        filt = "  |  ".join(x for x in [f"Section {section}" if section else "All sections",
                                         subject or "All subjects"])
        sh = Sheet(wb, f"Sem {sem}", REPORT_WIDTHS, f"Results report · Sem {sem}",
                   f"{branch}  |  Sem {sem}  |  {filt}  |  Rule: "
                   f"{selection.rule_text(rule['rule'], rule['cutoff'], selection.out_of(conn, sem, rule))}")

        sh.band("Summary", cols=2)
        sh.pairs([("Students in this semester", stt["students"]),
                  ("Below cutoff (at least one subject)", stt["below"]),
                  ("In remedial classes", stt["remedial"]),
                  ("Average attendance %", stt["attendance"]),
                  ("Improved after CIE 3", f"{stt['improved']} of {stt['improved_of']}")])

        t = imp["table"]
        sh.band("Improvement check · CIE 3 % compared with each student's previous %", cols=4)
        sh.table(["Result", f"Attendance ≥ {good}%", f"Attendance < {good}%", "Total"],
                 [[CAT_NAME[k], t[k]["good"], t[k]["low"], t[k]["good"] + t[k]["low"]]
                  for k in ("crossed", "improved", "same")]
                 + [["Waiting for CIE 3 marks", None, None, imp["waiting"]]],
                 left=(0,), fills=lambda r: CAT_FILL.get(r[0]))

        ch = reports.charts(rows)
        sh.band("By section", cols=5)
        sh.table(["Section", "Below cutoff %", "CIE 1 average %", "CIE 2 average %", "CIE 3 average %"],
                 [[f"Section {f['section']}", f["pct"], *a["cies"]] for f, a in zip(ch["fail"], ch["avg"])],
                 left=(0,))

        sh.band("Weakest subjects", cols=5)
        sh.table(["Subject", "Below cutoff", "Students with marks", "% below", "Average score %"],
                 [[w["subject"], w["below"], w["of"], w["pct"], w["avg"]] for w in reports.weakest_subjects(rows, 50)],
                 left=(0,))

        sh.band("Every student and subject")
        cats = {(d["student_id"], d["subject_id"]): CAT_NAME[d["cat"]] for d in imp["detail"]}
        sh.table(["Name", "USN", "Section", "Roll", "Subject", "CIE 1 %", "CIE 2 %", "CIE 3 %", "Score %",
                  "Below cutoff", "In remedial", "Previous %", "Attendance %", "CIE 3 result"],
                 [[r["name"], r["usn"], r["section"], r["roll"], r["subject"], r["pcts"][0], r["pcts"][1],
                   r["pcts"][2], r["score"], "Yes" if r["weak"] else "No", "Yes" if r["remedial"] else "No",
                   r["snapshot"] if r["remedial"] else None, r["att"] if r["remedial"] else None,
                   cats.get((r["student_id"], r["subject_id"]), "Waiting for CIE 3" if r["remedial"] else "")]
                  for r in sorted(rows, key=lambda r: (r["roll"] or 0, r["subject"]))],
                 left=(0, 4), fills=lambda r: CAT_FILL.get(r[-1]))
    return _bytes(wb)
