# 🌅 Horizon HQ - Leave Portal (Flask + SQLite)

A role-based leave portal with a sidebar workspace, a Python-built team calendar and live leave-balance tracking.

## Features
**Required rules**
- Login / logout with sessions; **a username is blocked after 3 failed attempts**
- Every employee starts with **12 leave days**; the dashboard shows the balance, the apply form and the request history
- Validations: no past `from_date`, `to_date >= from_date`, no overlap with Pending/Approved leave
- **Sundays are not counted**; approval is blocked (with a warning) if the days exceed the balance
- A manager cannot apply for leave (blocked in the UI *and* in the backend route)

**Extras that make this portal different**
- Sidebar workspace layout, split-screen login with click-to-fill demo accounts
- **Calendar page** built in Python (`calendar` module): employees see their own leave, managers see the whole team
- Balance bar showing *used* vs *awaiting approval* days
- Leave types (Casual / Sick / Emergency / Study) validated against a whitelist
- Live working-days preview while choosing dates
- Manager request cards with an "Exceeds balance" badge; manager notes (required when rejecting)
- Employees can cancel their own Pending requests
- Light / dark theme

## Demo accounts (auto-created)
| Role     | Username   | Password     |
|----------|------------|--------------|
| Manager  | `manager1` | `manager123` |
| Employee | `emp1`     | `emp123`     |
| Employee | `emp2`     | `emp123`     |

## Run
```bash
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

## Reset the demo (also unblocks locked users)
Stop the app, delete `horizon.db`, run `python app.py` again.

## Code structure
```
app.py        routes + decorators
db.py         connection, tables, demo users
rules.py      Sunday exclusion, overlap rule, calendar grid (pure Python)
templates/    base, login, employee_dashboard, manager_dashboard, calendar
static/       style.css
test_horizon.py   automated checks:  python test_horizon.py
```
