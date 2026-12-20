"""The remedial timetable builder and the Submit-for-check rules.

Idea (from the workflow doc):
* All weak students of one subject form one class, across sections.
  Fewer than the minimum: no class, the teacher handles them directly.
  More than the maximum: split into groups, keeping each section together.
* A class can only go in a period where the subject's teacher marked R and
  every section of its students is F (free) in the class timetable.
* Hardest groups are placed first, no teacher or student is in two places,
  a group meets at most once a day, quieter days are preferred, and many
  orders are tried; the best result is kept.
"""
import datetime as dt
import json
import random
from collections import defaultdict

from . import config

TRIES = 300


# ------------------------------------------------------------------ inputs

def _sessions_wanted(n_students, settings, override):
    if override in (1, 2):
        return override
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


def build_groups(conn, branch, sems, settings, overrides):
    """Turn the confirmed remedial lists into class groups.

    Returns (groups, direct, problems). direct = subjects the teacher handles
    directly (too few students). problems = subjects that cannot be scheduled
    at all (e.g. no teacher in the faculty file).
    """
    groups, direct, problems = [], [], []
    for sem in sems:
        sections = {r["section"]: r for r in conn.execute(
            "SELECT * FROM sections WHERE branch=? AND sem=?", (branch, sem))}
        faculty = defaultdict(list)
        for r in conn.execute("SELECT * FROM faculty WHERE branch=? AND sem=?", (branch, sem)):
            faculty[r["subject"].strip().lower()].append(r)
        subs = conn.execute(
            "SELECT DISTINCT s.* FROM subjects s JOIN remedial r ON r.subject_id = s.id "
            "WHERE s.branch=? AND s.sem=? ORDER BY s.name", (branch, sem)).fetchall()
        for sub in subs:
            studs = conn.execute(
                "SELECT st.id, st.section, st.name FROM remedial r JOIN students st ON st.id = r.student_id "
                "WHERE r.subject_id=? ORDER BY st.section, st.roll", (sub["id"],)).fetchall()
            if not studs:
                continue
            teachers = faculty.get(sub["name"].strip().lower(), [])
            n = len(studs)
            if n < settings["min_size"]:
                direct.append({"sem": sem, "subject_id": sub["id"], "subject": sub["name"],
                               "teacher": ", ".join(sorted({t["teacher"] for t in teachers})) or "—",
                               "students": n,
                               "why": f"Only {n} student{'s' if n != 1 else ''} (minimum is {settings['min_size']})"})
                continue
            if not teachers:
                problems.append({"sem": sem, "subject_id": sub["id"], "subject": sub["name"],
                                 "why": "No teacher for this subject in the faculty file "
                                        "(the name must match the marks file exactly)"})
                continue
            by_sec = defaultdict(list)
            for s in studs:
                by_sec[s["section"]].append(s["id"])
            missing = sorted(sec for sec in by_sec if sec not in sections)
            if missing:
                problems.append({"sem": sem, "subject_id": sub["id"], "subject": sub["name"],
                                 "why": f"Section {', '.join(missing)} is not in the class timetable file"})
                continue
            parts = _split_by_sections(by_sec, settings["max_size"]) if n > settings["max_size"] else [sorted(by_sec)]
            want = _sessions_wanted(n, settings, overrides.get(str(sub["id"])))
            for gi, secs in enumerate(parts, 1):
                ids = [sid for sec in secs for sid in by_sec[sec]]
                label = sub["name"] if len(parts) == 1 else f"{sub['name']} · Group {gi}"
                groups.append({
                    "key": f"{sub['id']}:{gi}", "label": label, "sem": sem,
                    "subject_id": sub["id"], "subject": sub["name"],
                    "sections": secs, "students": ids,
                    "teachers": [{"name": t["teacher"], "grid": t["grid"]} for t in teachers],
                    "section_grids": {sec: sections[sec]["grid"] for sec in secs},
                    "rooms": [sections[sec]["classroom"] for sec in secs],
                    "all_rooms": [(sec, sections[sec]["classroom"], sections[sec]["grid"])
                                  for sec in sorted(sections)],
                    "want": want,
                })
    return groups, direct, problems


def candidate_slots(group):
    """(slot, teacher) pairs: teacher has R and every section is free."""
    out = []
    for slot in range(config.N_SLOTS):
        if any(g[slot] != "F" for g in group["section_grids"].values()):
            continue
        for t in group["teachers"]:
            if t["grid"][slot] == "R":
                out.append((slot, t["name"]))
    return out


def busy_elsewhere(conn, branch):
    """Teacher-slots and room-slots already taken by SAVED timetables of other branches."""
    teacher_busy, room_busy = set(), set()
    rows = conn.execute(
        "SELECT se.* FROM sessions se JOIN timetable_state ts ON ts.branch = se.branch "
        "WHERE se.branch != ? AND ts.status = 'saved'", (branch,)).fetchall()
    for r in rows:
        slot = config.slot_index(r["day"], r["period"])
        teacher_busy.add((r["teacher"].lower(), slot))
        room_busy.add((r["room"].lower(), slot))
    return teacher_busy, room_busy


# ------------------------------------------------------------------ placing

def _pick_room(group, slot, rooms_used):
    for room in group["rooms"]:
        if (room.lower(), slot) not in rooms_used:
            return room
    # the next section's room, when that section is also free then
    for _sec, room, grid in group["all_rooms"]:
        if grid[slot] == "F" and (room.lower(), slot) not in rooms_used:
            return room
    return "Room to be fixed"


def _attempt(groups, cands, teacher_busy0, room_busy0, rng, randomize):
    teacher_busy = set(teacher_busy0)
    room_busy = set(room_busy0)
    student_busy = set()
    day_load = defaultdict(int)  # (sem, day) -> sessions
    placed, unplaced = [], []
    order = sorted(groups, key=lambda g: (len(cands[g["key"]]) / max(g["want"], 1), -len(g["students"])))
    if randomize:
        # shuffle among groups of similar difficulty
        order = sorted(order, key=lambda g: len(cands[g["key"]]) / max(g["want"], 1) * rng.uniform(0.6, 1.4))
    for g in order:
        days_used = set()
        for n in range(g["want"]):
            options = []
            for slot, teacher in cands[g["key"]]:
                day = slot // config.N_PERIODS
                if day in days_used:
                    continue
                if (teacher.lower(), slot) in teacher_busy:
                    continue
                if any((sid, slot) in student_busy for sid in g["students"]):
                    continue
                load = day_load[(g["sem"], day)]
                options.append((load, rng.random() if randomize else slot, slot, teacher))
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
            placed.append({"group": g, "slot": slot, "day": day, "period": period,
                           "teacher": teacher, "room": room})
    spread = max(day_load.values()) if day_load else 0
    return placed, unplaced, spread


def _why_unplaced(g, cands):
    if not cands[g["key"]]:
        secs = ", ".join(g["sections"])
        names = ", ".join(t["name"] for t in g["teachers"])
        return (f"No period where {names} has R and section{'s' if len(g['sections']) > 1 else ''} "
                f"{secs} {'are' if len(g['sections']) > 1 else 'is'} free")
    days = {s // config.N_PERIODS for s, _ in cands[g["key"]]}
    if len(days) < g["want"]:
        return f"Suitable periods are on only {len(days)} day(s), and a class meets once a day"
    return "Every suitable period clashes with another remedial class (teacher or students)"


def build(conn, branch, sems, settings, overrides, seed=None):
    groups, direct, problems = build_groups(conn, branch, sems, settings, overrides)
    cands = {g["key"]: candidate_slots(g) for g in groups}
    teacher_busy, room_busy = busy_elsewhere(conn, branch)
    rng = random.Random(seed)
    best = None
    for i in range(TRIES if groups else 1):
        placed, unplaced, spread = _attempt(groups, cands, teacher_busy, room_busy, rng, randomize=i > 0)
        rank = (len(unplaced), spread)
        if best is None or rank < best[0]:
            best = (rank, placed, unplaced)
        if not unplaced and spread <= 1:
            break
    _, placed, unplaced = best

    conn.execute(f"DELETE FROM sessions WHERE branch=? AND sem IN ({','.join('?' * len(sems))})",
                 (branch, *sems))
    for p in placed:
        g = p["group"]
        conn.execute("INSERT INTO sessions(branch, sem, subject_id, group_key, group_label, teacher, "
                     "students, sections, day, period, room) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (branch, g["sem"], g["subject_id"], g["key"], g["label"], p["teacher"],
                      json.dumps(g["students"]), json.dumps(g["sections"]), p["day"], p["period"], p["room"]))
    unplaced_out = [{"sem": u["group"]["sem"], "subject_id": u["group"]["subject_id"],
                     "group_key": u["group"]["key"], "label": u["group"]["label"],
                     "session": u["session"], "want": u["group"]["want"],
                     "teachers": [t["name"] for t in u["group"]["teachers"]],
                     "sections": u["group"]["sections"], "students": u["group"]["students"],
                     "why": _why_unplaced(u["group"], cands)} for u in unplaced]
    unplaced_out += [{"sem": p["sem"], "subject_id": p["subject_id"], "group_key": None,
                      "label": p["subject"], "session": 1, "want": 0, "teachers": [],
                      "sections": [], "students": [], "why": p["why"]} for p in problems]
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute("INSERT INTO timetable_state(branch, status, built_at, unplaced, direct, sessions_override, "
                 "check_result) VALUES (?, 'built', ?, ?, ?, ?, '[]') ON CONFLICT(branch) DO UPDATE SET "
                 "status='built', built_at=excluded.built_at, checked_at=NULL, saved_at=NULL, "
                 "unplaced=excluded.unplaced, direct=excluded.direct, "
                 "sessions_override=excluded.sessions_override, check_result='[]'",
                 (branch, now, json.dumps(unplaced_out), json.dumps(direct), json.dumps(overrides)))
    conn.commit()
    return {"placed": len(placed), "unplaced": len(unplaced_out), "direct": len(direct),
            "groups": len(groups)}


# ------------------------------------------------------------------ state

def state(conn, branch):
    row = conn.execute("SELECT * FROM timetable_state WHERE branch=?", (branch,)).fetchone()
    if row is None:
        return {"status": "none", "unplaced": [], "direct": [], "overrides": {}, "check": [],
                "built_at": None, "checked_at": None, "saved_at": None}
    return {"status": row["status"], "unplaced": json.loads(row["unplaced"]),
            "direct": json.loads(row["direct"]), "overrides": json.loads(row["sessions_override"]),
            "check": json.loads(row["check_result"]), "built_at": row["built_at"],
            "checked_at": row["checked_at"], "saved_at": row["saved_at"]}


def mark_edited(conn, branch):
    """Any change after a check sends the timetable back to 'built' (Save turns off)."""
    conn.execute("UPDATE timetable_state SET status='built', checked_at=NULL, saved_at=NULL, "
                 "check_result='[]' WHERE branch=?", (branch,))
    conn.commit()


def sessions(conn, branch, sem=None):
    q = ("SELECT se.*, su.name AS subject FROM sessions se JOIN subjects su ON su.id = se.subject_id "
         "WHERE se.branch=?")
    args = [branch]
    if sem is not None:
        q += " AND se.sem=?"
        args.append(sem)
    rows = conn.execute(q + " ORDER BY se.day, se.period, se.group_label", args).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["students"] = json.loads(r["students"])
        d["sections"] = json.loads(r["sections"])
        d["slot"] = config.slot_index(r["day"], r["period"])
        out.append(d)
    return out


# ------------------------------------------------------------------ checks

def clashes(conn, branch):
    """{session_id: [problems]} for the grid: red cells."""
    rows = sessions(conn, branch)
    teacher_busy, room_busy = busy_elsewhere(conn, branch)
    sec_grid = {(r["sem"], r["section"]): r["grid"] for r in conn.execute(
        "SELECT * FROM sections WHERE branch=?", (branch,))}
    fac = defaultdict(list)
    for r in conn.execute("SELECT * FROM faculty WHERE branch=?", (branch,)):
        fac[(r["sem"], r["teacher"].lower())].append(r["grid"])
    out = defaultdict(list)
    by_slot = defaultdict(list)
    for s in rows:
        by_slot[s["slot"]].append(s)
    for slot, here in by_slot.items():
        for i, a in enumerate(here):
            for b in here[i + 1:]:
                if a["teacher"].lower() == b["teacher"].lower():
                    out[a["id"]].append(f"{a['teacher']} also has {b['group_label']} then")
                    out[b["id"]].append(f"{b['teacher']} also has {a['group_label']} then")
                common = set(a["students"]) & set(b["students"])
                if common:
                    out[a["id"]].append(f"{len(common)} student(s) also in {b['group_label']}")
                    out[b["id"]].append(f"{len(common)} student(s) also in {a['group_label']}")
                if a["room"].lower() == b["room"].lower():
                    out[a["id"]].append(f"{a['room']} is also used by {b['group_label']}")
                    out[b["id"]].append(f"{b['room']} is also used by {a['group_label']}")
    for s in rows:
        slot = s["slot"]
        if (s["teacher"].lower(), slot) in teacher_busy:
            out[s["id"]].append(f"{s['teacher']} has a remedial class of another branch then")
        if (s["room"].lower(), slot) in room_busy:
            out[s["id"]].append(f"{s['room']} is used by another branch then")
        grids = fac.get((s["sem"], s["teacher"].lower()), [])
        if not any(g[slot] == "R" for g in grids):
            out[s["id"]].append(f"Not an R period for {s['teacher']}")
        busy = [sec for sec in s["sections"] if sec_grid.get((s["sem"], sec), "F" * config.N_SLOTS)[slot] != "F"]
        if busy:
            out[s["id"]].append(f"Section {', '.join(busy)} has a regular class then")
    return dict(out)


def run_check(conn, branch, sems):
    """Submit for check: the six rules. Returns the checklist and saves it."""
    st = state(conn, branch)
    rows = [s for s in sessions(conn, branch) if s["sem"] in sems]
    cl = clashes(conn, branch)
    flat = [(sid, p) for sid, probs in cl.items() for p in probs]

    def count(word):
        return [p for _, p in flat if word(p)]

    teacher_bad = count(lambda p: " also has " in p or "has a remedial class of another branch" in p)
    student_bad = count(lambda p: "student(s) also in" in p)
    slot_bad = count(lambda p: p.startswith("Not an R period") or "has a regular class" in p)
    room_bad = count(lambda p: " is also used by " in p or "used by another branch" in p)

    # every subject has its sessions
    short = [u for u in st["unplaced"] if u["sem"] in sems]

    # every subject with a confirmed list is either in the timetable or on the direct list
    marks = ",".join("?" * len(sems))
    listed = {r["id"]: r["name"] for r in conn.execute(
        f"SELECT DISTINCT s.id, s.name FROM subjects s JOIN remedial r ON r.subject_id = s.id "
        f"WHERE s.branch=? AND s.sem IN ({marks})", (branch, *sems))}
    covered = {s["subject_id"] for s in rows} | {d["subject_id"] for d in st["direct"]}
    left_out = [name for sid, name in listed.items() if sid not in covered]

    def item(ok, good, bad):
        return {"ok": ok, "text": good if ok else bad}

    checks = [
        item(not teacher_bad, "No teacher is booked twice",
             f"A teacher is booked twice ({len(teacher_bad)} clash{'es' if len(teacher_bad) != 1 else ''})"),
        item(not student_bad, "No student is booked twice",
             f"Students are booked twice ({len(student_bad)} clash{'es' if len(student_bad) != 1 else ''})"),
        item(not slot_bad, "Every class is in the teacher's R period, with all its sections free",
             f"{len(slot_bad)} class(es) are outside an R period or clash with a regular class"),
        item(not room_bad, "No room is used twice at the same time",
             f"A room is used twice ({len(room_bad)} clash{'es' if len(room_bad) != 1 else ''})"),
        item(not short, "Every subject has all its sessions",
             f"{len(short)} session(s) are not placed yet (see Couldn't place)"),
        item(not left_out, "Teacher-to-handle-directly list is complete",
             f"Not in the timetable or the direct list: {', '.join(left_out)}"),
    ]
    all_ok = all(c["ok"] for c in checks)
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute("UPDATE timetable_state SET status=?, checked_at=?, check_result=? WHERE branch=?",
                 ("checked" if all_ok else "built", now if all_ok else None, json.dumps(checks), branch))
    conn.commit()
    return all_ok, checks


def save(conn, branch):
    st = state(conn, branch)
    if st["status"] not in ("checked", "saved"):
        return False
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute("UPDATE timetable_state SET status='saved', saved_at=? WHERE branch=?", (now, branch))
    conn.commit()
    return True


def move_session(conn, branch, session_id, day, period, room):
    conn.execute("UPDATE sessions SET day=?, period=?, room=? WHERE id=? AND branch=?",
                 (day, period, room, session_id, branch))
    conn.commit()
    mark_edited(conn, branch)


def place_unplaced(conn, branch, index, day, period, room):
    """'Pick a slot' for a class that could not be placed."""
    st = state(conn, branch)
    if not (0 <= index < len(st["unplaced"])):
        return False
    u = st["unplaced"][index]
    if not u.get("group_key"):
        return False
    conn.execute("INSERT INTO sessions(branch, sem, subject_id, group_key, group_label, teacher, students, "
                 "sections, day, period, room) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (branch, u["sem"], u["subject_id"], u["group_key"], u["label"],
                  u["teachers"][0] if u["teachers"] else "—", json.dumps(u["students"]),
                  json.dumps(u["sections"]), day, period, room))
    st["unplaced"].pop(index)
    conn.execute("UPDATE timetable_state SET unplaced=? WHERE branch=?", (json.dumps(st["unplaced"]), branch))
    conn.commit()
    mark_edited(conn, branch)
    return True


def move_to_direct(conn, branch, index):
    """Give an unplaced subject to the teacher to handle directly."""
    st = state(conn, branch)
    if not (0 <= index < len(st["unplaced"])):
        return
    u = st["unplaced"].pop(index)
    # drop the other unplaced sessions and any placed sessions of the same subject
    st["unplaced"] = [x for x in st["unplaced"] if x["subject_id"] != u["subject_id"]]
    conn.execute("DELETE FROM sessions WHERE branch=? AND subject_id=?", (branch, u["subject_id"]))
    n = conn.execute("SELECT COUNT(*) FROM remedial WHERE subject_id=?", (u["subject_id"],)).fetchone()[0]
    st["direct"].append({"sem": u["sem"], "subject_id": u["subject_id"], "subject": u["label"].split(" · ")[0],
                         "teacher": ", ".join(u["teachers"]) or "—", "students": n,
                         "why": "Moved here by hand: " + u["why"]})
    conn.execute("UPDATE timetable_state SET unplaced=?, direct=? WHERE branch=?",
                 (json.dumps(st["unplaced"]), json.dumps(st["direct"]), branch))
    conn.commit()
    mark_edited(conn, branch)
