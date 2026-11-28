"""
Horizon HQ - a role-based Leave Portal built with Flask + SQLite.

  app.py    -> routes (what happens on each URL)
  db.py     -> database connection, tables, demo users
  rules.py  -> pure business rules (Sunday exclusion, overlap, calendar grid)
  templates/ -> all HTML (Jinja2), static/ -> CSS
"""

from datetime import date, datetime
from functools import wraps

from flask import (Flask, flash, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash

import db
from db import DEMO_ACCOUNTS, STARTING_LEAVE_BALANCE, get_db
from rules import (build_month_grid, calculate_leave_days, parse_date,
                   parse_month, ranges_overlap, shift_month)

MAX_LOGIN_ATTEMPTS = 3                                  # failed logins before blocking
LEAVE_TYPES = ["Casual", "Sick", "Emergency", "Study"]  # allowed leave categories

app = Flask(__name__)
app.secret_key = "horizon-hq-demo-secret-key"           # signs the session cookie
db.init_app(app)                                        # create tables + demo users


# --------------------------------------------------------------------------
# Helper functions that need the database
# --------------------------------------------------------------------------
def has_overlapping_leave(user_id, from_date, to_date):
    """True if the new range overlaps a Pending or Approved leave of this user."""
    rows = get_db().execute(
        "SELECT from_date, to_date FROM leave_requests "
        "WHERE user_id = ? AND status IN ('Pending', 'Approved')",
        (user_id,),
    ).fetchall()
    return any(
        ranges_overlap(from_date, to_date, parse_date(r["from_date"]), parse_date(r["to_date"]))
        for r in rows
    )


def get_failed_attempts(username):
    row = get_db().execute(
        "SELECT failed_count FROM login_attempts WHERE username = ?", (username,)
    ).fetchone()
    return row["failed_count"] if row else 0


def record_failed_attempt(username):
    """Add one failed attempt for this username and return the new total."""
    connection = get_db()
    connection.execute(
        "INSERT INTO login_attempts (username, failed_count) VALUES (?, 1) "
        "ON CONFLICT(username) DO UPDATE SET failed_count = failed_count + 1",
        (username,),
    )
    connection.commit()
    return get_failed_attempts(username)


def clear_failed_attempts(username):
    connection = get_db()
    connection.execute("DELETE FROM login_attempts WHERE username = ?", (username,))
    connection.commit()


# --------------------------------------------------------------------------
# Access-control decorators
# --------------------------------------------------------------------------
def login_required(view):
    """Only logged-in users may open the page; others go to the login screen."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(role):
    """Only users with this role may use the route (stacked under login_required)."""
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if session.get("role") != role:
                flash(f"Access denied: only a {role} can do this.", "error")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


# --------------------------------------------------------------------------
# Authentication
# --------------------------------------------------------------------------
@app.route("/")
def index():
    return redirect(url_for("dashboard"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if "user_id" in session:
        return redirect(url_for("dashboard"))

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        # 1. A blocked username can never log in, even with the right password
        if get_failed_attempts(username) >= MAX_LOGIN_ATTEMPTS:
            flash("Login blocked after 3 failed attempts. Please contact the administrator.", "error")
            return render_template("login.html", demo_accounts=DEMO_ACCOUNTS)

        # 2. Check the credentials
        user = get_db().execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            clear_failed_attempts(username)
            session.clear()
            session["user_id"] = user["id"]
            session["full_name"] = user["full_name"]
            session["role"] = user["role"]
            session["department"] = user["department"]
            return redirect(url_for("dashboard"))

        # 3. Wrong credentials -> count the failure
        remaining = MAX_LOGIN_ATTEMPTS - record_failed_attempt(username)
        if remaining <= 0:
            flash("Too many failed attempts. This account is now blocked.", "error")
        else:
            flash(f"Invalid username or password. {remaining} attempt(s) left.", "error")

    return render_template("login.html", demo_accounts=DEMO_ACCOUNTS)


@app.route("/logout")
def logout():
    session.clear()                      # forget everything about this user
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# --------------------------------------------------------------------------
# Dashboards and calendar
# --------------------------------------------------------------------------
@app.route("/dashboard")
@login_required
def dashboard():
    """Send each user to the dashboard that matches their role."""
    if session["role"] == "manager":
        return redirect(url_for("manager_dashboard"))
    return redirect(url_for("employee_dashboard"))


@app.route("/employee")
@login_required
@role_required("employee")
def employee_dashboard():
    connection = get_db()
    user = connection.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    history = connection.execute(
        "SELECT * FROM leave_requests WHERE user_id = ? ORDER BY id DESC", (session["user_id"],)
    ).fetchall()
    pending_days = connection.execute(
        "SELECT COALESCE(SUM(leave_days), 0) FROM leave_requests "
        "WHERE user_id = ? AND status = 'Pending'", (session["user_id"],)
    ).fetchone()[0]

    balance = user["leave_balance"]
    used_days = STARTING_LEAVE_BALANCE - balance
    # Widths (in %) of the two coloured parts of the balance bar
    bar = {
        "used": round(used_days / STARTING_LEAVE_BALANCE * 100, 1),
        "pending": round(min(pending_days, balance) / STARTING_LEAVE_BALANCE * 100, 1),
    }
    return render_template(
        "employee_dashboard.html",
        balance=balance, used_days=used_days, pending_days=pending_days, bar=bar,
        total=STARTING_LEAVE_BALANCE, leave_types=LEAVE_TYPES, leave_requests=history,
        today=date.today(),
    )


@app.route("/manager")
@login_required
@role_required("manager")
def manager_dashboard():
    connection = get_db()
    today = date.today().isoformat()

    pending = connection.execute(
        "SELECT lr.*, u.full_name, u.department, u.leave_balance FROM leave_requests lr "
        "JOIN users u ON u.id = lr.user_id WHERE lr.status = 'Pending' ORDER BY lr.from_date"
    ).fetchall()
    stats = {
        "pending": len(pending),
        "away_today": connection.execute(
            "SELECT COUNT(*) FROM leave_requests WHERE status = 'Approved' "
            "AND ? BETWEEN from_date AND to_date", (today,)).fetchone()[0],
        "approved_month": connection.execute(
            "SELECT COUNT(*) FROM leave_requests WHERE status = 'Approved' "
            "AND strftime('%Y-%m', from_date) = strftime('%Y-%m', 'now')").fetchone()[0],
    }
    upcoming = connection.execute(
        "SELECT u.full_name, lr.from_date, lr.to_date, lr.leave_type FROM leave_requests lr "
        "JOIN users u ON u.id = lr.user_id "
        "WHERE lr.status = 'Approved' AND lr.to_date >= ? ORDER BY lr.from_date LIMIT 5", (today,)
    ).fetchall()
    return render_template("manager_dashboard.html", pending_requests=pending,
                           stats=stats, upcoming=upcoming, today=date.today())


@app.route("/calendar")
@login_required
def calendar_view():
    """Month calendar. Employees see their own leaves; managers see everyone's."""
    year, month = parse_month(request.args.get("month"))

    sql = ("SELECT lr.from_date, lr.to_date, lr.leave_type, lr.status, u.full_name "
           "FROM leave_requests lr JOIN users u ON u.id = lr.user_id "
           "WHERE lr.status IN ('Pending', 'Approved')")
    params = ()
    if session["role"] == "employee":
        sql += " AND lr.user_id = ?"
        params = (session["user_id"],)
    leaves = get_db().execute(sql, params).fetchall()

    prev_year, prev_month = shift_month(year, month, -1)
    next_year, next_month = shift_month(year, month, +1)
    return render_template(
        "calendar.html",
        weeks=build_month_grid(year, month, leaves),
        month_label=date(year, month, 1).strftime("%B %Y"),
        prev_month=f"{prev_year}-{prev_month:02d}",
        next_month=f"{next_year}-{next_month:02d}",
    )


# --------------------------------------------------------------------------
# Leave actions
# --------------------------------------------------------------------------
@app.route("/apply", methods=["POST"])
@login_required
@role_required("employee")        # backend block: a manager can never apply for leave
def apply_leave():
    from_date = parse_date(request.form.get("from_date"))
    to_date = parse_date(request.form.get("to_date"))
    reason = request.form.get("reason", "").strip()
    leave_type = request.form.get("leave_type", "")

    if from_date is None or to_date is None:
        flash("Please enter valid From and To dates.", "error")
    elif leave_type not in LEAVE_TYPES:            # whitelist (the form could be tampered with)
        flash("Please choose a valid leave type.", "error")
    elif not reason:
        flash("Please enter a reason for the leave.", "error")
    elif from_date < date.today():                 # Rule 1: no past start date
        flash("From date cannot be in the past.", "error")
    elif to_date < from_date:                      # Rule 2: end cannot be before start
        flash("To date cannot be before From date.", "error")
    elif has_overlapping_leave(session["user_id"], from_date, to_date):   # Rule 3: no overlap
        flash("These dates overlap with an existing Pending or Approved leave.", "error")
    else:
        days = calculate_leave_days(from_date, to_date)
        if days == 0:
            # The whole range is Sundays -> nothing to deduct, so nothing to request
            flash("The selected dates are only Sundays, which are not counted as leave.", "error")
        else:
            connection = get_db()
            connection.execute(
                "INSERT INTO leave_requests "
                "(user_id, from_date, to_date, reason, leave_type, leave_days, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'Pending', ?)",
                (session["user_id"], from_date.isoformat(), to_date.isoformat(), reason,
                 leave_type, days, datetime.now().strftime("%Y-%m-%d %H:%M")),
            )
            connection.commit()
            flash(f"{leave_type} leave request submitted ({days} working day(s)).", "success")
    return redirect(url_for("employee_dashboard"))


@app.route("/approve/<int:request_id>", methods=["POST"])
@login_required
@role_required("manager")
def approve_leave(request_id):
    connection = get_db()
    note = request.form.get("note", "").strip()
    leave = connection.execute("SELECT * FROM leave_requests WHERE id = ?", (request_id,)).fetchone()

    if leave is None or leave["status"] != "Pending":
        flash("This request is not available for approval.", "error")
        return redirect(url_for("manager_dashboard"))

    # Re-calculate the days (Sundays excluded) and compare with the live balance
    days = calculate_leave_days(parse_date(leave["from_date"]), parse_date(leave["to_date"]))
    employee = connection.execute("SELECT * FROM users WHERE id = ?", (leave["user_id"],)).fetchone()

    if days > employee["leave_balance"]:
        # Blocked: neither the balance nor the status is changed
        flash(f"Cannot approve: {employee['full_name']} needs {days} day(s) but only has "
              f"{employee['leave_balance']} day(s) left.", "warning")
        return redirect(url_for("manager_dashboard"))

    connection.execute("UPDATE users SET leave_balance = leave_balance - ? WHERE id = ?",
                       (days, employee["id"]))
    connection.execute("UPDATE leave_requests SET status = 'Approved', manager_note = ? WHERE id = ?",
                       (note, request_id))
    connection.commit()
    flash(f"Approved {days} day(s) for {employee['full_name']}.", "success")
    return redirect(url_for("manager_dashboard"))


@app.route("/reject/<int:request_id>", methods=["POST"])
@login_required
@role_required("manager")
def reject_leave(request_id):
    connection = get_db()
    note = request.form.get("note", "").strip()
    leave = connection.execute("SELECT * FROM leave_requests WHERE id = ?", (request_id,)).fetchone()

    if leave is None or leave["status"] != "Pending":
        flash("This request is not available for rejection.", "error")
    elif not note:
        flash("Please write a short reason in the note box before rejecting.", "warning")
    else:
        connection.execute("UPDATE leave_requests SET status = 'Rejected', manager_note = ? WHERE id = ?",
                           (note, request_id))
        connection.commit()
        flash("Leave request rejected.", "success")
    return redirect(url_for("manager_dashboard"))


@app.route("/cancel/<int:request_id>", methods=["POST"])
@login_required
@role_required("employee")
def cancel_leave(request_id):
    """Employees may withdraw their OWN requests while they are still Pending."""
    connection = get_db()
    result = connection.execute(
        "UPDATE leave_requests SET status = 'Cancelled' "
        "WHERE id = ? AND user_id = ? AND status = 'Pending'",
        (request_id, session["user_id"]),
    )
    connection.commit()
    if result.rowcount:
        flash("Leave request cancelled.", "success")
    else:
        flash("Only your own Pending requests can be cancelled.", "error")
    return redirect(url_for("employee_dashboard"))


if __name__ == "__main__":
    app.run(debug=True, port=5004)
