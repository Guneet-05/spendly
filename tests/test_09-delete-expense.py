"""Tests for Step 9: delete an expense from the profile page.

Contract: .claude/specs/09-delete-expense.md

Isolation:
  * app.py initialises and seeds the database when it is imported, so DB_PATH
    is pointed at a temporary file *before* the import. Every test then gets
    its own empty temporary database. The real spendly.db is never opened.

Not covered here (needs a real browser): opening the confirmation dialog, the
text it shows, Cancel and Escape, the fetch() POST, the reload or login
redirect afterwards, the generic error, the disabled button, reopening the
dialog, main.js doing nothing on other pages, and the narrow-screen layout.
"""

import inspect
import os
import re
import sqlite3
import sys
import tempfile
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

PASSWORD = "password123"
EMAIL = "deleter@example.com"
OTHER_EMAIL = "other@example.com"
DELETED_MESSAGE = "Expense deleted."
MARCH = {"date_from": "2026-03-01", "date_to": "2026-03-31"}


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
    return db.create_user("Del Deleter", EMAIL, PASSWORD)


@pytest.fixture
def other_id():
    return db.create_user("Otto Other", OTHER_EMAIL, PASSWORD)


@pytest.fixture
def auth_client(client, user_id):
    response = client.post("/login", data={"email": EMAIL, "password": PASSWORD})
    assert response.status_code == 302, "Fixture login should succeed"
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


def _seed(
    owner,
    amount=100.25,
    category="Food",
    spent_on="2026-03-10",
    description="Team lunch",
):
    return db.create_expense(owner, amount, category, spent_on, description)


def _execute(sql, params=()):
    conn = db.get_db()
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _query(sql):
    conn = db.get_db()
    try:
        return [dict(row) for row in conn.execute(sql)]
    finally:
        conn.close()


def _rows():
    return _query("SELECT * FROM expenses ORDER BY id")


def _ids():
    return [row["id"] for row in _rows()]


def _url(app, endpoint, **values):
    with app.test_request_context():
        return url_for(endpoint, **values)


def _delete(client, expense_id, **kwargs):
    return client.post(f"/expenses/{expense_id}/delete", **kwargs)


def _flashes(client):
    with client.session_transaction() as session:
        return [tuple(item) for item in session.get("_flashes", [])]


def _assert_deleted(response, expense_id):
    assert (
        response.status_code == 200
    ), f"Expected 200, got {response.status_code}: {response.get_data(True)}"
    assert response.is_json, "A successful delete must answer with JSON"
    assert response.get_json() == {"id": expense_id}
    assert expense_id not in _ids(), "The row should be gone from the database"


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

    def classes(self):
        return self.attrs.get("class", "").split()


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


def _summary(page):
    return page.one("section", **{"aria-label": "Spending summary"}).text()


def _breakdown(page):
    return page.one("section", **{"aria-labelledby": "breakdown-heading"})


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


def _button(node, label):
    buttons = [b for b in node.find_all("button") if b.text() == label]
    assert len(buttons) == 1, f"Expected exactly one '{label}' button"
    return buttons[0]


def _delete_urls(page):
    return [
        value
        for row in _table_rows(page)
        for value in _button(row, "Delete").data_values()
        if value.endswith("/delete")
    ]


def _delete_dialog(page):
    dialogs = page.find_all("dialog")
    assert len(dialogs) == 2, "Expected the add/edit dialog and a delete dialog"
    others = [d for d in dialogs if d.attrs.get("id") != "expense-dialog"]
    assert len(others) == 1, "The confirmation must be a separate dialog"
    return others[0]


# ------------------------------------------------------------------ #
# delete_expense() helper                                             #
# ------------------------------------------------------------------ #


class TestDeleteExpenseHelper:
    def test_delete_expense_signature_matches_spec(self):
        assert list(inspect.signature(db.delete_expense).parameters) == [
            "expense_id",
            "user_id",
        ]

    def test_delete_expense_own_row_returns_true_and_commits(self, user_id, expense_id):
        sibling = _seed(user_id)

        assert db.delete_expense(expense_id, user_id) is True
        assert _ids() == [sibling], "Only the chosen row should be removed"

    def test_delete_expense_foreign_row_returns_false_and_deletes_nothing(
        self, user_id, foreign_id
    ):
        before = _rows()

        assert db.delete_expense(foreign_id, user_id) is False
        assert _rows() == before

    @pytest.mark.parametrize(
        "bad_id",
        [0, -1, 9999, 2**63, 10**30, -(10**30), "1 OR 1=1"],
        ids=["zero", "negative", "missing", "2^63", "huge", "huge-neg", "sql"],
    )
    def test_delete_expense_unmatched_id_returns_false_and_deletes_nothing(
        self, user_id, expense_id, bad_id
    ):
        before = _rows()

        assert db.delete_expense(bad_id, user_id) is False
        assert _rows() == before

    def test_delete_expense_second_call_returns_false(self, user_id, expense_id):
        assert db.delete_expense(expense_id, user_id) is True
        assert db.delete_expense(expense_id, user_id) is False

    @pytest.mark.parametrize("target", ["existing", "missing", "huge"])
    def test_delete_expense_closes_its_connection(
        self, user_id, expense_id, monkeypatch, target
    ):
        opened = []
        real_get_db = db.get_db

        def tracking_get_db():
            conn = real_get_db()
            opened.append(conn)
            return conn

        monkeypatch.setattr(db, "get_db", tracking_get_db)
        chosen = {"existing": expense_id, "missing": 9999, "huge": 10**30}[target]
        db.delete_expense(chosen, user_id)

        assert opened, "delete_expense should use get_db()"
        for conn in opened:
            with pytest.raises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")


# ------------------------------------------------------------------ #
# Route methods                                                       #
# ------------------------------------------------------------------ #


class TestRouteMethods:
    def test_delete_endpoint_url_has_spec_shape(self, app):
        assert _url(app, "delete_expense", id=7) == "/expenses/7/delete"

    def test_get_delete_signed_in_returns_405_and_deletes_nothing(
        self, auth_client, expense_id
    ):
        before = _rows()

        response = auth_client.get(f"/expenses/{expense_id}/delete")

        assert response.status_code == 405, "GET must not be served"
        assert _rows() == before
        assert _flashes(auth_client) == []

    def test_get_delete_signed_out_returns_405_and_deletes_nothing(
        self, client, expense_id
    ):
        before = _rows()

        response = client.get(f"/expenses/{expense_id}/delete")

        assert response.status_code == 405
        assert _rows() == before


# ------------------------------------------------------------------ #
# Auth guard                                                          #
# ------------------------------------------------------------------ #


class TestAuthGuard:
    def test_post_signed_out_redirects_to_login_and_deletes_nothing(
        self, app, client, expense_id
    ):
        before = _rows()

        response = _delete(client, expense_id)

        _assert_sent_to_login(app, response)
        assert _rows() == before
        assert ("success", DELETED_MESSAGE) not in _flashes(client)

    @pytest.mark.parametrize("path_id", [9999, 10**30])
    def test_post_signed_out_missing_id_redirects_to_login(self, app, client, path_id):
        _assert_sent_to_login(app, _delete(client, path_id))

    def test_post_after_logout_redirects_to_login_and_deletes_nothing(
        self, app, auth_client, expense_id
    ):
        before = _rows()
        auth_client.get("/logout")

        _assert_sent_to_login(app, _delete(auth_client, expense_id))
        assert _rows() == before

    def test_post_session_user_gone_redirects_to_login_and_deletes_nothing(
        self, app, auth_client, user_id, foreign_id
    ):
        _execute("DELETE FROM users WHERE id = ?", (user_id,))
        before = _rows()

        response = _delete(auth_client, foreign_id)

        _assert_sent_to_login(app, response)
        assert _rows() == before

    def test_post_session_user_gone_following_redirect_reaches_login(
        self, app, auth_client, user_id
    ):
        _execute("DELETE FROM users WHERE id = ?", (user_id,))

        response = _delete(auth_client, 1, follow_redirects=True)

        assert response.status_code == 200, "Must not loop between redirects"
        assert response.request.path == _url(app, "login")


# ------------------------------------------------------------------ #
# Successful delete                                                   #
# ------------------------------------------------------------------ #


class TestSuccessfulDelete:
    def test_post_own_expense_returns_200_json_and_removes_row(
        self, auth_client, expense_id
    ):
        _assert_deleted(_delete(auth_client, expense_id), expense_id)
        assert _rows() == []

    def test_post_own_expense_flashes_the_success_message_once(
        self, auth_client, expense_id
    ):
        _assert_deleted(_delete(auth_client, expense_id), expense_id)

        assert _flashes(auth_client) == [("success", DELETED_MESSAGE)]

    def test_post_leaves_identical_twin_other_users_and_accounts_untouched(
        self, auth_client, user_id, expense_id, foreign_id
    ):
        twin = _seed(user_id)
        users_before = _query("SELECT * FROM users ORDER BY id")
        kept = [row for row in _rows() if row["id"] != expense_id]

        _assert_deleted(_delete(auth_client, expense_id), expense_id)

        assert _rows() == kept
        assert _ids() == sorted([twin, foreign_id])
        assert _query("SELECT * FROM users ORDER BY id") == users_before


# ------------------------------------------------------------------ #
# Missing and foreign expenses                                        #
# ------------------------------------------------------------------ #


class TestNotFoundAndOwnership:
    @pytest.mark.parametrize(
        "path_id",
        ["0", "9999", "-1", "abc", "1.5", str(2**63), str(10**30), "1 OR 1=1"],
    )
    def test_post_nonexistent_id_returns_404_and_deletes_nothing(
        self, auth_client, expense_id, path_id
    ):
        before = _rows()

        response = _delete(auth_client, path_id)

        assert response.status_code == 404
        assert _rows() == before
        assert _flashes(auth_client) == []

    def test_post_foreign_expense_returns_404_and_deletes_nothing(
        self, auth_client, foreign_id
    ):
        before = _rows()

        response = _delete(auth_client, foreign_id)

        assert response.status_code == 404
        assert _rows() == before
        assert _flashes(auth_client) == []

    @pytest.mark.parametrize("source", ["query", "form", "json"])
    def test_post_forged_user_id_cannot_reach_foreign_expense(
        self, auth_client, other_id, foreign_id, source
    ):
        before = _rows()
        kwargs = {
            "query": {"query_string": {"user_id": other_id}},
            "form": {"data": {"user_id": str(other_id)}},
            "json": {"json": {"user_id": other_id}},
        }[source]

        response = _delete(auth_client, foreign_id, **kwargs)

        assert response.status_code == 404, "user_id must come from the session"
        assert _rows() == before

    def test_post_forged_id_in_body_does_not_change_the_target(
        self, auth_client, user_id, expense_id
    ):
        sibling = _seed(user_id)

        response = _delete(auth_client, expense_id, data={"id": str(sibling)})

        _assert_deleted(response, expense_id)
        assert _ids() == [sibling]

    def test_post_same_expense_twice_returns_404_the_second_time(
        self, auth_client, user_id, expense_id
    ):
        sibling = _seed(user_id)
        _assert_deleted(_delete(auth_client, expense_id), expense_id)

        assert _delete(auth_client, expense_id).status_code == 404
        assert _ids() == [sibling]

    def test_post_missing_and_foreign_responses_are_indistinguishable(
        self, auth_client, foreign_id
    ):
        missing = _delete(auth_client, 9999)
        foreign = _delete(auth_client, foreign_id)

        assert missing.status_code == foreign.status_code == 404
        assert (
            missing.get_data() == foreign.get_data()
        ), "The response must not reveal whether the expense exists"


# ------------------------------------------------------------------ #
# Profile page reflects the delete                                    #
# ------------------------------------------------------------------ #


class TestProfileAfterDelete:
    def test_profile_totals_count_top_category_and_breakdown_drop_the_expense(
        self, auth_client, user_id
    ):
        doomed = _seed(user_id, amount=900.0, category="Bills", description="Rent")
        _seed(user_id, amount=60.0, description="Groceries")
        _seed(user_id, amount=40.0, description="Snacks")
        assert "Bills" in _summary(_profile(auth_client))

        _assert_deleted(_delete(auth_client, doomed), doomed)
        page = _profile(auth_client)

        assert sorted(_descriptions(page)) == ["Groceries", "Snacks"]
        summary = _summary(page)
        assert "₹100.00" in summary
        assert "Transactions 2" in summary
        assert "Food" in summary and "Bills" not in summary
        breakdown = _breakdown(page).text()
        assert "Food" in breakdown and "100%" in breakdown
        assert "Bills" not in breakdown and "₹900.00" not in breakdown

    def test_profile_shows_success_message_once(self, auth_client, expense_id):
        _assert_deleted(_delete(auth_client, expense_id), expense_id)

        assert _profile(auth_client).text().count(DELETED_MESSAGE) == 1
        assert DELETED_MESSAGE not in _profile(auth_client).text()

    @pytest.mark.parametrize("query", [None, MARCH], ids=["all-time", "filtered"])
    def test_profile_deleting_only_expense_in_view_shows_empty_states(
        self, auth_client, user_id, expense_id, query
    ):
        if query:
            _seed(user_id, spent_on="2026-04-05", description="Outside range")

        _assert_deleted(_delete(auth_client, expense_id), expense_id)
        page = _profile(auth_client, query_string=query)

        assert _table_rows(page) == []
        assert "No " in _recent_panel(page).text()
        assert _breakdown(page).find_all("li") == []
        assert "No " in _breakdown(page).text()
        summary = _summary(page)
        assert "₹0.00" in summary
        assert "Transactions 0" in summary

    def test_profile_active_date_filter_still_applies_after_delete(
        self, auth_client, user_id, expense_id
    ):
        _seed(user_id, amount=20.0, description="Stays")
        _seed(user_id, amount=500.0, spent_on="2026-04-05", description="April")

        _assert_deleted(_delete(auth_client, expense_id), expense_id)
        page = _profile(auth_client, query_string=MARCH)

        assert _descriptions(page) == ["Stays"]
        summary = _summary(page)
        assert "₹20.00" in summary and "Transactions 1" in summary

    def test_add_and_edit_still_work_after_a_delete(
        self, auth_client, user_id, expense_id
    ):
        survivor = _seed(user_id)
        _assert_deleted(_delete(auth_client, expense_id), expense_id)
        form = {
            "amount": "12.50",
            "category": "Health",
            "date": "2026-03-11",
            "description": "Pills",
        }

        added = auth_client.post("/expenses/add", data=form)
        edited = auth_client.post(f"/expenses/{survivor}/edit", data=form)

        assert added.status_code == 201
        assert edited.status_code == 200
        assert _ids() == [survivor, added.get_json()["id"]]


# ------------------------------------------------------------------ #
# Template markup                                                     #
# ------------------------------------------------------------------ #


class TestDeleteMarkup:
    def test_profile_every_row_has_edit_and_delete_buttons_side_by_side(
        self, auth_client, user_id
    ):
        for number in range(3):
            _seed(user_id, description=f"Item {number}")

        rows = _table_rows(_profile(auth_client))

        assert len(rows) == 3
        for row in rows:
            for label in ("Edit", "Delete"):
                assert _button(row, label).attrs.get("type") == "button"
            shared = [
                cell
                for cell in row.find_all("td")
                if {"Edit", "Delete"} <= {b.text() for b in cell.find_all("button")}
            ]
            assert len(shared) == 1, "Delete should sit beside Edit"

    def test_profile_with_no_expenses_has_no_row_delete_buttons(self, auth_client):
        panel = _recent_panel(_profile(auth_client))

        assert [b for b in panel.find_all("button") if b.text() == "Delete"] == []

    def test_profile_delete_buttons_carry_their_own_delete_url(
        self, app, auth_client, user_id
    ):
        older = _seed(user_id, spent_on="2026-03-01")
        newer = _seed(user_id, spent_on="2026-03-02")

        urls = _delete_urls(_profile(auth_client))

        assert urls == [
            _url(app, "delete_expense", id=newer),
            _url(app, "delete_expense", id=older),
        ]

    def test_profile_delete_url_respects_url_prefix(self, auth_client, expense_id):
        page = _profile(auth_client, environ_overrides={"SCRIPT_NAME": "/prefix"})

        assert _delete_urls(page) == [
            f"/prefix/expenses/{expense_id}/delete"
        ], "The delete URL must be built with url_for()"

    def test_profile_has_no_link_or_get_form_pointing_at_delete(
        self, auth_client, expense_id
    ):
        page = _profile(auth_client)

        assert [
            a for a in page.find_all("a") if "/delete" in a.attrs.get("href", "")
        ] == []
        assert [
            f
            for f in page.find_all("form")
            if "/delete" in f.attrs.get("action", "")
            and f.attrs.get("method", "get").lower() != "post"
        ] == []

    def test_profile_delete_button_labels_name_each_expense(self, auth_client, user_id):
        _seed(user_id, spent_on="2026-03-02", description="Train ticket")
        _seed(
            user_id,
            amount=75.5,
            category="Health",
            spent_on="2026-03-01",
            description=None,
        )

        rows = _table_rows(_profile(auth_client))
        described, blank = [
            _button(row, "Delete").attrs.get("aria-label", "") for row in rows
        ]

        assert "delete" in described.lower() and "delete" in blank.lower()
        assert "Train ticket" in described or "2 Mar 2026" in described
        assert "Health" in blank or "1 Mar 2026" in blank
        assert "—" not in blank, "The placeholder dash does not name an expense"

    def test_profile_only_ten_most_recent_are_deletable_until_filtered(
        self, app, auth_client, user_id
    ):
        ids = [
            _seed(user_id, spent_on=f"2026-03-{day:02d}", description=f"Day {day}")
            for day in range(1, 12)
        ]
        oldest_url = _url(app, "delete_expense", id=ids[0])

        unfiltered = _delete_urls(_profile(auth_client))
        narrowed = _delete_urls(
            _profile(
                auth_client,
                query_string={"date_from": "2026-03-01", "date_to": "2026-03-01"},
            )
        )

        assert len(unfiltered) == 10
        assert oldest_url not in unfiltered
        assert narrowed == [oldest_url]

    def test_profile_delete_dialog_is_separate_closed_and_warns(
        self, auth_client, expense_id
    ):
        dialog = _delete_dialog(_profile(auth_client))

        assert "open" not in dialog.attrs, "Nothing is confirmed until asked"
        assert "expense-modal" in dialog.classes(), "Reuse the modal classes"
        assert "cannot be undone" in dialog.text().lower()
        _button(dialog, "Cancel")
        _button(dialog, "Delete")
        for alert in dialog.find_all(role="alert"):
            assert "hidden" in alert.attrs or not alert.text()

    def test_profile_hostile_description_is_escaped(self, auth_client, user_id):
        hostile = "\"'><script>alert(1)</script>"
        _seed(user_id, description=hostile)

        page = _profile(auth_client)

        label = _button(_table_rows(page)[0], "Delete").attrs.get("aria-label", "")
        assert hostile in label or "10 Mar 2026" in label
        assert not [s for s in page.find_all("script") if "alert(1)" in s.text()]
        assert _descriptions(page) == [hostile], "Text must survive as text"

    def test_profile_has_no_inline_styles_or_style_tags(self, auth_client, expense_id):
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


def _css_rules(name):
    source = (PROJECT_ROOT / "static" / "css" / name).read_text(encoding="utf-8")
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.findall(r"([^{}]+)\{([^{}]*)\}", source)


class TestStaticRules:
    @pytest.mark.parametrize("token", ["showModal", "textContent", "fetch("])
    def test_main_js_uses_required_browser_apis(self, token):
        assert token in _main_js()

    @pytest.mark.parametrize(
        "pattern",
        [r"innerHTML", r"window\.confirm", r"(?<![\w.])confirm\s*\(", r"/expenses/"],
        ids=["innerHTML", "window.confirm", "bare-confirm", "hardcoded-url"],
    )
    def test_main_js_avoids_forbidden_constructs(self, pattern):
        assert not re.search(pattern, _main_js())

    def test_profile_css_has_no_hardcoded_hex_colours(self):
        hexes = [
            (selector.strip(), body.strip())
            for selector, body in _css_rules("profile.css")
            if re.search(r"#[0-9a-fA-F]{3,8}\b", body)
        ]

        assert hexes == [], "Colours must come from CSS variables"

    def test_delete_buttons_are_styled_with_danger_variables(
        self, auth_client, expense_id
    ):
        page = _profile(auth_client)
        buttons = [
            _button(_table_rows(page)[0], "Delete"),
            _button(_delete_dialog(page), "Delete"),
        ]
        rules = _css_rules("profile.css") + _css_rules("style.css")
        styles = []
        for button in buttons:
            styles.append(
                " ".join(
                    body
                    for selector, body in rules
                    if any(
                        re.search(rf"\.{re.escape(name)}(?![\w-])", selector)
                        for name in button.classes()
                    )
                )
            )

        for style in styles:
            assert "var(--danger" in style, "Delete buttons are danger actions"
        combined = " ".join(styles)
        assert "var(--danger)" in combined
        assert "var(--danger-light)" in combined

    def test_delete_route_contains_no_db_logic(self):
        source = inspect.getsource(app_module.app.view_functions["delete_expense"])

        for token in ("get_db", "execute(", "DELETE FROM"):
            assert token not in source, f"DB logic in the route: {token}"
