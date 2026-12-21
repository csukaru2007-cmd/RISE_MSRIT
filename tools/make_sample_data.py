"""Make FAKE sample Excel files from the real RISE templates.

Every name, USN and mark here is made up. Use these files to try RISE, to run
the tests, and for the online demo. Never put real student data in this repo.

    python tools/make_sample_data.py          (writes into sample_data/)
"""
import os
import random
import shutil
import sys

import openpyxl
from openpyxl.styles import Font

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(ROOT, "rise", "xlsx_templates")
OUT = os.path.join(ROOT, "sample_data")

FIRST = ["Aarav", "Aditi", "Akash", "Ananya", "Arjun", "Bhavana", "Chetan", "Deepa", "Dev", "Divya", "Farhan",
         "Gauri", "Harsha", "Ishaan", "Jahnavi", "Karthik", "Kavya", "Kiran", "Lakshmi", "Manoj", "Meera", "Nikhil",
         "Nisha", "Pooja", "Pranav", "Rahul", "Riya", "Rohan", "Sahana", "Sanjay", "Shreya", "Siddharth", "Sneha",
         "Tanvi", "Tejas", "Uday", "Varun", "Vidya", "Yash", "Zoya", "Abhay", "Bindu", "Chirag", "Disha", "Esha",
         "Gagan", "Hema", "Irfan", "Jayant", "Keerthi", "Lohith", "Madhu", "Naveen", "Ojas", "Pallavi", "Rakesh"]
LAST = ["Rao", "Shetty", "Kumar", "Hegde", "Nair", "Iyer", "Reddy", "Gowda", "Pai", "Menon", "Kulkarni", "Bhat",
        "Joshi", "Patil", "Naik", "Murthy", "Prasad", "Sharma", "Das", "Kamath"]
TEACHERS = ["Dr. Test Anand", "Prof. Test Bhagya", "Dr. Test Chandra", "Prof. Test Deepika", "Dr. Test Eshwar",
            "Prof. Test Farida", "Dr. Test Girish", "Prof. Test Hamsa", "Dr. Test Indu", "Prof. Test Jagadish",
            "Dr. Test Kamala", "Prof. Test Lokesh", "Dr. Test Mallika", "Prof. Test Nandan", "Dr. Test Omkar",
            "Prof. Test Padma", "Dr. Test Raghu", "Prof. Test Sudha", "Dr. Test Tarun", "Prof. Test Usha",
            "Dr. Test Vasanth", "Prof. Test Waheeda", "Dr. Test Yamini", "Prof. Test Zubin", "Dr. Test Akhila",
            "Prof. Test Bharath", "Dr. Test Chaitra", "Prof. Test Dinesh"]

BRANCHES = {
    "aiml": {"code": "CI", "sems": {
        1: {"year": 26, "sections": ["A", "B", "C"], "per_section": 20,
            "subjects": [("Calculus and Linear Algebra", 50), ("Engineering Physics", 50),
                         ("Principles of Programming Using C", 50), ("Basic Electrical Engineering", 50),
                         ("Engineering Graphics", 50)],
            "electives": []},
        3: {"year": 25, "sections": ["A", "B", "C"], "per_section": 20,
            "subjects": [("Data Structures", 50), ("Discrete Mathematics", 50), ("Digital Design", 30),
                         ("Computer Organization", 50), ("Object Oriented Programming", 50)],
            "electives": []},
        5: {"year": 24, "sections": ["A", "B", "C"], "per_section": 18,
            "subjects": [("Operating Systems", 50), ("Machine Learning", 50), ("Database Systems", 50),
                         ("Computer Networks", 50)],
            "electives": ["Cloud Computing", "Blockchain Basics"]},
        7: {"year": 23, "sections": ["A", "B"], "per_section": 20,
            "subjects": [("Deep Learning", 50), ("Natural Language Processing", 50), ("Big Data Analytics", 50)],
            "electives": ["Robotics", "Computer Vision"]},
    }},
    "cyber": {"code": "CY", "sems": {
        1: {"year": 26, "sections": ["A", "B"], "per_section": 20,
            "subjects": [("Calculus and Linear Algebra", 50), ("Engineering Chemistry", 50),
                         ("Principles of Programming Using C", 50), ("Basic Electronics", 50)],
            "electives": []},
        3: {"year": 25, "sections": ["A", "B"], "per_section": 20,
            "subjects": [("Data Structures", 50), ("Number Theory", 50), ("Digital Logic", 50),
                         ("Java Programming", 50)],
            "electives": []},
        5: {"year": 24, "sections": ["A", "B"], "per_section": 18,
            "subjects": [("Cryptography", 50), ("Network Security", 50), ("Operating Systems", 50)],
            "electives": ["Ethical Hacking", "Cyber Law"]},
    }},
}

N_SLOTS = 48


def plain(cell):
    cell.font = Font(name="Calibri", size=11, italic=False, color="000000")


def put(ws, r, c, v):
    cell = ws.cell(r, c)
    cell.value = v
    plain(cell)


def make_people(rng, branch, sem, info):
    people = []
    n = 0
    used = set()
    for sec in info["sections"]:
        for _ in range(info["per_section"]):
            n += 1
            while True:
                name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                if name not in used:
                    used.add(name)
                    break
            usn = f"1MS{info['year']:02d}{BRANCHES[branch]['code']}{n:03d}"
            ability = min(0.95, max(0.15, rng.gauss(0.56, 0.17)))
            people.append({"usn": usn, "name": name, "section": sec, "ability": ability})
    return people


def mark(rng, ability, mx, hard):
    v = round(mx * min(1.0, max(0.0, rng.gauss(ability - hard, 0.08))))
    return v


def section_grids(rng, sections):
    """Each section: about 30 busy (E) periods. A few periods are free for ALL sections."""
    common_free = set(rng.sample(range(N_SLOTS), 14))
    grids = {}
    for sec in sections:
        g = []
        for s in range(N_SLOTS):
            day, period = divmod(s, 8)
            if s in common_free or (day == 5 and period >= 4):
                g.append("F")
            else:
                g.append("E" if rng.random() < 0.82 else "F")
        grids[sec] = "".join(g)
    return grids


def teacher_grid(rng, sec_grids, n_r, avoid=()):
    all_free = [s for s in range(N_SLOTS) if all(g[s] == "F" for g in sec_grids.values()) and s not in avoid]
    r = set(rng.sample(all_free, min(n_r, len(all_free))))
    g = []
    for s in range(N_SLOTS):
        if s in r:
            g.append("R")
        else:
            g.append("E" if rng.random() < 0.35 else "F")
    return "".join(g), r


def build_branch(branch, seed):
    rng = random.Random(seed)
    folder = os.path.join(OUT, branch)
    os.makedirs(folder, exist_ok=True)
    marks_wb = openpyxl.load_workbook(os.path.join(TEMPLATES, "student_marks_template.xlsx"))
    marks_wb_12 = openpyxl.load_workbook(os.path.join(TEMPLATES, "student_marks_template.xlsx"))
    fac_wb = openpyxl.load_workbook(os.path.join(TEMPLATES, "faculty_template.xlsx"))
    cls_wb = openpyxl.load_workbook(os.path.join(TEMPLATES, "class_timetable_template.xlsx"))
    teachers = iter(rng.sample(TEACHERS, len(TEACHERS)))
    hard_case_done = False
    for sem, info in BRANCHES[branch]["sems"].items():
        people = make_people(rng, branch, sem, info)
        # ---------- marks ----------
        hardness = {name: rng.uniform(-0.02, 0.10) for name, _ in info["subjects"]}
        hardest = info["subjects"][0][0]
        hardness[hardest] = 0.16  # the first subject is the hard one: many students below the cutoff
        for wb, with_cie3 in ((marks_wb, True), (marks_wb_12, False)):
            ws = wb[f"Sem {sem}"]
            r2 = random.Random(seed * 100 + sem)
            for k, (name, mx) in enumerate(info["subjects"]):
                col = 5 + 3 * k
                ws.cell(1, col).value = name
                for i in range(3):
                    ws.cell(3, col + i).value = mx
            for row, p in enumerate(people, 4):
                put(ws, row, 1, None)
                put(ws, row, 2, p["usn"])
                put(ws, row, 3, p["name"])
                put(ws, row, 4, p["section"])
                for k, (name, mx) in enumerate(info["subjects"]):
                    col = 5 + 3 * k
                    c1 = mark(r2, p["ability"], mx, hardness[name])
                    c2 = mark(r2, p["ability"], mx, hardness[name])
                    # remedial classes help: weak students gain more in CIE 3
                    boost = 0.12 if (c1 + c2) / (2 * mx) < 0.4 else 0.02
                    c3 = mark(r2, p["ability"] + boost, mx, hardness[name])
                    if r2.random() < 0.03:
                        c2 = "AB"  # absent for one CIE: treated as blank, not zero
                    put(ws, row, col, c1)
                    put(ws, row, col + 1, c2)
                    put(ws, row, col + 2, c3 if with_cie3 else None)
            if info["electives"]:
                we = wb[f"Sem {sem} Electives"]
                for i in range(3):
                    we.cell(2, 3 + i).value = 50
                for row, p in enumerate(people, 3):
                    el = info["electives"][row % len(info["electives"])]
                    c1 = mark(r2, p["ability"], 50, 0.05)
                    c2 = mark(r2, p["ability"], 50, 0.05)
                    boost = 0.12 if (c1 + c2) / 100 < 0.4 else 0.02
                    put(we, row, 1, p["usn"])
                    put(we, row, 2, el)
                    put(we, row, 3, c1)
                    put(we, row, 4, c2)
                    put(we, row, 5, mark(r2, p["ability"] + boost, 50, 0.05) if with_cie3 else None)
        # ---------- class timetable ----------
        grids = section_grids(rng, info["sections"])
        ws = cls_wb[f"Sem {sem}"]
        for row, sec in enumerate(info["sections"], 3):
            put(ws, row, 1, sec)
            put(ws, row, 2, f"Room {sem}0{row - 2}")
            for s, v in enumerate(grids[sec]):
                put(ws, row, 3 + s, v)
        # ---------- faculty ----------
        ws = fac_wb[f"Sem {sem}"]
        row = 3
        subjects = [n for n, _ in info["subjects"]] + info["electives"]
        for name in subjects:
            teacher = next(teachers)
            n_r = rng.randint(4, 6)
            if not hard_case_done and sem == min(BRANCHES[branch]["sems"]) and name == subjects[0]:
                n_r = 1  # only one R period: 2 sessions cannot both be placed (shows "Couldn't place")
                hard_case_done = True
            g, _ = teacher_grid(rng, grids, n_r)
            put(ws, row, 1, teacher)
            put(ws, row, 2, name)
            for s, v in enumerate(g):
                put(ws, row, 3 + s, v)
            row += 1
    marks_wb_12.save(os.path.join(folder, "student_marks_cie1_cie2.xlsx"))
    marks_wb.save(os.path.join(folder, "student_marks_all_cies.xlsx"))
    fac_wb.save(os.path.join(folder, "faculty.xlsx"))
    cls_wb.save(os.path.join(folder, "class_timetable.xlsx"))

    # a copy with mistakes, to see the check table on the Uploads page
    bad = openpyxl.load_workbook(os.path.join(folder, "student_marks_cie1_cie2.xlsx"))
    sem = min(BRANCHES[branch]["sems"])
    ws = bad[f"Sem {sem}"]
    ws.cell(14, 6).value = 62            # more than the max of 50
    ws.cell(27, 2).value = ws.cell(27, 2).value[:-2] + "O8"   # letter O instead of zero
    ws.cell(30, 2).value = ws.cell(29, 2).value               # repeated USN
    ws.cell(33, 3).value = None                                # missing name
    bad.save(os.path.join(folder, "student_marks_with_mistakes.xlsx"))


def main():
    if os.path.isdir(OUT):
        for sub in ("aiml", "cyber"):
            shutil.rmtree(os.path.join(OUT, sub), ignore_errors=True)
    build_branch("aiml", 7)
    build_branch("cyber", 11)
    print("Sample files written to", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
