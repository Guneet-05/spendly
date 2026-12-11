"""Read-only query helpers for the profile page. No Flask imports here."""

from datetime import date

from database.db import get_db


def get_user_by_id(user_id):
    """Return the user's name, email and member-since month, or None."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT name, email, created_at FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None
    joined = date.fromisoformat(row["created_at"][:10])
    return {
        "name": row["name"],
        "email": row["email"],
        "member_since": f"{joined:%B %Y}",
    }


# --- Transaction history (subagent 1) ---------------------------------
def get_recent_transactions(user_id, limit=10):
    """Return the user's latest expenses, newest first."""
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT date, description, category, amount FROM expenses "
            "WHERE user_id = ? ORDER BY date DESC, id DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
    finally:
        conn.close()

    transactions = []
    for row in rows:
        spent_on = date.fromisoformat(row["date"])
        transactions.append(
            {
                "date": f"{spent_on.day} {spent_on:%b %Y}",
                "description": row["description"] or "—",
                "category": row["category"],
                "amount": row["amount"],
            }
        )
    return transactions


# --- Summary stats (subagent 2) ---------------------------------------
def get_summary_stats(user_id):
    """Return total spent, transaction count and top category."""
    conn = get_db()
    try:
        totals = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS total_spent, "
            "COUNT(*) AS transaction_count FROM expenses WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        # Rounded so float noise (0.1 + 0.2 vs 0.3) does not break ties.
        top = conn.execute(
            "SELECT category FROM expenses WHERE user_id = ? "
            "GROUP BY category "
            "ORDER BY ROUND(SUM(amount), 2) DESC, category ASC LIMIT 1",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()

    return {
        "total_spent": round(totals["total_spent"], 2),
        "transaction_count": totals["transaction_count"],
        "top_category": top["category"] if top else "—",
    }


# --- Category breakdown (subagent 3) ----------------------------------
def get_category_breakdown(user_id):
    """Return per-category totals and percentages, largest first."""
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT category, ROUND(SUM(amount), 2) AS amount FROM expenses "
            "WHERE user_id = ? GROUP BY category "
            "ORDER BY amount DESC, category ASC",
            (user_id,),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return []
    total = sum(row["amount"] for row in rows)
    breakdown = [
        {
            "name": row["category"],
            "amount": row["amount"],
            "pct": round(row["amount"] * 100 / total),
        }
        for row in rows
    ]
    breakdown[0]["pct"] += 100 - sum(item["pct"] for item in breakdown)
    return breakdown
