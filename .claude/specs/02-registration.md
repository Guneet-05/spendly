# Spec: Registration

## Overview
Let a new visitor create a Spendly account. `GET /register` already renders the form, but the form's `POST` has no handler. This step adds that handler: it validates the submitted name, email and password, stores the user with a hashed password, and shows a success message and then sends the visitor to the login page. Registration comes right after the database setup (Step 1) and before login/logout (Step 3), because login needs real users to authenticate.

## Depends on
- Step 1 — Database setup (`users` table, `get_db()`, `init_db()`)

## Routes
- `GET /register` — render the registration form (already implemented, behaviour unchanged) — public
- `POST /register` — validate the form, create the user, redirect to `login` on success; re-render the form with an error message and HTTP 400 on failure — public

The existing `register` view function is extended to accept both methods. No new URL is added.

## Database changes
No database changes. The `users` table in `database/db.py` already has `name`, `email` (UNIQUE, NOT NULL), `password_hash` and `created_at`.

New helper functions in `database/db.py` (no schema change):
- `create_user(name, email, password)` — hashes the password with `generate_password_hash`, inserts the row with a parameterised query, and returns the new user's id. Returns `None` when the email already exists (catch `sqlite3.IntegrityError`). Always closes the connection.

## Templates
- **Create:** none
- **Modify:**
  - `templates/register.html` — change the hardcoded `action="/register"` to `action="{{ url_for('register') }}"`. The existing `{% if error %}` block is reused to show errors. Optionally re-fill the name and email inputs after a failed submit, never the password.
  - `templates/login.html` — render flashed messages (category `success`) in an `.auth-success` block above the existing error block, so the visitor sees "Account created! Please sign in." after registering.
  - `static/css/style.css` — add an `.auth-success` rule next to `.auth-error`, using CSS variables only.

## Files to change
- `app.py` — import `flash`, `request`, `redirect`, `url_for` and `create_user`; set `app.secret_key` (from the `SECRET_KEY` env var, with a dev-only fallback) so `flash()` works; extend the `register` route to handle `POST`
- `database/db.py` — add `create_user()`
- `templates/register.html` — `url_for` form action (and optional re-fill of name and email)
- `templates/login.html` — show flashed success messages
- `static/css/style.css` — add `.auth-success`

## Files to create
- `.claude/specs/02-registration.md` (this spec)
- Optionally `tests/test_registration.py` — pytest coverage for the cases in the Definition of done

## New dependencies
No new dependencies. `werkzeug.security` and `sqlite3` are already in use.

## Validation rules
- `name`: required, trimmed of surrounding whitespace
- `email`: required, trimmed and lowercased before the uniqueness check and before storing, so `A@x.com` and `a@x.com` count as the same account
- `password`: required, at least 8 characters (matches the form placeholder). The password is not trimmed.
- Duplicate email → error "An account with that email already exists."
- Any validation failure → re-render `register.html` with `error` set and status 400. Nothing is written to the database.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only (`?` placeholders), never f-strings in SQL
- Passwords hashed with werkzeug (`generate_password_hash`); never store or log plain text
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- DB logic lives in `database/db.py` only; the route just reads the form, calls the helper and renders or redirects
- Use `url_for()` for every internal link and redirect
- The route does not log the user in. Sessions and login belong to Step 3. `app.secret_key` is configured in this step only so `flash()` can carry the success message.
- Do not implement any other stub route (`/logout`, `/profile`, `/expenses/...`)
- Keep the app on port 5001

## Definition of done
- [ ] `GET /register` returns 200 and shows the form
- [ ] The form's action is produced by `url_for('register')`, with no hardcoded URL
- [ ] Submitting a valid name, email and password redirects (302) to `/login`
- [ ] After a successful signup, `/login` shows the success message once, and it is gone after a reload
- [ ] The new row in `users` has a `password_hash` that is not the plain password, and `check_password_hash` accepts the original password
- [ ] Registering the same email again, including in a different letter case, returns 400 and shows "An account with that email already exists."
- [ ] A password shorter than 8 characters returns 400 with an error and creates no user
- [ ] An empty name, email or password returns 400 with an error and creates no user
- [ ] After a failed submit the page still renders correctly, with the error shown in the existing `auth-error` block
- [ ] The demo user (`demo@spendly.com`) still exists and is unaffected
- [ ] The app starts on port 5001 without errors
- [ ] `pytest` passes
