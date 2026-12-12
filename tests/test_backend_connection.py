import re

import pytest

import database.db as db
from app import app
from database.queries import (
    get_category_breakdown,
    get_recent_transactions,
    get_summary_stats,
    get_user_by_id,
)

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
EMPTY_STATS = {"total_spent": 0, "transaction_count": 0, "top_category": "—"}


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()


@pytest.fixture
def client():
    app.config["TESTING"] = True
    return app.test_client()


def make_user(email="a@example.com", expenses=()):
    """Create a user with (amount, category, date, description) expenses."""
    user_id = db.create_user("Test User", email, "password123")
    conn = db.get_db()
    try:
        conn.executemany(
            "INSERT INTO expenses (user_id, amount, category, date, description) "
            "VALUES (?, ?, ?, ?, ?)",
            [(user_id, *expense) for expense in expenses],
        )
        conn.commit()
    finally:
        conn.close()
    return user_id


def expense(amount=10, category="Food", day="2026-01-15", description="Item"):
    return (amount, category, day, description)


# --- get_user_by_id -----------------------------------------------------


def test_user_details():
    user_id = make_user()
    conn = db.get_db()
    try:
        conn.execute(
            "UPDATE users SET created_at = ? WHERE id = ?",
            ("2026-01-05 10:00:00", user_id),
        )
        conn.commit()
    finally:
        conn.close()

    assert get_user_by_id(user_id) == {
        "name": "Test User",
        "email": "a@example.com",
        "member_since": "January 2026",
    }


def test_unknown_user_is_none():
    assert get_user_by_id(9999) is None


# --- get_recent_transactions --------------------------------------------


def test_transaction_keys_and_formatting():
    user_id = make_user(expenses=[expense(12.5, "Food", "2026-12-08", "Lunch")])
    conn = db.get_db()
    expense_id = conn.execute("SELECT id FROM expenses").fetchone()["id"]
    conn.close()
    assert get_recent_transactions(user_id) == [
        {
            "date": "8 Dec 2026",
            "description": "Lunch",
            "category": "Food",
            "amount": 12.5,
            "id": expense_id,
            "date_iso": "2026-12-08",
            "description_raw": "Lunch",
        }
    ]


@pytest.mark.parametrize("description", [None, ""])
def test_missing_description_becomes_dash(description):
    user_id = make_user(expenses=[expense(description=description)])
    assert get_recent_transactions(user_id)[0]["description"] == "—"


def test_transactions_ordered_by_date_then_newest_id():
    user_id = make_user(
        expenses=[
            expense(day="2026-03-01", description="middle first"),
            expense(day="2025-01-15", description="oldest"),
            expense(day="2027-01-02", description="future"),
            expense(day="2026-03-01", description="middle second"),
        ]
    )
    assert [t["description"] for t in get_recent_transactions(user_id)] == [
        "future",
        "middle second",
        "middle first",
        "oldest",
    ]


def test_transaction_limit():
    user_id = make_user(
        expenses=[expense(day=f"2026-11-{day:02d}") for day in range(1, 13)]
    )
    assert len(get_recent_transactions(user_id)) == 10
    assert [t["date"] for t in get_recent_transactions(user_id, limit=2)] == [
        "12 Nov 2026",
        "11 Nov 2026",
    ]


# --- get_summary_stats --------------------------------------------------


def test_stats_cover_all_time():
    user_id = make_user(
        expenses=[
            expense(10.25, "Food", "2001-01-01"),
            expense(5.50, "Bills", "2026-12-01"),
        ]
    )
    assert get_summary_stats(user_id) == {
        "total_spent": 15.75,
        "transaction_count": 2,
        "top_category": "Food",
    }


def test_top_category_uses_summed_amount():
    user_id = make_user(expenses=[expense(50, "Bills"), expense(30), expense(30)])
    assert get_summary_stats(user_id)["top_category"] == "Food"


def test_top_category_tie_ignores_float_noise():
    user_id = make_user(
        expenses=[
            expense(0.1, "Transport"),
            expense(0.2, "Transport"),
            expense(0.3, "Food"),
        ]
    )
    assert get_summary_stats(user_id)["top_category"] == "Food"


# --- get_category_breakdown ---------------------------------------------


def test_breakdown_orders_by_amount_then_name():
    user_id = make_user(
        expenses=[
            expense(10, "Transport"),
            expense(30, "Food"),
            expense(40, "Bills"),
            expense(10, "Food"),
            expense(10, "Health"),
        ]
    )
    assert get_category_breakdown(user_id) == [
        {"name": "Bills", "amount": 40, "pct": 40},
        {"name": "Food", "amount": 40, "pct": 40},
        {"name": "Health", "amount": 10, "pct": 10},
        {"name": "Transport", "amount": 10, "pct": 10},
    ]


@pytest.mark.parametrize(
    "count, expected",
    [
        # Plain rounding gives 33 + 33 + 33 = 99.
        (3, [34, 33, 33]),
        # Plain rounding gives 17 * 6 = 102, so the remainder is negative.
        (6, [15, 17, 17, 17, 17, 17]),
    ],
)
def test_breakdown_pct_sums_to_100(count, expected):
    user_id = make_user(
        expenses=[expense(1, category) for category in db.CATEGORIES[:count]]
    )
    result = get_category_breakdown(user_id)
    assert [item["pct"] for item in result] == expected


# --- empty and isolated users -------------------------------------------


def test_user_without_expenses():
    user_id = make_user()
    assert get_summary_stats(user_id) == EMPTY_STATS
    assert get_recent_transactions(user_id) == []
    assert get_category_breakdown(user_id) == []


def test_users_only_see_their_own_expenses():
    first = make_user("a@example.com", [expense(25, "Food")])
    second = make_user("b@example.com", [expense(75, "Bills")])

    assert get_summary_stats(first)["total_spent"] == 25
    assert [t["amount"] for t in get_recent_transactions(first)] == [25]
    assert [c["name"] for c in get_category_breakdown(first)] == ["Food"]
    assert get_summary_stats(second)["total_spent"] == 75


# --- GET /profile -------------------------------------------------------


def test_profile_redirects_when_signed_out(client):
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_profile_shows_seed_user_data(client):
    db.seed_db()
    client.post("/login", data=DEMO)
    response = client.get("/profile")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Demo User" in page
    assert "demo@spendly.com" in page
    assert "₹373.54" in page

    user_id = db.get_user_by_email(DEMO["email"])["id"]
    assert get_summary_stats(user_id) == {
        "total_spent": 373.54,
        "transaction_count": 8,
        "top_category": "Bills",
    }
    breakdown = get_category_breakdown(user_id)
    assert {c["name"] for c in breakdown} == set(db.CATEGORIES)
    assert sum(c["pct"] for c in breakdown) == 100
    assert page.count("<progress") == 7

    dates = re.findall(r'profile-table__date">([^<]+)<', page)
    assert dates == [t["date"] for t in get_recent_transactions(user_id)]
    assert len(dates) == 8
    descriptions = re.findall(r'profile-table__desc">([^<]+)<', page)
    assert descriptions[0] == "Weekly groceries"  # latest seeded day
    assert descriptions[-1] == "Lunch at cafe"  # earliest seeded day


def test_profile_for_new_user_shows_empty_states(client):
    make_user()
    client.post("/login", data={"email": "a@example.com", "password": "password123"})
    response = client.get("/profile")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "₹0.00" in page
    assert "No expenses yet." in page
    assert "No spending to break down yet." in page
    assert "cat-badge" not in page
