"""Who needs remedial classes: scores, the per-semester rule, and the confirmed list."""
import datetime as dt

from . import config


def cie_pcts(mark_row, subject):
    """Each CIE as a % of its own max. Blank CIEs stay None (skipped, never counted as 0)."""
    out = []
    for i in (1, 2, 3):
        v = mark_row[f"cie{i}"] if mark_row is not None else None
        mx = subject[f"max{i}"] or 50
        out.append(None if v is None else round(100.0 * v / mx, 1))
    return out


def score(pcts, rule):
    """The score the rule looks at, or None when the needed CIE has not happened."""
    done = [p for p in pcts if p is not None]
    if rule == "avg3":
        return round(sum(done) / len(done), 1) if done else None
    if rule == "best2":
        best = sorted(done, reverse=True)[:2]
        return round(sum(best) / len(best), 1) if best else None
    if rule in ("cie1", "cie2", "cie3"):
        return pcts[int(rule[-1]) - 1]
    raise ValueError(rule)


def _n(x):
    x = round(float(x), 2)
    return f"{x:g}"


def marks_for(cutoff, out_of):
    """The cutoff % as marks out of a max: 40% of 30 -> 12."""
    return round(cutoff * out_of / 100.0, 2)


def rule_text(rule, cutoff, out_of=None):
    """'Best 2 of 3 CIEs below 12 of 30 (40%)', or with no max known '... below 40%'."""
    if out_of:
        return f"{config.RULES[rule]} below {_n(marks_for(cutoff, out_of))} of {_n(out_of)} ({_n(cutoff)}%)"
    return f"{config.RULES[rule]} below {_n(cutoff)}%"


def sem_maxes(conn, sem):
    """Max marks used in this semester's marks files (every branch), most used first."""
    count = {}
    for r in conn.execute("SELECT max1, max2, max3 FROM subjects WHERE sem=?", (sem,)):
        for v in r:
            if v:
                count[float(v)] = count.get(float(v), 0) + 1
    return [m for m, _ in sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))]


def out_of(conn, sem, rule_settings):
    """'Out of' shown beside the cutoff: the teacher's own choice, else the most used max (30 if none yet)."""
    if rule_settings.get("out_of"):
        return float(rule_settings["out_of"])
    maxes = sem_maxes(conn, sem)
    return maxes[0] if maxes else 30.0


def same_for_every(conn, sem, cutoff):
    """'Same 40% for every subject: 12 of 30, 20 of 50' (only when the maxes differ)."""
    maxes = sorted(sem_maxes(conn, sem))
    if len(maxes) < 2:
        return ""
    parts = ", ".join(f"{_n(marks_for(cutoff, m))} of {_n(m)}" for m in maxes)
    return f"Same {_n(cutoff)}% for every subject: {parts}"


def cies_done(conn, branch, sem):
    """Which CIEs have any marks in this semester: e.g. {1, 2}."""
    done = set()
    for i in (1, 2, 3):
        row = conn.execute(
            f"SELECT 1 FROM marks m JOIN subjects s ON s.id = m.subject_id "
            f"WHERE s.branch=? AND s.sem=? AND m.cie{i} IS NOT NULL LIMIT 1", (branch, sem)).fetchone()
        if row:
            done.add(i)
    return done


def rule_warning(rule, done):
    """Yellow warning when the chosen rule needs a CIE that has no marks yet."""
    if rule in ("cie1", "cie2", "cie3") and int(rule[-1]) not in done:
        return f"CIE {rule[-1]} has not happened yet (no marks), so nobody can be picked with this rule."
    if rule in ("avg3", "best2") and len(done) < 3 and done:
        using = ", ".join(f"CIE {i}" for i in sorted(done))
        return f"Only {using} done so far. The score uses only the CIEs that have happened."
    if not done:
        return "No CIE marks uploaded yet for this semester."
    return ""


def subjects(conn, branch, sem):
    return conn.execute("SELECT * FROM subjects WHERE branch=? AND sem=? ORDER BY is_elective, name",
                        (branch, sem)).fetchall()


def students_of_subject(conn, subject):
    """Students who take the subject: everyone in the sem for core subjects,
    only the students listed for an elective."""
    if subject["is_elective"]:
        return conn.execute(
            "SELECT st.* FROM students st JOIN marks m ON m.student_id = st.id "
            "WHERE m.subject_id=? ORDER BY st.roll", (subject["id"],)).fetchall()
    return conn.execute("SELECT * FROM students WHERE branch=? AND sem=? ORDER BY roll",
                        (subject["branch"], subject["sem"])).fetchall()


def subject_table(conn, subject, settings):
    """Every student of the subject with their CIE %s, score and whether the rule picks them."""
    rule = settings["rules"][str(subject["sem"])]
    marks = {r["student_id"]: r for r in conn.execute("SELECT * FROM marks WHERE subject_id=?",
                                                      (subject["id"],))}
    rows = []
    for st in students_of_subject(conn, subject):
        m = marks.get(st["id"])
        pcts = cie_pcts(m, subject)
        sc = score(pcts, rule["rule"])
        rows.append({
            "student": st,
            "raw": [m[f"cie{i}"] if m is not None else None for i in (1, 2, 3)],
            "pcts": pcts,
            "score": sc,
            "weak": sc is not None and sc < rule["cutoff"],
        })
    return rows


def confirmed(conn, subject_id):
    return {r["student_id"]: r for r in conn.execute("SELECT * FROM remedial WHERE subject_id=?",
                                                     (subject_id,))}


def manual_adds(conn, subject_id):
    return {r["student_id"] for r in conn.execute(
        "SELECT student_id FROM remedial_draft WHERE subject_id=?", (subject_id,))}


def pick_list(conn, subject, settings):
    """Rows for the Students page: weak students + hand-added + already confirmed."""
    rule = settings["rules"][str(subject["sem"])]
    conf = confirmed(conn, subject["id"])
    added = manual_adds(conn, subject["id"])
    out = []
    for r in subject_table(conn, subject, settings):
        sid = r["student"]["id"]
        if not (r["weak"] or sid in added or sid in conf):
            continue
        if r["weak"]:
            reason = f"Score {r['score']:g}% is below {rule['cutoff']:g}%"
        elif sid in added or (sid in conf and conf[sid]["source"] == "manual"):
            reason = "Added by hand"
        elif sid in conf and conf[sid]["snapshot"] is not None and r["score"] is not None:
            reason = f"Previous {conf[sid]['snapshot']:g}%, now {r['score']:g}%"
        else:
            reason = f"Score {r['score']:g}%" if r["score"] is not None else "No marks yet"
        picked = (sid in conf) if conf else True
        out.append({**r, "reason": reason, "picked": picked,
                    "source": "auto" if r["weak"] else "manual"})
    return out, bool(conf)


def confirm(conn, subject, settings, student_ids):
    """Save the remedial list for one subject with each student's score right now (the snapshot)."""
    table = {r["student"]["id"]: r for r in subject_table(conn, subject, settings)}
    now = dt.datetime.now().isoformat(timespec="seconds")
    conn.execute("DELETE FROM remedial WHERE subject_id=?", (subject["id"],))
    for sid in student_ids:
        r = table.get(sid)
        if r is None:
            continue
        conn.execute("INSERT INTO remedial(subject_id, student_id, source, snapshot, confirmed_at) "
                     "VALUES (?,?,?,?,?)",
                     (subject["id"], sid, "auto" if r["weak"] else "manual", r["score"], now))
    conn.commit()


def confirm_new_lists(conn, branch, sems, settings):
    """After a marks upload: confirm the rule's picks for every subject that has no confirmed list yet.
    Lists already confirmed are kept as they are (so a CIE 3 upload keeps everyone's previous %).
    Returns (subjects confirmed, students on them)."""
    n_sub = n_st = 0
    for sem in sems:
        for sub in subjects(conn, branch, sem):
            if confirmed(conn, sub["id"]):
                continue
            rows, _ = pick_list(conn, sub, settings)
            ids = [r["student"]["id"] for r in rows if r["picked"]]
            if ids:
                confirm(conn, sub, settings, ids)
                conn.execute("DELETE FROM remedial_draft WHERE subject_id=?", (sub["id"],))
                n_sub += 1
                n_st += len(ids)
    conn.commit()
    return n_sub, n_st


def confirmed_counts(conn, branch, sems):
    """{subject_id: number of confirmed students} for these semesters."""
    marks = ",".join("?" * len(sems))
    rows = conn.execute(
        f"SELECT r.subject_id, COUNT(*) n FROM remedial r JOIN subjects s ON s.id=r.subject_id "
        f"WHERE s.branch=? AND s.sem IN ({marks}) GROUP BY r.subject_id", (branch, *sems)).fetchall()
    return {r["subject_id"]: r["n"] for r in rows}
