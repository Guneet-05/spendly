# Spec: Edit Expense

## Overview
Step 8 replaces the `/expenses/<id>/edit` stub so a signed-in user can correct
an expense they have already saved. Step 7 lets users create expenses, but a
mistyped amount, category or date currently cannot be fixed. Editing follows the
Add Expense pattern: each row in the profile page's recent transactions gets an
"Edit" button that opens the same modal, filled in with that expense. Only the
expenses shown in that list (the 10 most recent in the active date filter) can
be edited; an older one is reached by narrowing the date filter.

## Depends on
- Step 1: Database setup (`expenses` table, `get_db()`, `CATEGORIES`)
- Step 3: Login / Logout (`session["user_id"]` is set on login)
- Step 5: Backend connection (`get_recent_transactions()`)
- Step 6: Date filter
- Step 7: Add expense (modal, `parse_expense_form()`, `main.js` submit logic)

## Routes
- `POST /expenses/<int:id>/edit` — validate and update the expense, answer with
  JSON — logged-in, owner only

It replaces the `GET` stub. There is no edit page, so `GET /expenses/<id>/edit`
is no longer served (405).

| Case | Response |
|---|---|
| Saved | 200, `{"id": <id>}`, and a `success` message is flashed |
| Invalid input | 400, `{"error": "<message>"}`, nothing written |
| Expense does not exist or belongs to another user | `abort(404)`, nothing written |
| Not signed in, or the session's user no longer exists | 302 to `/login`, nothing written |

## Database changes
No schema changes. The `expenses` table in `database/db.py` already has every
column needed.

One new write helper in `database/db.py`:
- `update_expense(expense_id, user_id, amount, category, date, description)` —
  updates `amount`, `category`, `date` and `description` where both `id` and
  `user_id` match, commits, closes the connection and returns `True` if a row
  was updated, else `False`

`id`, `user_id` and `created_at` are never changed.

`get_recent_transactions()` in `database/queries.py` also returns, for each row:
- `id` — the expense id
- `date_iso` — the stored `YYYY-MM-DD` date, for the date input
- `description_raw` — the stored description, or `""` when it is `NULL`

The existing `date` and `description` keys keep their current formatting.

## Form fields
Same fields and validation as Add Expense (Step 7). Reuse
`parse_expense_form()`; do not write a second validator.

## Modal behaviour
- One `<dialog>` serves both add and edit
- "Edit" opens it with the title "Edit expense", the button "Save changes", the
  row's values filled in and the form's `action` set to that expense's edit URL
- "Add expense" still opens an empty form with today's date, the title "Add
  expense", the button "Save expense" and the add URL, even after an edit was
  opened and cancelled
- On success (201 for add, 200 for edit) the current URL is reloaded, so the
  active date filter is kept
- Errors, redirects, the disabled save button, Cancel and Escape behave as in
  Step 7
- A 404 shows the generic error inside the modal

## Templates
- **Create:** none
- **Modify:** `templates/profile.html`
  - Add an actions column to the transactions table, with a screen-reader-only
    header and one "Edit" button per row
  - Each button carries the row's values and edit URL (built with `url_for()`)
    in `data-` attributes, and has an accessible label naming the expense

## Files to change
- `app.py` — implement `edit_expense()` for POST and move it out of the
  placeholder-routes section
- `database/db.py` — add `update_expense()`
- `database/queries.py` — return `id`, `date_iso` and `description_raw`
- `templates/profile.html` — see Templates
- `static/js/main.js` — open the modal in add or edit mode
- `static/css/profile.css` — style the Edit button and place it in the mobile
  (max-width 600px) row layout
- `tests/test_backend_connection.py` — `test_transaction_keys_and_formatting`
  compares the whole dictionary, so add the three new keys
- `CLAUDE.md` — change the route table to `POST /expenses/<id>/edit`,
  implemented

## Files to create
- `tests/test_08-edit-expense.py`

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
- All internal links and form URLs use `url_for()`
- `user_id` comes from the session only, never from the form
- Check ownership in the `UPDATE` statement's `WHERE` clause
- Use `abort(404)` for a missing or foreign expense; do not reveal which it is
- Vanilla JS only, in `static/js/main.js`; it must do nothing on pages that have
  no modal
- Set values with `.value` and text with `textContent`, never `innerHTML`
- Do not implement the delete stub (Step 9)

CSRF protection is out of scope, as in Step 7.

## Definition of done
- [ ] Every row in recent transactions has an "Edit" button
- [ ] Clicking it opens the modal with that row's amount, category, date and
  description filled in; an empty description shows as blank, not "—"
- [ ] Saving a valid change closes the modal, stays on the profile page and
  shows a success message
- [ ] The row, total, top category and category breakdown show the new values
- [ ] The number of transactions does not change after an edit
- [ ] An active date filter is still applied after saving; an expense moved
  outside it disappears from the list
- [ ] Clearing the description saves and shows "—"
- [ ] Invalid input saves nothing and shows the error inside the modal, with the
  typed values kept
- [ ] "Cancel" and Escape change nothing
- [ ] After cancelling an edit, "Add expense" opens an empty form that creates a
  new expense
- [ ] Editing another user's expense, or a missing id, returns 404 and changes
  nothing
- [ ] `POST /expenses/<id>/edit` while signed out redirects to `/login` and
  changes nothing
- [ ] The Edit button is usable at a narrow (phone) width
- [ ] `pytest` passes
