# Spec: Login and Logout

## Overview
Let a registered user sign in and sign out. `GET /login` renders the form and `GET /logout` returns a placeholder string, but nothing authenticates anyone yet. This step adds the `POST /login` handler, which checks the email and password against the `users` table and stores the user's id in the Flask session. It also turns `/logout` into a real route that clears the session. Login comes right after registration (Step 2) and before the profile page (Step 4), because every later page needs to know who is signed in. The navbar also changes to show the signed-in state.

## Depends on
- Step 1 — Database setup (`users` table, `get_db()`, `init_db()`, demo user)
- Step 2 — Registration (`create_user()`, `app.secret_key`, flashed messages on the login page)

## Routes
- `GET /login` — render the sign-in form (already implemented). If the visitor is already signed in, redirect to `landing` — public
- `POST /login` — validate the credentials. On success, store `user_id` in the session and redirect to `landing`. On failure, re-render the form with a generic error and HTTP 400 — public
- `GET /logout` — clear the session, flash "You have been signed out." and redirect to `login` — logged-in (a signed-out visitor is simply redirected to `login` with no error)

The existing `login` and `logout` view functions are changed, so no new URL is added. `/profile` is still a Step 4 stub, so the post-login redirect goes to `landing`. There is no `next` parameter, so there is no open-redirect surface.

## Database changes
No database changes. The `users` table in `database/db.py` already has `email` (UNIQUE, NOT NULL) and `password_hash`.

New helper functions in `database/db.py` (no schema change):
- `get_user_by_email(email)` — returns the matching `sqlite3.Row` or `None`. Parameterised query. Always closes the connection.
- `get_user_by_id(user_id)` — returns the matching `sqlite3.Row` or `None`. Parameterised query. Used to show the user's name in the navbar. Always closes the connection.

Password checking uses `werkzeug.security.check_password_hash` against the stored `password_hash`.

## Templates
- **Create:** none
- **Modify:**
  - `templates/login.html` — change the hardcoded `action="/login"` to `action="{{ url_for('login') }}"`. Re-fill the email input after a failed submit, never the password. The existing flash and `{% if error %}` blocks are reused.
  - `templates/base.html` — make the navbar depend on the session. Signed out: "Sign in" and "Get started". Signed in: the user's name and a "Sign out" link built with `url_for('logout')`. The name comes from a `current_user` context variable, so the template does no DB work. Add a block that shows flashed messages, so the "signed out" message is visible on the login page (login.html already renders flashes, so avoid showing them twice).
  - `static/css/style.css` — only if the signed-in navbar needs a small rule for the name label. CSS variables only.

## Files to change
- `app.py` — import `session`, `check_password_hash` and the new DB helpers. Extend `login` to handle `POST`, implement `logout`, and add a `context_processor` that exposes `current_user`. Remove the "coming in Step 3" string from `logout`.
- `database/db.py` — add `get_user_by_email()` and `get_user_by_id()`
- `templates/login.html` — `url_for` form action and email re-fill
- `templates/base.html` — session-aware navbar
- `static/css/style.css` — optional navbar rule

## Files to create
- `.claude/specs/03-login-logout.md` (this spec)
- Optionally `tests/test_login_logout.py` — pytest coverage for the cases in the Definition of done

## New dependencies
No new dependencies. `werkzeug.security` and Flask's `session` are already available.

## Validation rules
- `email`: required, trimmed and lowercased before lookup, matching how registration stores it
- `password`: required, not trimmed
- A missing field, an unknown email and a wrong password all return the same error, "Invalid email or password." The response must not reveal whether the email exists.
- Any failure re-renders `login.html` with `error` set and status 400. The session is not modified.
- On success, call `session.clear()` first, then set only `session["user_id"]`. Never store the password, the hash or the full user row.
- If `session["user_id"]` points to a user that no longer exists, `current_user` is `None` and the navbar shows the signed-out state.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only (`?` placeholders), never f-strings in SQL
- Passwords hashed with werkzeug; verify with `check_password_hash`, never compare plain text, and never log passwords
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- DB logic lives in `database/db.py` only; routes read the form, call helpers, then render or redirect
- Use `url_for()` for every internal link and redirect
- Use Flask's built-in signed-cookie `session`. No Flask-Login or other new packages.
- Use `abort()` for HTTP errors, not bare error strings
- Do not implement any other stub route (`/profile`, `/expenses/...`)
- Do not add route protection to the other stubs. That belongs to the steps that implement them.
- Keep the app on port 5001

## Definition of done
- [ ] `GET /login` returns 200 and shows the form, and the form's action comes from `url_for('login')`
- [ ] Signing in as `demo@spendly.com` / `demo123` redirects (302) to `/` and the page shows the signed-in navbar
- [ ] Email matching is case-insensitive, so `Demo@Spendly.com` also signs in
- [ ] A wrong password returns 400 and shows "Invalid email or password."
- [ ] An unknown email returns 400 with the same message as a wrong password
- [ ] An empty email or password returns 400 with an error
- [ ] After a failed attempt the email field is re-filled and the password field is empty
- [ ] A user created through `/register` can sign in with the password they chose
- [ ] While signed in, the navbar shows the user's name and a "Sign out" link, and hides "Sign in" and "Get started"
- [ ] While signed out, the navbar shows "Sign in" and "Get started"
- [ ] Visiting `/login` while signed in redirects to `/`
- [ ] `GET /logout` redirects (302) to `/login`, shows "You have been signed out." once, and the navbar returns to the signed-out state
- [ ] Visiting `/logout` while signed out does not error and redirects to `/login`
- [ ] A session cookie with a non-existent `user_id` renders the signed-out navbar without an error
- [ ] The session cookie holds only the user id (no password or hash)
- [ ] The app starts on port 5001 without errors
- [ ] `pytest` passes
