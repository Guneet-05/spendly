"""Tests for Step 8: edit an expense from the modal on the profile page.

Contract: .claude/specs/08-edit-expense.md

Isolation:
  * app.py initialises and seeds the database when it is imported, so DB_PATH
    is pointed at a temporary file *before* the import. Every test then gets
    its own empty temporary database. The real spendly.db is never opened.

Not covered here (needs a real browser): opening the dialog in add or edit
mode, filling the fields, switching title/button/action, reload after save,
keeping typed values on error, the 404 and generic-error messages, Cancel and
Escape, the disabled save button, and the narrow-screen layout.
"""

import inspect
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
EMAIL = "editor@example.com"
OTHER_EMAIL = "other@example.com"
CREATED_AT = "2020-01-02 03:04:05"
CATEGORIES = [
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


@pytest.fixture
def user_id():
    return db.create_user("Ed Editor", EMAIL, PASSWORD)


@pytest.fixture
def other_id():
    return db.create_user("Otto Other", OTHER_EMAIL, PASSWORD)


@pytest.fixture
def auth_client(client, user_id):
    _login(client, EMAIL)
    return client


@pytest.fixture
def expense_id(user_id):
    return _seed(user_id)


@pytest.fixture
def foreign_id(other_id):
    return _seed(other_id, description="Not yours")


# ------------------------------------------------------------------ #
# Helpers                                                             #
# ------------------------------------------------------------------ #


def _login(client, email):
    response = client.post("/login", data={"email": email, "password": PASSWORD})
    assert response.status_code == 302, "Fixture login should succeed"


def _execute(sql, params=()):
    conn = db.get_db()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _seed(
    owner,
    amount=100.25,
    category="Food",
    spent_on="2026-03-10",
    description="Original lunch",
):
    """Insert an expense with an old created_at, so preservation is visible."""
    new_id = db.create_expense(owner, amount, category, spent_on, description)
    _execute("UPDATE expenses SET created_at = ? WHERE id = ?", (CREATED_AT, new_id))
    return new_id


def _rows():
    conn = db.get_db()
    try:
        return [dict(r) for r in conn.execute("SELECT * FROM expenses ORDER BY id")]
    finally:
        conn.close()


def _row(expense_id):
    matches = [r for r in _rows() if r["id"] == expense_id]
    assert len(matches) == 1, f"Expense {expense_id} should exist"
    return matches[0]


def _form(**overrides):
    """A valid edit form; pass a field as None to leave it out."""
    form = {
        "amount": "250.75",
        "category": "Bills",
        "date": "2026-03-20",
        "description": "Corrected bill",
    }
    form.update(overrides)
    return {k: v for k, v in form.items() if v is not None}


def _url(app, endpoint, **values):
    with app.test_request_context():
        return url_for(endpoint, **values)


def _edit(client, expense_id, **overrides):
    return client.post(f"/expenses/{expense_id}/edit", data=_form(**overrides))


def _flashes(client):
    with client.session_transaction() as session:
        return [tuple(item) for item in session.get("_flashes", [])]


def _success_messages(client):
    return [message for kind, message in _flashes(client) if kind == "success"]


def _assert_saved(response, expense_id):
    assert (
        response.status_code == 200
    ), f"Expected 200, got {response.status_code}: {response.get_data(True)}"
    assert response.is_json, "A saved edit must answer with JSON"
    assert response.get_json() == {"id": expense_id}
    return _row(expense_id)


def _assert_sent_to_login(app, response):
    assert response.status_code == 302, "Expected a redirect"
    location = urlsplit(response.headers["Location"]).path
    assert location == _url(app, "login"), "Expected a redirect to /login"


class Node:
    def __init__(self, tag, attrs=()):
        self.tag = tag
        self.attrs = {k: ("" if v is None else v) for k, v in attrs}
        self.parts = []

    def walk(self):
        yield self
        for part in self.parts:
            if isinstance(part, Node):
                yield from part.walk()

    def text(self):
        raw = " ".join(p if isinstance(p, str) else p.text() for p in self.parts)
        return " ".join(raw.split())

    def find_all(self, tag=None, **attrs):
        return [
            node
            for node in self.walk()
            if (tag is None or node.tag == tag)
            and all(node.attrs.get(k) == v for k, v in attrs.items())
        ]

    def one(self, tag=None, **attrs):
        found = self.find_all(tag, **attrs)
        assert (
            len(found) == 1
        ), f"Expected one <{tag or '*'}> with {attrs}, found {len(found)}"
        return found[0]

    def data_values(self):
        return [v for k, v in self.attrs.items() if k.startswith("data-")]


class TreeBuilder(HTMLParser):
    VOID = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "source",
        "track",
        "wbr",
    }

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


def _recent_panel(page):
    return page.one("section", **{"aria-labelledby": "recent-heading"})


def _table_rows(page):
    return [
        row
        for body in _recent_panel(page).find_all("tbody")
        for row in body.find_all("tr")
    ]


def _cells(row):
    return [cell.text() for cell in row.find_all("td")]


def _descriptions(page):
    return [_cells(row)[1] for row in _table_rows(page)]


def _edit_button(row):
    buttons = [b for b in row.find_all("button") if b.text() == "Edit"]
    assert len(buttons) == 1, "Each row needs exactly one 'Edit' button"
    return buttons[0]


def _summary(page):
    return page.one("section", **{"aria-label": "Spending summary"}).text()


def _breakdown(page):
    return page.one("section", **{"aria-labelledby": "breakdown-heading"}).text()


def _as_floats(values):
    numbers = []
    for value in values:
        try:
            numbers.append(float(value))
        except ValueError:
            pass
    return numbers


# ------------------------------------------------------------------ #
# update_expense() helper                                             #
# ------------------------------------------------------------------ #


class TestUpdateExpense:
    def test_update_expense_signature_matches_spec(self):
        assert list(inspect.signature(db.update_expense).parameters) == [
            "expense_id",
            "user_id",
            "amount",
            "category",
            "date",
            "description",
        ]

    def test_update_expense_own_row_returns_true_and_commits(self, user_id, expense_id):
        result = db.update_expense(
            expense_id, user_id, 9.5, "Health", "2026-04-01", "Pills"
        )

        assert result is True
        assert _row(expense_id) == {
            "id": expense_id,
            "user_id": user_id,
            "amount": 9.5,
            "category": "Health",
            "date": "2026-04-01",
            "description": "Pills",
            "created_at": CREATED_AT,
        }

    def test_update_expense_none_description_stored_as_null(self, user_id, expense_id):
        assert db.update_expense(expense_id, user_id, 1.0, "Food", "2026-03-10", None)
        assert _row(expense_id)["description"] is None

    def test_update_expense_missing_id_returns_false_and_changes_nothing(
        self, user_id, expense_id
    ):
        before = _rows()
        result = db.update_expense(9999, user_id, 1.0, "Other", "2026-04-01", "x")
        assert result is False
        assert _rows() == before, "Must not update or insert anything"

    def test_update_expense_foreign_row_returns_false_and_changes_nothing(
        self, user_id, foreign_id
    ):
        before = _rows()
        result = db.update_expense(foreign_id, user_id, 1.0, "Other", "2026-04-01", "x")
        assert result is False
        assert _rows() == before

    @pytest.mark.parametrize("target", ["existing", "missing"])
    def test_update_expense_closes_its_connection(
        self, user_id, expense_id, monkeypatch, target
    ):
        opened = []
        real_get_db = db.get_db

        def tracking_get_db():
            conn = real_get_db()
            opened.append(conn)
            return conn

        monkeypatch.setattr(db, "get_db", tracking_get_db)
        chosen = expense_id if target == "existing" else 9999
        db.update_expense(chosen, user_id, 1.0, "Food", "2026-03-10", None)

        assert opened, "update_expense should use get_db()"
        for conn in opened:
            with pytest.raises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")


# ------------------------------------------------------------------ #
# get_recent_transactions() new keys                                  #
# ------------------------------------------------------------------ #


class TestRecentTransactionKeys:
    def test_recent_transactions_returns_new_keys_and_keeps_old_formatting(
        self, user_id, expense_id
    ):
        assert queries.get_recent_transactions(user_id) == [
            {
                "id": expense_id,
                "date": "10 Mar 2026",
                "date_iso": "2026-03-10",
                "description": "Original lunch",
                "description_raw": "Original lunch",
                "category": "Food",
                "amount": 100.25,
            }
        ]

    def test_recent_transactions_null_description_raw_is_empty_string(self, user_id):
        _seed(user_id, description=None)
        transaction = queries.get_recent_transactions(user_id)[0]
        assert transaction["description_raw"] == ""
        assert transaction["description"] == "—"


# ------------------------------------------------------------------ #
# Route methods and auth guard                                        #
# ------------------------------------------------------------------ #


class TestRouteAndAuth:
    def test_get_edit_signed_in_returns_405(self, auth_client, expense_id):
        response = auth_client.get(f"/expenses/{expense_id}/edit")
        assert response.status_code == 405

    def test_get_edit_signed_out_returns_405(self, client, expense_id):
        assert client.get(f"/expenses/{expense_id}/edit").status_code == 405

    def test_edit_url_has_spec_shape(self, app):
        assert _url(app, "edit_expense", id=7) == "/expenses/7/edit"

    @pytest.mark.parametrize("overrides", [{}, {"amount": "abc"}])
    def test_post_signed_out_redirects_to_login_and_writes_nothing(
        self, app, client, expense_id, overrides
    ):
        before = _rows()
        response = _edit(client, expense_id, **overrides)
        _assert_sent_to_login(app, response)
        assert _rows() == before
        assert _success_messages(client) == []

    def test_post_signed_out_missing_id_redirects_to_login(self, app, client):
        _assert_sent_to_login(app, _edit(client, 9999))
        assert _rows() == []

    def test_post_after_logout_redirects_to_login_and_writes_nothing(
        self, app, auth_client, expense_id
    ):
        before = _rows()
        auth_client.get("/logout")
        _assert_sent_to_login(app, _edit(auth_client, expense_id))
        assert _rows() == before

    def test_post_deleted_session_user_redirects_to_login_and_writes_nothing(
        self, app, auth_client, user_id, foreign_id
    ):
        _execute("DELETE FROM users WHERE id = ?", (user_id,))
        before = _rows()

        response = _edit(auth_client, foreign_id)

        _assert_sent_to_login(app, response)
        assert _rows() == before

    def test_post_deleted_session_user_following_redirect_reaches_login(
        self, app, auth_client, user_id
    ):
        _execute("DELETE FROM users WHERE id = ?", (user_id,))
        response = auth_client.post(
            "/expenses/1/edit", data=_form(), follow_redirects=True
        )
        assert response.status_code == 200, "Must not loop between redirects"
        assert response.request.path == _url(app, "login")


# ------------------------------------------------------------------ #
# Missing and foreign expenses                                        #
# ------------------------------------------------------------------ #


class TestNotFoundAndOwnership:
    @pytest.mark.parametrize("path_id", ["0", "9999", "-1", "abc"])
    def test_post_nonexistent_id_returns_404_and_writes_nothing(
        self, auth_client, expense_id, path_id
    ):
        before = _rows()
        response = _edit(auth_client, path_id)
        assert response.status_code == 404
        assert _rows() == before
        assert _success_messages(auth_client) == []

    def test_post_id_beyond_sqlite_integer_range_returns_404(
        self, auth_client, expense_id
    ):
        before = _rows()
        response = _edit(auth_client, 2**63)
        assert response.status_code == 404, "No such expense, so 404 rather than 500"
        assert _rows() == before

    def test_post_foreign_expense_returns_404_and_writes_nothing(
        self, auth_client, foreign_id
    ):
        before = _rows()
        response = _edit(auth_client, foreign_id)
        assert response.status_code == 404
        assert _rows() == before
        assert _success_messages(auth_client) == []

    def test_post_forged_owner_fields_cannot_reach_foreign_expense(
        self, auth_client, other_id, foreign_id
    ):
        before = _rows()
        response = auth_client.post(
            f"/expenses/{foreign_id}/edit?user_id={other_id}",
            data=_form(user_id=str(other_id)),
        )
        assert response.status_code == 404
        assert _rows() == before

    def test_post_deleted_expense_returns_404_and_is_not_recreated(
        self, auth_client, expense_id
    ):
        _execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
        assert _edit(auth_client, expense_id).status_code == 404
        assert _rows() == []

    @pytest.mark.parametrize("overrides", [{}, {"amount": "abc"}])
    def test_post_missing_and_foreign_responses_are_indistinguishable(
        self, auth_client, foreign_id, overrides
    ):
        missing = _edit(auth_client, 9999, **overrides)
        foreign = _edit(auth_client, foreign_id, **overrides)

        assert missing.status_code == foreign.status_code
        assert (
            missing.get_data() == foreign.get_data()
        ), "The response must not reveal whether the expense exists"


# ------------------------------------------------------------------ #
# Saving a valid edit                                                 #
# ------------------------------------------------------------------ #


class TestSaveEdit:
    def test_post_valid_form_updates_the_four_fields_only(
        self, auth_client, user_id, expense_id
    ):
        row = _assert_saved(_edit(auth_client, expense_id), expense_id)
        assert row == {
            "id": expense_id,
            "user_id": user_id,
            "amount": 250.75,
            "category": "Bills",
            "date": "2026-03-20",
            "description": "Corrected bill",
            "created_at": CREATED_AT,
        }

    def test_post_valid_form_flashes_one_success_message(self, auth_client, expense_id):
        _assert_saved(_edit(auth_client, expense_id), expense_id)
        messages = _success_messages(auth_client)
        assert len(messages) == 1 and messages[0].strip()

    def test_post_valid_edit_leaves_other_expenses_and_count_unchanged(
        self, auth_client, user_id, expense_id, foreign_id
    ):
        sibling = _seed(user_id, description="Sibling")
        untouched = [_row(sibling), _row(foreign_id)]

        _assert_saved(_edit(auth_client, expense_id), expense_id)

        assert len(_rows()) == 3, "Editing must not add or remove expenses"
        assert [_row(sibling), _row(foreign_id)] == untouched

    def test_post_unchanged_values_still_returns_200(self, auth_client, expense_id):
        before = _row(expense_id)
        response = _edit(
            auth_client,
            expense_id,
            amount="100.25",
            category="Food",
            date="2026-03-10",
            description="Original lunch",
        )
        assert _assert_saved(response, expense_id) == before

    def test_post_forged_id_user_id_and_created_at_are_ignored(
        self, auth_client, user_id, other_id, expense_id
    ):
        response = _edit(
            auth_client,
            expense_id,
            id="555",
            user_id=str(other_id),
            created_at="1999-01-01 00:00:00",
        )
        row = _assert_saved(response, expense_id)
        assert row["user_id"] == user_id
        assert row["created_at"] == CREATED_AT
        assert len(_rows()) == 1

    def test_post_multipart_form_data_is_saved(self, auth_client, expense_id):
        response = auth_client.post(
            f"/expenses/{expense_id}/edit",
            data=_form(),
            content_type="multipart/form-data",
        )
        assert _assert_saved(response, expense_id)["amount"] == 250.75

    @pytest.mark.parametrize(
        "amount, stored",
        [("0.01", 0.01), ("12.346", 12.35), ("10000000", 10_000_000.0)],
    )
    def test_post_boundary_amount_is_stored_rounded(
        self, auth_client, expense_id, amount, stored
    ):
        response = _edit(auth_client, expense_id, amount=amount)
        assert _assert_saved(response, expense_id)["amount"] == stored

    @pytest.mark.parametrize("category", CATEGORIES)
    def test_post_each_listed_category_is_saved(
        self, auth_client, expense_id, category
    ):
        response = _edit(auth_client, expense_id, category=category)
        assert _assert_saved(response, expense_id)["category"] == category

    @pytest.mark.parametrize("value", ["1999-01-01", "2024-02-29", "2099-12-31"])
    def test_post_past_leap_and_future_dates_are_saved(
        self, auth_client, expense_id, value
    ):
        response = _edit(auth_client, expense_id, date=value)
        assert _assert_saved(response, expense_id)["date"] == value

    @pytest.mark.parametrize("description", [None, "", "   ", " \t\n "])
    def test_post_cleared_description_is_stored_as_null(
        self, auth_client, expense_id, description
    ):
        response = _edit(auth_client, expense_id, description=description)
        assert _assert_saved(response, expense_id)["description"] is None

    @pytest.mark.parametrize(
        "description, stored",
        [
            ("  Bus fare \n", "Bus fare"),
            ("a" * 200, "a" * 200),
            ("  " + "é" * 200 + "  ", "é" * 200),
            ("x'); DROP TABLE expenses; --", "x'); DROP TABLE expenses; --"),
        ],
        ids=["stripped", "ascii-200", "padded-unicode-200", "sql-literal"],
    )
    def test_post_description_is_stored_as_expected(
        self, auth_client, expense_id, description, stored
    ):
        response = _edit(auth_client, expense_id, description=description)
        assert _assert_saved(response, expense_id)["description"] == stored


# ------------------------------------------------------------------ #
# Validation                                                          #
# ------------------------------------------------------------------ #

INVALID_FIELDS = (
    [
        ("amount", value)
        for value in (
            None,
            "",
            "   ",
            "abc",
            "12,50",
            "0",
            "-5",
            "0.004",
            "nan",
            "inf",
            "1e309",
            "10000000.01",
        )
    ]
    + [("category", v) for v in (None, "", "Groceries", "food", "Food' OR '1'='1")]
    + [
        ("date", value)
        for value in (
            None,
            "",
            "not-a-date",
            "2026-13-01",
            "2026-02-30",
            "2025-02-29",
            "15-03-2026",
            "2026-03-15'; --",
        )
    ]
    + [("description", "a" * 201), ("description", "a" * 5000)]
)


class TestValidation:
    @pytest.mark.parametrize("field, value", INVALID_FIELDS)
    def test_post_invalid_field_returns_400_and_writes_nothing(
        self, auth_client, expense_id, field, value
    ):
        before = _rows()

        response = _edit(auth_client, expense_id, **{field: value})

        assert response.status_code == 400
        assert response.is_json, "Validation errors must be JSON"
        body = response.get_json()
        assert set(body) == {"error"}, f"Expected only 'error', got {body}"
        assert isinstance(body["error"], str) and body["error"].strip()
        assert _rows() == before, "Invalid input must write nothing"
        assert _success_messages(auth_client) == []

    @pytest.mark.parametrize(
        "field, value",
        [
            ("amount", "abc"),
            ("amount", "0"),
            ("amount", "10000001"),
            ("category", "Groceries"),
            ("date", "2026-02-30"),
            ("description", "a" * 201),
        ],
    )
    def test_post_invalid_field_gives_same_error_as_add_expense(
        self, auth_client, expense_id, field, value
    ):
        data = _form(**{field: value})
        added = auth_client.post("/expenses/add", data=data)
        edited = auth_client.post(f"/expenses/{expense_id}/edit", data=data)

        assert added.status_code == edited.status_code == 400
        assert edited.get_json() == added.get_json()

    def test_post_edit_validates_through_parse_expense_form(
        self, auth_client, expense_id, monkeypatch
    ):
        monkeypatch.setattr(
            app_module, "parse_expense_form", lambda form: (None, "sentinel error")
        )
        before = _rows()

        response = _edit(auth_client, expense_id)

        assert response.status_code == 400
        assert response.get_json() == {"error": "sentinel error"}
        assert _rows() == before


# ------------------------------------------------------------------ #
# Profile page reflects the edit                                      #
# ------------------------------------------------------------------ #


class TestProfileAfterEdit:
    def test_profile_row_totals_top_category_and_breakdown_show_new_values(
        self, auth_client, user_id, expense_id
    ):
        _seed(user_id, amount=50.0, category="Transport", description="Cab")

        _assert_saved(_edit(auth_client, expense_id), expense_id)
        page = _profile(auth_client)

        edited = [
            _cells(r) for r in _table_rows(page) if _cells(r)[1] == "Corrected bill"
        ]
        assert len(edited) == 1, "The row should show the new description"
        for expected in ("20 Mar 2026", "Bills", "₹250.75"):
            assert expected in edited[0]
        assert "Original lunch" not in _recent_panel(page).text()

        summary = _summary(page)
        assert "₹300.75" in summary, "Total should use the new amount"
        assert "Bills" in summary, "Top category should be the new one"
        assert "2" in summary.split(), "Transaction count must not change"

        breakdown = _breakdown(page)
        assert "Bills" in breakdown and "₹250.75" in breakdown
        assert "Food" not in breakdown and "₹100.25" not in breakdown

    def test_profile_expense_moved_outside_date_filter_disappears(
        self, auth_client, user_id, expense_id
    ):
        _seed(user_id, description="Stays")
        march = {"date_from": "2026-03-01", "date_to": "2026-03-31"}
        assert "Original lunch" in _descriptions(
            _profile(auth_client, query_string=march)
        )

        _assert_saved(_edit(auth_client, expense_id, date="2026-04-05"), expense_id)

        assert _descriptions(_profile(auth_client, query_string=march)) == ["Stays"]
        assert "Corrected bill" in _descriptions(_profile(auth_client))

    def test_profile_cleared_description_shows_dash(self, auth_client, expense_id):
        _assert_saved(_edit(auth_client, expense_id, description=""), expense_id)
        assert _descriptions(_profile(auth_client)) == ["—"]

    def test_profile_shows_success_message_once(self, auth_client, expense_id):
        _assert_saved(_edit(auth_client, expense_id), expense_id)
        messages = _success_messages(auth_client)
        assert messages, "A success message should be flashed"

        assert messages[0] in _profile(auth_client).text()
        assert messages[0] not in _profile(auth_client).text()


# ------------------------------------------------------------------ #
# Template markup                                                     #
# ------------------------------------------------------------------ #


class TestEditMarkup:
    def test_profile_every_row_has_an_edit_button_that_does_not_submit(
        self, auth_client, user_id
    ):
        for number in range(3):
            _seed(user_id, description=f"Item {number}")

        rows = _table_rows(_profile(auth_client))

        assert len(rows) == 3
        for row in rows:
            assert _edit_button(row).attrs.get("type") == "button"

    def test_profile_with_no_expenses_has_no_edit_buttons(self, auth_client):
        panel = _recent_panel(_profile(auth_client))
        assert [b for b in panel.find_all("button") if b.text() == "Edit"] == []

    def test_profile_only_ten_most_recent_are_editable_until_filtered(
        self, app, auth_client, user_id
    ):
        ids = [
            _seed(user_id, spent_on=f"2026-03-{day:02d}", description=f"Day {day}")
            for day in range(1, 12)
        ]
        oldest_url = _url(app, "edit_expense", id=ids[0])

        def edit_urls(page):
            return [
                value
                for row in _table_rows(page)
                for value in _edit_button(row).data_values()
                if value.endswith("/edit")
            ]

        unfiltered = edit_urls(_profile(auth_client))
        assert len(unfiltered) == 10
        assert oldest_url not in unfiltered

        narrowed = _profile(
            auth_client,
            query_string={"date_from": "2026-03-01", "date_to": "2026-03-01"},
        )
        assert edit_urls(narrowed) == [oldest_url]

    def test_profile_edit_button_data_attributes_carry_row_values_and_url(
        self, app, auth_client, expense_id
    ):
        row = _table_rows(_profile(auth_client))[0]
        values = _edit_button(row).data_values()

        assert 100.25 in _as_floats(values), "Amount missing from data-"
        assert "Food" in values
        assert "2026-03-10" in values, "Date must be YYYY-MM-DD"
        assert "Original lunch" in values
        assert _url(app, "edit_expense", id=expense_id) in values

    def test_profile_edit_button_empty_description_is_blank_not_dash(
        self, auth_client, user_id
    ):
        _seed(user_id, description=None)
        values = _edit_button(_table_rows(_profile(auth_client))[0]).data_values()
        assert "" in values, "An empty description must be carried as blank"
        assert "—" not in values

    def test_profile_edit_url_respects_url_prefix(self, auth_client, expense_id):
        page = _profile(auth_client, environ_overrides={"SCRIPT_NAME": "/prefix"})
        values = _edit_button(_table_rows(page)[0]).data_values()
        assert (
            f"/prefix/expenses/{expense_id}/edit" in values
        ), "The edit URL must be built with url_for()"

    def test_profile_edit_buttons_have_labels_naming_the_expense(
        self, auth_client, user_id
    ):
        _seed(user_id, spent_on="2026-03-02", description="Train ticket")
        _seed(
            user_id,
            amount=75.5,
            category="Health",
            spent_on="2026-03-01",
            description="Vitamins",
        )

        rows = _table_rows(_profile(auth_client))
        labels = [_edit_button(r).attrs.get("aria-label", "") for r in rows]

        assert len(set(labels)) == 2, "Each label must be distinct"
        for row, label in zip(rows, labels):
            assert "edit" in label.lower()
            date_text, description, category, amount = _cells(row)[:4]
            names = (date_text, description, category, amount)
            assert any(
                name in label for name in names
            ), f"Label {label!r} does not name the expense"

    def test_profile_table_has_a_screen_reader_only_actions_header(
        self, auth_client, expense_id
    ):
        panel = _recent_panel(_profile(auth_client))
        headers = panel.one("thead").find_all("th")
        cells = _table_rows(_profile(auth_client))[0].find_all("td")
        assert len(headers) == len(cells), "Every column needs a header"

        column = next(i for i, c in enumerate(cells) if c.find_all("button"))
        header = headers[column]
        assert header.text(), "The actions header needs text for screen readers"

        classes = {
            name
            for node in header.walk()
            for name in node.attrs.get("class", "").split()
        }
        css = "".join(
            path.read_text(encoding="utf-8")
            for path in (PROJECT_ROOT / "static" / "css").glob("*.css")
        )
        hides = [
            body
            for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css)
            if any(re.search(rf"\.{re.escape(n)}(?![\w-])", selector) for n in classes)
        ]
        assert any(
            re.search(r"clip|-9999", body) for body in hides
        ), "The actions header text must be visually hidden"

    def test_profile_hostile_description_is_escaped_in_attributes(
        self, auth_client, user_id
    ):
        hostile = "\"'><script>alert(1)</script>"
        _seed(user_id, description=hostile)

        page = _profile(auth_client)

        button = _edit_button(_table_rows(page)[0])
        assert hostile in button.data_values(), "Value must survive intact"
        assert not [s for s in page.find_all("script") if "alert(1)" in s.text()]

    def test_profile_expense_dialog_renders_in_add_mode(
        self, app, auth_client, expense_id
    ):
        _assert_saved(_edit(auth_client, expense_id), expense_id)

        dialog = _profile(auth_client).one("dialog", id="expense-dialog")
        form = dialog.one("form")

        assert "open" not in dialog.attrs
        assert form.attrs.get("action") == _url(app, "add_expense")
        assert "Add expense" in dialog.text()
        assert "Edit expense" not in dialog.text()
        assert "Save expense" in [b.text() for b in dialog.find_all("button")]
        assert dialog.one("input", name="amount").attrs.get("value", "") == ""
        assert dialog.one("input", name="description").attrs.get("value", "") == ""
        assert dialog.one("input", name="date").attrs.get("value") == (
            date.today().isoformat()
        )

    def test_profile_with_rows_has_no_inline_styles_or_style_tags(
        self, auth_client, expense_id
    ):
        page = _profile(auth_client)
        assert page.find_all("style") == []
        assert [n.tag for n in page.walk() if "style" in n.attrs] == []


# ------------------------------------------------------------------ #
# Static implementation rules                                         #
# ------------------------------------------------------------------ #


def _main_js():
    source = (PROJECT_ROOT / "static" / "js" / "main.js").read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.sub(r"(?m)^\s*//.*$", "", source)


class TestStaticRules:
    @pytest.mark.parametrize("token", [".value", "textContent"])
    def test_main_js_sets_values_and_text_safely(self, token):
        assert token in _main_js()

    @pytest.mark.parametrize("text", ["Edit expense", "Save changes"])
    def test_edit_mode_wording_is_shipped_to_the_browser(
        self, auth_client, expense_id, text
    ):
        html = auth_client.get("/profile").get_data(as_text=True)
        assert text in html or text in _main_js()

    @pytest.mark.parametrize("token", ["innerHTML", "/expenses/"])
    def test_main_js_avoids_forbidden_text(self, token):
        assert token not in _main_js()

    def test_edit_route_contains_no_db_logic(self):
        source = inspect.getsource(app_module.edit_expense)
        for token in ("get_db", "execute(", "UPDATE "):
            assert token not in source, f"DB logic in the route: {token}"
