import pytest

import database.db as db
from app import app

DEMO = {"email": "demo@spendly.com", "password": "demo123"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.seed_db()
    app.config["TESTING"] = True
    return app.test_client()


def test_profile_redirects_to_login_when_signed_out(client):
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_profile_renders_for_signed_in_user(client):
    client.post("/login", data=DEMO)
    response = client.get("/profile")
    assert response.status_code == 200
    page = response.data
    assert b"Demo User" in page
    assert b"demo@spendly.com" in page
    assert b"Member since" in page
    assert b"coming in Step" not in page


def test_profile_shows_stats_categories_and_transactions(client):
    client.post("/login", data=DEMO)
    page = client.get("/profile").data
    assert b"Total spent" in page
    assert page.count(b"<progress") >= 3
    assert page.count(b"<tr>") - 1 >= 3  # minus the header row


def test_navbar_name_links_to_profile(client):
    client.post("/login", data=DEMO)
    assert b'href="/profile"' in client.get("/").data


def test_profile_with_unknown_user_id_redirects_to_login(client):
    with client.session_transaction() as sess:
        sess["user_id"] = 9999
    response = client.get("/profile")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")
