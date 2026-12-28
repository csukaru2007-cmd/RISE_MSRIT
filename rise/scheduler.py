"""The remedial timetable builder and the Submit-for-check rules.

Idea (from the workflow doc):
* All weak students of one subject form one class, across sections.
  Fewer than the minimum: no class, the teacher handles them directly.
  More than the maximum: split into groups, keeping each section together.
* A subject taught in two branches can be combined into one class (ticked on
  the Combine page) when both branches together fit in the combine limit.
* A class can only go in a period where the subject's teacher marked R (and
  has no E in any faculty file of any branch) and every section of its
  students is F (free) in the class timetable.
* All branches and semesters of the term are built together, so a teacher,
  a room or a student is never in two places.
* Hardest groups are placed first, a group meets at most once a day, quieter
  days are preferred, and many orders are tried; the best result is kept.
"""
import datetime as dt
import json
import random
from collections import defaultdict

from . import config

TRIES = 300
KEY = "ALL"  # one timetable for the whole term, all branches
NO_ROOM = "Room to be fixed"  # a class with no classroom yet: she types one on the Timetable page


# ------------------------------------------------------------------ helpers

def _sessions_wanted(n_students, settings, overrides, subject_ids):
    for sid in subject_ids:
        o = overrides.get(str(sid))
        if o in (1, 2):
            return o
    return 2 if n_students >= settings["two_sessions_from"] else 1


def _split_by_sections(students_by_section, max_size):
    """Pack whole sections into groups of at most max_size students."""
    groups, current, size = [], [], 0
    for sec in sorted(students_by_section):
        n = len(students_by_section[sec])
        if current and size + n > max_size:
            groups.append(current)
            current, size = [], 0
        current.append(sec)
        size += n
    if current:
        groups.append(current)
    return groups


def short_branch(branch):
    return branch.replace("CSE (", "").replace(")", "").replace("Cyber Security", "Cyber")


def sec_label(branch, sec, combined):
    """Section name as shown: 'A', or 'AI & ML A' inside a combined class."""
    return f"{short_branch(branch)} {sec}" if combined else sec


def teacher_engaged(conn, sems):
    """{teacher (lower): set of slots} where the teacher has E in ANY faculty file of the term."""
    q = ",".join("?" * len(sems))
    busy = defaultdict(set)
    for r in conn.execute(f"SELECT teacher, grid FROM faculty WHERE sem IN ({q})", list(sems)):
        for i, v in enumerate(r["grid"]):
            if v == "E":
                busy[r["teacher"].strip().lower()].add(i)
    return busy


def combined_choices(settings):
    """{(sem, subject name lower): chosen teacher or ''} from the Combine page."""
    return {(int(c["sem"]), c["subject"].strip().lower()): c.get("teacher", "")
            for c in settings.get("combined", [])}


def confirmed_students(conn, subject_id):
    return conn.execute(
        "SELECT st.id, st.section, st.name FROM remedial r JOIN students st ON st.id = r.student_id "
        "WHERE r.subject_id=? ORDER BY st.section, st.roll", (subject_id,)).fetchall()


def combine_candidates(conn, branches, sem, settings):
    """Subjects of this semester and how they could be combined across branches."""
    by_name = defaultdict(dict)
    for b in branches:
        for s in conn.execute("SELECT * FROM subjects WHERE branch=? AND sem=?", (b, sem)):
            by_name[s["name"].strip().lower()][b] = s
    chosen = combined_choices(settings)
    out = []
    for key, per in sorted(by_name.items()):
        name = next(iter(per.values()))["name"]
        counts, teachers = {}, {}
        for b, s in per.items():
            counts[b] = len(confirmed_students(conn, s["id"]))
            teachers[b] = sorted({r["teacher"] for r in conn.execute(
                "SELECT teacher FROM faculty WHERE branch=? AND sem=? AND lower(trim(subject))=?", (b, sem, key))})
        total = sum(counts.values())
        all_teachers = sorted({t for ts in teachers.values() for t in ts})
        if len(per) < 2:
            status, ok = f"Only in {next(iter(per))}", False
        elif any(counts[b] == 0 for b in per):
            status, ok = "No confirmed remedial students in one branch", False
        elif total > settings["combine_limit"]:
            status, ok = f"Too many: {total} is over {settings['combine_limit']}", False
        elif not all_teachers:
            status, ok = "No teacher in the faculty files", False
        elif len(all_teachers) > 1:
            status, ok = "Can combine · pick 1 teacher", True
        else:
            status, ok = "Can combine · same teacher", True
        out.append({"key": key, "name": name, "branches": per, "counts": counts, "teachers": teachers,
                    "all_teachers": all_teachers, "total": total, "status": status, "ok": ok,
                    "ticked": (sem, key) in chosen and ok, "chosen_teacher": chosen.get((sem, key), "")})
    return out


# ------------------------------------------------------------------ groups

def build_groups(conn, branches, sems, settings, overrides):
    """Turn the confirmed remedial lists of every branch into class groups.

    Returns (groups, direct, problems)."""
    groups, direct, problems = [], [], []
    chosen = combined_choices(settings)
    bq = ",".join("?" * len(branches))
    for sem in sems:
        sections = {(r["branch"], r["section"]): r for r in conn.execute(
            f"SELECT * FROM sections WHERE sem=? AND branch IN ({bq})", (sem, *branches))}
        faculty = defaultdict(list)
        for r in conn.execute("SELECT * FROM faculty WHERE sem=?", (sem,)):
            faculty[(r["branch"], r["subject"].strip().lower())].append(r)
        by_name = defaultdict(list)
        for b in branches:
            for sub in conn.execute(
                    "SELECT DISTINCT s.* FROM subjects s JOIN remedial r ON r.subject_id = s.id "
                    "WHERE s.branch=? AND s.sem=? ORDER BY s.name", (b, sem)):
                by_name[sub["name"].strip().lower()].append(sub)
        units = []  # each unit = the subjects taught as one class (2 when combined)
        for key, subs in sorted(by_name.items()):
            total = sum(len(confirmed_students(conn, s["id"])) for s in subs)
            if len(subs) > 1 and (sem, key) in chosen and total <= settings["combine_limit"]:
                units.append((subs, chosen[(sem, key)]))
            else:
                units.extend(([s], "") for s in subs)
        for subs, chosen_teacher in units:
            combined = len(subs) > 1
            name = subs[0]["name"]
            parts = [{"branch": s["branch"], "subject_id": s["id"],
                      "students": [(x["id"], x["section"]) for x in confirmed_students(conn, s["id"])]}
                     for s in subs]
            n = sum(len(p["students"]) for p in parts)
            if not n:
                continue
            teachers = [t for s in subs for t in faculty.get((s["branch"], name.strip().lower()), [])]
            if chosen_teacher:
                teachers = [t for t in teachers if t["teacher"] == chosen_teacher] or teachers
            branches_here = [s["branch"] for s in subs]
            base = {"sem": sem, "branches": branches_here, "subject_ids": [s["id"] for s in subs],
                    "subject": name, "combined": combined}
            if n < settings["min_size"]:
                direct.append({**base, "teacher": ", ".join(sorted({t["teacher"] for t in teachers})) or "—",
                               "students": n,
                               "why": f"Only {n} student{'s' if n != 1 else ''} (minimum is {settings['min_size']})"})
                continue
            if not teachers:
                problems.append({**base, "why": "No teacher for this subject in the faculty file "
                                                "(the name must match the marks file exactly)"})
                continue
            by_sec = defaultdict(list)
            for p in parts:
                for sid, sec in p["students"]:
                    by_sec[(p["branch"], sec)].append(sid)
            missing = sorted(sec_label(b, s, combined) for b, s in by_sec if (b, s) not in sections)
            if missing:
                problems.append({**base, "why": f"Section {', '.join(missing)} is not in the class timetable file"})
                continue
            split = _split_by_sections(by_sec, settings["max_size"]) if n > settings["max_size"] else [sorted(by_sec)]
            want = _sessions_wanted(n, settings, overrides, base["subject_ids"])
            uniq_teachers = {}
            for t in teachers:
                uniq_teachers.setdefault(t["teacher"], t["grid"])
            for gi, secs in enumerate(split, 1):
                group_parts = []
                for p in parts:
                    secs_b = sorted(s for b, s in secs if b == p["branch"])
                    if secs_b:
                        group_parts.append({"branch": p["branch"], "subject_id": p["subject_id"], "sections": secs_b,
                                            "students": [sid for s in secs_b for sid in by_sec[(p["branch"], s)]]})
                groups.append({
                    **base, "key": f"{'C' if combined else 'S'}:{sem}:{'+'.join(map(str, base['subject_ids']))}:{gi}",
                    "label": name if len(split) == 1 else f"{name} · Group {gi}", "parts": group_parts,
                    "students": [sid for gp in group_parts for sid in gp["students"]],
                    "teachers": [{"name": k, "grid": v} for k, v in uniq_teachers.items()],
                    "section_grids": {bs: sections[bs]["grid"] for bs in secs},
                    "rooms": [sections[bs]["classroom"] for bs in secs],
                    "all_rooms": [(bs, sections[bs]["classroom"], sections[bs]["grid"])
                                  for bs in sorted(sections) if bs[0] in branches_here],
                    "want": want,
                })
    return groups, direct, problems


def candidate_slots(group, engaged):
    """(slot, teacher) pairs: teacher has R (and no E anywhere) and every section is free."""
    out = []
    for slot in range(config.N_SLOTS):
        if any(g[slot] != "F" for g in group["section_grids"].values()):
            continue
        for t in group["teachers"]:
            if t["grid"][slot] == "R" and slot not in engaged.get(t["name"].strip().lower(), ()):
                out.append((slot, t["name"]))
    return out


# ------------------------------------------------------------------ placing

def _pick_room(group, slot, rooms_used):
    for room in group["rooms"]:
        if (room.lower(), slot) not in rooms_used:
            return room
    for _bs, room, grid in group["all_rooms"]:
        if grid[slot] == "F" and (room.lower(), slot) not in rooms_used:
            return room
    return NO_ROOM


def _attempt(groups, cands, rng, randomize):
    teacher_busy, room_busy, student_busy = set(), set(), set()
    day_load = defaultdict(int)  # (sem, day) -> sessions
    placed, unplaced = [], []

    def hardness(g):
        return len(cands[g["key"]]) / max(g["want"], 1)
    order = sorted(groups, key=lambda g: (hardness(g), -len(g["students"])))
    if randomize:
        order = sorted(order, key=lambda g: hardness(g) * rng.uniform(0.6, 1.4))
    for g in order:
        days_used = set()
        for n in range(g["want"]):
            options = []
            for slot, teacher in cands[g["key"]]:
                day = slot // config.N_PERIODS
                if day in days_used or (teacher.lower(), slot) in teacher_busy:
                    continue
                if any((sid, slot) in student_busy for sid in g["students"]):
                    continue
                options.append((day_load[(g["sem"], day)], rng.random() if randomize else slot, slot, teacher))
            if not options:
                unplaced.append({"group": g, "session": n + 1})
                continue
            options.sort()
            _, _, slot, teacher = options[0]
            day, period = divmod(slot, config.N_PERIODS)
            days_used.add(day)
            teacher_busy.add((teacher.lower(), slot))
            for sid in g["students"]:
                student_busy.add((sid, slot))
            room = _pick_room(g, slot, room_busy)
            room_busy.add((room.lower(), slot))
            day_load[(g["sem"], day)] += 1
            placed.append({"group": g, "slot": slot, "day": day, "period": period, "teacher": teacher, "room": room})
    spread = max(day_load.values()) if day_load else 0
    return placed, unplaced, spread


def _why_unplaced(g, cands):
    if not cands[g["key"]]:
        secs = ", ".join(sec_label(b, s, g["combined"]) for b, s in sorted(g["section_grids"]))
        names = ", ".join(t["name"] for t in g["teachers"])
        many = len(g["section_grids"]) > 1
        return f"No period where {names} has R and section{'s' if many else ''} {secs} {'are' if many else 'is'} free"
    days = {s // config.N_PERIODS for s, _ in cands[g["key"]]}
    if len(days) < g["want"]:
        return f"Suitable periods are on only {len(days)} day(s), and a class meets once a day"
    return "Every suitable period clashes with another remedial class (teacher or students)"


def _insert_session(conn, g, part, day, period, teacher, room):
    conn.execute("INSERT INTO sessions(branch, sem, subject_id, group_key, group_label, teacher, students, sections, "
                 "day, period, room, combo) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (part["branch"], g["sem"], part["subject_id"], g["key"], g["label"], teacher,
                  json.dumps(part["students"]), json.dumps(part["sections"]), day, period, room,
                  g["key"] if g["combined"] else None))


def build(conn, branches, sems, settings, overrides, seed=None):
    """Build the remedial timetable for every branch and semester of the term at once."""
    groups, direct, problems = build_groups(conn, branches, sems, settings, overrides)
    engaged = teacher_engaged(conn, sems)
    cands = {g["key"]: candidate_slots(g, engaged) for g in groups}
    rng = random.Random(seed)
    best = None
    for i in range(TRIES if groups else 1):
        placed, unplaced, spread = _attempt(groups, cands, rng, randomize=i > 0)
        rank = (len(unplaced), spread)
        if best is None or rank < best[0]:
            best = (rank, placed, unplaced)
        if not unplaced and spread <= 1:
            break
    _, placed, unplaced = best

    conn.execute(f"DELETE FROM sessions WHERE sem IN ({','.join('?' * len(sems))})", list(sems))
    for p in placed:
        for part in p["group"]["parts"]:
            _insert_session(conn, p["group"], part, p["day"], p["period"], p["teacher"], p["room"])

    def plain(g):
        return {"sem": g["sem"], "branches": g["branches"], "subject_ids": g["subject_ids"], "subject": g["subject"],
                "combined": g["combined"], "group_key": g["key"], "label": g["label"], "want": g["want"],
                "teachers": [t["name"] for t in g["teachers"]], "parts": g["parts"],
                "sections": [sec_label(b, s, g["combined"]) for b, s in sorted(g["section_grids"])],
                "section_keys": [[b, s] for b, s in sorted(g["section_grids"])]}
    unplaced_out = [{**plain(u["group"]), "session": u["session"], "why": _why_unplaced(u["group"], cands)}
                    for u in unplaced]
    unplaced_out += [{**p, "group_key": None, "label": p["subject"], "session": 1, "want": 0, "teachers": [],
                      "parts": [], "sections": [], "section_keys": []} for p in problems]
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute("INSERT INTO timetable_state(branch, status, built_at, unplaced, direct, sessions_override, "
                 "check_result) VALUES (?, 'built', ?, ?, ?, ?, '[]') ON CONFLICT(branch) DO UPDATE SET "
                 "status='built', built_at=excluded.built_at, checked_at=NULL, saved_at=NULL, "
                 "unplaced=excluded.unplaced, direct=excluded.direct, "
                 "sessions_override=excluded.sessions_override, check_result='[]'",
                 (KEY, now, json.dumps(unplaced_out), json.dumps(direct), json.dumps(overrides)))
    conn.commit()
    return {"placed": len({(p["group"]["key"], p["slot"]) for p in placed}), "unplaced": len(unplaced_out),
            "direct": len(direct), "groups": len(groups),
            "combined": len({g["key"] for g in groups if g["combined"]})}


# ------------------------------------------------------------------ state

def state(conn, branch=None):
    """The term's timetable state. With a branch, unplaced/direct lists keep only that branch's items
    (each unplaced item keeps its 'index' in the full list, for the buttons)."""
    row = conn.execute("SELECT * FROM timetable_state WHERE branch=?", (KEY,)).fetchone()
    if row is None:
        return {"status": "none", "unplaced": [], "direct": [], "overrides": {}, "check": [],
                "built_at": None, "checked_at": None, "saved_at": None}
    st = {"status": row["status"], "unplaced": json.loads(row["unplaced"]),
          "direct": json.loads(row["direct"]), "overrides": json.loads(row["sessions_override"]),
          "check": json.loads(row["check_result"]), "built_at": row["built_at"],
          "checked_at": row["checked_at"], "saved_at": row["saved_at"]}
    for i, u in enumerate(st["unplaced"]):
        u["index"] = i
    if branch is not None:
        st["unplaced"] = [u for u in st["unplaced"] if branch in u["branches"]]
        st["direct"] = [d for d in st["direct"] if branch in d["branches"]]
    return st


def _save_lists(conn, unplaced, direct):
    for u in unplaced:
        u.pop("index", None)
    conn.execute("UPDATE timetable_state SET unplaced=?, direct=? WHERE branch=?",
                 (json.dumps(unplaced), json.dumps(direct), KEY))


def mark_edited(conn, branch=None):
    """Any change after a check sends the timetable back to 'built' (Save turns off)."""
    conn.execute("UPDATE timetable_state SET status='built', checked_at=NULL, saved_at=NULL, "
                 "check_result='[]' WHERE branch=?", (KEY,))
    conn.commit()


def sessions(conn, branch=None, sem=None):
    q = "SELECT se.*, su.name AS subject FROM sessions se JOIN subjects su ON su.id = se.subject_id WHERE 1=1"
    args = []
    if branch is not None:
        q += " AND se.branch=?"
        args.append(branch)
    if sem is not None:
        q += " AND se.sem=?"
        args.append(sem)
    out = []
    for r in conn.execute(q + " ORDER BY se.day, se.period, se.group_label", args).fetchall():
        d = dict(r)
        d["students"] = json.loads(r["students"])
        d["sections"] = json.loads(r["sections"])
        d["slot"] = config.slot_index(r["day"], r["period"])
        d["combined"] = bool(r["combo"])
        out.append(d)
    return out


def combined_partners(conn, session):
    """The other branches' rows of a combined class at the same time."""
    if not session.get("combo"):
        return []
    return [s for s in sessions(conn) if s["combo"] == session["combo"] and s["slot"] == session["slot"]
            and s["id"] != session["id"]]


# ------------------------------------------------------------------ checks

def clashes(conn, branch=None):
    """{session_id: [problems]} for the grid: red cells. Looks across every branch."""
    rows = sessions(conn)
    if not rows:
        return {}
    sec_grid = {(r["branch"], r["sem"], r["section"]): r["grid"] for r in conn.execute("SELECT * FROM sections")}
    fac = defaultdict(list)
    for r in conn.execute("SELECT * FROM faculty"):
        fac[(r["sem"], r["teacher"].lower())].append(r["grid"])
    engaged = teacher_engaged(conn, sorted({r["sem"] for r in rows}))
    out = defaultdict(list)
    by_slot = defaultdict(list)
    for s in rows:
        by_slot[s["slot"]].append(s)
    for here in by_slot.values():
        for i, a in enumerate(here):
            for b in here[i + 1:]:
                if a["combo"] and a["combo"] == b["combo"]:
                    continue  # the two branches of one combined class
                if a["teacher"].lower() == b["teacher"].lower():
                    out[a["id"]].append(f"{a['teacher']} also has {b['group_label']} then")
                    out[b["id"]].append(f"{b['teacher']} also has {a['group_label']} then")
                common = set(a["students"]) & set(b["students"])
                if common:
                    out[a["id"]].append(f"{len(common)} student(s) also in {b['group_label']}")
                    out[b["id"]].append(f"{len(common)} student(s) also in {a['group_label']}")
                if a["room"].lower() == b["room"].lower() and a["room"] != NO_ROOM:
                    out[a["id"]].append(f"{a['room']} is also used by {b['group_label']}")
                    out[b["id"]].append(f"{b['room']} is also used by {a['group_label']}")
    for s in rows:
        slot = s["slot"]
        grids = fac.get((s["sem"], s["teacher"].lower()), [])
        if not any(g[slot] == "R" for g in grids) or slot in engaged.get(s["teacher"].lower(), ()):
            out[s["id"]].append(f"Not an R period for {s['teacher']}")
        busy = [sec for sec in s["sections"]
                if sec_grid.get((s["branch"], s["sem"], sec), "F" * config.N_SLOTS)[slot] != "F"]
        if busy:
            out[s["id"]].append(f"Section {', '.join(busy)} has a regular class then")
        if s["room"] == NO_ROOM:
            out[s["id"]].append("No classroom yet: tap the class and type one")
    return dict(out)


def run_check(conn, sems):
    """Submit for check: the six rules, for every branch. Returns the checklist and saves it."""
    st = state(conn)
    rows = [s for s in sessions(conn) if s["sem"] in sems]
    flat = [p for probs in clashes(conn).values() for p in probs]
    teacher_bad = [p for p in flat if " also has " in p]
    student_bad = [p for p in flat if "student(s) also in" in p]
    slot_bad = [p for p in flat if p.startswith("Not an R period") or "has a regular class" in p]
    room_bad = [p for p in flat if " is also used by " in p or p.startswith("No classroom yet")]
    short = [u for u in st["unplaced"] if u["sem"] in sems]
    q = ",".join("?" * len(sems))
    listed = {r["id"]: f"{r['name']} ({r['branch']})" for r in conn.execute(
        f"SELECT DISTINCT s.id, s.name, s.branch FROM subjects s JOIN remedial r ON r.subject_id = s.id "
        f"WHERE s.sem IN ({q})", list(sems))}
    covered = {s["subject_id"] for s in rows} | {sid for d in st["direct"] for sid in d["subject_ids"]} | \
        {sid for u in st["unplaced"] for sid in u["subject_ids"]}  # unplaced ones are already counted above
    left_out = [name for sid, name in listed.items() if sid not in covered]

    def item(ok, good, bad, required=True):
        return {"ok": ok, "text": good if ok else bad, "required": required}

    def n(x):
        return f"{len(x)} clash{'es' if len(x) != 1 else ''}"
    checks = [
        item(not teacher_bad, "No teacher is booked twice", f"A teacher is booked twice ({n(teacher_bad)})"),
        item(not student_bad, "No student is booked twice", f"Students are booked twice ({n(student_bad)})"),
        item(not slot_bad, "Every class is in the teacher's R period, with all its sections free",
             f"{len(slot_bad)} class(es) are outside an R period or clash with a regular class"),
        item(not room_bad, "Every class has a classroom, and no room is used twice at the same time",
             f"{len(room_bad)} classroom problem(s): a room used twice, or a class with no classroom yet"),
        # Optional: the rest of the timetable can be saved; these are handled by hand.
        item(not short, "Every subject has all its sessions",
             f"{len(short)} session(s) couldn't be placed (see Couldn't place). Optional: you can still save, "
             f"and the teacher handles them directly", required=False),
        item(not left_out, "Teacher-to-handle-directly list is complete",
             f"Not in the timetable or the direct list: {', '.join(left_out)}. Optional: you can still save",
             required=False),
    ]
    all_ok = all(c["ok"] for c in checks if c["required"])
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute("UPDATE timetable_state SET status=?, checked_at=?, check_result=? WHERE branch=?",
                 ("checked" if all_ok else "built", now if all_ok else None, json.dumps(checks), KEY))
    conn.commit()
    return all_ok, checks


def save(conn, branch=None):
    if state(conn)["status"] not in ("checked", "saved"):
        return False
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute("UPDATE timetable_state SET status='saved', saved_at=? WHERE branch=?", (now, KEY))
    conn.commit()
    return True


# ------------------------------------------------------------------ hand changes

def move_session(conn, session_id, day, period, room):
    """Move a class (both branches of a combined class move together)."""
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        return
    if row["combo"]:
        conn.execute("UPDATE sessions SET day=?, period=?, room=? WHERE combo=? AND day=? AND period=?",
                     (day, period, room, row["combo"], row["day"], row["period"]))
    else:
        conn.execute("UPDATE sessions SET day=?, period=?, room=? WHERE id=?", (day, period, room, session_id))
    conn.commit()
    mark_edited(conn)


def place_unplaced(conn, index, day, period, room):
    """'Pick a slot' for a class that could not be placed."""
    st = state(conn)
    if not (0 <= index < len(st["unplaced"])):
        return False
    u = st["unplaced"][index]
    if not u.get("group_key"):
        return False
    g = {"sem": u["sem"], "key": u["group_key"], "label": u["label"], "combined": u["combined"]}
    for part in u["parts"]:
        _insert_session(conn, g, part, day, period, u["teachers"][0] if u["teachers"] else "—", room)
    st["unplaced"].pop(index)
    _save_lists(conn, st["unplaced"], st["direct"])
    conn.commit()
    mark_edited(conn)
    return True


def move_to_direct(conn, index):
    """Give an unplaced subject to the teacher to handle directly."""
    st = state(conn)
    if not (0 <= index < len(st["unplaced"])):
        return
    u = st["unplaced"].pop(index)
    ids = set(u["subject_ids"])
    st["unplaced"] = [x for x in st["unplaced"] if not (set(x["subject_ids"]) & ids)]
    q = ",".join("?" * len(ids))
    conn.execute(f"DELETE FROM sessions WHERE subject_id IN ({q})", list(ids))
    n = conn.execute(f"SELECT COUNT(*) FROM remedial WHERE subject_id IN ({q})", list(ids)).fetchone()[0]
    st["direct"].append({"sem": u["sem"], "branches": u["branches"], "subject_ids": u["subject_ids"],
                         "subject": u["subject"], "combined": u["combined"],
                         "teacher": ", ".join(u["teachers"]) or "—", "students": n,
                         "why": "Moved here by hand: " + u["why"]})
    _save_lists(conn, st["unplaced"], st["direct"])
    conn.commit()
    mark_edited(conn)


def teacher_weeks(conn, sems):
    """One line per teacher who teaches in more than one branch or semester: what, when, clashes."""
    q = ",".join("?" * len(sems))
    teaches = defaultdict(set)
    for r in conn.execute(f"SELECT DISTINCT teacher, branch, sem, subject FROM faculty WHERE sem IN ({q})",
                          list(sems)):
        teaches[r["teacher"]].add((r["branch"], r["sem"], r["subject"]))
    rows = sessions(conn)
    cl = clashes(conn)
    out = []
    for t, what in sorted(teaches.items()):
        if len({(b, s) for b, s, _ in what}) < 2:
            continue
        mine = [s for s in rows if s["teacher"] == t]
        seen, classes = set(), []
        for s in sorted(mine, key=lambda s: (s["day"], s["period"])):
            k = (s["combo"] or s["id"], s["slot"])
            if k in seen:
                continue
            seen.add(k)
            tag = "combined" if s["combined"] else short_branch(s["branch"])
            classes.append(f"{config.DAY_SHORT[s['day']]} {config.PERIODS[s['period']][0]} "
                           f"({s['group_label']}, Sem {s['sem']}, {tag})")
        bad = sorted({p for s in mine for p in cl.get(s["id"], []) if " also has " in p})
        out.append({"teacher": t,
                    "teaches": sorted(f"{short_branch(b)} Sem {s} {sub}" for b, s, sub in what),
                    "classes": classes, "clashes": bad})
    return out


# ------------------------------------------------------------------ classes added by hand

def default_room(conn, branch, sem, subject_id):
    """With no room typed: the classroom of the first section on the list (like Make timetable)."""
    for sec in sorted({x["section"] for x in confirmed_students(conn, subject_id)}):
        r = conn.execute("SELECT classroom FROM sections WHERE branch=? AND sem=? AND section=?", (branch, sem, sec)).fetchone()
        if r:
            return r["classroom"]
    return NO_ROOM


def slot_problems(conn, branch, sem, subject_id, teacher, day, period, room, ignore=(), group=None):
    """Live check for Add class / Move class: [(ok, text)] for one subject, teacher, period and room.
    group: (student ids, sections) of an existing class (a split group has only part of the list)."""
    slot = config.slot_index(day, period)
    if group is None:
        studs = confirmed_students(conn, subject_id)
        ids, secs = {x["id"] for x in studs}, sorted({x["section"] for x in studs})
    else:
        ids, secs = set(group[0]), sorted(group[1])
    room = room or default_room(conn, branch, sem, subject_id)
    out = []
    grids = [r["grid"] for r in conn.execute(
        "SELECT grid FROM faculty WHERE lower(trim(teacher))=lower(trim(?)) AND sem=?", (teacher, sem))]
    engaged = slot in teacher_engaged(conn, [sem] + [x for x in range(1, 9) if x != sem]).get(teacher.strip().lower(), ())
    if not any(g[slot] == "R" for g in grids):
        marked = sorted({g[slot] for g in grids}) or ["not in the faculty file"]
        out.append((False, f"Not an R period for {teacher} (marked {'/'.join(marked)})"))
    elif engaged:
        out.append((False, f"{teacher} has E (engaged) then in another faculty file"))
    else:
        out.append((True, f"R period for {teacher}"))
    busy = []
    for sec in secs:
        r = conn.execute("SELECT grid FROM sections WHERE branch=? AND sem=? AND section=?", (branch, sem, sec)).fetchone()
        if r is None or r["grid"][slot] != "F":
            busy.append(sec)
    out.append((not busy, f"Section {', '.join(busy)} {'has' if len(busy) == 1 else 'have'} a regular class then"
                if busy else f"Section{'s' if len(secs) != 1 else ''} {', '.join(secs) or '—'} free then"))
    others = [x for x in sessions(conn) if x["slot"] == slot and x["id"] not in ignore
              and not (x["combo"] and x["combo"] in ignore)]
    t_bad = [x for x in others if x["teacher"].strip().lower() == teacher.strip().lower()]
    out.append((not t_bad, f"{teacher} already has {t_bad[0]['group_label']} then" if t_bad
                else f"{teacher} has no other remedial class then"))
    r_bad = [x for x in others if x["room"].strip().lower() == room.strip().lower()]
    if room == NO_ROOM:
        out.append((False, "No classroom yet: type one"))
    else:
        out.append((not r_bad, f"Room {room} is taken by {r_bad[0]['group_label']} ({r_bad[0]['branch']} Sem "
                    f"{r_bad[0]['sem']})" if r_bad else f"Room {room} is free"))
    s_bad = [x for x in others if ids & set(x["students"])]
    out.append((not s_bad, f"{len(ids & set(s_bad[0]['students']))} student(s) also in {s_bad[0]['group_label']} then"
                if s_bad else "No student has another remedial class then"))
    return out


def add_class(conn, branch, sem, subject_id, teacher, day, period, room):
    """Add a class by hand for a subject's whole remedial list."""
    sub = conn.execute("SELECT * FROM subjects WHERE id=? AND branch=? AND sem=?", (subject_id, branch, sem)).fetchone()
    if sub is None:
        return False
    studs = confirmed_students(conn, subject_id)
    n = conn.execute("SELECT COUNT(*) FROM sessions WHERE group_key LIKE ?", (f"M:{subject_id}:%",)).fetchone()[0]
    conn.execute("INSERT INTO sessions(branch, sem, subject_id, group_key, group_label, teacher, students, sections, "
                 "day, period, room, combo) VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL)",
                 (branch, sem, subject_id, f"M:{subject_id}:{n + 1}", sub["name"], teacher,
                  json.dumps([x["id"] for x in studs]), json.dumps(sorted({x["section"] for x in studs})),
                  day, period, room or default_room(conn, branch, sem, subject_id)))
    st = state(conn)
    if st["status"] != "none":
        # a hand-added class covers one "couldn't place" session of that subject
        for i, u in enumerate(st["unplaced"]):
            if subject_id in u["subject_ids"] and not u.get("combined"):
                st["unplaced"].pop(i)
                break
        _save_lists(conn, st["unplaced"], st["direct"])
    else:
        conn.execute("INSERT INTO timetable_state(branch, status, built_at) VALUES (?, 'built', ?)",
                     (KEY, dt.datetime.now().isoformat(timespec="seconds")))
    conn.commit()
    mark_edited(conn)
    return True


def delete_class(conn, session_id):
    """Delete a class (both branches of a combined class)."""
    row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        return None
    if row["combo"]:
        conn.execute("DELETE FROM sessions WHERE combo=? AND day=? AND period=?", (row["combo"], row["day"], row["period"]))
    else:
        conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
    conn.commit()
    mark_edited(conn)
    return row
