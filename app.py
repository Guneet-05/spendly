import calendar
import os
from datetime import date, datetime

from flask import (
    Flask,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from database import queries
from database.db import (
    create_user,
    get_db,
    get_user_by_email,
    get_user_by_id,
    init_db,
    seed_db,
)

app = Flask(__name__)
# Dev-only fallback; set SECRET_KEY in the environment for anything real.
app.secret_key = os.environ.get("SECRET_KEY", "dev-only-change-me")

with app.app_context():
    init_db()
    seed_db()


# ------------------------------------------------------------------ #
# Date filter helpers                                                 #
# ------------------------------------------------------------------ #

def parse_date(value):
    """Return the date for a YYYY-MM-DD string, or None if it is not one."""
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def months_ago(day, months):
    """Return the date `months` before `day`, clamped to the month's end."""
    year, month_index = divmod(day.year * 12 + day.month - 1 - months, 12)
    month = month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def date_presets(today):
    """Return the quick-select ranges; "All Time" has no bounds."""
    month_end = today.replace(
        day=calendar.monthrange(today.year, today.month)[1]
    )
    ranges = [
        ("This Month", today.replace(day=1), month_end),
        ("Last 3 Months", months_ago(today, 3), today),
        ("Last 6 Months", months_ago(today, 6), today),
    ]
    presets = [
        {"label": label, "date_from": start.isoformat(), "date_to": end.isoformat()}
        for label, start, end in ranges
    ]
    presets.append({"label": "All Time", "date_from": None, "date_to": None})
    return presets


# ------------------------------------------------------------------ #
# Routes                                                              #
# ------------------------------------------------------------------ #

@app.route("/")
def landing():
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html")

    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not name or not email or not password:
        error = "All fields are required."
    elif len(password) < 8:
        error = "Password must be at least 8 characters."
    elif create_user(name, email, password) is None:
        error = "An account with that email already exists."
    else:
        flash("Account created! Please sign in.", "success")
        return redirect(url_for("login"))

    return (
        render_template("register.html", error=error, name=name, email=email),
        400,
    )


@app.context_processor
def inject_current_user():
    user_id = session.get("user_id")
    return {"current_user": get_user_by_id(user_id) if user_id else None}


@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("user_id"):
        return redirect(url_for("profile"))

    if request.method == "GET":
        return render_template("login.html")

    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    user = get_user_by_email(email) if email and password else None
    if user is None or not check_password_hash(user["password_hash"], password):
        return (
            render_template(
                "login.html", error="Invalid email or password.", email=email
            ),
            400,
        )

    session.clear()
    session["user_id"] = user["id"]
    return redirect(url_for("profile"))


@app.route("/terms")
def terms():
    return render_template("terms.html")


@app.route("/privacy")
def privacy():
    return render_template("privacy.html")


# ------------------------------------------------------------------ #
# Placeholder routes — students will implement these                  #
# ------------------------------------------------------------------ #

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("login"))


@app.route("/profile")
def profile():
    user_id = session.get("user_id")
    user = queries.get_user_by_id(user_id) if user_id else None
    if user is None:
        session.clear()
        return redirect(url_for("login"))

    initials = "".join(part[0] for part in user["name"].split()[:2]).upper() or "?"

    # --- Date filter ---
    start = parse_date(request.args.get("date_from"))
    end = parse_date(request.args.get("date_to"))
    date_from = date_to = None
    if start and end:
        if start > end:
            flash("Start date must be before end date.", "error")
        else:
            date_from, date_to = start.isoformat(), end.isoformat()
    date_range = {"date_from": date_from, "date_to": date_to}

    presets = date_presets(date.today())
    active_preset = next(
        (
            p["label"]
            for p in presets
            if (p["date_from"], p["date_to"]) == (date_from, date_to)
        ),
        None,
    )
    # --- end date filter ---

    # --- Transaction history (subagent 1) ---
    transactions = queries.get_recent_transactions(user_id, **date_range)
    # --- end transaction history ---

    # --- Summary stats (subagent 2) ---
    stats = queries.get_summary_stats(user_id, **date_range)
    # --- end summary stats ---

    # --- Category breakdown (subagent 3) ---
    categories = queries.get_category_breakdown(user_id, **date_range)
    # --- end category breakdown ---

    return render_template(
        "profile.html",
        user=user,
        initials=initials,
        member_since=user["member_since"],
        stats=stats,
        categories=categories,
        transactions=transactions,
        presets=presets,
        active_preset=active_preset,
        **date_range,
    )


@app.route("/expenses/add")
def add_expense():
    return "Add expense — coming in Step 7"


@app.route("/expenses/<int:id>/edit")
def edit_expense(id):
    return "Edit expense — coming in Step 8"


@app.route("/expenses/<int:id>/delete")
def delete_expense(id):
    return "Delete expense — coming in Step 9"


if __name__ == "__main__":
    app.run(debug=True, port=5001)
