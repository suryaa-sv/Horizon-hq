"""Automated checks for Horizon HQ.  Run:  python test_horizon.py
Uses the real database file - delete horizon.db afterwards to reset the demo."""
import os, sys, sqlite3
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from datetime import date, timedelta
import app as A
from db import DATABASE
from rules import build_month_grid, calculate_leave_days, parse_month, ranges_overlap, shift_month
A.app.config["TESTING"] = True

def login(c, u, p): return c.post("/login", data={"username": u, "password": p}, follow_redirects=True)
def apply(c, f, t, typ="Casual", r="trip"):
    return c.post("/apply", data={"from_date": f, "to_date": t, "reason": r, "leave_type": typ}, follow_redirects=True)
def q(sql, *a):
    d = sqlite3.connect(DATABASE); row = d.execute(sql, a).fetchone(); d.close(); return row[0]
bal = lambda u: q("select leave_balance from users where username=?", u)
count = lambda: q("select count(*) from leave_requests")
status = lambda i: q("select status from leave_requests where id=?", i)
failed = []
def ok(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond: failed.append(name)

today = date.today()
mon = today + timedelta(days=(7 - today.weekday()) % 7 or 7)    # next Monday
iso = lambda d: d.isoformat()

# ---- pure rules ----
ok("rules: Mon-Sun = 6 days", calculate_leave_days(mon, mon + timedelta(6)) == 6)
ok("rules: Sunday only = 0 days", calculate_leave_days(mon + timedelta(6), mon + timedelta(6)) == 0)
ok("rules: overlap logic", ranges_overlap(mon, mon+timedelta(2), mon+timedelta(2), mon+timedelta(4)) and not ranges_overlap(mon, mon+timedelta(1), mon+timedelta(2), mon+timedelta(3)))
ok("rules: month shift across year", shift_month(2026, 12, 1) == (2027, 1) and shift_month(2026, 1, -1) == (2025, 12))
ok("rules: bad month falls back", parse_month("garbage") == (today.year, today.month))
grid = build_month_grid(2026, 12, [])
ok("rules: grid has 7 columns, Sunday last", all(len(w) == 7 for w in grid) and all(w[6]["is_sunday"] for w in grid))

# ---- login / session ----
c = A.app.test_client()
for _ in range(3): r = login(c, "emp2", "wrong")
ok("3rd failure shows blocked", b"blocked" in r.data)
ok("correct password refused after block", b"blocked" in login(c, "emp2", "emp123").data)
for _ in range(3): login(c, "ghost", "x")
ok("unknown username blocked after 3", b"blocked" in login(c, "ghost", "x").data)
c2 = A.app.test_client()
ok("pages need login", all(c2.get(p).status_code == 302 for p in ("/employee", "/manager", "/calendar")))
login(c2, "emp1", "emp123"); c2.get("/logout")
ok("logout clears session", c2.get("/employee").status_code == 302)

# ---- employee validations ----
e = A.app.test_client(); login(e, "emp1", "emp123")
ok("past date rejected", b"cannot be in the past" in apply(e, iso(today - timedelta(1)), iso(today + timedelta(2))).data)
ok("reversed dates rejected", b"cannot be before" in apply(e, iso(mon + timedelta(3)), iso(mon)).data)
ok("Sunday-only rejected", b"only Sundays" in apply(e, iso(mon + timedelta(6)), iso(mon + timedelta(6))).data)
ok("invalid leave type rejected", b"valid leave type" in apply(e, iso(mon), iso(mon), typ="Hacked").data)
ok("nothing saved by invalid requests", count() == 0)
ok("Mon-Sun = 6 days submitted", b"6 working day" in apply(e, iso(mon), iso(mon + timedelta(6)), typ="Sick").data)
ok("overlap rejected", b"overlap" in apply(e, iso(mon + timedelta(2)), iso(mon + timedelta(9))).data)
ok("next-week day allowed", b"submitted" in apply(e, iso(mon + timedelta(7)), iso(mon + timedelta(7)), typ="Study").data)
dash = e.get("/employee").data
ok("employee dashboard: balance, form, history", b"Remaining leave balance" in dash and b"Apply for leave" in dash and b"Sick" in dash)
ok("awaiting-approval days shown (7 pending)", b"<strong>7</strong>" in dash)

# ---- cancel ----
e.post("/cancel/2"); ok("employee cancels own Pending", status(2) == "Cancelled")
ok("cancelled leave frees the dates", b"submitted" in apply(e, iso(mon + timedelta(7)), iso(mon + timedelta(7))).data)   # id 3
e2 = A.app.test_client(); d = sqlite3.connect(DATABASE); d.execute("delete from login_attempts"); d.commit(); d.close()
login(e2, "emp2", "emp123"); e2.post("/cancel/1")
ok("cannot cancel someone else's request", status(1) == "Pending")

# ---- calendar ----
cal = e.get(f"/calendar?month={mon.year}-{mon.month:02d}").data
ok("employee calendar shows own leave", b"chip-pending" in cal and b"My calendar" in cal)
ok("calendar: bad month does not crash", e.get("/calendar?month=zzz").status_code == 200)

# ---- manager ----
m = A.app.test_client(); login(m, "manager1", "manager123")
page = m.get("/manager").data
ok("manager sees name, days, type, stats", b"Arjun Pillai" in page and b"working day" in page and b"Pending requests" in page)
n = count(); r = m.post("/apply", data={"from_date": iso(mon + timedelta(20)), "to_date": iso(mon + timedelta(21)), "reason": "x", "leave_type": "Casual"}, follow_redirects=True)
ok("manager cannot apply (backend)", count() == n and b"Access denied" in r.data)
ok("manager page has no apply form", b"Apply for leave" not in page)
ok("employee blocked from manager page", b"Access denied" in e.get("/manager", follow_redirects=True).data)
e.post("/approve/1"); ok("employee cannot approve", bal("emp1") == 12)
m.post("/approve/1", data={"note": "Enjoy!"}); ok("approve deducts 6 (Sunday skipped)", bal("emp1") == 6)
ok("manager note stored", q("select manager_note from leave_requests where id=1") == "Enjoy!")
m.post("/approve/1"); ok("double approve does not deduct again", bal("emp1") == 6)
ok("upcoming approved leave listed", b"Upcoming approved leave" in m.get("/manager").data)
mc = m.get(f"/calendar?month={mon.year}-{mon.month:02d}").data
ok("manager team calendar shows names", b"Team calendar" in mc and b"Arjun" in mc and b"chip-approved" in mc)
m.post("/reject/3", data={"note": ""}); ok("reject without note blocked", status(3) == "Pending")
m.post("/reject/3", data={"note": "Team deadline"}); ok("reject with note works", status(3) == "Rejected" and bal("emp1") == 6)
ok("employee sees manager note", b"Team deadline" in e.get("/employee").data)

# ---- over-balance ----
apply(e2, iso(mon + timedelta(30)), iso(mon + timedelta(44)))       # 13 working days -> id 4
ok("manager card flags 'Exceeds balance'", b"Exceeds balance" in m.get("/manager").data)
r = m.post("/approve/4", data={"note": ""}, follow_redirects=True)
ok("over-balance approval blocked with warning", bal("emp2") == 12 and b"Cannot approve" in r.data and status(4) == "Pending")

print("\nALL PASSED" if not failed else f"\n{len(failed)} FAILED: {failed}")
sys.exit(1 if failed else 0)
