# Demo content: one or more of every kind of item (class changes, help contacts, blood and achievements too), to show the
# board and train staff. Run from the app folder:
#   DATA_DIR=/data/notice-board/data python3 deploy/demo-data.py            add it
#   DATA_DIR=/data/notice-board/data python3 deploy/demo-data.py --remove   take all of it away again
# then restart the server (sudo systemctl restart notice-board) so open screens reload.
# Everything is marked created_by "demo"; staff content is never touched. Dates and times count from now, so the
# demo looks current whenever it runs. The pictures in deploy/demo/ were drawn for this demo (no real people or brands).
import datetime as dt
import os
import pathlib
import secrets
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))  # the app folder

import config  # noqa: E402
import db  # noqa: E402
import server  # noqa: E402

DEMO = pathlib.Path(__file__).with_name("demo")
WHO = "demo"
now = dt.datetime.now()
today = now.date()


def day(n, time=None):
    d = (today + dt.timedelta(days=n)).isoformat()
    return f"{d}T{time}" if time else d


def hm(hours_from_now):
    """HH:MM a whole number of hours from the start of this hour (9 am when run earlier), kept inside today."""
    t = max(now, now.replace(hour=9)).replace(minute=0, second=0, microsecond=0) + dt.timedelta(hours=hours_from_now)
    return "23:59" if t.date() > today else t.strftime("%H:%M")


def media(*files):
    names = []
    for f in files:
        name = secrets.token_hex(16) + ".jpg"
        tmp = config.TMP_DIR / ("demo-" + name)  # never in place; db.sweep() removes it after a power cut
        shutil.copyfile(DEMO / f, tmp)
        db.fsync_file(tmp)
        os.replace(tmp, config.MEDIA_DIR / name)
        names.append(name)
    db.fsync_dir(config.MEDIA_DIR)
    return names


def remove(con):
    items = [i for i in db.list_items(con) if i["created_by"] == WHO]
    for i in items:
        db.delete_item(con, i["id"])
        server.remove_unreferenced(con, i["media"])
    sheets = [s for s in db.list_sheets(con) if s.get("created_by") == WHO]
    for s in sheets:
        db.delete_sheet(con, s["id"])
    print(f"Removed {len(items)} demo items and {len(sheets)} demo date sheets")


def add(con):
    weekday = (today.weekday() + 1) % 7  # 0 = Sunday, as server.py clean_slots counts
    quaid = dt.date(today.year if today <= dt.date(today.year, 12, 25) else today.year + 1, 12, 25)
    items = [
        # Text notices: urgent and flashing, bold and bullets, Urdu, with a QR code link
        dict(kind="notice", priority="urgent", attention=1, title="Fee for the next semester: last date in 10 days",
             body="Collect your fee challan from the **Accounts Section** and deposit it at the bank.\n"
                  "- A late fee is charged after the last date\n- Keep the bank copy: it is needed for registration"),
        dict(kind="notice", title="Library timings during the exams",
             body="The **Central Library** stays open from **8 am to 8 pm**, Monday to Saturday.\n"
                  "- Bring your college card\n- Bags stay at the counter"),
        dict(kind="notice", title="ہاسٹل خالی کرنے کا اعلان",
             body="سرمائی تعطیلات میں ہاسٹل بند رہیں گے۔ طلبہ اپنے کمرے خالی کر کے چابیاں **وارڈن کے دفتر** میں جمع کرائیں۔"),
        dict(kind="notice", title="Online result portal", link="https://example.com/results",
             body="Results of the mid-term exams are on the portal. Scan the QR code to open it."),
        # Notice cards, one of each type (a letter written as key facts)
        dict(kind="notice", title="Winter Internship 2027", event_date=day(8), link="https://example.com/internship",
             facts={"type": "internship", "who": "Students of all departments (each department sends 2 male and 2 female)",
                    "points": ["Not open to students who did this internship before", "Accommodation and transport are your own"],
                    "action": "Give your name to your department chairperson's office", "contact": "Directorate of Students Affairs",
                    "source": "Directorate of Students Affairs · No 000/DSA · demo"}),
        dict(kind="notice", title="Need-based scholarships 2027", event_date=day(12),
             facts={"type": "scholarship", "who": "BS students with a family income under Rs 60,000 a month",
                    "points": ["Covers the full tuition fee for one year", "Attach your last result card and a guardian's CNIC"],
                    "action": "Collect the form from the Student Affairs office", "contact": "Student Affairs office, Room 4"}),
        dict(kind="notice", title="Skills test for final-year computing students", event_date=day(0),
             facts={"type": "exam", "who": "7th and 8th semester BS Computer Science and Software Engineering",
                    "points": ["Twice a year; the test is now required", "Bring your CNIC and college card"],
                    "action": "Register online today: it is the last day", "source": "Higher education office · demo"}),
        dict(kind="notice", title="AI and cyber security weekend course", event_date=day(15),
             facts={"type": "training", "who": "5th semester and above", "points": ["Free, with a certificate", "Saturdays and Sundays for 8 weeks"],
                    "action": "Apply with your latest transcript", "contact": "CS Department office"}),
        dict(kind="notice", title="Spring admissions open", event_date=day(20),
             facts={"type": "admission", "who": "Intermediate pass students", "points": ["BS programmes in 24 departments", "Merit list two weeks after the last date"],
                    "action": "Apply online and send the printed form to the Admissions office"}),
        dict(kind="notice", title="Teaching assistants wanted",
             facts={"type": "jobs", "who": "MPhil students of the Physics and Chemistry departments", "points": ["Six hours a week, paid"],
                    "action": "Send your CV to the department office", "contact": "Physics Department"}),
        dict(kind="notice", title="College card renewal",
             facts={"type": "general", "who": "Students whose card shows last year's date", "action": "Bring one photo to the Examination branch",
                    "contact": "Examination branch, ground floor"}),
        # Posters: with key facts beside it, a company hiring advert with a last date, and a plain landscape poster
        dict(kind="media", title="Semester exchange programme", media=media("poster_exchange.jpg"), event_date=day(25),
             link="https://example.com/exchange",
             facts={"type": "scholarship", "points": ["160 seats: 100 worldwide, 60 in Central Asia", "Semesters 3 to 6, CGPA 2.5 or more, age 19 to 25",
                                                      "Tuition, stipend and air ticket paid"]}),
        dict(kind="media", title="Demo Tech is hiring", media=media("poster_hiring.jpg"), event_date=day(14), facts={"type": "jobs"}),
        dict(kind="media", title="Career guidance seminar", media=media("poster_seminar.jpg")),
        dict(kind="gallery", title="Annual Sports Day", media=media("gallery_1.jpg", "gallery_2.jpg", "gallery_3.jpg", "gallery_4.jpg"),
             ends_at=day(7, "23:59")),
        dict(kind="countdown", title="Final term exams begin", event_date=day(9, "09:00")),
        # Sidebars
        dict(kind="event", title="Career guidance seminar", event_date=day(2, "11:00"), location="Main Hall"),
        dict(kind="event", title="Inter-department cricket final", event_date=day(3, "14:00"), location="College cricket ground"),
        dict(kind="event", title="Blood donation camp", event_date=day(4, "09:00"), location="Student Affairs office"),
        dict(kind="event", title="English and Urdu declamation contest", event_date=day(6, "10:00"), location="Roos Keppel Hall"),
        dict(kind="calendar", category="exam", title="BS final term exams", event_date=day(9), end_date=day(19)),
        dict(kind="calendar", category="holiday", title="Quaid-e-Azam Day", event_date=quaid.isoformat()),
        dict(kind="calendar", category="holiday", title="Winter vacations", event_date=day(21), end_date=day(36)),
        dict(kind="calendar", category="registration", title="Course registration", event_date=day(30), end_date=day(34)),
        dict(kind="calendar", category="event", title="Convocation", event_date=day(40)),
        dict(kind="calendar", category="other", title="Classes begin", event_date=day(37)),
        dict(kind="ticker", title="Point buses leave the college at 1:30 pm and 4:30 pm"),
        dict(kind="ticker", title="Library open until 8 pm during the exams"),
        dict(kind="ticker", title="طلبہ کالج کارڈ ہر وقت اپنے ساتھ رکھیں"),
        # Lost & found: an urgent lost card (also a full slide), a found item with a photo, one without
        dict(kind="lostfound", category="lost", priority="urgent", title="Student card: BS CS 5th semester",
             location="Library reading room, this morning", body="Student Affairs office, Room 4", ends_at=day(14, "23:59")),
        dict(kind="lostfound", category="found", title="Blue water bottle", media=media("lost_bottle.jpg"),
             location="Main hall", body="Porter's lodge, main gate", ends_at=day(14, "23:59")),
        dict(kind="lostfound", category="found", title="Black umbrella", location="Cafeteria", body="Security office",
             ends_at=day(14, "23:59")),
        # Class changes: one of each, today and tomorrow, in two departments
        dict(kind="classchange", category="cancelled", title="BS CS 3rd · Data Structures", location="Computer Science",
             body="Today's lecture is cancelled", event_date=day(0)),
        dict(kind="classchange", category="room", title="BS CS 5th · Operating Systems", location="Computer Science",
             body="Now in Room 14, same time", event_date=day(0)),
        dict(kind="classchange", category="leave", title="BS Physics 3rd · Mechanics", location="Physics",
             body="Dr. N. Bibi (demo) is on leave until Thursday", event_date=day(1)),
        dict(kind="classchange", category="extra", title="BS Physics 7th · Quantum Mechanics", location="Physics",
             body="Extra class at 2 pm in Physics Lab 2", event_date=day(1)),
        # Help & complaints: the committee is made up; 1122 and 15 are Pakistan's real rescue and police numbers
        dict(kind="helpline", category="committee", title="Prof. S. Ahmad (demo)", location="Convener, Admin Block", body="Ext 101 (demo)"),
        dict(kind="helpline", category="committee", title="Dr. R. Begum (demo)", location="Member, Women's Hostel", body="Ext 102 (demo)"),
        dict(kind="helpline", category="committee", title="Mr. K. Yousaf (demo)", location="Member, Student Affairs", body="Ext 103 (demo)"),
        dict(kind="helpline", category="helpline", title="Rescue", location="Ambulance and fire", body="1122"),
        dict(kind="helpline", category="helpline", title="Police", location="Emergency", body="15"),
        # A blood request (no patient name) and two achievements without photos
        dict(kind="blood", category="B-", title="2 bags needed today (demo)", location="Lady Reading Hospital, Peshawar",
             body="0300-0000000 (demo)", ends_at=day(2, "23:59")),
        dict(kind="achievement", title="Ayesha Bibi (demo)", location="BS Physics, 8th semester",
             body="**First position** in the university, BS Physics 2026", ends_at=day(14, "23:59")),
        dict(kind="achievement", title="Hamza Khan (demo)", location="BS Computer Science, 5th semester",
             body="Winner of the provincial programming contest", ends_at=day(14, "23:59")),
    ]
    # Counselling hours: today's slots start now (or at 9 am), so the slide shows on the day the demo runs
    other = [d for d in (1, 2, 3, 4, 5) if d != weekday]
    for n, (teacher, room) in enumerate([("Dr. A. Rahman (demo)", "Room 12, Computer Science"), ("Ms. S. Khan (demo)", "Room 3, English"),
                                         ("Mr. F. Ali (demo)", "Physics Lab 2"), ("Dr. N. Bibi (demo)", "Room 7, Chemistry")]):
        slots = [{"d": weekday, "from": hm(n), "to": hm(n + 2)}] if hm(n) < hm(n + 2) else []
        slots += [{"d": other[(n + k) % len(other)], "from": "11:00", "to": "12:00"} for k in range(2)]
        items.append(dict(kind="counsel", title=teacher, location=room, slots=slots))
    # Skip what the board already has (the built-in samples share some titles), so nothing shows twice
    have = {(i["kind"], i["title"]) for i in db.list_items(con)}
    skipped = [d["title"] for d in items if (d["kind"], d["title"]) in have]
    items = [d for d in items if (d["kind"], d["title"]) not in have]
    ids = db.create_items(con, [server.validate_item(d) for d in items], user=WHO)
    if skipped:
        print(f"Skipped {len(skipped)} already on the board: " + "; ".join(skipped))
    # A paused notice, to show Pause and Resume in the panel
    db.create_item(con, server.validate_item(dict(kind="notice", title="Sports week (paused demo)",
                                                  body="Shown again when someone presses Resume.")), status="paused", user=WHO)
    # An exam date sheet: papers today (one slot under way, one later) and tomorrow
    classes = [("BS CS 1", "Calculus I"), ("BS CS 3", "Data Structures"), ("BS SE 5", "Operating Systems"), ("BS English 1", "Functional English"),
               ("BS Physics 3", "Mechanics"), ("BS Chemistry 5", "Organic Chemistry"), ("BS Maths 7", "Real Analysis"), ("BS Botany 3", "Plant Ecology")]
    slots = [(day(0), hm(-1), hm(2)), (day(0), hm(2), hm(5)), (day(1), "09:00", "12:00"), (day(1), "13:00", "16:00")]
    papers = [{"date": d, "start": a, "end": b, "class": c, "room": f"Room {k + 10}", "paper": p, "flag": ""}
              for d, a, b in slots if a < b for k, (c, p) in enumerate(classes[:6] if a < "12:00" else classes[2:])]
    db.save_sheet(con, None, "Demo final term date sheet", papers, "published", user=WHO)
    print(f"Added {len(ids) + 1} demo items and a date sheet with {len(papers)} papers")


if __name__ == "__main__":
    con = db.connect()
    if "--remove" in sys.argv:
        remove(con)
    elif any(i["created_by"] == WHO for i in db.list_items(con)):
        raise SystemExit("The demo is already there. Remove it first: deploy/demo-data.py --remove")
    else:
        add(con)
