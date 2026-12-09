import pytest
from werkzeug.security import check_password_hash

import database.db as db
from app import app

VALID = {"name": "Test User", "email": "test@example.com", "password": "password1"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.seed_db()
    app.config["TESTING"] = True
    return app.test_client()


def fetch_users(email=None):
    conn = db.get_db()
    try:
        if email is None:
            return conn.execute("SELECT * FROM users").fetchall()
        return conn.execute(
            "SELECT * FROM users WHERE email = ?", (email,)
        ).fetchall()
    finally:
        conn.close()


def test_get_register_renders_form(client):
    response = client.get("/register")
    assert response.status_code == 200
    assert b'action="/register"' in response.data


def test_valid_signup_redirects_to_login_and_hashes_password(client):
    response = client.post("/register", data=VALID)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")

    rows = fetch_users(VALID["email"])
    assert len(rows) == 1
    assert rows[0]["password_hash"] != VALID["password"]
    assert check_password_hash(rows[0]["password_hash"], VALID["password"])


def test_success_message_shown_once_on_login(client):
    response = client.post("/register", data=VALID, follow_redirects=True)
    assert b"Account created! Please sign in." in response.data
    assert b"Account created!" not in client.get("/login").data


def test_duplicate_email_rejected_case_insensitively(client):
    client.post("/register", data=VALID)
    response = client.post(
        "/register", data={**VALID, "email": VALID["email"].upper()}
    )
    assert response.status_code == 400
    assert b"already exists" in response.data
    assert len(fetch_users(VALID["email"])) == 1


def test_short_password_rejected(client):
    response = client.post("/register", data={**VALID, "password": "short"})
    assert response.status_code == 400
    assert b"at least 8 characters" in response.data
    assert fetch_users(VALID["email"]) == []


@pytest.mark.parametrize("field", ["name", "email", "password"])
def test_empty_field_rejected(client, field):
    response = client.post("/register", data={**VALID, field: ""})
    assert response.status_code == 400
    assert b"All fields are required." in response.data
    assert fetch_users(VALID["email"]) == []


def test_failed_submit_refills_name_and_email_but_not_password(client):
    response = client.post("/register", data={**VALID, "password": "short"})
    assert b'value="Test User"' in response.data
    assert b'value="test@example.com"' in response.data
    assert b'value="short"' not in response.data


def test_demo_user_unaffected(client):
    client.post("/register", data=VALID)
    assert len(fetch_users("demo@spendly.com")) == 1
