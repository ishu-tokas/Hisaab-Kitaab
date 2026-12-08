"""Create, read, update, delete and query operations.

Nothing here knows about HTTP; errors are raised as plain exceptions and
main.py turns them into responses.
"""
import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, contains_eager

import calculations
from models import EXPENSE, Budget, Category, RecurringTransaction, Transaction
from schemas import BudgetSet, RecurringCreate, RecurringUpdate, TransactionCreate


class CategoryNotFoundError(Exception):
    pass


class CategoryTypeMismatchError(Exception):
    pass


class BudgetNotFoundError(Exception):
    pass


class RecurringNotFoundError(Exception):
    pass


class RecurringInactiveError(Exception):
    pass


@dataclass
class TransactionFilters:
    type: str | None = None
    category: str | None = None  # category name, case-insensitive
    category_id: int | None = None
    month: int | None = None  # 1-12, requires year
    year: int | None = None
    date_from: date | None = None
    date_to: date | None = None
    q: str | None = None  # substring search in the note


# ---------- categories ----------

def list_categories(db: Session, type_: str | None = None) -> list[Category]:
    stmt = select(Category).order_by(Category.type, Category.name)
    if type_:
        stmt = stmt.where(Category.type == type_)
    return list(db.scalars(stmt))


def _validated_category(db: Session, data: TransactionCreate) -> Category:
    category = db.get(Category, data.category_id)
    if category is None:
        raise CategoryNotFoundError(f"Category {data.category_id} does not exist.")
    if category.type != data.type:
        raise CategoryTypeMismatchError(
            f"Category '{category.name}' is an {category.type} category and cannot be "
            f"used for an {data.type} transaction."
        )
    return category


# ---------- transactions ----------

def _filtered_query(f: TransactionFilters):
    stmt = select(Transaction).join(Transaction.category).options(contains_eager(Transaction.category))

    if f.type:
        stmt = stmt.where(Transaction.type == f.type)
    if f.category_id is not None:
        stmt = stmt.where(Transaction.category_id == f.category_id)
    if f.category:
        stmt = stmt.where(func.lower(Category.name) == f.category.strip().lower())
    if f.year is not None:
        if f.month is not None:
            start = date(f.year, f.month, 1)
            end = date(f.year + (f.month == 12), f.month % 12 + 1, 1)
        else:
            start, end = date(f.year, 1, 1), date(f.year + 1, 1, 1)
        stmt = stmt.where(Transaction.date >= start, Transaction.date < end)
    if f.date_from:
        stmt = stmt.where(Transaction.date >= f.date_from)
    if f.date_to:
        stmt = stmt.where(Transaction.date <= f.date_to)
    if f.q:
        stmt = stmt.where(Transaction.note.icontains(f.q.strip(), autoescape=True))
    return stmt


def create_transaction(db: Session, data: TransactionCreate) -> Transaction:
    _validated_category(db, data)
    tx = Transaction(**data.model_dump())
    db.add(tx)
    db.commit()
    db.refresh(tx)
    return tx


def get_transaction(db: Session, transaction_id: int) -> Transaction | None:
    stmt = (
        select(Transaction)
        .join(Transaction.category)
        .options(contains_eager(Transaction.category))
        .where(Transaction.id == transaction_id)
    )
    return db.scalars(stmt).first()


def list_transactions(
    db: Session, filters: TransactionFilters, skip: int = 0, limit: int = 100
) -> list[Transaction]:
    stmt = (
        _filtered_query(filters)
        .order_by(Transaction.date.desc(), Transaction.id.desc())
        .offset(skip)
        .limit(limit)
    )
    return list(db.scalars(stmt))


def update_transaction(db: Session, transaction_id: int, data: TransactionCreate) -> Transaction | None:
    tx = db.get(Transaction, transaction_id)
    if tx is None:
        return None
    _validated_category(db, data)
    for field, value in data.model_dump().items():
        setattr(tx, field, value)
    db.commit()
    return get_transaction(db, transaction_id)


def delete_transaction(db: Session, transaction_id: int) -> bool:
    tx = db.get(Transaction, transaction_id)
    if tx is None:
        return False
    db.delete(tx)
    db.commit()
    return True


# ---------- summaries (always computed on the filtered set) ----------

def _all_filtered(db: Session, filters: TransactionFilters) -> list[Transaction]:
    return list(db.scalars(_filtered_query(filters)))


def get_summary(db: Session, filters: TransactionFilters) -> dict:
    transactions = _all_filtered(db, filters)
    income = calculations.calculate_income(transactions)
    expenses = calculations.calculate_expenses(transactions)
    return {
        "total_income": income,
        "total_expenses": expenses,
        "balance": calculations.calculate_balance(income, expenses),
        "savings_percentage": calculations.savings_percentage(income, expenses),
        "transaction_count": len(transactions),
    }


def get_category_breakdown(db: Session, filters: TransactionFilters) -> list[dict]:
    return calculations.category_breakdown(_all_filtered(db, filters))


# ---------- chart series ----------

def get_monthly_series(db: Session, end_year: int, end_month: int, months: int) -> list[dict]:
    window = calculations.month_window(end_year, end_month, months)
    (first_year, first_month), (last_year, last_month) = window[0], window[-1]
    start = date(first_year, first_month, 1)
    end = date(last_year + (last_month == 12), last_month % 12 + 1, 1)  # exclusive
    stmt = select(Transaction).where(Transaction.date >= start, Transaction.date < end)
    return calculations.monthly_series(db.scalars(stmt), window)


def get_daily_series(db: Session, year: int, month: int) -> list[dict]:
    start = date(year, month, 1)
    end = date(year + (month == 12), month % 12 + 1, 1)  # exclusive
    stmt = select(Transaction).where(Transaction.date >= start, Transaction.date < end)
    return calculations.daily_series(db.scalars(stmt), year, month)


# ---------- budgets ----------

def set_budget(db: Session, data: BudgetSet) -> Budget:
    """Create the budget for this category/month/year, or update its amount
    if one already exists (an upsert, since a category has one budget per month)."""
    category = db.get(Category, data.category_id)
    if category is None:
        raise CategoryNotFoundError(f"Category {data.category_id} does not exist.")
    if category.type != EXPENSE:
        raise CategoryTypeMismatchError(f"Category '{category.name}' is not an expense category.")

    stmt = select(Budget).where(
        Budget.category_id == data.category_id, Budget.month == data.month, Budget.year == data.year
    )
    budget = db.scalars(stmt).first()
    if budget is None:
        budget = Budget(category_id=data.category_id, month=data.month, year=data.year, amount=data.amount)
        db.add(budget)
    else:
        budget.amount = data.amount
    db.commit()
    db.refresh(budget)
    return budget


def delete_budget(db: Session, budget_id: int) -> bool:
    budget = db.get(Budget, budget_id)
    if budget is None:
        return False
    db.delete(budget)
    db.commit()
    return True


def get_budget_status(db: Session, month: int, year: int) -> list[dict]:
    """Every expense category for the month, with its budget (if any set), how
    much was actually spent, what's left, and a status:
    - "no_budget": nothing set for this category this month
    - "ok": spent under 80% of the budget
    - "warning": spent at or over 80%, but at or under 100%
    - "exceeded": spent over the budget
    """
    categories = list_categories(db, EXPENSE)
    budgets = {b.category_id: b for b in db.scalars(
        select(Budget).where(Budget.month == month, Budget.year == year)
    )}
    spent_by_category = {
        row.category_id: row.total
        for row in db.execute(
            select(Transaction.category_id, func.sum(Transaction.amount).label("total"))
            .where(Transaction.type == EXPENSE, Transaction.category_id.in_([c.id for c in categories]))
            .where(func.strftime("%Y-%m", Transaction.date) == f"{year:04d}-{month:02d}")
            .group_by(Transaction.category_id)
        )
    }

    result = []
    for category in categories:
        budget = budgets.get(category.id)
        spent = calculations.quantize(spent_by_category.get(category.id, Decimal("0")))
        if budget is None:
            result.append({
                "budget_id": None, "category_id": category.id, "category": category.name,
                "budget": None, "spent": spent, "remaining": None, "percentage": None, "status": "no_budget",
            })
            continue
        remaining = calculations.quantize(budget.amount - spent)
        percentage = calculations.quantize(spent / budget.amount * 100)
        if spent > budget.amount:
            budget_status = "exceeded"
        elif percentage >= 80:
            budget_status = "warning"
        else:
            budget_status = "ok"
        result.append({
            "budget_id": budget.id, "category_id": category.id, "category": category.name,
            "budget": calculations.quantize(budget.amount), "spent": spent, "remaining": remaining,
            "percentage": percentage, "status": budget_status,
        })
    # Over budget first, then by how close to the limit, so the categories
    # that need attention are at the top.
    order = {"exceeded": 0, "warning": 1, "ok": 2, "no_budget": 3}
    result.sort(key=lambda r: (order[r["status"]], -(r["percentage"] or 0)))
    return result


# ---------- recurring transactions ----------

def _next_due_date(day_of_month: int, on_or_after: date) -> date:
    """The first occurrence of `day_of_month` that falls on or after `on_or_after`."""
    if on_or_after.day <= day_of_month:
        return date(on_or_after.year, on_or_after.month, day_of_month)
    year, month = on_or_after.year + (on_or_after.month == 12), on_or_after.month % 12 + 1
    return date(year, month, day_of_month)


def create_recurring(db: Session, data: RecurringCreate) -> RecurringTransaction:
    category = db.get(Category, data.category_id)
    if category is None:
        raise CategoryNotFoundError(f"Category {data.category_id} does not exist.")
    if category.type != data.type:
        raise CategoryTypeMismatchError(
            f"Category '{category.name}' is an {category.type} category and cannot be "
            f"used for an {data.type} recurring transaction."
        )
    recurring = RecurringTransaction(
        amount=data.amount, type=data.type, category_id=data.category_id, note=data.note,
        day_of_month=data.day_of_month, next_due_date=_next_due_date(data.day_of_month, date.today()),
    )
    db.add(recurring)
    db.commit()
    db.refresh(recurring)
    return recurring


def _recurring_query():
    return (
        select(RecurringTransaction)
        .join(RecurringTransaction.category)
        .options(contains_eager(RecurringTransaction.category))
    )


def list_recurring(db: Session, active_only: bool = False) -> list[RecurringTransaction]:
    stmt = _recurring_query().order_by(RecurringTransaction.next_due_date)
    if active_only:
        stmt = stmt.where(RecurringTransaction.is_active.is_(True))
    return list(db.scalars(stmt))


def get_recurring(db: Session, recurring_id: int) -> RecurringTransaction | None:
    stmt = _recurring_query().where(RecurringTransaction.id == recurring_id)
    return db.scalars(stmt).first()


def update_recurring(db: Session, recurring_id: int, data: RecurringUpdate) -> RecurringTransaction | None:
    recurring = db.get(RecurringTransaction, recurring_id)
    if recurring is None:
        return None
    category = db.get(Category, data.category_id)
    if category is None:
        raise CategoryNotFoundError(f"Category {data.category_id} does not exist.")
    if category.type != data.type:
        raise CategoryTypeMismatchError(
            f"Category '{category.name}' is an {category.type} category and cannot be "
            f"used for an {data.type} recurring transaction."
        )
    recurring.amount = data.amount
    recurring.type = data.type
    recurring.category_id = data.category_id
    recurring.note = data.note
    if data.day_of_month != recurring.day_of_month:
        recurring.day_of_month = data.day_of_month
        recurring.next_due_date = _next_due_date(data.day_of_month, date.today())
    recurring.is_active = data.is_active
    db.commit()
    return get_recurring(db, recurring_id)


def delete_recurring(db: Session, recurring_id: int) -> bool:
    recurring = db.get(RecurringTransaction, recurring_id)
    if recurring is None:
        return False
    db.delete(recurring)
    db.commit()
    return True


def log_recurring_occurrence(db: Session, recurring_id: int) -> Transaction:
    """Create a real transaction for this recurring template's due occurrence,
    and advance the template to its next month. Nothing happens automatically
    -- this only runs when the user explicitly logs it."""
    recurring = db.get(RecurringTransaction, recurring_id)
    if recurring is None:
        raise RecurringNotFoundError(f"Recurring transaction {recurring_id} does not exist.")
    if not recurring.is_active:
        raise RecurringInactiveError(f"Recurring transaction {recurring_id} is not active.")

    tx = Transaction(
        amount=recurring.amount, type=recurring.type, category_id=recurring.category_id,
        note=recurring.note, date=recurring.next_due_date,
    )
    db.add(tx)
    year = recurring.next_due_date.year + (recurring.next_due_date.month == 12)
    month = recurring.next_due_date.month % 12 + 1
    recurring.next_due_date = date(year, month, recurring.day_of_month)
    db.commit()
    db.refresh(tx)
    return get_transaction(db, tx.id)


# ---------- smart category suggestions ----------

def suggest_category(db: Session, note: str | None, type_: str) -> tuple[Category | None, str | None]:
    """Suggest a category for a transaction note using simple keyword rules.
    Only considers categories of the given type, and only suggests a category
    that actually exists in the database."""
    match = calculations.suggest_category_name(note or "")
    if match is None:
        return None, None
    category_name, keyword = match
    stmt = select(Category).where(func.lower(Category.name) == category_name.lower(), Category.type == type_)
    category = db.scalars(stmt).first()
    if category is None:
        return None, None
    return category, keyword


# ---------- financial insights ----------

def get_insights(db: Session, year: int, month: int) -> dict:
    """Highest spending category, largest expense, most frequent expense
    category, month-over-month change in spending, and average daily spending
    -- all for one calendar month."""
    current = _all_filtered(db, TransactionFilters(year=year, month=month))

    prev_year, prev_month = year - (month == 1), month - 1 or 12
    previous = _all_filtered(db, TransactionFilters(year=prev_year, month=prev_month))

    current_expenses = calculations.calculate_expenses(current)
    previous_expenses = calculations.calculate_expenses(previous)

    today = date.today()
    if (year, month) > (today.year, today.month):
        days_elapsed = 0
    elif (year, month) == (today.year, today.month):
        days_elapsed = today.day
    else:
        days_elapsed = calendar.monthrange(year, month)[1]

    return {
        "highest_spending_category": _category_stat_out(calculations.highest_spending_category(current)),
        "largest_expense": _largest_expense_out(calculations.largest_expense(current)),
        "most_frequent_category": calculations.most_frequent_category(current),
        "month_over_month_change": calculations.month_over_month_change(current_expenses, previous_expenses),
        "average_daily_spending": calculations.average_daily_spending(current_expenses, days_elapsed),
    }


def _category_stat_out(entry: dict | None) -> dict | None:
    if entry is None:
        return None
    return {"category_id": entry["category_id"], "category": entry["category"], "amount": entry["total"]}


def _largest_expense_out(tx: Transaction | None) -> dict | None:
    if tx is None:
        return None
    return {
        "transaction_id": tx.id, "amount": calculations.quantize(tx.amount),
        "category": tx.category.name, "note": tx.note, "date": tx.date,
    }


# ---------- CSV export ----------

def export_rows(db: Session, filters: TransactionFilters):
    """Transactions matching `filters`, oldest first (a natural reading order
    for a downloaded statement)."""
    stmt = _filtered_query(filters).order_by(Transaction.date, Transaction.id)
    return db.scalars(stmt)
