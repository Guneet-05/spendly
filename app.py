import os
from datetime import datetime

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
    user_row = get_user_by_id(user_id) if user_id else None
    if user_row is None:
        session.clear()
        return redirect(url_for("login"))

    name = user_row["name"]
    initials = "".join(part[0] for part in name.split()[:2]).upper() or "?"
    member_since = datetime.strptime(
        user_row["created_at"][:10], "%Y-%m-%d"
    ).strftime("%b %Y")

    # Hardcoded sample data: Step 5 replaces this with real queries.
    stats = {
        "total_spent": 7064.50,
        "transaction_count": 14,
        "top_category": "Shopping",
        "top_category_amount": 2499.00,
    }
    categories = [
        {"name": "Shopping", "total": 2499.00, "percent": 35},
        {"name": "Bills", "total": 1840.00, "percent": 26},
        {"name": "Food", "total": 1260.00, "percent": 18},
        {"name": "Entertainment", "total": 600.00, "percent": 8},
        {"name": "Transport", "total": 500.00, "percent": 7},
        {"name": "Health", "total": 365.50, "percent": 5},
    ]
    transactions = [
        {"date": "8 Dec 2026", "description": "Swiggy order",
         "category": "Food", "amount": 420.00},
        {"date": "7 Dec 2026", "description": "Metro card top-up",
         "category": "Transport", "amount": 500.00},
        {"date": "5 Dec 2026", "description": "Electricity bill",
         "category": "Bills", "amount": 1840.00},
        {"date": "4 Dec 2026", "description": "Pharmacy",
         "category": "Health", "amount": 365.50},
        {"date": "2 Dec 2026", "description": "Movie tickets",
         "category": "Entertainment", "amount": 600.00},
        {"date": "1 Dec 2026", "description": "Headphones",
         "category": "Shopping", "amount": 2499.00},
    ]

    return render_template(
        "profile.html",
        user={"name": name, "email": user_row["email"]},
        initials=initials,
        member_since=member_since,
        stats=stats,
        categories=categories,
        transactions=transactions,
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
