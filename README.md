<p align="center">
  <img src="rise/static/img/rise_icon.png" alt="RISE logo" width="120">
</p>

<h1 align="center">RISE · Remedial Classes</h1>

<p align="center">
  A remedial classes app for the <b>CSE (AI &amp; ML)</b> and <b>CSE (Cyber Security)</b> departments of
  <b>Ramaiah Institute of Technology (RIT), Bengaluru</b>.<br>
  Upload three Excel files and RISE finds the students who need help, builds a clash-free remedial timetable,
  takes attendance and shows whether the classes worked.
</p>

<p align="center">
  <a href="https://github.com/csukaru2007-cmd/RISE_MSRIT/releases/latest/download/RISE.exe"><b>Download RISE.exe</b></a> ·
  <a href="#online-test-copy-for-friends">Online test copy</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#about-me">About me</a>
</p>

![Home page](docs/screenshots/home.png)

<p align="center"><sub>The yellow bar in the screenshots is from the demo with made-up data; the laptop app has no bar.</sub></p>

---

## Contents

1. [What RISE does](#what-rises-does)
2. [The workflow, step by step](#the-workflow-step-by-step)
3. [Screens](#screens)
4. [How it works](#how-it-works) (rules, timetable builder, checks)
5. [Run it on the coordinator's laptop (Windows)](#run-it-on-the-coordinators-laptop-windows)
6. [Run it from the code (any computer)](#run-it-from-the-code-any-computer)
7. [Online test copy for friends](#online-test-copy-for-friends)
8. [Data, privacy and backups](#data-privacy-and-backups)
9. [Testing](#testing)
10. [Project structure](#project-structure)
11. [Design decisions](#design-decisions)
12. [Waiting list (later)](#waiting-list-later)
13. [About me](#about-me)
14. [Credits](#credits)

---

<a id="what-rises-does"></a>
## 1. What RISE does

| Step | What the coordinator does | What RISE does |
|---|---|---|
| **Upload** | Fills the 3 Excel templates (student marks, faculty, class timetable) and drops them in | Checks every row, lists mistakes with sheet + row + column, saves only after **Confirm and save** |
| **Pick students** | Reviews the list, ticks or unticks, adds students or subjects by hand | Picks everyone below the cutoff using the semester's rule, then saves each student's **previous %** (their score right now) on **Confirm remedial list** |
| **Combine** | Ticks the subjects both branches have that should be one class | Shows what can be combined (same teacher, pick 1 teacher, too many, only in one branch) and rebuilds both timetables |
| **Timetable** | Presses **Make timetable**, moves classes if needed, presses **Submit for check**, then **Save** | Builds the week for every branch and semester of the term at once, only in free periods, with no teacher ever booked twice, and checks 6 rules |
| **Attendance** | Opens the day, unticks absent students, saves | Keeps each student's attendance % |
| **Results** | Picks a semester / section / subject | Shows stats, the **CIE 3 improvement check**, charts, weakest subjects and an **Excel report** |

There is **no login and no password**: RISE runs only on the coordinator's own laptop and opens straight to Home.

---

<a id="the-workflow-step-by-step"></a>
## 2. The workflow, step by step

```
 Settings (once a term)          Uploads                 Students                  Timetable                    Attendance         Home
 ─────────────────────          ─────────               ──────────               ───────────                  ────────────       ──────
 Odd / Even term        ──►  Student marks    ──►  Rule picks students  ──►  Make timetable          ──►  Tick who came   ──►  Results and reports
 Rule + cutoff per sem       Faculty (E/F/R)       + add / remove by hand     Move class / change room       every class day      CIE 3 vs previous %
 Class size, sessions        Class timetable       Confirm remedial list      Submit for check (6 rules)                         Charts per semester
 Remedial start date         Check → Confirm         (previous % saved)       Save timetable                                     Excel report
                                                                              Student lists + timetable (Excel)
```

1. **Settings.** Choose the current term (Odd = Sem 1, 3, 5, 7 · Even = Sem 2, 4, 6, 8), the rule and cutoff for each semester, class sizes and the remedial start date.
2. **Uploads.** Download each template, fill it, drop it back. Fix the errors RISE lists, or save only the correct rows.
3. **Students.** For each semester and subject, check the picked students, add anyone by hand, then **Confirm remedial list**.
4. **Combine (optional).** Press **⇄ Combine** beside the branches, tick the shared subjects to teach as one class, pick one teacher where the branches have different ones, then **Save and rebuild both timetables**.
5. **Timetable.** **Make timetable** → fix anything in *Couldn't place* → **Submit for check** → when every line is green, **Save timetable**. Download the student lists and the timetables in Excel.
6. **Attendance.** Every class day, mark who came. Mark cancelled classes and holidays so they don't count.
7. **After CIE 3.** Upload the marks file again. Home shows who **crossed the cutoff**, who **improved but is still below**, and who **did not change**, split by attendance.

---

<a id="screens"></a>
## 3. Screens

| Uploads | Students |
|---|---|
| ![Uploads](docs/screenshots/uploads.png) | ![Students](docs/screenshots/students.png) |

| Timetable | Attendance |
|---|---|
| ![Timetable](docs/screenshots/timetable.png) | ![Attendance](docs/screenshots/attendance.png) |

| Combine branches | Settings |
|---|---|
| ![Combine](docs/screenshots/combine.png) | ![Settings](docs/screenshots/settings.png) |

*All names and marks in the screenshots are fake sample data.*

**Every page** has the top bar (Ramaiah logo, RISE, Home · Uploads · Students · Timetable · Attendance, and the Settings gear), the page title, the **branch switch** (CSE (AI & ML) | CSE (Cyber Security) | **⇄ Combine**) and the **term badge**.

### Home
- **Next step** banner that always tells the coordinator what to do now.
- **Today's remedial classes**, each with *Mark attendance*.
- **Shortcuts:** Upload Excel files, Make timetable, Download reports, Settings.
- **Results and reports:** Semester / Section / Subject filters and 5 stat cards (Students, Below cutoff, In remedial, Attendance, Improved).
- **Improvement check (CIE 3 only).**
- **Charts and weakest subjects** appear only when **one semester** is picked. With *All*, it says “Pick a semester to see the charts”.
- **Download report (Excel):** *All* gives one sheet per semester; a picked semester gives only its sheet.

### Uploads
Three cards (Student marks, Faculty, Class timetable). Each has *Download template*, a drop box and a status line. After a file is dropped, a check table lists every problem **before anything is saved**, with *Cancel* and *Confirm and save*.

### Students
- Two tabs: **Remedial students** and **Faculty preview** (each teacher's E/F/R week). In Faculty preview, tap a period to change it (E → F → R), then **Save changes**; E / F can be copied to the same teacher's other rows.
- Semester and subject pickers, the rule chip, a yellow warning when the chosen CIE hasn't happened yet.
- “N selected of M”, *Select all*, *Clear all*, *+ Add student*, *+ Add subject*.
- **+ Add student**: tick students by section, or **type a new student** who is not in the marks file (name, USN, section and optional CIE marks).
- Lists are **confirmed automatically** when the marks file is saved on Uploads (the rule's picks, with each student's previous %). A later upload, e.g. after CIE 3, keeps the confirmed lists. To change one, tick or untick students and press **Save changes**.

### Timetable
- **Make timetable** (yellow) and **Download all (Excel)**, with a progress line.
- One **tab per semester** with a Mon–Sat × P1–P8 grid. Click a class to move it or change its room. A clash turns it **red**.
- **Sessions per week** (− / +, 1 or 2) and **Reschedule**.
- **Couldn't place:** *Pick a slot*, *Ask teacher for R periods* (a ready message to copy), *Reduce to 1*, *Give to teacher directly*.
- **Teacher to handle directly** list.
- **Submit for check** shows the checklist; **Save timetable** stays off until it is all green.
- **Student lists (Excel)** (by subject, by teacher, by section, whole semester, each student) and **Download Sem N timetable (Excel)**, both with a **Branch** column.
- A combined class shows a yellow **Combined** tag in each branch's grid; moving it moves it in both branches.

### Combine branches
- Opened with **⇄ Combine** in the branch switch. One tab per semester.
- Each subject that both branches have: the teacher(s) and remedial count in each branch, the total and a status: **Can combine · same teacher**, **Can combine · pick 1 teacher**, **Too many: N is over 40**, or **Only in one branch**.
- A tick box appears only where combining is possible. Nothing is combined unless the coordinator ticks it.
- **Save and rebuild both timetables** (yellow) saves the ticks and rebuilds every branch's timetable together.
- **Teachers in more than one branch or semester**: each one's remedial classes this week and whether anything clashes.
- Attendance for a combined class is marked once, in one card with both branches' students.

### Attendance
Date picker (an earlier date can be used to mark a missed day), the day's classes, everyone ticked present by default with each student's attendance %, *Class cancelled*, *Whole day is a holiday* and *Save attendance*.

### Settings
Current term (switching asks whether to delete last term's data), rule + cutoff per semester (typed in marks: *Cutoff [12] out of [30] marks = 40%*), class sizes and sessions, remedial start date, good-attendance level, the combine limit (default 40), branches (+ Add branch, **Remove**: at once if the branch has no data, otherwise a warning naming what will be deleted and typing DELETE; the last branch can't be removed), **Backup** (*Download backup* / *Restore from backup*) and the **Danger zone** (*Delete last term's data*, needs typing DELETE).

---

<a id="how-it-works"></a>
## 4. How it works

### 4.1 The three Excel files
The templates are in [`rise/xlsx_templates/`](rise/xlsx_templates) and can be downloaded from the Uploads page.

| File | One row per | Columns |
|---|---|---|
| **Student marks** | student (sheet *Sem N*) | Roll No, USN, Name, Section, then for each subject CIE 1, CIE 2, CIE 3. Row 3 holds each CIE's max marks. Electives go in *Sem N Electives* (USN, Elective name, CIE 1–3). |
| **Faculty** | teacher + subject (sheet *Sem N*) | Teacher name, Subject, then 48 cells (Mon–Sat × P1–P8): **E** engaged, **F** free, **R** free for remedial. Blank = F. |
| **Class timetable** | section (sheet *Sem N*) | Section, Classroom, then 48 cells: **E** has a class, **F** free. Blank = F. |

- **Subject names** link the marks file and the faculty file. **Sections** link the marks file and the class timetable.
- Grey italic **sample rows** in the templates are skipped automatically.
- Subject blocks still called “Subject N”, empty sheets and sheets of the other term are skipped with a note.
- “AB” (absent) is read as a blank mark.
- The key for a student is **USN + semester**: uploading again updates marks instead of making duplicates. The joining year can be read from the USN (1MS**26**EC001 → 2026).
- **Roll No** is 1..N in alphabetical order inside each semester, for display only.

### 4.2 Who needs remedial classes
1. Each CIE is turned into a **% of its own max** first (a CIE out of 30 and one out of 50 are compared fairly).
2. **Blank marks are skipped, never counted as zero.**
3. The semester's rule gives one score per student per subject:

| Rule | Score |
|---|---|
| Average of all 3 CIEs | average of the CIEs that have happened |
| Best 2 of 3 CIEs | average of the best two (or the only one so far) |
| CIE 1 only / CIE 2 only / CIE 3 only | that CIE (a yellow warning shows if it hasn't happened yet) |

4. Score **below the cutoff** → picked. The cutoff is **typed in marks** in Settings, e.g. *Cutoff 12 out of 30 marks = 40%*. “Out of” starts as the max used most in that semester's marks file and can be changed. RISE keeps it as a %, so the same 40% is used for a subject with another max (12 of 30, 20 of 50). The rule chip reads *Best 2 of 3 CIEs below 12 of 30 (40%)*. The coordinator can untick anyone or add anyone by hand.
5. **Confirm remedial list** saves each student's score at that moment as their **previous %**.

### 4.3 The CIE 3 improvement check
After CIE 3, RISE compares each remedial student's **CIE 3 %** with their **previous %**:

| Result | Meaning |
|---|---|
| **Crossed the cutoff** | CIE 3 % is at or above the cutoff |
| **Improved, still below** | better than the previous % but still below the cutoff |
| **No change or dropped** | not better than the previous % |

Each result is split into **attendance ≥ 75 %** and **below 75 %** (the level can be changed in Settings), so it is easy to see whether coming to the classes helped.

### 4.4 The timetable builder
1. All picked students of one subject form **one class across sections**.
   - Fewer than the **minimum** (default 3) → no class; the subject goes to **Teacher to handle directly**.
   - More than the **maximum** (default 40) → split into groups, **keeping each section together**.
2. Sessions per week: **2 from 16 students**, otherwise 1 (min 1, max 2, changeable per subject).
3. A class can only go in a period where **the subject's teacher marked R** and **every section of its students is F**.
4. Placing: **hardest groups first** (fewest possible periods), no teacher or student in two places, a group meets **at most once a day**, the **least busy day** is preferred. **300 different orders** are tried and the best result is kept.
5. **Room:** the classroom of one of the students' sections, or the next free section's room if that one is taken.
6. **All branches and semesters of the term are built together**, so there is **one week per teacher**. The same teacher name in two files means the same person, and a period counts as R only if the teacher has no E for it in **any** faculty file. A teacher, a room or a student is never in two places.
7. **Combined classes** (ticked on the Combine page): both branches' students of a subject in one class, if the total is at most the **combine limit** (default 40). The class needs a period where the chosen teacher has R and every section of both branches is free.
8. Anything that can't be placed is listed with the reason, and with ways to fix it.

### 4.5 Submit for check: the 6 rules
- ✓ No teacher is booked twice
- ✓ No student is booked twice
- ✓ Every class is in the teacher's R period, with all its sections free
- ✓ No room is used twice at the same time
- ✓ Every subject has all its sessions
- ✓ The teacher-to-handle-directly list is complete

The check covers **every branch** at once, and **Save timetable** only works when all six are green. Any later change (moving a class, a new list, a new faculty file) sends it back for a new check.

### 4.6 College day
| P1 | P2 | break | P3 | P4 | P5 | P6 | P7 | P8 |
|---|---|---|---|---|---|---|---|---|
| 9:00–9:55 | 9:55–10:50 | 10:50–11:05 | 11:05–12:00 | 12:00–12:50 | 12:50–1:45 | 1:45–2:40 | 2:40–3:35 | 3:35–4:30 |

Lunch is P4 or P5 (whichever is free in the class timetable).

---

<a id="run-it-on-the-coordinators-laptop-windows"></a>
## 5. Run it on the coordinator's laptop (Windows)

1. **[Download RISE.exe](https://github.com/csukaru2007-cmd/RISE_MSRIT/releases/latest/download/RISE.exe)** (the newest version, from **[Releases](../../releases)**). No GitHub account is needed.
2. Put `RISE.exe` anywhere (for example on the Desktop) and double-click it.
3. A black window opens and RISE opens in the browser by itself. **Keep the black window open** while using RISE; close it to stop.
4. The data is kept in `C:\Users\<name>\RISE_data\`, **not** next to the .exe, so replacing the .exe with a newer version keeps everything.

> Windows may say “Windows protected your PC” the first time, because the .exe is not signed. Click **More info → Run anyway**.

The .exe is built on GitHub's own Windows computers by [`.github/workflows/build-exe.yml`](.github/workflows/build-exe.yml): it runs all the tests, builds the .exe with PyInstaller (with the RISE logo as its icon), starts it once to make sure it opens, and uploads it.

---

<a id="run-it-from-the-code-any-computer"></a>
### On the lab PC for teachers (server mode)

`python run.py --server` runs the whole of RISE on one PC for everyone on the college network (port 8080):
the coordinator signs in with a password, teachers sign in with their name and a PIN and mark attendance for
their own classes, and a backup is saved every day. Steps, start-with-Windows and backup: [docs/LAB_PC_SETUP.md](docs/LAB_PC_SETUP.md).
RISE.exe without `--server` is unchanged (no password).

## 6. Run it from the code (any computer)

Needs Python 3.10 or newer.

```bash
git clone https://github.com/csukaru2007-cmd/RISE_MSRIT.git
cd RISE_MSRIT
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python run.py
```

RISE opens at `http://127.0.0.1:5050/`.

| Setting | What it does |
|---|---|
| `RISE_DATA_DIR` | folder for the database (default `~/RISE_data`) |
| `RISE_PORT` | port number (default 5050, or the next free one) |
| `RISE_DEMO=1` | demo mode: banner, fake sample data, *Reset demo* button |

To try it with fake data on your own computer: `RISE_DEMO=1 RISE_DATA_DIR=./demo_data python run.py`.

---

<a id="online-test-copy-for-friends"></a>
## 7. Online test copy for friends

The online test copy runs on **PythonAnywhere** (free) at **https://whitehat2007.pythonanywhere.com**. It **starts empty, exactly like the final app**, with no data filled in. A yellow *Test website* bar at the top has **Reset (empty everything)** to clear it after testing (the bar is only on the online copy, never in the laptop app). Testers download the templates on the Uploads page (or use the **fake** files in [`sample_data/`](sample_data)) and upload them. There is no login, so anyone with the link sees what was uploaded: **never upload real student data there**.

(Demo mode with pre-filled fake data still exists for trying RISE on your own computer: start it with `RISE_DEMO=1`.)

Step-by-step setup: **[docs/DEPLOY_PYTHONANYWHERE.md](docs/DEPLOY_PYTHONANYWHERE.md)**.

---

<a id="data-privacy-and-backups"></a>
## 8. Data, privacy and backups

- **Real student data never goes to GitHub.** `.gitignore` blocks every Excel file except the empty templates and the fake `sample_data/`, and blocks the database and backup files.
- All data is in **one SQLite file** (`rise.db`) in the data folder, outside the code folder.
- **Download backup** (Settings) saves one `.rise` file with everything: students, marks, remedial lists with previous %, timetables, attendance and settings. Keep it on a pen drive or Google Drive.
- **Restore from backup** puts everything back exactly as it was in that file, on the same laptop or a new one. A file that is not a RISE backup is refused and nothing changes.
- **Delete last term's data** (Settings → Danger zone) clears the other term's semesters. Switching the term also asks.

---

<a id="testing"></a>
## 9. Testing

```bash
pip install pytest
python -m pytest -q
```

[`tests/test_flow.py`](tests/test_flow.py) runs the whole flow with the fake sample files, through the real pages and buttons:

- every page opens, empty and full; the three templates download;
- upload checks: mark over the max, USN with the letter O instead of zero, repeated USN, blank name, wrong file in the wrong box; nothing is saved before *Confirm and save*; the correct rows are saved;
- Roll No is alphabetical; score rules (blank ≠ zero, best 2, CIE not happened);
- confirm lists → previous % saved for everyone;
- timetable: every class is in an R period with its sections free, no teacher / student / room double-booked, once a day per group, min/max class size and section-keeping split, *Couldn't place* reported, *Reduce to 1* and *Give to teacher directly* work, Save refused before the check, a moved class makes the check fail;
- every Excel download opens (timetables, the 5 student-list sheets, the report with one sheet per semester or one sheet);
- attendance save, class cancelled, class back on;
- CIE 3 upload keeps the previous % and fills the improvement check; charts only for one semester;
- Settings: rule warning, term switch with delete, backup → restore, a bad backup file is refused, add branch, branches are kept apart;
- **combine:** statuses (pick 1 teacher, too many, only in one branch), no tick box when it can't be combined, a ticked subject becomes one class in both branches at the same time, room and teacher, the combine limit, moving a combined class moves both, downloads have a Branch column, attendance is saved to both branches;
- **one week per teacher:** a teacher in both branches is never booked twice and never placed in a period she has E in any file;
- **remove a branch:** no data → removed at once; with data → warning + DELETE; the last branch can't be removed;
- **cutoff in marks:** “out of” auto-fills from the marks file, 12 of 30 is saved as 40%, the rule chip shows “below 12 of 30 (40%)”;
- the online copy's WSGI file does not switch on demo data;
- demo mode seeds both branches with a saved timetable and attendance, and *Reset demo* works.

Fake sample files are made from the real templates by [`tools/make_sample_data.py`](tools/make_sample_data.py) (every name, including the “Dr. Test …” teachers, is made up).

---

<a id="project-structure"></a>
## 10. Project structure

```
RISE_MSRIT/
├── run.py                     start RISE (opens the browser)
├── requirements.txt
├── rise/
│   ├── __init__.py            app setup
│   ├── config.py              periods, days, terms, rules, default settings, data folder
│   ├── db.py                  SQLite tables, settings, delete term data, remove a branch
│   ├── excel_import.py        read + check the 3 Excel files, save after Confirm
│   ├── selection.py           scores, rules, remedial list, previous %
│   ├── scheduler.py           timetable builder (all branches, combined classes), clashes, checks
│   ├── attendance.py          marking, cancelled/holiday, attendance %
│   ├── reports.py             stats, CIE 3 check, charts, weakest subjects
│   ├── excel_export.py        timetable, student lists and report downloads
│   ├── views.py               every page and button
│   ├── demo.py                demo mode (RISE_DEMO=1) fake data
│   ├── templates/             HTML pages (Jinja)
│   ├── static/                CSS, JS, fonts, logos
│   └── xlsx_templates/        the 3 empty Excel templates
├── sample_data/               FAKE Excel files for testing
├── tools/make_sample_data.py  makes the fake files from the templates
├── tests/test_flow.py         end-to-end tests
├── deploy/pythonanywhere_wsgi.py
├── packaging/rise.ico         .exe icon
├── docs/                      screenshots, PythonAnywhere steps
└── .github/workflows/build-exe.yml
```

---

<a id="design-decisions"></a>
## 11. Design decisions

| Decision | Why |
|---|---|
| **Python + Flask** with hand-written HTML/CSS (not Streamlit) | to match the UPSOLVE look exactly: pill nav, white cards with a blue lift shadow, one yellow main button per screen |
| **SQLite**, one file | nothing to install, easy to back up and restore |
| **Runs on the laptop as a .exe**, no login | student marks stay on the coordinator's laptop; only she uses it |
| **Excel in and out** | teachers already work in Excel; all downloads are Excel |
| **Fonts bundled**, charts in plain HTML/CSS | works with no internet |
| **Three separate uploads** | marks change after each CIE; faculty and class timetables change less often |
| **R periods** chosen by teachers | remedial classes go only where the teacher has agreed to take them |
| **Previous % saved at Confirm** | lets RISE show later whether the remedial classes helped |
| **Submit for check before Save** | a saved timetable is always clash-free |
| **One timetable for all branches** | a teacher who teaches in both branches has one week; combined classes need both branches built together |
| **Combining is ticked by hand**, never automatic | the coordinator decides which shared subjects become one class |
| **Cutoff typed in marks, kept as a %** | teachers think in marks (12 of 30); a % works for every max |

---

<a id="waiting-list-later"></a>
## 12. Waiting list (later)

- **HoD online view** (“Send to HoD”): a view-only copy the HoD can open from anywhere. Planned, not built yet.

---

<a id="about-me"></a>
## About me

**Sucaru C** · ECE, 1st semester · Ramaiah Institute of Technology
Guided by **Dr. Rajeshwari S**

- **Core idea, workflow design, every decision, and the verification and final checking** were done by me: the three Excel templates, the selection rules, the R-period idea for the timetable, the previous % and CIE 3 check, the screens and the order of the steps.
- **The code was written with [Claude Code](https://claude.ai/code)** (Anthropic's AI coding assistant), following my workflow document and screen designs, and tested against my templates.

---

<a id="credits"></a>
## Credits

- Fonts: [Baloo 2](https://fonts.google.com/specimen/Baloo+2) and [Nunito](https://fonts.google.com/specimen/Nunito), SIL Open Font License (licences in `rise/static/fonts/`).
- Built with [Flask](https://flask.palletsprojects.com/), [openpyxl](https://openpyxl.readthedocs.io/), [Waitress](https://docs.pylonsproject.org/projects/waitress/) and [PyInstaller](https://pyinstaller.org/).
- The Ramaiah Institute of Technology name and logo belong to the institute and are used here for this college project.
