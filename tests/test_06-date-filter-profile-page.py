"""Tests for Step 6: date filter on the profile page.

Contract: .claude/specs/06-date-filter-profile-page.md

Isolation and determinism:
  * app.py initialises and seeds the database when it is imported, so DB_PATH
    is pointed at a temporary file *before* the import. Every test then gets
    its own temporary database.
  * "today" is frozen by replacing the `date` name in app.py, so no test
    depends on the day it is run.
"""

import os
import sys
import tempfile
from datetime import date
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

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

from database.queries import (  # noqa: E402
    get_category_breakdown,
    get_recent_transactions,
    get_summary_stats,
)

EMAIL = "filter@example.com"
PASSWORD = "password123"
RANGE_ERROR = "Start date must be before end date."
PRESET_LABELS = ("This Month", "Last 3 Months", "Last 6 Months", "All Time")
DEFAULT_TODAY = date(2026, 7, 15)

# (amount, category, date, description)
SAMPLE = [
    (5.00, "Other", "2001-06-15", "ancient"),
    (11.00, "Health", "2026-02-28", "day before range"),
    (60.00, "Food", "2026-03-01", "range first day"),
    (30.00, "Transport", "2026-03-15", "range middle"),
    (10.00, "Food", "2026-03-31", "range last day"),
    (400.00, "Bills", "2026-04-01", "day after range"),
    (7.00, "Shopping", "2099-01-01", "far future"),
]
MARCH = {"date_from": "2026-03-01", "date_to": "2026-03-31"}
MARCH_NEWEST_FIRST = ["range last day", "range middle", "range first day"]
ALL_NEWEST_FIRST = [
    "far future",
    "day after range",
    "range last day",
    "range middle",
    "range first day",
    "day before range",
    "ancient",
]
ALL_TOTAL = "₹523.00"


# ------------------------------------------------------------------ #
# HTML helpers                                                        #
# ------------------------------------------------------------------ #

class Node:
    def __init__(self, tag, attrs=(), parent=None):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parent = parent
        self.parts = []

    def walk(self):
        yield self
        for part in self.parts:
            if isinstance(part, Node):
                yield from part.walk()

    def text(self):
        raw = "".join(p if isinstance(p, str) else p.text() for p in self.parts)
        return " ".join(raw.split())

    def find_all(self, tag=None, cls=None):
        return [
            n for n in self.walk()
            if (tag is None or n.tag == tag)
            and (cls is None or cls in (n.attrs.get("class") or "").split())
        ]


class TreeBuilder(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.root = Node("document")
        self.current = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.current)
        self.current.parts.append(node)
        if tag not in self.VOID:
            self.current = node

    def handle_startendtag(self, tag, attrs):
        self.current.parts.append(Node(tag, attrs, self.current))

    def handle_endtag(self, tag):
        node = self.current
        while node is not self.root and node.tag != tag:
            node = node.parent
        if node is not self.root:
            self.current = node.parent

    def handle_data(self, data):
        self.current.parts.append(data)


def parse(html):
    builder = TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder.root


def dashboard(html):
    """Extract the data shown in all three filtered sections."""
    root = parse(html)
    stats = {}
    for card in root.find_all(cls="stat-card"):
        label = card.find_all(cls="stat-card__label")[0].text()
        stats[label] = card.find_all(cls="stat-card__value")[0].text()

    categories = {}
    for row in root.find_all(cls="profile-breakdown__row"):
        name = row.find_all(cls="cat-badge")[0].text()
        categories[name] = (
            row.find_all(cls="profile-breakdown__amount")[0].text(),
            int(row.find_all("progress")[0].attrs["value"]),
        )

    return {
        "total": stats["Total spent"],
        "count": int(stats["Transactions"]),
        "top": stats["Top category"],
        "categories": categories,
        "descriptions": [
            n.text() for n in root.find_all(cls="profile-table__desc")
        ],
        "amounts": [
            n.text() for n in root.find_all("td", "profile-table__num")
        ],
    }


def preset_links(root):
    links = {
        a.text(): a for a in root.find_all("a") if a.text() in PRESET_LABELS
    }
    assert set(links) == set(PRESET_LABELS), f"Preset links found: {set(links)}"
    return links


def filter_form(root):
    for form in root.find_all("form"):
        names = {i.attrs.get("name") for i in form.find_all("input")}
        if {"date_from", "date_to"} <= names:
            return form
    raise AssertionError("No form with date_from and date_to inputs")


def date_input(root, name):
    return next(
        i for i in filter_form(root).find_all("input")
        if i.attrs.get("name") == name
    )


def link_state(link):
    """Everything about a link's markup that could style it, except href."""
    return tuple(
        sorted((k, v or "") for k, v in link.attrs.items() if k != "href")
    )


def form_state(root):
    """Styling-relevant markup of the custom range form."""
    ignored = {"value", "href", "action"}
    return [
        (n.tag, sorted((k, v or "") for k, v in n.attrs.items()
                       if k not in ignored))
        for n in filter_form(root).walk()
    ]


def assert_only_highlighted(html, label):
    links = preset_links(parse(html))
    others = {link_state(links[name]) for name in PRESET_LABELS if name != label}
    assert len(others) == 1, f"Inactive presets differ from each other: {others}"
    assert link_state(links[label]) not in others, f"{label} is not highlighted"


# ------------------------------------------------------------------ #
# Fixtures and data helpers                                           #
# ------------------------------------------------------------------ #

@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    path = str(tmp_path / "test.db")
    assert path != REAL_DB_PATH
    monkeypatch.setattr(db, "DB_PATH", path)
    db.init_db()


@pytest.fixture
def freeze_today(monkeypatch):
    def freeze(day):
        class FrozenDate(date):
            @classmethod
            def today(cls):
                return cls(day.year, day.month, day.day)

        monkeypatch.setattr(app_module, "date", FrozenDate)

    return freeze


@pytest.fixture(autouse=True)
def default_today(freeze_today):
    freeze_today(DEFAULT_TODAY)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setitem(app_module.app.config, "TESTING", True)
    return app_module.app.test_client()


def add_expenses(user_id, expenses):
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


def make_user(expenses=(), email=EMAIL):
    user_id = db.create_user("Filter User", email, PASSWORD)
    add_expenses(user_id, expenses)
    return user_id


def login(client, email=EMAIL):
    response = client.post("/login", data={"email": email, "password": PASSWORD})
    assert response.status_code == 302, "Login should succeed"


@pytest.fixture
def user_id():
    return make_user(SAMPLE)


@pytest.fixture
def auth_client(client, user_id):
    login(client)
    return client


def get_page(client, url="/profile", **params):
    response = client.get(url, query_string=params or None, follow_redirects=True)
    assert response.status_code == 200, f"{url} {params}"
    return response.get_data(as_text=True)


def table_snapshot():
    conn = db.get_db()
    try:
        return {
            table: [
                tuple(row)
                for row in conn.execute(f"SELECT * FROM {table} ORDER BY id")
            ]
            for table in ("users", "expenses")
        }
    finally:
        conn.close()


def assert_unfiltered(html):
    data = dashboard(html)
    assert data["descriptions"] == ALL_NEWEST_FIRST
    assert data["count"] == len(SAMPLE)
    assert data["total"] == ALL_TOTAL
    assert set(data["categories"]) == {row[1] for row in SAMPLE}


# ------------------------------------------------------------------ #
# Auth guard                                                          #
# ------------------------------------------------------------------ #

@pytest.mark.parametrize(
    "params",
    [
        {},
        MARCH,
        {"date_from": "2026-03-31", "date_to": "2026-03-01"},
        {"date_from": "not-a-date", "date_to": "2026-03-31"},
    ],
    ids=["none", "valid", "reversed", "malformed"],
)
def test_profile_signed_out_redirects_to_login(client, user_id, params):
    response = client.get("/profile", query_string=params)

    assert response.status_code == 302
    assert urlsplit(response.headers["Location"]).path == "/login"
    assert b"range middle" not in response.data, "No data may leak"


def test_profile_stale_session_with_filter_redirects_to_login(client):
    with client.session_transaction() as sess:
        sess["user_id"] = 9999

    response = client.get("/profile", query_string=MARCH)

    assert response.status_code == 302
    assert urlsplit(response.headers["Location"]).path == "/login"


# ------------------------------------------------------------------ #
# Unfiltered and custom range                                         #
# ------------------------------------------------------------------ #

def test_profile_without_params_shows_all_expenses(auth_client):
    html = get_page(auth_client)

    assert_unfiltered(html)
    assert RANGE_ERROR not in html


def test_custom_range_filters_all_three_sections_inclusively(auth_client):
    data = dashboard(get_page(auth_client, **MARCH))

    assert data["descriptions"] == MARCH_NEWEST_FIRST
    assert data["amounts"] == ["₹10.00", "₹30.00", "₹60.00"]
    assert data["total"] == "₹100.00"
    assert data["count"] == 3
    assert data["top"] == "Food"
    assert data["categories"] == {
        "Food": ("₹70.00", 70),
        "Transport": ("₹30.00", 30),
    }


def test_custom_range_top_category_follows_filter(auth_client):
    unfiltered = dashboard(get_page(auth_client))
    filtered = dashboard(get_page(auth_client, **MARCH))

    assert unfiltered["top"] == "Bills"
    assert filtered["top"] == "Food"


def test_custom_range_same_start_and_end_shows_single_day(auth_client):
    html = get_page(auth_client, date_from="2026-03-15", date_to="2026-03-15")
    data = dashboard(html)

    assert RANGE_ERROR not in html
    assert data["descriptions"] == ["range middle"]
    assert data["total"] == "₹30.00"
    assert data["count"] == 1
    assert data["categories"] == {"Transport": ("₹30.00", 100)}


def test_custom_range_percentages_are_recalculated_to_100(client):
    make_user(
        [
            (1.00, "Food", "2026-03-02", "a"),
            (1.00, "Bills", "2026-03-03", "b"),
            (1.00, "Health", "2026-03-04", "c"),
            (97.00, "Shopping", "2026-05-01", "outside"),
        ]
    )
    login(client)

    categories = dashboard(get_page(client, **MARCH))["categories"]

    assert sorted(pct for _, pct in categories.values()) == [33, 33, 34]


def test_custom_range_applies_before_ten_row_limit(client):
    newer = [(1, "Bills", f"2026-05-{d:02d}", f"new {d}") for d in range(1, 12)]
    older = [(2, "Food", f"2026-03-{d:02d}", f"old {d}") for d in (1, 2)]
    make_user(newer + older)
    login(client)

    data = dashboard(get_page(client, **MARCH))

    assert data["descriptions"] == ["old 2", "old 1"]
    assert data["count"] == 2


def test_custom_range_keeps_limit_and_newest_first_order(client):
    make_user(
        [(1, "Food", f"2026-03-{d:02d}", f"day {d}") for d in range(1, 13)]
    )
    login(client)

    data = dashboard(get_page(client, **MARCH))

    assert data["descriptions"] == [f"day {d}" for d in range(12, 2, -1)]
    assert data["count"] == 12, "Stats must not be capped by the list limit"
    assert data["total"] == "₹12.00"


def test_custom_range_without_matches_shows_empty_state(auth_client):
    html = get_page(auth_client, date_from="2010-01-01", date_to="2010-12-31")
    data = dashboard(html)

    assert data["total"] == "₹0.00"
    assert data["count"] == 0
    assert data["categories"] == {}
    assert data["descriptions"] == []
    assert RANGE_ERROR not in html


def test_filter_for_user_without_expenses_shows_empty_state(client):
    make_user()
    login(client)

    data = dashboard(get_page(client, **MARCH))

    assert (data["total"], data["count"]) == ("₹0.00", 0)
    assert data["categories"] == {}
    assert data["descriptions"] == []


def test_filter_never_shows_another_users_expenses(auth_client):
    make_user(
        [(999.00, "Entertainment", "2026-03-10", "someone else")],
        email="other@example.com",
    )

    data = dashboard(get_page(auth_client, **MARCH))

    assert data["descriptions"] == MARCH_NEWEST_FIRST
    assert data["total"] == "₹100.00"
    assert "Entertainment" not in data["categories"]


def test_filtered_amounts_all_use_rupee_symbol(auth_client):
    data = dashboard(get_page(auth_client, **MARCH))
    amounts = data["amounts"] + [a for a, _ in data["categories"].values()]
    amounts.append(data["total"])

    assert len(amounts) == 6
    assert all(a.startswith("₹") for a in amounts), amounts


def test_widest_valid_range_includes_everything(auth_client):
    html = get_page(auth_client, date_from="0001-01-01", date_to="9999-12-31")

    assert_unfiltered(html)


# ------------------------------------------------------------------ #
# Validation                                                          #
# ------------------------------------------------------------------ #

@pytest.mark.parametrize(
    "date_from, date_to",
    [
        ("2026-03-31", "2026-03-01"),
        ("2026-03-02", "2026-03-01"),
        ("2027-01-01", "2026-12-31"),
    ],
    ids=["same-month", "one-day", "across-years"],
)
def test_reversed_range_flashes_error_and_shows_all(
    auth_client, date_from, date_to
):
    html = get_page(auth_client, date_from=date_from, date_to=date_to)

    assert RANGE_ERROR in html
    assert_unfiltered(html)
    assert_only_highlighted(html, "All Time")


def test_reversed_range_error_does_not_persist(auth_client):
    get_page(auth_client, date_from="2026-03-31", date_to="2026-03-01")

    assert RANGE_ERROR not in get_page(auth_client)


@pytest.mark.parametrize(
    "bad",
    [
        "not-a-date",
        "2026-13-01",
        "2026-02-30",
        "2027-02-29",
        "01/03/2026",
        "20260301",
        "2026-03",
        "2026-03-01T00:00:00",
        "",
        "   ",
        "9" * 5000,
        "<script>alert(1)</script>",
        "2026-03-01' OR '1'='1",
        "'; DROP TABLE expenses; --",
    ],
)
@pytest.mark.parametrize("bad_param", ["date_from", "date_to", "both"])
def test_malformed_date_silently_shows_all(auth_client, bad, bad_param):
    params = dict(MARCH)
    for name in params:
        if bad_param in (name, "both"):
            params[name] = bad

    html = get_page(auth_client, **params)

    assert_unfiltered(html)
    assert RANGE_ERROR not in html
    assert "<script>alert(1)</script>" not in html


@pytest.mark.parametrize(
    "params",
    [{"date_from": "2026-03-01"}, {"date_to": "2026-03-31"}],
    ids=["only-from", "only-to"],
)
def test_single_bound_shows_all(auth_client, params):
    html = get_page(auth_client, **params)

    assert_unfiltered(html)
    assert RANGE_ERROR not in html


def test_unpadded_dates_never_produce_a_wrong_subset(auth_client):
    """strptime accepts 2026-3-1; filtering on it must still be correct."""
    data = dashboard(
        get_page(auth_client, date_from="2026-3-1", date_to="2026-3-31")
    )

    assert data["descriptions"] in (MARCH_NEWEST_FIRST, ALL_NEWEST_FIRST)


# ------------------------------------------------------------------ #
# Presets                                                             #
# ------------------------------------------------------------------ #

def follow_preset(client, label):
    """'Click' a preset: follow the href rendered on the profile page."""
    link = preset_links(parse(get_page(client)))[label]
    return link.attrs["href"], get_page(client, link.attrs["href"])


@pytest.mark.parametrize(
    "today, first_day, last_day, day_before, day_after",
    [
        (date(2026, 7, 15), "2026-07-01", "2026-07-31",
         "2026-06-30", "2026-08-01"),
        (date(2026, 1, 31), "2026-01-01", "2026-01-31",
         "2025-12-31", "2026-02-01"),
        (date(2027, 1, 1), "2027-01-01", "2027-01-31",
         "2026-12-31", "2027-02-01"),
        (date(2026, 12, 31), "2026-12-01", "2026-12-31",
         "2026-11-30", "2027-01-01"),
        (date(2027, 2, 28), "2027-02-01", "2027-02-28",
         "2027-01-31", "2027-03-01"),
        (date(2028, 2, 1), "2028-02-01", "2028-02-29",
         "2028-01-31", "2028-03-01"),
    ],
    ids=["mid-month", "jan-end", "new-year", "dec-end", "feb", "leap-feb"],
)
def test_this_month_covers_current_calendar_month_only(
    client, freeze_today, today, first_day, last_day, day_before, day_after
):
    freeze_today(today)
    make_user(
        [
            (1, "Bills", day_before, "previous month"),
            (2, "Food", first_day, "month start"),
            (3, "Food", last_day, "month end"),
            (4, "Bills", day_after, "next month"),
        ]
    )
    login(client)

    href, html = follow_preset(client, "This Month")
    data = dashboard(html)

    assert parse_qs(urlsplit(href).query)["date_from"] == [first_day]
    assert data["descriptions"] == ["month end", "month start"]
    assert (data["total"], data["count"]) == ("₹5.00", 2)
    assert set(data["categories"]) == {"Food"}


# The spec does not say whether the first day of a rolling window is counted,
# so rows sit three days either side of "today minus N months".
@pytest.mark.parametrize(
    "label, today, inside, outside, tomorrow",
    [
        ("Last 3 Months", date(2026, 7, 15),
         "2026-04-18", "2026-04-12", "2026-07-16"),
        ("Last 3 Months", date(2027, 1, 15),
         "2026-10-18", "2026-10-12", "2027-01-16"),
        ("Last 3 Months", date(2026, 5, 31),
         "2026-03-03", "2026-02-25", "2026-06-01"),
        ("Last 3 Months", date(2028, 2, 29),
         "2027-12-02", "2027-11-26", "2028-03-01"),
        ("Last 3 Months", date(2027, 1, 1),
         "2026-10-04", "2026-09-28", "2027-01-02"),
        ("Last 6 Months", date(2026, 7, 15),
         "2026-01-18", "2026-01-12", "2026-07-16"),
        ("Last 6 Months", date(2027, 1, 15),
         "2026-07-18", "2026-07-12", "2027-01-16"),
        ("Last 6 Months", date(2026, 8, 31),
         "2026-03-03", "2026-02-25", "2026-09-01"),
        ("Last 6 Months", date(2026, 12, 31),
         "2026-07-03", "2026-06-27", "2027-01-01"),
        ("Last 6 Months", date(2028, 2, 29),
         "2027-09-01", "2027-08-26", "2028-03-01"),
    ],
)
def test_rolling_preset_filters_window_ending_today(
    client, freeze_today, label, today, inside, outside, tomorrow
):
    freeze_today(today)
    make_user(
        [
            (100, "Bills", outside, "before window"),
            (2, "Food", inside, "inside window"),
            (3, "Food", today.isoformat(), "today"),
            (200, "Bills", tomorrow, "after today"),
        ]
    )
    login(client)

    href, html = follow_preset(client, label)
    data = dashboard(html)

    assert parse_qs(urlsplit(href).query)["date_to"] == [today.isoformat()]
    assert data["descriptions"] == ["today", "inside window"]
    assert (data["total"], data["count"]) == ("₹5.00", 2)
    assert set(data["categories"]) == {"Food"}


def test_all_time_preset_is_a_clean_url_that_removes_filter(auth_client):
    page = parse(get_page(auth_client, **MARCH))
    href = preset_links(page)["All Time"].attrs["href"]

    assert href == "/profile"
    assert_unfiltered(get_page(auth_client, href))


def test_preset_links_target_profile_with_only_date_params(auth_client):
    links = preset_links(parse(get_page(auth_client)))

    for label in PRESET_LABELS[:3]:
        url = urlsplit(links[label].attrs["href"])
        assert url.path == "/profile", label
        assert set(parse_qs(url.query)) == {"date_from", "date_to"}, label


def test_preset_links_respect_application_prefix(auth_client):
    """url_for() includes SCRIPT_NAME; hardcoded URL strings would not."""
    response = auth_client.get(
        "/profile", environ_overrides={"SCRIPT_NAME": "/spendly"}
    )
    assert response.status_code == 200

    links = preset_links(parse(response.get_data(as_text=True)))

    for label, link in links.items():
        path = urlsplit(link.attrs["href"]).path
        assert path == "/spendly/profile", label


# ------------------------------------------------------------------ #
# Filter bar and active state                                         #
# ------------------------------------------------------------------ #

def test_filter_bar_has_date_inputs_and_apply_above_stats(auth_client):
    html = get_page(auth_client)
    root = parse(html)
    form = filter_form(root)

    assert date_input(root, "date_from").attrs.get("type") == "date"
    assert date_input(root, "date_to").attrs.get("type") == "date"
    assert (form.attrs.get("method") or "get").lower() == "get"
    assert urlsplit(form.attrs.get("action") or "/profile").path == "/profile"
    controls = form.find_all("button") + form.find_all("input")
    assert any(
        (c.text() or c.attrs.get("value")) == "Apply" for c in controls
    ), "Apply submit button missing"
    assert html.index('name="date_from"') < html.index("Total spent")


def test_unfiltered_view_highlights_all_time(auth_client):
    assert_only_highlighted(get_page(auth_client), "All Time")


@pytest.mark.parametrize("label", PRESET_LABELS)
def test_followed_preset_is_highlighted(auth_client, label):
    _, html = follow_preset(auth_client, label)

    assert_only_highlighted(html, label)


def test_custom_range_is_reflected_and_highlighted(auth_client):
    plain = parse(get_page(auth_client))
    html = get_page(auth_client, **MARCH)
    custom = parse(html)

    assert date_input(custom, "date_from").attrs.get("value") == "2026-03-01"
    assert date_input(custom, "date_to").attrs.get("value") == "2026-03-31"
    states = {link_state(a) for a in preset_links(custom).values()}
    assert len(states) == 1, "No preset should be active for a custom range"
    assert form_state(custom) != form_state(plain), "Custom range not marked"


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-03-31", "date_to": "2026-03-01"},
        {"date_from": "not-a-date", "date_to": "2026-03-31"},
        {"date_from": "2026-03-01"},
    ],
    ids=["reversed", "malformed", "one-sided"],
)
def test_rejected_filter_is_not_reflected_in_inputs(auth_client, params):
    root = parse(get_page(auth_client, **params))

    assert not date_input(root, "date_from").attrs.get("value")
    assert not date_input(root, "date_to").attrs.get("value")


def test_filter_markup_has_no_inline_styles(auth_client):
    root = parse(get_page(auth_client, **MARCH))
    nodes = list(filter_form(root).walk()) + list(preset_links(root).values())

    assert not [n.tag for n in nodes if "style" in n.attrs]
    assert not root.find_all("style")


def test_profile_stylesheet_uses_no_hardcoded_hex_colours():
    css = (PROJECT_ROOT / "static" / "css" / "profile.css").read_text("utf-8")
    declarations = [line.split(":", 1)[1] for line in css.splitlines()
                    if ":" in line and ";" in line]

    assert not [value for value in declarations if "#" in value]


# ------------------------------------------------------------------ #
# Query helpers                                                       #
# ------------------------------------------------------------------ #

def test_summary_stats_with_range(user_id):
    assert get_summary_stats(user_id, **MARCH) == {
        "total_spent": 100.00,
        "transaction_count": 3,
        "top_category": "Food",
    }


def test_recent_transactions_with_range_and_limit(user_id):
    all_rows = get_recent_transactions(user_id, **MARCH)
    limited = get_recent_transactions(user_id, limit=2, **MARCH)

    assert [t["description"] for t in all_rows] == MARCH_NEWEST_FIRST
    assert [t["description"] for t in limited] == MARCH_NEWEST_FIRST[:2]


def test_category_breakdown_with_range(user_id):
    assert get_category_breakdown(user_id, **MARCH) == [
        {"name": "Food", "amount": 70.00, "pct": 70},
        {"name": "Transport", "amount": 30.00, "pct": 30},
    ]


@pytest.mark.parametrize(
    "bounds",
    [
        {"date_from": None, "date_to": None},
        {"date_from": "2026-03-01"},
        {"date_to": "2026-03-31"},
    ],
    ids=["neither", "only-from", "only-to"],
)
def test_query_helpers_without_both_bounds_are_unfiltered(user_id, bounds):
    assert get_summary_stats(user_id, **bounds) == get_summary_stats(user_id)
    assert get_summary_stats(user_id)["transaction_count"] == len(SAMPLE)
    assert get_recent_transactions(user_id, **bounds) == (
        get_recent_transactions(user_id)
    )
    assert len(get_recent_transactions(user_id)) == len(SAMPLE)
    assert get_category_breakdown(user_id, **bounds) == (
        get_category_breakdown(user_id)
    )


def test_query_helpers_empty_range(user_id):
    bounds = {"date_from": "2010-01-01", "date_to": "2010-12-31"}
    stats = get_summary_stats(user_id, **bounds)

    assert stats["total_spent"] == 0
    assert stats["transaction_count"] == 0
    assert get_recent_transactions(user_id, **bounds) == []
    assert get_category_breakdown(user_id, **bounds) == []


def test_query_helpers_treat_hostile_bounds_as_data(user_id):
    before = table_snapshot()
    bounds = {
        "date_from": "'; DROP TABLE expenses; --",
        "date_to": "' OR '1'='1",
    }

    get_summary_stats(user_id, **bounds)
    get_recent_transactions(user_id, **bounds)
    get_category_breakdown(user_id, **bounds)

    assert table_snapshot() == before


# ------------------------------------------------------------------ #
# DB side effects                                                     #
# ------------------------------------------------------------------ #

def test_filtering_never_modifies_stored_data(auth_client):
    before = table_snapshot()

    for params in (
        {},
        MARCH,
        {"date_from": "2010-01-01", "date_to": "2010-12-31"},
        {"date_from": "2026-03-31", "date_to": "2026-03-01"},
        {"date_from": "not-a-date", "date_to": "2026-03-31"},
        {"date_from": "'; DELETE FROM expenses; --", "date_to": "2026-03-31"},
    ):
        get_page(auth_client, **params)
    for label in PRESET_LABELS:
        follow_preset(auth_client, label)

    assert table_snapshot() == before
    assert len(before["expenses"]) == len(SAMPLE)
