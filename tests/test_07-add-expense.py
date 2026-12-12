"""Tests for Step 7: add an expense from a modal on the profile page.

Contract: .claude/specs/07-add-expense.md

Isolation:
  * app.py initialises and seeds the database when it is imported, so DB_PATH
    is pointed at a temporary file *before* the import. Every test then gets
    its own empty temporary database. The real spendly.db is never opened.

Not covered here (needs a real browser): opening and closing the dialog,
Cancel/Escape, reload after save, keeping typed values on error, the redirect
and generic-error handling, and disabling the save button in flight.
"""

import os
import re
import sqlite3
import sys
import tempfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from flask import url_for

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import database.db as db  # noqa: E402

REAL_DB_PATH = db.DB_PATH
with tempfile.TemporaryDirectory() as _import_dir:
    db.DB_PATH = os.path.join(_import_dir, "import.db")
    try:
        import app as app_module  # noqa: E402
    finally:
        db.DB_PATH = REAL_DB_PATH

from database import queries  # noqa: E402

PASSWORD = "password123"
EMAIL = "adder@example.com"
OTHER_EMAIL = "other@example.com"
SEVEN_CATEGORIES = [
    "Food",
    "Transport",
    "Bills",
    "Health",
    "Entertainment",
    "Shopping",
    "Other",
]


# ------------------------------------------------------------------ #
# Fixtures                                                            #
# ------------------------------------------------------------------ #

@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    path = str(tmp_path / "test.db")
    monkeypatch.setattr(db, "DB_PATH", path)
    assert db.DB_PATH != REAL_DB_PATH, "Tests must not use the real database"
    db.init_db()
    return path


@pytest.fixture
def app(temp_db, monkeypatch):
    flask_app = app_module.app
    monkeypatch.setitem(flask_app.config, "TESTING", True)
    monkeypatch.setitem(flask_app.config, "SECRET_KEY", "test-secret")
    return flask_app


@pytest.fixture
def client(app):
    return app.test_client()


def _login(client, email):
    response = client.post(
        "/login", data={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 302, "Fixture login should succeed"


@pytest.fixture
def user_id():
    return db.create_user("Ada Adder", EMAIL, PASSWORD)


@pytest.fixture
def auth_client(client, user_id):
    _login(client, EMAIL)
    return client


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #

def _url(app, endpoint, **values):
    with app.test_request_context():
        return url_for(endpoint, **values)


def _form(**overrides):
    """A valid form; pass a field as None to leave it out."""
    form = {
        "amount": "150.50",
        "category": "Food",
        "date": "2026-03-15",
        "description": "Team lunch",
    }
    form.update(overrides)
    return {key: value for key, value in form.items() if value is not None}


def _add(client, **overrides):
    return client.post("/expenses/add", data=_form(**overrides))


def _rows():
    conn = db.get_db()
    try:
        return [
            dict(row)
            for row in conn.execute("SELECT * FROM expenses ORDER BY id")
        ]
    finally:
        conn.close()


def _flashes(client):
    with client.session_transaction() as session:
        return [tuple(item) for item in session.get("_flashes", [])]


def _assert_rejected(client, response):
    assert response.status_code == 400, "Invalid input must answer 400"
    assert response.is_json, "Validation errors must be JSON"
    body = response.get_json()
    assert set(body) == {"error"}, f"Expected only an 'error' key, got {body}"
    assert isinstance(body["error"], str) and body["error"].strip(), (
        "The error message must be a non-empty string"
    )
    assert _rows() == [], "Invalid input must write nothing"
    assert not [f for f in _flashes(client) if f[0] == "success"], (
        "Invalid input must not flash a success message"
    )


def _assert_saved(response):
    assert response.status_code == 201, (
        f"Expected 201, got {response.status_code}: {response.get_data(True)}"
    )
    rows = _rows()
    assert len(rows) == 1, "Exactly one expense should be written"
    return rows[0]


def _assert_sent_to_login(app, response):
    assert response.status_code == 302, "Expected a redirect"
    location = urlsplit(response.headers["Location"]).path
    assert location == _url(app, "login"), "Expected a redirect to /login"


class Node:
    def __init__(self, tag, attrs=()):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parts = []

    def walk(self):
        yield self
        for part in self.parts:
            if isinstance(part, Node):
                yield from part.walk()

    def text(self):
        raw = " ".join(
            p if isinstance(p, str) else p.text() for p in self.parts
        )
        return " ".join(raw.split())

    def find_all(self, tag=None, **attrs):
        return [
            node for node in self.walk()
            if (tag is None or node.tag == tag)
            and all(node.attrs.get(k) == v for k, v in attrs.items())
        ]

    def one(self, tag=None, **attrs):
        found = self.find_all(tag, **attrs)
        assert len(found) == 1, (
            f"Expected one <{tag or '*'}> with {attrs}, found {len(found)}"
        )
        return found[0]

    def classes(self):
        return (self.attrs.get("class") or "").split()


class TreeBuilder(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack = [Node("document")]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs)
        self.stack[-1].parts.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].parts.append(Node(tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        self.stack[-1].parts.append(data)


def _profile(client, **kwargs):
    response = client.get("/profile", **kwargs)
    assert response.status_code == 200, "Profile page should render"
    builder = TreeBuilder()
    builder.feed(response.get_data(as_text=True))
    return builder.stack[0]


def _transaction_rows(page):
    panel = page.one("section", **{"aria-labelledby": "recent-heading"})
    return [
        [cell.text() for cell in row.find_all("td")]
        for body in panel.find_all("tbody")
        for row in body.find_all("tr")
    ]


# ------------------------------------------------------------------ #
# create_expense() helper                                             #
# ------------------------------------------------------------------ #

class TestCreateExpense:
    def test_create_expense_valid_row_commits_and_returns_new_id(
        self, user_id
    ):
        first = db.create_expense(user_id, 10.5, "Food", "2026-03-01", "a")
        second = db.create_expense(user_id, 20.0, "Bills", "2026-03-02", "b")

        rows = _rows()  # read through a separate connection
        assert [row["id"] for row in rows] == [first, second]
        stored = {
            key: rows[0][key]
            for key in ("user_id", "amount", "category", "date", "description")
        }
        assert stored == {
            "user_id": user_id,
            "amount": 10.5,
            "category": "Food",
            "date": "2026-03-01",
            "description": "a",
        }

    def test_create_expense_none_description_stored_as_null(self, user_id):
        db.create_expense(user_id, 1.0, "Other", "2026-03-01", None)
        assert _rows()[0]["description"] is None

    def test_create_expense_closes_its_connection(self, user_id, monkeypatch):
        opened = []
        real_get_db = db.get_db

        def tracking_get_db():
            conn = real_get_db()
            opened.append(conn)
            return conn

        monkeypatch.setattr(db, "get_db", tracking_get_db)
        db.create_expense(user_id, 1.0, "Other", "2026-03-01", None)

        assert opened, "create_expense should use get_db()"
        for conn in opened:
            with pytest.raises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_create_expense_unknown_user_raises_integrity_error(self):
        with pytest.raises(sqlite3.IntegrityError):
            db.create_expense(9999, 1.0, "Other", "2026-03-01", None)
        assert _rows() == []

    def test_create_expense_lives_in_db_not_read_only_queries(self):
        assert callable(getattr(db, "create_expense", None))
        assert "def create_expense" not in Path(queries.__file__).read_text(
            encoding="utf-8"
        )


# ------------------------------------------------------------------ #
# Route methods and auth guard                                        #
# ------------------------------------------------------------------ #

class TestRouteAndAuth:
    def test_get_add_expense_signed_in_returns_405(self, auth_client):
        assert auth_client.get("/expenses/add").status_code == 405

    def test_get_add_expense_signed_out_returns_405(self, client):
        assert client.get("/expenses/add").status_code == 405

    def test_post_signed_out_redirects_to_login_and_saves_nothing(
        self, app, client, user_id
    ):
        response = _add(client)
        _assert_sent_to_login(app, response)
        assert _rows() == []

    def test_post_signed_out_invalid_input_still_redirects_to_login(
        self, app, client
    ):
        response = _add(client, amount="abc")
        _assert_sent_to_login(app, response)
        assert _rows() == []

    def test_post_after_logout_redirects_to_login_and_saves_nothing(
        self, app, auth_client
    ):
        auth_client.get("/logout")
        response = _add(auth_client)
        _assert_sent_to_login(app, response)
        assert _rows() == []

    def test_post_deleted_session_user_redirects_to_login_and_saves_nothing(
        self, app, auth_client, user_id
    ):
        conn = db.get_db()
        try:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()

        response = _add(auth_client)
        _assert_sent_to_login(app, response)
        assert _rows() == []

    def test_post_deleted_session_user_following_redirect_reaches_login(
        self, app, auth_client, user_id
    ):
        conn = db.get_db()
        try:
            conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()

        response = auth_client.post(
            "/expenses/add", data=_form(), follow_redirects=True
        )
        assert response.status_code == 200, "Must not loop between redirects"
        assert response.request.path == _url(app, "login")


# ------------------------------------------------------------------ #
# Happy path                                                          #
# ------------------------------------------------------------------ #

class TestSaveExpense:
    def test_post_valid_form_returns_201_json(self, auth_client):
        response = _add(auth_client)
        assert response.status_code == 201
        assert response.is_json, "The route answers with JSON"

    def test_post_valid_form_writes_row_for_session_user(
        self, auth_client, user_id
    ):
        row = _assert_saved(_add(auth_client))
        assert row["user_id"] == user_id
        assert row["amount"] == 150.50
        assert row["category"] == "Food"
        assert row["date"] == "2026-03-15"
        assert row["description"] == "Team lunch"

    def test_post_multipart_form_data_is_saved(self, auth_client):
        response = auth_client.post(
            "/expenses/add", data=_form(), content_type="multipart/form-data"
        )
        _assert_saved(response)

    def test_post_valid_form_flashes_success_message(self, auth_client):
        _assert_saved(_add(auth_client))
        success = [m for c, m in _flashes(auth_client) if c == "success"]
        assert len(success) == 1 and success[0].strip()

    def test_post_forged_user_id_is_ignored(self, auth_client, user_id):
        other_id = db.create_user("Other", OTHER_EMAIL, PASSWORD)
        response = auth_client.post(
            f"/expenses/add?user_id={other_id}",
            data=_form(user_id=str(other_id)),
        )
        assert _assert_saved(response)["user_id"] == user_id


# ------------------------------------------------------------------ #
# Amount validation                                                   #
# ------------------------------------------------------------------ #

class TestAmount:
    @pytest.mark.parametrize(
        "amount",
        [
            None, "", "   ", "abc", "12,50", "₹100", "1; DROP TABLE expenses",
            "0", "0.00", "-5", "-0.01", "0.001", "0.004",
            "nan", "NaN", "inf", "-inf", "Infinity", "1e309",
            "10000000.01", "10000001", "1e300",
        ],
    )
    def test_post_invalid_amount_returns_400_and_writes_nothing(
        self, auth_client, amount
    ):
        _assert_rejected(auth_client, _add(auth_client, amount=amount))

    @pytest.mark.parametrize(
        "amount, stored",
        [
            ("0.01", 0.01),
            ("0.006", 0.01),
            ("1", 1.0),
            ("12.344", 12.34),
            ("12.346", 12.35),
            ("10000000", 10_000_000.0),
            ("10000000.00", 10_000_000.0),
        ],
    )
    def test_post_valid_amount_is_stored_rounded_to_two_decimals(
        self, auth_client, amount, stored
    ):
        row = _assert_saved(_add(auth_client, amount=amount))
        assert row["amount"] == stored


# ------------------------------------------------------------------ #
# Category validation                                                 #
# ------------------------------------------------------------------ #

class TestCategory:
    @pytest.mark.parametrize(
        "category",
        [None, "", "Groceries", "food", "FOOD", "Food' OR '1'='1"],
    )
    def test_post_unknown_category_returns_400_and_writes_nothing(
        self, auth_client, category
    ):
        _assert_rejected(auth_client, _add(auth_client, category=category))

    @pytest.mark.parametrize("category", SEVEN_CATEGORIES)
    def test_post_each_listed_category_is_saved(self, auth_client, category):
        row = _assert_saved(_add(auth_client, category=category))
        assert row["category"] == category


# ------------------------------------------------------------------ #
# Date validation                                                     #
# ------------------------------------------------------------------ #

class TestDate:
    @pytest.mark.parametrize(
        "value",
        [
            None, "", "not-a-date", "2026-13-01", "2026-00-10", "2026-02-30",
            "2025-02-29", "15-03-2026", "2026/03/15", "20260315",
            "2026-03-15T10:00:00", "2026-03-15'; --",
        ],
    )
    def test_post_missing_or_malformed_date_returns_400_and_writes_nothing(
        self, auth_client, value
    ):
        _assert_rejected(auth_client, _add(auth_client, date=value))

    @pytest.mark.parametrize(
        "value", ["1999-01-01", "2024-02-29", "2099-12-31"]
    )
    def test_post_past_leap_and_future_dates_are_saved(
        self, auth_client, value
    ):
        assert _assert_saved(_add(auth_client, date=value))["date"] == value


# ------------------------------------------------------------------ #
# Description handling                                                #
# ------------------------------------------------------------------ #

class TestDescription:
    @pytest.mark.parametrize("description", [None, "", "   ", " \t\n "])
    def test_post_empty_description_is_stored_as_null(
        self, auth_client, description
    ):
        row = _assert_saved(_add(auth_client, description=description))
        assert row["description"] is None

    def test_post_description_is_stripped(self, auth_client):
        row = _assert_saved(_add(auth_client, description="  Bus fare \n"))
        assert row["description"] == "Bus fare"

    @pytest.mark.parametrize(
        "description",
        ["a" * 200, "é" * 200, "  " + "a" * 200 + "  "],
        ids=["ascii-200", "unicode-200", "padded-200"],
    )
    def test_post_200_character_description_is_saved(
        self, auth_client, description
    ):
        row = _assert_saved(_add(auth_client, description=description))
        assert row["description"] == description.strip()

    @pytest.mark.parametrize("length", [201, 5000])
    def test_post_too_long_description_returns_400_and_writes_nothing(
        self, auth_client, length
    ):
        response = _add(auth_client, description="a" * length)
        _assert_rejected(auth_client, response)

    def test_post_sql_in_description_is_stored_literally(self, auth_client):
        text = "x'); DROP TABLE expenses; --"
        row = _assert_saved(_add(auth_client, description=text))
        assert row["description"] == text

    def test_profile_markup_in_description_is_escaped(self, auth_client):
        text = "<script>alert(1)</script>"
        _assert_saved(_add(auth_client, description=text))
        html = auth_client.get("/profile").get_data(as_text=True)
        assert text not in html, "Description must be HTML-escaped"
        assert "&lt;script&gt;" in html


# ------------------------------------------------------------------ #
# Profile reflects the new expense                                    #
# ------------------------------------------------------------------ #

class TestProfileAfterSave:
    def test_profile_totals_count_and_breakdown_include_new_expenses(
        self, auth_client
    ):
        for amount, category in (("100.25", "Food"), ("50.25", "Bills")):
            response = _add(auth_client, amount=amount, category=category)
            assert response.status_code == 201

        page = _profile(auth_client)
        stats = page.one("section", **{"aria-label": "Spending summary"}).text()
        assert "₹150.50" in stats, "Total should include both expenses"
        assert "2" in stats.split(), "Transaction count should be 2"

        breakdown = page.one(
            "section", **{"aria-labelledby": "breakdown-heading"}
        ).text()
        for expected in ("Food", "₹100.25", "Bills", "₹50.25"):
            assert expected in breakdown, f"Breakdown lacks {expected}"

    def test_profile_expense_dated_today_appears_in_recent_transactions(
        self, auth_client
    ):
        response = _add(
            auth_client, date=date.today().isoformat(), description="Today tea"
        )
        assert response.status_code == 201

        rows = _transaction_rows(_profile(auth_client))
        assert len(rows) == 1
        assert "Today tea" in rows[0]
        assert "₹150.50" in rows[0], "Amount should be shown in rupees"

    def test_profile_empty_description_shows_dash(self, auth_client):
        assert _add(auth_client, description="").status_code == 201
        rows = _transaction_rows(_profile(auth_client))
        assert len(rows) == 1
        assert rows[0][1] == "—"

    def test_profile_date_filter_still_applies_after_save(self, auth_client):
        assert _add(
            auth_client, date="2026-03-15", description="inside"
        ).status_code == 201
        assert _add(
            auth_client, date="2026-04-15", description="outside"
        ).status_code == 201

        page = _profile(
            auth_client,
            query_string={"date_from": "2026-03-01", "date_to": "2026-03-31"},
        )
        descriptions = [row[1] for row in _transaction_rows(page)]
        assert descriptions == ["inside"]

    def test_profile_new_expense_is_not_shown_to_another_user(
        self, app, auth_client
    ):
        db.create_user("Other", OTHER_EMAIL, PASSWORD)
        other_client = app.test_client()
        _login(other_client, OTHER_EMAIL)

        assert _add(
            auth_client, description="private purchase"
        ).status_code == 201

        page = _profile(other_client)
        assert "private purchase" not in page.text()
        assert "₹150.50" not in page.text()
        assert _transaction_rows(page) == []

    def test_profile_shows_success_message_once(self, auth_client):
        _assert_saved(_add(auth_client))
        success = [m for c, m in _flashes(auth_client) if c == "success"]
        assert success, "A success message should be flashed"

        assert success[0] in _profile(auth_client).text()
        assert success[0] not in _profile(auth_client).text()

    def test_profile_still_shows_error_flash_messages(self, auth_client):
        page = _profile(
            auth_client,
            query_string={"date_from": "2026-03-31", "date_to": "2026-03-01"},
        )
        assert "Start date must be before end date." in page.text()


# ------------------------------------------------------------------ #
# Modal markup                                                        #
# ------------------------------------------------------------------ #

class TestModalMarkup:
    def test_profile_has_add_button_outside_a_closed_dialog(
        self, auth_client
    ):
        page = _profile(auth_client)
        dialog = page.one("dialog", id="expense-dialog")
        assert "open" not in dialog.attrs, "The modal must start closed"

        inside = dialog.find_all("button")
        openers = [
            b for b in page.find_all("button")
            if b.text() == "Add expense" and b not in inside
        ]
        assert len(openers) == 1

    def test_dialog_has_save_and_cancel_buttons(self, auth_client):
        dialog = _profile(auth_client).one("dialog", id="expense-dialog")
        buttons = {b.text(): b for b in dialog.find_all("button")}
        assert "Save expense" in buttons and "Cancel" in buttons
        assert buttons["Save expense"].attrs.get("type", "submit") == "submit"
        assert buttons["Cancel"].attrs.get("type") == "button", (
            "Cancel must not submit the form"
        )

    def test_dialog_form_posts_to_add_expense_url(self, app, auth_client):
        form = _profile(auth_client).one("dialog", id="expense-dialog").one("form")
        assert form.attrs.get("method", "").lower() == "post"
        assert form.attrs.get("action") == _url(app, "add_expense")

    def test_dialog_form_action_respects_url_prefix(self, auth_client):
        page = _profile(
            auth_client, environ_overrides={"SCRIPT_NAME": "/prefix"}
        )
        form = page.one("dialog", id="expense-dialog").one("form")
        assert form.attrs.get("action") == "/prefix/expenses/add", (
            "The action must be built with url_for()"
        )

    def test_dialog_amount_field_attributes_and_rupee_label(
        self, auth_client
    ):
        dialog = _profile(auth_client).one("dialog", id="expense-dialog")
        field = dialog.one("input", name="amount")
        assert field.attrs.get("type") == "number"
        assert field.attrs.get("step") == "0.01"
        assert field.attrs.get("min") == "0.01"
        assert "required" in field.attrs
        label = dialog.one("label", **{"for": field.attrs.get("id")})
        assert "₹" in label.text()

    def test_dialog_category_select_lists_all_seven_categories(
        self, auth_client
    ):
        select = _profile(auth_client).one("dialog", id="expense-dialog").one(
            "select", name="category"
        )
        assert "required" in select.attrs
        values = [
            option.attrs.get("value", option.text())
            for option in select.find_all("option")
        ]
        assert [v for v in values if v] == SEVEN_CATEGORIES

    def test_dialog_category_options_come_from_categories_list(
        self, auth_client
    ):
        app_module.CATEGORIES.append("Sentinel")
        try:
            select = _profile(auth_client).one("dialog", id="expense-dialog").one(
                "select", name="category"
            )
        finally:
            app_module.CATEGORIES.remove("Sentinel")

        values = [o.attrs.get("value") for o in select.find_all("option")]
        assert "Sentinel" in values, "Options must not be retyped by hand"

    def test_dialog_date_field_is_required_and_defaults_to_today(
        self, auth_client
    ):
        before = date.today().isoformat()
        field = _profile(auth_client).one("dialog", id="expense-dialog").one("input", name="date")
        after = date.today().isoformat()

        assert field.attrs.get("type") == "date"
        assert "required" in field.attrs
        assert field.attrs.get("value") in {before, after}
        assert "min" not in field.attrs and "max" not in field.attrs, (
            "Past and future dates are both allowed"
        )

    def test_dialog_description_field_is_optional_with_maxlength_200(
        self, auth_client
    ):
        field = _profile(auth_client).one("dialog", id="expense-dialog").one(
            "input", name="description"
        )
        assert field.attrs.get("type", "text") == "text"
        assert field.attrs.get("maxlength") == "200"
        assert "required" not in field.attrs

    def test_dialog_has_no_user_id_field(self, auth_client):
        dialog = _profile(auth_client).one("dialog", id="expense-dialog")
        assert dialog.find_all(name="user_id") == []

    def test_dialog_reuses_existing_form_classes(self, auth_client):
        dialog = _profile(auth_client).one("dialog", id="expense-dialog")
        groups = [n for n in dialog.walk() if "form-group" in n.classes()]
        assert len(groups) == 4, "One form-group per field"
        fields = [
            n for n in dialog.walk()
            if n.tag in ("input", "select") and n.attrs.get("type") != "hidden"
        ]
        assert all("form-input" in n.classes() for n in fields)
        errors = [n for n in dialog.walk() if "auth-error" in n.classes()]
        assert len(errors) == 1, "The modal needs a place to show errors"
        assert errors[0].text() == "", "No error before anything is submitted"


# ------------------------------------------------------------------ #
# Static implementation rules                                         #
# ------------------------------------------------------------------ #

def _main_js():
    source = (PROJECT_ROOT / "static" / "js" / "main.js").read_text(
        encoding="utf-8"
    )
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.sub(r"(?m)^\s*//.*$", "", source)


class TestStaticRules:
    @pytest.mark.parametrize("token", ["showModal(", "fetch(", "textContent"])
    def test_main_js_uses_required_browser_api(self, token):
        assert token in _main_js()

    @pytest.mark.parametrize("token", ["innerHTML", "/expenses/add"])
    def test_main_js_avoids_forbidden_text(self, token):
        assert token not in _main_js()

    def test_profile_page_has_no_inline_styles_or_style_tags(
        self, auth_client
    ):
        assert _add(auth_client).status_code == 201
        page = _profile(auth_client)
        assert page.find_all("style") == []
        assert [n.tag for n in page.walk() if "style" in n.attrs] == []

    def test_profile_css_has_no_hardcoded_hex_colours(self):
        css = (PROJECT_ROOT / "static" / "css" / "profile.css").read_text(
            encoding="utf-8"
        )
        css = re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)
        values = re.findall(r":([^;{}]*);", css)
        assert not [v for v in values if re.search(r"#[0-9a-fA-F]{3,8}\b", v)]
