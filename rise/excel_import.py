"""Reading and checking the three Excel templates.

Every reader returns a dict:
    summary: one line per semester ("Sem 3: 120 students, 6 subjects")
    errors:  rows that are wrong; they are skipped when saving
    notes:   things skipped on purpose (sample rows, unused subject blocks...)
    data:    what will be saved, as plain JSON
Nothing touches the database until save_* is called.
"""
import re

import openpyxl

from . import config

USN_RE = re.compile(r"^[1-4][A-Z]{2}\d{2}[A-Z]{2,3}\d{3}$")
SEM_RE = re.compile(r"^Sem (\d)$")
ELECTIVE_RE = re.compile(r"^Sem (\d) Electives$")
PLACEHOLDER_SUBJECT = re.compile(r"^Subject \d+$", re.I)
ABSENT = {"AB", "A", "ABSENT", "-", "NA", "N/A"}


class Result:
    def __init__(self, kind):
        self.kind = kind
        self.summary, self.errors, self.notes = [], [], []
        self.data = {}

    def error(self, sheet, row, column, problem):
        self.errors.append({"sheet": sheet, "row": row, "column": column, "problem": problem})

    def note(self, text):
        self.notes.append(text)

    def as_dict(self):
        return {"kind": self.kind, "summary": self.summary, "errors": self.errors,
                "notes": self.notes, "data": self.data}


def _text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _is_sample(cell):
    """Template sample rows are grey italic; real rows typed by the coordinator are not."""
    font = cell.font
    color = getattr(font.color, "rgb", None) if font and font.color else None
    return bool(font and font.i and isinstance(color, str) and color.upper().endswith("808080"))


def _row_empty(values):
    return all(_text(v) == "" for v in values)


def _open(path):
    try:
        return openpyxl.load_workbook(path, data_only=True)
    except Exception:  # noqa: BLE001 - any unreadable file gets the same friendly message
        return None


def _mark(value, maximum, res, sheet, row, column):
    """A CIE mark: None when blank/absent, a number when valid, or an error."""
    t = _text(value)
    if t == "":
        return None, True
    if t.upper() in ABSENT:
        return None, True
    try:
        num = float(t)
    except ValueError:
        res.error(sheet, row, column, f"“{t}” is not a number")
        return None, False
    if num < 0:
        res.error(sheet, row, column, f"{t} is below 0")
        return None, False
    if num > maximum:
        res.error(sheet, row, column, f"{t} is more than the max of {maximum:g}")
        return None, False
    return num, True


def _max(value, res, sheet, row, column):
    t = _text(value)
    if t == "":
        return 50.0
    try:
        num = float(t)
    except ValueError:
        res.error(sheet, row, column, f"Max marks “{t}” is not a number")
        return 50.0
    if num <= 0:
        res.error(sheet, row, column, "Max marks must be more than 0")
        return 50.0
    return num


def _sheet_sems(wb, regex, term_sems, res, label, first_row=3):
    """Yield (sem, sheet) for sheets of this term; note other-term sheets that hold data."""
    for name in wb.sheetnames:
        m = regex.match(name)
        if not m:
            continue
        sem = int(m.group(1))
        ws = wb[name]
        if sem not in term_sems:
            has_data = any(any(_text(v) for v in row[:4]) and not _is_sample(ws.cell(i, 1))
                           for i, row in enumerate(ws.iter_rows(min_row=first_row, max_row=min(ws.max_row, 400),
                                                                values_only=True), first_row))
            if has_data:
                res.note(f"{name}: skipped, not in the current term ({label}).")
            continue
        yield sem, ws


# ---------------------------------------------------------------- student marks

def read_student_marks(path, term_sems, term_label, known_usns=None):
    """known_usns: {sem: set(usn)} already in the database (for the electives check)."""
    res = Result("marks")
    wb = _open(path)
    if wb is None:
        res.error("File", "—", "—", "This is not an Excel file RISE can open. Use the student marks template.")
        return res.as_dict()
    if not any(SEM_RE.match(n) for n in wb.sheetnames):
        res.error("File", "—", "—", "No “Sem 1” to “Sem 8” sheets. Is this the student marks template?")
        return res.as_dict()
    if any("Teacher" in _text(wb[n].cell(1, 1).value) or "Section" == _text(wb[n].cell(1, 1).value)
           for n in wb.sheetnames if SEM_RE.match(n)):
        res.error("File", "—", "—", "This looks like the faculty or class timetable file. Upload it in its own box.")
        return res.as_dict()
    known_usns = known_usns or {}
    sems = {}
    for sem, ws in _sheet_sems(wb, SEM_RE, term_sems, res, term_label, first_row=4):
        sheet = ws.title
        # subject blocks: 3 columns each from column E
        blocks = []
        col = 5
        while col <= ws.max_column:
            name = _text(ws.cell(1, col).value)
            if name:
                maxes = [_max(ws.cell(3, col + i).value, res, sheet, 3,
                              f"{name} · CIE {i + 1} max") for i in range(3)]
                blocks.append({"name": name, "col": col, "max": maxes})
            col += 3
        students, seen, samples = [], {}, 0
        for r in range(4, ws.max_row + 1):
            values = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
            if _row_empty(values):
                continue
            usn = _text(values[1]).upper().replace(" ", "")
            if _is_sample(ws.cell(r, 1)) or usn.startswith("1XX"):
                samples += 1
                continue
            name = _text(values[2])
            section = _text(values[3]).upper()
            ok = True
            if not USN_RE.match(usn):
                hint = " (letter O instead of zero?)" if "O" in usn[-3:] else ""
                res.error(sheet, r, "USN", f"{usn or 'blank'} is not a valid USN{hint}")
                ok = False
            elif usn in seen:
                res.error(sheet, r, "USN", f"{usn} is repeated (also row {seen[usn]})")
                ok = False
            if not name:
                res.error(sheet, r, "Name", "Name is blank")
                ok = False
            if not section:
                res.error(sheet, r, "Section", "Section is blank")
                ok = False
            marks = {}
            for b in blocks:
                trio = []
                for i in range(3):
                    v, good = _mark(ws.cell(r, b["col"] + i).value, b["max"][i], res, sheet, r,
                                    f"{b['name']} · CIE {i + 1}")
                    ok = ok and good
                    trio.append(v)
                marks[b["name"]] = trio
            if ok:
                seen[usn] = r
                students.append({"usn": usn, "name": name, "section": section, "marks": marks})
        if samples:
            res.note(f"{sheet}: {samples} grey sample row(s) skipped.")
        subjects = []
        for b in blocks:
            has_marks = any(any(v is not None for v in s["marks"][b["name"]]) for s in students)
            if PLACEHOLDER_SUBJECT.match(b["name"]):
                if has_marks:
                    res.note(f"{sheet}: “{b['name']}” skipped: rename it to the real subject name.")
                continue
            if not has_marks:
                if not b["name"].lower().startswith("example"):
                    res.note(f"{sheet}: “{b['name']}” has no marks yet, kept as a subject.")
                if b["name"].lower().startswith("example"):
                    continue
            subjects.append({"name": b["name"], "max": b["max"], "elective": False})
        keep = {s["name"] for s in subjects}
        for s in students:
            s["marks"] = {k: v for k, v in s["marks"].items() if k in keep}
        if students or subjects:
            sems[str(sem)] = {"students": students, "subjects": subjects}

    # electives
    for sem, ws in _sheet_sems(wb, ELECTIVE_RE, term_sems, res, term_label):
        sheet = ws.title
        maxes = [_max(ws.cell(2, 3 + i).value, res, sheet, 2, f"CIE {i + 1} max") for i in range(3)]
        entry = sems.get(str(sem), {"students": [], "subjects": []})
        usns_here = {s["usn"] for s in entry["students"]} | set(known_usns.get(sem, set()))
        electives, samples = {}, 0
        for r in range(3, ws.max_row + 1):
            values = [ws.cell(r, c).value for c in range(1, 6)]
            if _row_empty(values):
                continue
            usn = _text(values[0]).upper().replace(" ", "")
            if _is_sample(ws.cell(r, 1)) or usn.startswith("1XX"):
                samples += 1
                continue
            ename = _text(values[1])
            ok = True
            if not USN_RE.match(usn):
                res.error(sheet, r, "USN", f"{usn or 'blank'} is not a valid USN")
                ok = False
            elif usn not in usns_here:
                res.error(sheet, r, "USN", f"{usn} is not in the Sem {sem} sheet")
                ok = False
            if not ename:
                res.error(sheet, r, "Elective name", "Elective name is blank")
                ok = False
            trio = []
            for i in range(3):
                v, good = _mark(values[2 + i], maxes[i], res, sheet, r, f"CIE {i + 1}")
                ok = ok and good
                trio.append(v)
            if ok:
                electives.setdefault(ename, []).append({"usn": usn, "marks": trio})
        if samples:
            res.note(f"{sheet}: {samples} grey sample row(s) skipped.")
        if electives:
            entry["electives"] = [{"name": n, "max": maxes, "rows": rows} for n, rows in electives.items()]
            sems[str(sem)] = entry

    for sem in sorted(sems, key=int):
        e = sems[sem]
        n_el = len(e.get("electives", []))
        el = f" + {n_el} elective{'s' if n_el != 1 else ''}" if n_el else ""
        res.summary.append(f"Sem {sem}: {len(e['students'])} students, {len(e['subjects'])} subjects{el}")
    if not sems:
        res.error("File", "—", "—", f"No student rows found for the current term ({term_label}).")
    res.data = {"sems": sems}
    return res.as_dict()


# ---------------------------------------------------------------- grids

def _grid(ws, r, first_col, allowed, res, sheet):
    cells = []
    ok = True
    for d in range(config.N_DAYS):
        for p in range(config.N_PERIODS):
            v = _text(ws.cell(r, first_col + d * config.N_PERIODS + p).value).upper()
            if v == "":
                v = "F"
            if v not in allowed:
                res.error(sheet, r, f"{config.DAY_SHORT[d]} {config.PERIODS[p][0]}",
                          f"“{v}” is not one of {', '.join(sorted(allowed))}")
                ok = False
                v = "F"
            cells.append(v)
    return "".join(cells), ok


def read_faculty(path, term_sems, term_label, known_subjects=None):
    res = Result("faculty")
    wb = _open(path)
    if wb is None:
        res.error("File", "—", "—", "This is not an Excel file RISE can open. Use the faculty template.")
        return res.as_dict()
    first = next((wb[n] for n in wb.sheetnames if SEM_RE.match(n)), None)
    if first is None or _text(first.cell(1, 1).value) != "Teacher name":
        res.error("File", "—", "—", "Column A should be “Teacher name”. Is this the faculty template?")
        return res.as_dict()
    known_subjects = known_subjects or {}
    sems = {}
    for sem, ws in _sheet_sems(wb, SEM_RE, term_sems, res, term_label):
        sheet = ws.title
        rows, samples = [], 0
        for r in range(3, ws.max_row + 1):
            values = [ws.cell(r, c).value for c in range(1, 3 + config.N_SLOTS)]
            if _row_empty(values):
                continue
            if _is_sample(ws.cell(r, 1)) or _text(values[0]).lower().startswith("sample teacher"):
                samples += 1
                continue
            teacher, subject = _text(values[0]), _text(values[1])
            ok = True
            if not teacher:
                res.error(sheet, r, "Teacher name", "Teacher name is blank")
                ok = False
            if not subject:
                res.error(sheet, r, "Subject", "Subject is blank")
                ok = False
            grid, good = _grid(ws, r, 3, {"E", "F", "R"}, res, sheet)
            if ok and good:
                rows.append({"teacher": teacher, "subject": subject, "grid": grid})
        if samples:
            res.note(f"{sheet}: {samples} grey sample row(s) skipped.")
        if rows:
            sems[str(sem)] = rows
            unknown = sorted({x["subject"] for x in rows} - set(known_subjects.get(sem, set())))
            if known_subjects.get(sem) and unknown:
                res.note(f"{sheet}: subject(s) not in the marks file: {', '.join(unknown)}. "
                         "Names must match the student marks file exactly.")
            no_r = sorted({x["teacher"] for x in rows if "R" not in x["grid"]})
            if no_r:
                res.note(f"{sheet}: no R (free for remedial) periods for {', '.join(no_r)}.")
            res.summary.append(f"Sem {sem}: {len({x['teacher'] for x in rows})} teachers, "
                               f"{len({x['subject'] for x in rows})} subjects")
    if not sems:
        res.error("File", "—", "—", f"No teacher rows found for the current term ({term_label}).")
    res.data = {"sems": sems}
    return res.as_dict()


def read_class_timetable(path, term_sems, term_label):
    res = Result("classes")
    wb = _open(path)
    if wb is None:
        res.error("File", "—", "—", "This is not an Excel file RISE can open. Use the class timetable template.")
        return res.as_dict()
    first = next((wb[n] for n in wb.sheetnames if SEM_RE.match(n)), None)
    if first is None or _text(first.cell(1, 1).value) != "Section":
        res.error("File", "—", "—", "Column A should be “Section”. Is this the class timetable template?")
        return res.as_dict()
    sems = {}
    for sem, ws in _sheet_sems(wb, SEM_RE, term_sems, res, term_label):
        sheet = ws.title
        rows, seen, samples = [], set(), 0
        for r in range(3, ws.max_row + 1):
            values = [ws.cell(r, c).value for c in range(1, 3 + config.N_SLOTS)]
            if _row_empty(values):
                continue
            if _is_sample(ws.cell(r, 1)):
                samples += 1
                continue
            section, room = _text(values[0]).upper(), _text(values[1])
            ok = True
            if not section:
                res.error(sheet, r, "Section", "Section is blank")
                ok = False
            elif section in seen:
                res.error(sheet, r, "Section", f"Section {section} is repeated")
                ok = False
            if not room:
                res.error(sheet, r, "Classroom", "Classroom is blank")
                ok = False
            grid, good = _grid(ws, r, 3, {"E", "F"}, res, sheet)
            if ok and good:
                seen.add(section)
                rows.append({"section": section, "classroom": room, "grid": grid})
        if samples:
            res.note(f"{sheet}: {samples} grey sample row(s) skipped.")
        if rows:
            sems[str(sem)] = rows
            res.summary.append(f"Sem {sem}: {len(rows)} sections")
    if not sems:
        res.error("File", "—", "—", f"No section rows found for the current term ({term_label}).")
    res.data = {"sems": sems}
    return res.as_dict()


# ---------------------------------------------------------------- saving

def save_marks(conn, branch, data):
    for sem_s, entry in data.get("sems", {}).items():
        sem = int(sem_s)
        subj_ids = {}
        if entry.get("partial"):
            # PDF: the subject is matched by NAME (codes differ), ignoring capitals and extra spaces
            def norm(x):
                return " ".join(x.lower().split())
            have = {norm(r["name"]): r["name"] for r in conn.execute(
                "SELECT name FROM subjects WHERE branch=? AND sem=?", (branch, sem))}
            rename = {s["name"]: have.get(norm(s["name"]), s["name"]) for s in entry["subjects"]}
            for s in entry["subjects"]:
                s["name"] = rename[s["name"]]
            for st in entry["students"]:
                st["marks"] = {rename.get(k, k): v for k, v in st["marks"].items()}
        for s in entry["subjects"]:
            if entry.get("partial"):  # PDF: maxes only for a new subject or the CIEs in the file
                conn.execute("INSERT OR IGNORE INTO subjects(branch, sem, name, is_elective, max1, max2, max3) "
                             "VALUES (?,?,?,0,?,?,?)", (branch, sem, s["name"], *s["max"]))
                for t in s.get("tests", []):
                    conn.execute(f"UPDATE subjects SET max{int(t)}=? WHERE branch=? AND sem=? AND name=?",
                                 (s["max"][int(t) - 1], branch, sem, s["name"]))
                continue
            conn.execute("INSERT INTO subjects(branch, sem, name, is_elective, max1, max2, max3) "
                         "VALUES (?,?,?,0,?,?,?) ON CONFLICT(branch, sem, name) DO UPDATE SET "
                         "max1=excluded.max1, max2=excluded.max2, max3=excluded.max3",
                         (branch, sem, s["name"], *s["max"]))
        for el in entry.get("electives", []):
            conn.execute("INSERT INTO subjects(branch, sem, name, is_elective, max1, max2, max3) "
                         "VALUES (?,?,?,1,?,?,?) ON CONFLICT(branch, sem, name) DO UPDATE SET "
                         "is_elective=1, max1=excluded.max1, max2=excluded.max2, max3=excluded.max3",
                         (branch, sem, el["name"], *el["max"]))
        for row in conn.execute("SELECT id, name FROM subjects WHERE branch=? AND sem=?", (branch, sem)):
            subj_ids[row["name"]] = row["id"]
        stu_ids = {}
        for st in entry["students"]:
            conn.execute("INSERT INTO students(branch, sem, usn, name, section) VALUES (?,?,?,?,?) "
                         "ON CONFLICT(branch, sem, usn) DO UPDATE SET name=excluded.name, "
                         "section=excluded.section", (branch, sem, st["usn"], st["name"], st["section"]))
        for row in conn.execute("SELECT id, usn FROM students WHERE branch=? AND sem=?", (branch, sem)):
            stu_ids[row["usn"]] = row["id"]
        for st in entry["students"]:
            for subj, trio in st["marks"].items():
                _upsert_mark(conn, stu_ids[st["usn"]], subj_ids[subj], trio)
        for el in entry.get("electives", []):
            for r in el["rows"]:
                if r["usn"] in stu_ids:
                    _upsert_mark(conn, stu_ids[r["usn"]], subj_ids[el["name"]], r["marks"])
        renumber_rolls(conn, branch, sem)
    conn.commit()


def _upsert_mark(conn, student_id, subject_id, trio):
    if "keep" in trio:  # from a PDF: a CIE that is not in the file stays as it is
        conn.execute("INSERT OR IGNORE INTO marks(student_id, subject_id) VALUES (?,?)", (student_id, subject_id))
        for i, v in enumerate(trio, 1):
            if v != "keep":
                conn.execute(f"UPDATE marks SET cie{i}=? WHERE student_id=? AND subject_id=?", (v, student_id, subject_id))
        return
    conn.execute("INSERT INTO marks(student_id, subject_id, cie1, cie2, cie3) VALUES (?,?,?,?,?) "
                 "ON CONFLICT(student_id, subject_id) DO UPDATE SET cie1=excluded.cie1, "
                 "cie2=excluded.cie2, cie3=excluded.cie3", (student_id, subject_id, *trio))


def renumber_rolls(conn, branch, sem):
    """Roll No is 1..N in alphabetical order, display only."""
    rows = conn.execute("SELECT id FROM students WHERE branch=? AND sem=? ORDER BY name COLLATE NOCASE, usn",
                        (branch, sem)).fetchall()
    for i, row in enumerate(rows, 1):
        conn.execute("UPDATE students SET roll=? WHERE id=?", (i, row["id"]))


def save_faculty(conn, branch, data):
    for sem_s, rows in data.get("sems", {}).items():
        sem = int(sem_s)
        conn.execute("DELETE FROM faculty WHERE branch=? AND sem=?", (branch, sem))
        conn.executemany("INSERT INTO faculty(branch, sem, teacher, subject, grid) VALUES (?,?,?,?,?)",
                         [(branch, sem, r["teacher"], r["subject"], r["grid"]) for r in rows])
    conn.commit()


def save_classes(conn, branch, data):
    for sem_s, rows in data.get("sems", {}).items():
        sem = int(sem_s)
        conn.execute("DELETE FROM sections WHERE branch=? AND sem=?", (branch, sem))
        conn.executemany("INSERT INTO sections(branch, sem, section, classroom, grid) VALUES (?,?,?,?,?)",
                         [(branch, sem, r["section"], r["classroom"], r["grid"]) for r in rows])
    conn.commit()


# ---------------------------------------------------------------- college CIE PDF

PDF_USN = r"[1-4][A-Z]{2}\d{2}[A-Z]{2,3}\d{3}"
PDF_ROW = re.compile(rf"^(?P<name>.+?)\s+(?P<usn>{PDF_USN})(?:-[A-Z0-9]+)?\s+(?P<roll>\S+)\s+(?P<rest>.+)$")


def _pdf_field(text, label, until=None):
    m = re.search(rf"{label}\s*:\s*(.+?)\s*(?:{until}\s*:|$)" if until else rf"{label}\s*:\s*(.+)$", text, re.M)
    return m.group(1).strip() if m else ""


def read_cie_pdfs(files, term_sems, term_label, test_max=30.0):
    """The college 'CIE FINAL REPORT' PDFs: one subject and one section each.
    files: [(path, filename)]. T 1 / T 2 / T 3 become CIE 1 / 2 / 3; Roll No and Total are ignored.
    A CIE that is not in the PDF is kept as it is in RISE ('keep')."""
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover
        res = Result("marks")
        res.error("File", "—", "—", "This copy of RISE can't read PDFs.")
        return res.as_dict()
    res = Result("marks")
    sems, seen_files = {}, []
    for path, fname in files:
        sheet = fname
        try:
            pages = [p.extract_text() or "" for p in PdfReader(path).pages]
        except Exception:
            res.error(sheet, "—", "—", "RISE can't open this PDF.")
            continue
        head = pages[0] if pages else ""
        if "CIE" not in head or "USN" not in head:
            res.error(sheet, "—", "—", "This is not a college CIE report PDF (no CIE / USN table).")
            continue
        sem_t = _pdf_field(head, "Semester", "Section")
        sec_t = _pdf_field(head, "Section")
        subject = " ".join(_pdf_field(head, "Subject Name", "Subject Code").split())
        code = _pdf_field(head, "Subject Code")
        m = re.search(r"(\d)", sem_t)
        sem = int(m.group(1)) if m else None
        section = re.sub(r"^(SEC(TION)?)\s*", "", sec_t.upper()).strip()
        if sem is None or not subject or not section:
            res.error(sheet, "—", "—", "Couldn't find the Semester, Section or Subject Name at the top.")
            continue
        if sem not in term_sems:
            res.error(sheet, "—", "Semester", f"Sem {sem} is not in the current term ({term_label}).")
            continue
        tests = []
        for page in pages:
            hm = re.search(r"Student Name\s+USN\s+Roll No\s+(.+)$", page, re.M)
            if hm:
                tests = [int(x) for x in re.findall(r"T\s*(\d)", hm.group(1))]
                has_total = "Total" in hm.group(1)
                break
        if not tests or any(t not in (1, 2, 3) for t in tests):
            res.error(sheet, "—", "—", "Couldn't find the T 1 / T 2 / T 3 columns.")
            continue
        entry = sems.setdefault(str(sem), {"students": [], "subjects": [], "partial": True})
        subj = next((s for s in entry["subjects"] if s["name"] == subject), None)
        if subj is None:
            subj = {"name": subject, "max": [test_max] * 3, "elective": False, "tests": []}
            entry["subjects"].append(subj)
        subj["tests"] = sorted(set(subj["tests"]) | set(tests))
        known = {s["usn"]: s for s in entry["students"]}
        n_rows, line_no = 0, 0
        for page in pages:
            for line in page.splitlines():
                line_no += 1
                line = line.strip()
                if not re.search(PDF_USN, line):
                    continue
                rm = PDF_ROW.match(line)
                if not rm:
                    res.error(sheet, line_no, "Row", f"Couldn't read: {line[:60]}")
                    continue
                vals = rm.group("rest").split()
                if len(vals) != len(tests) + (1 if has_total else 0):
                    res.error(sheet, line_no, "Marks", f"{rm.group('usn')}: expected {len(tests)} test marks")
                    continue
                trio, ok = ["keep", "keep", "keep"], True
                for t, v in zip(tests, vals):
                    num, good = _mark(v, test_max, res, sheet, line_no, f"{rm.group('usn')} · T {t}")
                    ok = ok and good
                    trio[t - 1] = num
                if not ok:
                    continue
                usn = rm.group("usn")
                st = known.get(usn)
                if st is None:
                    st = {"usn": usn, "name": " ".join(rm.group("name").split()).title(), "section": section, "marks": {}}
                    entry["students"].append(st)
                    known[usn] = st
                st["marks"][subject] = trio
                n_rows += 1
        if not n_rows:
            res.error(sheet, "—", "—", "No student rows found in this PDF.")
            continue
        seen_files.append(f"{fname}: Sem {sem} · Section {section} · {subject}"
                          + (f" ({code})" if code else "") + f" · {n_rows} students · "
                          + ", ".join(f"T {t} → CIE {t}" for t in tests))
    for sem in sorted(sems, key=int):
        e = sems[sem]
        res.summary.append(f"Sem {sem}: {len(e['students'])} students, {len(e['subjects'])} subject"
                           f"{'s' if len(e['subjects']) != 1 else ''} (from PDF, each test out of {test_max:g})")
    for line in seen_files:
        res.note(line)
    if sems:
        res.note("Roll No and Total in the PDF are not used: RISE numbers students itself and uses the CIE rule "
                 "from Settings. A CIE that is not in the PDF stays as it is in RISE.")
    sems = {k: v for k, v in sems.items() if v["students"]}
    if not sems and not res.errors:
        res.error("File", "—", "—", "No student rows found.")
    res.data = {"sems": sems}
    return res.as_dict()
