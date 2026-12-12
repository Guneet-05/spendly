# Spec: Delete Expense

## Overview
Step 9 replaces the `/expenses/<id>/delete` stub so a signed-in user can remove
an expense they recorded by mistake. It completes the add, edit and delete
cycle started in Steps 7 and 8. Each row in the profile page's recent
transactions gets a "Delete" button beside "Edit", which opens a confirmation
dialog before anything is removed. Deletion is permanent. Only the expenses
shown in that list (the 10 most recent in the active date filter) can be
deleted; an older one is reached by narrowing the date filter.

## Depends on
- Step 1: Database setup (`expenses` table, `get_db()`)
- Step 3: Login / Logout (`session["user_id"]` is set on login)
- Step 5: Backend connection (`get_recent_transactions()`)
- Step 6: Date filter
- Step 7: Add expense (modal styles, `fetch()` submit pattern)
- Step 8: Edit expense (actions column, `id` on each transaction)

## Routes
- `POST /expenses/<int:id>/delete` — delete the expense, answer with JSON —
  logged-in, owner only

It replaces the `GET` stub. A `GET` must never delete data, since a link, image
tag or browser prefetch can trigger one, so `GET /expenses/<id>/delete` is no
longer served (405).

| Case | Response |
|---|---|
| Deleted | 200, `{"id": <id>}`, and a `success` message "Expense deleted." is flashed |
| Expense does not exist or belongs to another user | `abort(404)`, nothing deleted |
| Not signed in, or the session's user no longer exists | 302 to `/login`, nothing deleted |

## Database changes
No schema changes.

One new write helper in `database/db.py`:
- `delete_expense(expense_id, user_id)` — deletes the row where both `id` and
  `user_id` match, commits, closes the connection and returns `True` if a row
  was deleted, else `False`. An id too large for SQLite returns `False`, as in
  `update_expense()`.

The route function in `app.py` is also named `delete_expense`, so import the
helper without shadowing it (for example `from database.db import
delete_expense as remove_expense`). Keep the route's endpoint name
`delete_expense` for `url_for()`.

## Confirmation dialog
- A second native `<dialog>`, separate from the add/edit one, opened with
  `showModal()`
- It names the expense being deleted (description or category, date and amount)
  and says that this cannot be undone
- "Delete" sends a `POST` with `fetch()` to that row's delete URL
- "Cancel" and the Escape key close it without deleting
- On 200, the current URL is reloaded, so the active date filter is kept and the
  new totals and success message appear
- If the response was redirected (session ended), the browser goes to the login
  page
- On 404 or any other failure, the dialog stays open and shows a generic error
- The "Delete" button is disabled while a request is in flight
- Reopening the dialog shows no old error and an enabled button

## Templates
- **Create:** none
- **Modify:** `templates/profile.html`
  - Add a "Delete" button beside "Edit" in each transaction row, with an
    accessible label naming the expense and the delete URL (built with
    `url_for()`) in a `data-` attribute
  - Add the confirmation `<dialog>`

## Files to change
- `app.py` — implement `delete_expense()` for POST and move it out of the
  placeholder-routes section
- `database/db.py` — add `delete_expense()`
- `templates/profile.html` — see Templates
- `static/js/main.js` — open, close and submit the confirmation dialog
- `static/css/profile.css` — style the Delete button and dialog, and fit both row
  buttons in the mobile (max-width 600px) layout
- `CLAUDE.md` — change the route table to `POST /expenses/<id>/delete`,
  implemented
- `tests/test_07-add-expense.py`, `tests/test_08-edit-expense.py` — select the
  add/edit dialog by id, since the page now has two dialogs

## Files to create
- `tests/test_09-delete-expense.py`

## New dependencies
No new dependencies.

## Rules for implementation
- No SQLAlchemy or ORMs
- Parameterised queries only
- Passwords hashed with werkzeug (no changes to auth in this step)
- Use CSS variables — never hardcode hex values (danger actions use `--danger`
  and `--danger-light`)
- All templates extend `base.html`
- No inline styles and no `<style>` tags
- No DB logic in the route function
- All internal links and request URLs use `url_for()`
- `user_id` comes from the session only, never from the request
- Check ownership in the `DELETE` statement's `WHERE` clause
- Use `abort(404)` for a missing or foreign expense; do not reveal which it is
- Vanilla JS only, in `static/js/main.js`; it must do nothing on pages that have
  no dialog
- Set text with `textContent`, never `innerHTML`
- Do not use `window.confirm()`
- Reuse the `expense-modal` classes before adding new ones

CSRF protection is out of scope, as in Steps 7 and 8.

## Definition of done
- [ ] Every row in recent transactions has "Edit" and "Delete" buttons
- [ ] "Delete" opens a confirmation dialog naming that expense; nothing is
  deleted yet
- [ ] "Cancel" and Escape close it and delete nothing
- [ ] Confirming removes only that expense, stays on the profile page and shows
  "Expense deleted."
- [ ] The total, transaction count, top category and category breakdown no
  longer include it
- [ ] An active date filter is still applied after deleting
- [ ] Deleting the only expense in view shows the empty states and a ₹0.00 total
- [ ] Deleting another user's expense, or a missing id, returns 404 and deletes
  nothing
- [ ] `POST /expenses/<id>/delete` while signed out redirects to `/login` and
  deletes nothing
- [ ] `GET /expenses/<id>/delete` returns 405 and deletes nothing
- [ ] Add and Edit still work
- [ ] Both row buttons are usable at a narrow (phone) width
- [ ] `pytest` passes
