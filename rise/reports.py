"""Home page 'Results and reports': stats, the CIE 3 improvement check, charts and the Excel report."""
from collections import defaultdict

from . import attendance, selection


def gather(conn, branch, sems, settings, section=None, subject_name=None):
    """One row per (student, subject) in the filter, with everything the reports need."""
    att_subject, att_student = attendance.percentages(conn, branch, settings["start_date"])
    rows = []
    for sem in sems:
        rule = settings["rules"][str(sem)]
        for sub in selection.subjects(conn, branch, sem):
            if subject_name and sub["name"] != subject_name:
                continue
            conf = selection.confirmed(conn, sub["id"])
            for r in selection.subject_table(conn, sub, settings):
                st = r["student"]
                if section and st["section"] != section:
                    continue
                c = conf.get(st["id"])
                rows.append({
                    "sem": sem, "subject": sub["name"], "subject_id": sub["id"],
                    "student_id": st["id"], "usn": st["usn"], "name": st["name"],
                    "section": st["section"], "roll": st["roll"],
                    "pcts": r["pcts"], "score": r["score"], "weak": r["weak"],
                    "cutoff": rule["cutoff"],
                    "remedial": c is not None, "snapshot": c["snapshot"] if c else None,
                    "att": attendance.pct(att_subject.get((st["id"], sub["id"]))),
                    "att_overall": attendance.pct(att_student.get(st["id"])),
                })
    return rows


def improvement(rows, good_att):
    """CIE 3 vs the snapshot taken at Confirm remedial list, for students in remedial."""
    cats = ["crossed", "improved", "same"]
    table = {c: {"good": 0, "low": 0} for c in cats}
    waiting = 0
    detail = []
    for r in rows:
        if not r["remedial"]:
            continue
        cie3 = r["pcts"][2]
        if cie3 is None or r["snapshot"] is None:
            waiting += 1
            continue
        if cie3 >= r["cutoff"]:
            cat = "crossed"
        elif cie3 > r["snapshot"]:
            cat = "improved"
        else:
            cat = "same"
        band = "good" if (r["att"] or 0) >= good_att else "low"
        table[cat][band] += 1
        detail.append({**r, "cat": cat, "cie3": cie3})
    total = sum(v["good"] + v["low"] for v in table.values())
    return {"table": table, "waiting": waiting, "total": total, "detail": detail}


def stats(rows, imp):
    students = {r["student_id"] for r in rows}
    below = {r["student_id"] for r in rows if r["weak"]}
    remedial = {r["student_id"] for r in rows if r["remedial"]}
    att = [r["att"] for r in rows if r["remedial"] and r["att"] is not None]
    improved = imp["table"]["crossed"]["good"] + imp["table"]["crossed"]["low"] + \
        imp["table"]["improved"]["good"] + imp["table"]["improved"]["low"]
    return {
        "students": len(students),
        "below": len(below),
        "remedial": len(remedial),
        "attendance": round(sum(att) / len(att)) if att else None,
        "improved": improved,
        "improved_of": imp["total"],
    }


def charts(rows):
    """Only for one semester: fail % by section and class average per CIE per section."""
    by_sec = defaultdict(list)
    for r in rows:
        by_sec[r["section"]].append(r)
    fail = []
    avg = []
    for sec in sorted(by_sec):
        rs = by_sec[sec]
        scored = [r for r in rs if r["score"] is not None]
        fail.append({"section": sec,
                     "pct": round(100.0 * sum(r["weak"] for r in scored) / len(scored)) if scored else 0})
        cies = []
        for i in range(3):
            vals = [r["pcts"][i] for r in rs if r["pcts"][i] is not None]
            cies.append(round(sum(vals) / len(vals)) if vals else None)
        avg.append({"section": sec, "cies": cies})
    return {"fail": fail, "avg": avg}


def weakest_subjects(rows, limit=8):
    by_sub = defaultdict(list)
    for r in rows:
        by_sub[r["subject"]].append(r)
    out = []
    for name, rs in by_sub.items():
        scored = [r["score"] for r in rs if r["score"] is not None]
        if not scored:
            continue
        below = sum(1 for r in rs if r["weak"])
        out.append({"subject": name, "below": below, "of": len(scored),
                    "pct": round(100.0 * below / len(scored)),
                    "avg": round(sum(scored) / len(scored))})
    out.sort(key=lambda x: (-x["pct"], x["avg"]))
    return out[:limit]


def hod_summary(conn, branch, sems, settings, section=None, subject_name=None, term_label=""):
    """Short plain-text summary for the HoD's mail: readable on a phone."""
    rows = gather(conn, branch, sems, settings, section, subject_name)
    imp = improvement(rows, settings["good_attendance"])
    st = stats(rows, imp)
    q = ",".join("?" * len(sems)) or "NULL"
    held = conn.execute(f"SELECT COUNT(*) FROM class_days cd JOIN sessions se ON se.id = cd.session_id "
                        f"WHERE cd.status='held' AND se.branch=? AND se.sem IN ({q})", (branch, *sems)).fetchone()[0]
    t = imp["table"]
    crossed = t["crossed"]["good"] + t["crossed"]["low"]
    improved = t["improved"]["good"] + t["improved"]["low"]
    same = t["same"]["good"] + t["same"]["low"]
    which = ("Sem " + ", ".join(map(str, sems))) if sems else "no semesters yet"
    filt = "".join(f", {x}" for x in (f"Section {section}" if section else "", subject_name or "") if x)
    lines = [
        "Dear Sir/Madam,",
        "",
        f"Please find attached the remedial classes report for {branch}, {which}{filt} ({term_label}).",
        "",
        "Summary",
        f"- Students: {st['students']}",
        f"- Below the cutoff: {st['below']}",
        f"- In remedial classes: {st['remedial']}",
        f"- Remedial classes held so far: {held}",
        "- Average attendance in remedial classes: " + (f"{st['attendance']}%" if st["attendance"] is not None
                                                         else "not marked yet"),
    ]
    if imp["total"]:
        lines += [
            "",
            f"After CIE 3 ({imp['total']} remedial student-subjects checked):",
            f"- Crossed the cutoff: {crossed}",
            f"- Improved, still below: {improved}",
            f"- No change or dropped: {same}",
        ]
    else:
        lines += ["", "CIE 3 marks are not in yet, so the improvement check will come in the next report."]
    lines += ["", "The full details are in the attached Excel file.", "", "Regards,", "Remedial Classes Coordinator"]
    return "\n".join(lines)
