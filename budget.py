"""
budget.py - Smart Budget Alert logic (pure functions, no database access)
=========================================================================

    Total Spent       = sum of all expenses of the trip
    Remaining Budget  = Total Budget - Total Spent        (negative when over budget)
    Budget Usage %    = Total Spent * 100 / Total Budget

    below 80 %          -> "ok"        normal status
    80 % up to < 100 %  -> "warning"   "Warning! You have used N% of your trip budget."
    100 % or more       -> "exceeded"  "Budget Exceeded! You have crossed your planned trip budget."

The totals come from a MongoDB aggregation (db.get_trip_budget_summary); the alert is recalculated on
every page view, so it always follows an expense that was added, edited or deleted.
"""
import math

WARNING_THRESHOLD = 80.0
EXCEEDED_THRESHOLD = 100.0

EXPENSE_CATEGORIES = ["Accommodation", "Transport", "Food", "Activities", "Shopping", "Other"]

EXCEEDED_MESSAGE = "Budget Exceeded! You have crossed your planned trip budget."
OK_MESSAGE = "You're within your budget."


def _floor1(value):
    """Round DOWN to one decimal so 79.96 is never shown as 80.0 while still being 'ok'."""
    return math.floor(value * 10) / 10


def budget_status(total_budget, total_spent):
    budget = float(total_budget or 0)
    spent = float(total_spent or 0)

    if budget > 0:
        percent = spent * 100 / budget
    else:
        percent = 100.0 if spent > 0 else 0.0

    if percent >= EXCEEDED_THRESHOLD:
        level, message = "exceeded", EXCEEDED_MESSAGE
    elif percent >= WARNING_THRESHOLD:
        level, message = "warning", f"Warning! You have used {int(math.floor(percent))}% of your trip budget."
    else:
        level, message = "ok", OK_MESSAGE

    return {
        "budget": budget,
        "spent": spent,
        "remaining": budget - spent,
        "over_by": max(spent - budget, 0.0),
        "percent": _floor1(percent),
        "bar_percent": min(percent, 100.0),
        "level": level,
        "message": message,
    }
