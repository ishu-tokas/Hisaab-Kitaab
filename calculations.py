"""Pure financial calculations.

These functions take any iterable of objects with `.amount`, `.type` and (for
the category breakdown) `.category`, so they can be unit-tested without a
database and reused on *filtered* transaction lists.

All money maths uses `Decimal`, never `float`, so 0.1 + 0.2 really is 0.3.
"""
import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

ZERO = Decimal("0.00")
_CENT = Decimal("0.01")


def quantize(value: Decimal) -> Decimal:
    """Round to 2 decimal places the way people expect (half rounds up)."""
    return value.quantize(_CENT, rounding=ROUND_HALF_UP)


def calculate_income(transactions: Iterable) -> Decimal:
    return quantize(sum((t.amount for t in transactions if t.type == "income"), ZERO))


def calculate_expenses(transactions: Iterable) -> Decimal:
    return quantize(sum((t.amount for t in transactions if t.type == "expense"), ZERO))


def calculate_balance(income: Decimal, expenses: Decimal) -> Decimal:
    return quantize(income - expenses)


def savings_percentage(income: Decimal, expenses: Decimal) -> Decimal | None:
    """(income - expenses) / income * 100, or None when there is no income.

    Returns None instead of 0 for zero income: "0% saved" and "undefined" are
    different things, and dividing by zero must never crash the dashboard.
    Negative values are valid and mean the user overspent.
    """
    if income == 0:
        return None
    return quantize((income - expenses) / income * 100)


def category_breakdown(transactions: Iterable) -> list[dict]:
    """Expense totals per category, largest first, with each one's share of
    total spending as a percentage."""
    totals: dict[int, dict] = {}
    for t in transactions:
        if t.type != "expense":
            continue
        entry = totals.setdefault(
            t.category_id, {"category_id": t.category_id, "category": t.category.name, "total": ZERO}
        )
        entry["total"] += t.amount

    grand_total = sum((e["total"] for e in totals.values()), ZERO)
    result = []
    for entry in sorted(totals.values(), key=lambda e: e["total"], reverse=True):
        pct = quantize(entry["total"] / grand_total * 100) if grand_total else ZERO
        result.append({**entry, "total": quantize(entry["total"]), "percentage": pct})
    return result


# ---------- time series for the charts ----------
# Both series are gap-filled: a month or day with no transactions appears as
# zeros instead of being skipped, so a chart's x-axis never silently jumps.

def month_window(end_year: int, end_month: int, months: int) -> list[tuple[int, int]]:
    """The `months` calendar months ending at (end_year, end_month), oldest first.

    month_window(2026, 2, 3) -> [(2025, 12), (2026, 1), (2026, 2)]
    """
    last = end_year * 12 + (end_month - 1)  # months counted from year 0, so December -> January rolls over cleanly
    window = []
    for index in range(last - months + 1, last + 1):
        year, month_index = divmod(index, 12)
        window.append((year, month_index + 1))
    return window


def monthly_series(transactions: Iterable, window: list[tuple[int, int]]) -> list[dict]:
    """Income, expenses, balance and savings % for each (year, month) in `window`.
    Transactions outside the window are ignored."""
    buckets = {key: {"income": ZERO, "expenses": ZERO} for key in window}
    for t in transactions:
        bucket = buckets.get((t.date.year, t.date.month))
        if bucket is None:
            continue
        if t.type == "income":
            bucket["income"] += t.amount
        elif t.type == "expense":
            bucket["expenses"] += t.amount

    series = []
    for year, month in window:
        income = quantize(buckets[(year, month)]["income"])
        expenses = quantize(buckets[(year, month)]["expenses"])
        series.append({
            "month": f"{year:04d}-{month:02d}",
            "income": income,
            "expenses": expenses,
            "balance": calculate_balance(income, expenses),
            "savings_percentage": savings_percentage(income, expenses),
        })
    return series


def daily_series(transactions: Iterable, year: int, month: int) -> list[dict]:
    """Income and expenses for every day of the given month (28-31 entries)."""
    days_in_month = calendar.monthrange(year, month)[1]
    buckets = {d: {"income": ZERO, "expenses": ZERO} for d in range(1, days_in_month + 1)}
    for t in transactions:
        if (t.date.year, t.date.month) != (year, month):
            continue
        if t.type == "income":
            buckets[t.date.day]["income"] += t.amount
        elif t.type == "expense":
            buckets[t.date.day]["expenses"] += t.amount
    return [
        {"date": date(year, month, d), "income": quantize(b["income"]), "expenses": quantize(b["expenses"])}
        for d, b in buckets.items()
    ]


# ---------- financial insights ----------

def highest_spending_category(transactions: Iterable) -> dict | None:
    """The expense category with the largest total, or None if there are no expenses."""
    breakdown = category_breakdown(transactions)
    return breakdown[0] if breakdown else None


def largest_expense(transactions: Iterable):
    """The single biggest expense transaction, or None if there are no expenses."""
    expenses = [t for t in transactions if t.type == "expense"]
    return max(expenses, key=lambda t: t.amount) if expenses else None


def most_frequent_category(transactions: Iterable) -> dict | None:
    """The expense category with the most transactions (ties broken by total spent)."""
    counts: dict[int, dict] = {}
    for t in transactions:
        if t.type != "expense":
            continue
        entry = counts.setdefault(t.category_id, {"category_id": t.category_id, "category": t.category.name,
                                                     "count": 0, "total": ZERO})
        entry["count"] += 1
        entry["total"] += t.amount
    if not counts:
        return None
    best = max(counts.values(), key=lambda e: (e["count"], e["total"]))
    return {"category_id": best["category_id"], "category": best["category"], "count": best["count"]}


def month_over_month_change(current_expenses: Decimal, previous_expenses: Decimal) -> Decimal | None:
    """Percentage change in total expenses vs. the previous period.
    None when the previous period had no expenses (change is undefined, not 0 or infinite)."""
    if previous_expenses == 0:
        return None
    return quantize((current_expenses - previous_expenses) / previous_expenses * 100)


def average_daily_spending(total_expenses: Decimal, days_elapsed: int) -> Decimal | None:
    """Total expenses divided by the number of days to average over.
    None when there are no days to divide by (e.g. a future month)."""
    if days_elapsed <= 0:
        return None
    return quantize(total_expenses / days_elapsed)


# ---------- smart category suggestions ----------
# Simple keyword rules: the first matching keyword (checked in the order
# below) wins. Matching is case-insensitive and looks for the keyword
# anywhere in the transaction note.

CATEGORY_KEYWORDS: dict[str, list[str]] = {
    "Food": ["zomato", "swiggy", "restaurant", "cafe", "coffee", "lunch", "dinner", "breakfast", "grocery",
              "groceries", "food"],
    "Transportation": ["uber", "ola", "metro", "taxi", "cab", "fuel", "petrol", "diesel", "bus fare", "train",
                        "flight", "parking"],
    "Shopping": ["amazon", "flipkart", "myntra", "mall", "shopping"],
    "Entertainment": ["netflix", "spotify", "prime video", "hotstar", "movie", "cinema", "concert", "game"],
    "Bills & Utilities": ["electricity", "wifi", "broadband", "internet", "recharge", "mobile bill", "water bill",
                           "gas bill", "utility", "utilities"],
    "Health": ["pharmacy", "hospital", "doctor", "medicine", "clinic", "medical"],
    "Education": ["course", "tuition", "udemy", "coursera", "school fee", "college fee", "tuition fee"],
    "Rent": ["rent"],
    "Salary": ["salary", "payroll"],
    "Freelancing": ["freelance", "upwork", "fiverr", "client payment"],
}


def suggest_category_name(note: str) -> tuple[str, str] | None:
    """Return (category_name, matched_keyword) for the first keyword found in
    `note`, or None if nothing matches."""
    if not note:
        return None
    lowered = note.lower()
    for category_name, keywords in CATEGORY_KEYWORDS.items():
        for keyword in keywords:
            if keyword in lowered:
                return category_name, keyword
    return None
