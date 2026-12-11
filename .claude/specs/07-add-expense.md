# Spec: Add Expense

## Overview
Step 7 replaces the `/expenses/add` stub so a signed-in user can record an
expense from a modal on the profile page, without opening a new page. Until now
the only expenses in the database are the seed rows, so a newly registered user
has an empty profile with no way to fill it. This is the first feature that
writes expense data. Once saved, a new expense feeds the summary stats,
transaction list and category breakdown built in Steps 5 and 6 with no changes
to their queries.

## Depends on
- Step 1: Database setup (`expenses` table, `get_db()`, `CATEGORIES`)
- Step 3: Login / Logout (`session["user_id"]` is set on login)
- Step 5: Backend connection (profile page reads live expense data)
- Step 6: Date filter (`parse_date()` exists in `app.py`)

## Routes
- `POST /expenses/add` — validate and save the expense, answer with JSON —
  logged-in

It replaces the `GET` stub. There is no add-expense page, so `GET /expenses/add`
is no longer served (405).

| Case | Response |
|---|---|
| Saved | 201, and a `success` message is flashed |
| Invalid input | 400, `{"error": "<message>"}`, nothing written |
| Not signed in, or the session's user no longer exists | 302 to `/login`, nothing written |

## Database changes
No schema changes. The `expenses` table in `database/db.py` already has
`user_id`, `amount`, `category`, `date` and `description`.

One new write helper in `database/db.py`:
- `create_expense(user_id, amount, category, date, description)` — inserts one
  row, commits, closes the connection and returns the new id

It belongs in `db.py`, not `database/queries.py`, which holds read-only helpers.

## Form fields
| Field | Input | Required | Validation |
|---|---|---|---|
| `amount` | number, `step="0.01"`, `min="0.01"` | yes | a finite number, greater than 0 after rounding to 2 decimals and at most 10,000,000 (`nan` and `inf` are rejected) |
| `category` | select | yes | one of `CATEGORIES` |
| `date` | date, defaults to today | yes | a real `YYYY-MM-DD` date, checked with `parse_date()`; past and future dates are both allowed |
| `description` | text, `maxlength="200"` | no | stripped; at most 200 characters; stored as `NULL` when empty |

The server validates every field, whatever the browser already checked.

## Modal behaviour
- An "Add expense" button on the profile page opens a native `<dialog>` with
  `showModal()`
- The form is sent with `fetch()`, so the page does not navigate
- On 400, the error is shown inside the modal, which stays open with the typed
  values intact
- On success, the current URL is reloaded, so the active date filter is kept and
  the new totals and success message appear
- If the response was redirected (session ended), the browser goes to the login
  page
- If the request fails for any other reason, the modal shows a generic error
- The save button is disabled while a request is in flight, to prevent a double
  save
- "Cancel" and the Escape key close the modal without saving; reopening it shows
  an empty form with no old error

## Templates
- **Create:** none
- **Modify:** `templates/profile.html`
  - Add the "Add expense" button and the `<dialog>` holding the form, a "Save
    expense" button and a "Cancel" button
  - Show `success` flash messages (it currently shows only `error` ones)

## Files to change
- `app.py` — implement `add_expense()` for POST, move it out of the
  placeholder-routes section, and pass the category list and today's date to
  `profile.html`
- `database/db.py` — add `create_expense()`
- `templates/profile.html` — see Templates
- `static/js/main.js` — open, close and submit the modal
- `static/css/profile.css` — styles for the button, modal and success message
- `CLAUDE.md` — change the route table to `POST /expenses/add`, implemented

## Files to create
- `tests/test_07-add-expense.py`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only
- Passwords hashed with werkzeug (no changes to auth in this step)
- Use CSS variables — never hardcode hex values
- All templates extend `base.html`
- No inline styles and no `<style>` tags
- No DB logic in the route function
- All internal links use `url_for()`
- `user_id` comes from the session only, never from the form
- Build the category options from `CATEGORIES`; do not retype the list
- Amounts are shown and labelled in ₹
- Reuse the existing form classes (`form-group`, `form-input`, `btn-submit`,
  `auth-error`) before adding new ones
- Vanilla JS only, in `static/js/main.js`; it must do nothing on pages that have
  no modal
- Show error text with `textContent`, never `innerHTML`
- Take the form's URL from its `action`, set with `url_for()`; do not hardcode it
  in the JS
- Do not implement the edit or delete stubs (Steps 8 and 9)

CSRF protection is out of scope: no form in the app has it yet, and it is better
added to all forms at once.

## Definition of done
- [ ] The "Add expense" button on the profile page opens a modal; the URL does
  not change and no new page loads
- [ ] The modal has today's date filled in and lists all seven categories
- [ ] "Cancel" and Escape close it without saving
- [ ] Saving a valid expense closes the modal, stays on the profile page and
  shows a success message
- [ ] An active date filter is still applied after saving
- [ ] The total, transaction count and category breakdown include the new expense
- [ ] An expense dated today appears in the recent transactions list
- [ ] Saving with an empty description works and shows "—" in the list
- [ ] A missing, zero, negative or non-numeric amount saves nothing
- [ ] A category not in the list saves nothing
- [ ] A missing or malformed date saves nothing
- [ ] A description over 200 characters saves nothing
- [ ] A server-side error appears inside the modal, with the typed values kept
- [ ] `POST /expenses/add` while signed out redirects to `/login` and saves
  nothing
- [ ] One user's new expense does not appear on another user's profile
- [ ] `pytest` passes
