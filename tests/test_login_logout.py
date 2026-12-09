import pytest

import database.db as db
from app import app

DEMO = {"email": "demo@spendly.com", "password": "demo123"}
ERROR = b"Invalid email or password."


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "test.db"))
    db.init_db()
    db.seed_db()
    app.config["TESTING"] = True
    return app.test_client()


def test_get_login_renders_form(client):
    response = client.get("/login")
    assert response.status_code == 200
    assert b'action="/login"' in response.data


def test_demo_login_redirects_and_shows_signed_in_nav(client):
    response = client.post("/login", data=DEMO)
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")
    page = client.get("/").data
    assert b"Demo User" in page
    assert b"Sign out" in page
    assert b"Get started" not in page


def test_email_is_case_insensitive(client):
    response = client.post(
        "/login", data={"email": "Demo@Spendly.com", "password": "demo123"}
    )
    assert response.status_code == 302


def test_wrong_password_returns_400(client):
    response = client.post(
        "/login", data={"email": DEMO["email"], "password": "wrong-pass"}
    )
    assert response.status_code == 400
    assert ERROR in response.data


def test_unknown_email_same_error_as_wrong_password(client):
    response = client.post(
        "/login", data={"email": "nobody@example.com", "password": "whatever1"}
    )
    assert response.status_code == 400
    assert ERROR in response.data


@pytest.mark.parametrize(
    "data",
    [
        {"email": "", "password": "demo123"},
        {"email": DEMO["email"], "password": ""},
        {},
    ],
)
def test_empty_fields_return_400(client, data):
    response = client.post("/login", data=data)
    assert response.status_code == 400
    assert ERROR in response.data


def test_failed_login_refills_email_but_not_password(client):
    response = client.post(
        "/login", data={"email": DEMO["email"], "password": "wrong-pass"}
    )
    assert b'value="demo@spendly.com"' in response.data
    assert b"wrong-pass" not in response.data


def test_registered_user_can_sign_in(client):
    client.post(
        "/register",
        data={"name": "New Person", "email": "new@example.com", "password": "password1"},
    )
    response = client.post(
        "/login", data={"email": "new@example.com", "password": "password1"}
    )
    assert response.status_code == 302
    assert b"New Person" in client.get("/").data


def test_login_page_redirects_when_signed_in(client):
    client.post("/login", data=DEMO)
    response = client.get("/login")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/profile")


def test_logout_redirects_flashes_once_and_signs_out(client):
    client.post("/login", data=DEMO)
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")

    page = client.get("/login").data
    assert b"You have been signed out." in page
    assert b"Get started" in page
    assert b"Sign out" not in page
    assert b"You have been signed out." not in client.get("/login").data


def test_logout_when_signed_out_does_not_error(client):
    response = client.get("/logout")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


def test_stale_user_id_renders_signed_out_nav(client):
    with client.session_transaction() as sess:
        sess["user_id"] = 99999
    response = client.get("/")
    assert response.status_code == 200
    assert b"Get started" in response.data
    assert b"Sign out" not in response.data


def test_session_holds_only_user_id(client):
    client.post("/login", data=DEMO)
    with client.session_transaction() as sess:
        assert list(sess.keys()) == ["user_id"]
