"""Hisaab Kitaab: FastAPI application entry point.

Run with:  uvicorn main:app --reload
API docs:  http://127.0.0.1:8000/docs
"""
import csv
import io
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session

import crud
import models  # noqa: F401  (registers the tables on Base before create_all)
import pages
import schemas
from database import Base, SessionLocal, engine, get_db
from seed import seed_categories

BASE_DIR = Path(__file__).resolve().parent


@asynccontextmanager
async def lifespan(app: FastAPI):
    """On startup: create any missing tables and seed default categories."""
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_categories(db)
    yield


app = FastAPI(
    title="Hisaab Kitaab",
    description="Personal expense manager: track income and expenses, see where the money goes.",
    version="0.1.0",
    lifespan=lifespan,
)


def get_filters(
    type_: schemas.TransactionType | None = Query(None, alias="type", description="income or expense"),
    category: str | None = Query(None, description="Category name, case-insensitive (e.g. food)"),
    category_id: int | None = Query(None, gt=0),
    month: int | None = Query(None, ge=1, le=12, description="1-12; requires year"),
    year: int | None = Query(None, ge=1900, le=2100),
    date_from: date | None = Query(None, description="Inclusive, YYYY-MM-DD"),
    date_to: date | None = Query(None, description="Inclusive, YYYY-MM-DD"),
    q: str | None = Query(None, max_length=100, description="Search in the note"),
) -> crud.TransactionFilters:
    """Shared by /transactions and /summary so a filtered list and its totals always agree."""
    if month is not None and year is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'month' requires 'year'.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'date_from' must not be after 'date_to'.")
    return crud.TransactionFilters(
        type=type_, category=category, category_id=category_id, month=month,
        year=year, date_from=date_from, date_to=date_to, q=q,
    )


# Frontend: CSS, JavaScript, fonts and images, plus the HTML page routes.
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
app.include_router(pages.router)


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}


# ---------- categories ----------

@app.get("/categories", response_model=list[schemas.CategoryOut], tags=["categories"])
def read_categories(
    type_: schemas.TransactionType | None = Query(None, alias="type"),
    db: Session = Depends(get_db),
):
    return crud.list_categories(db, type_)


# ---------- transactions ----------

@app.post("/transactions", response_model=schemas.TransactionOut,
          status_code=status.HTTP_201_CREATED, tags=["transactions"])
def add_transaction(data: schemas.TransactionCreate, db: Session = Depends(get_db)):
    try:
        return crud.create_transaction(db, data)
    except (crud.CategoryNotFoundError, crud.CategoryTypeMismatchError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))


@app.get("/transactions", response_model=list[schemas.TransactionOut], tags=["transactions"])
def read_transactions(
    filters: crud.TransactionFilters = Depends(get_filters),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    return crud.list_transactions(db, filters, skip, limit)


@app.get("/transactions/{transaction_id}", response_model=schemas.TransactionOut, tags=["transactions"])
def read_transaction(transaction_id: int, db: Session = Depends(get_db)):
    tx = crud.get_transaction(db, transaction_id)
    if tx is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transaction not found.")
    return tx


@app.put("/transactions/{transaction_id}", response_model=schemas.TransactionOut, tags=["transactions"])
def edit_transaction(transaction_id: int, data: schemas.TransactionCreate, db: Session = Depends(get_db)):
    try:
        tx = crud.update_transaction(db, transaction_id, data)
    except (crud.CategoryNotFoundError, crud.CategoryTypeMismatchError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
    if tx is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transaction not found.")
    return tx


@app.delete("/transactions/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["transactions"])
def remove_transaction(transaction_id: int, db: Session = Depends(get_db)):
    if not crud.delete_transaction(db, transaction_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Transaction not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- summaries ----------

@app.get("/summary", response_model=schemas.Summary, tags=["analytics"])
def read_summary(filters: crud.TransactionFilters = Depends(get_filters), db: Session = Depends(get_db)):
    """Income, expenses, balance and savings % for the filtered transactions
    (all transactions if no filter is given)."""
    return crud.get_summary(db, filters)


@app.get("/summary/categories", response_model=list[schemas.CategoryExpense], tags=["analytics"])
def read_category_breakdown(filters: crud.TransactionFilters = Depends(get_filters), db: Session = Depends(get_db)):
    """Expense totals per category with each category's share of spending."""
    return crud.get_category_breakdown(db, filters)


@app.get("/analytics/monthly", response_model=list[schemas.MonthlyPoint], tags=["analytics"])
def read_monthly_series(
    months: int = Query(6, ge=1, le=36, description="How many months to return"),
    end: str | None = Query(
        None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
        description="Last month of the window as YYYY-MM. Defaults to the current month.",
    ),
    db: Session = Depends(get_db),
):
    """Income, expenses, balance and savings % for each of the last N months, oldest first.
    Months with no transactions are included as zeros."""
    if end is None:
        today = date.today()
        end_year, end_month = today.year, today.month
    else:
        end_year, end_month = int(end[:4]), int(end[5:7])
        if not 1900 <= end_year <= 2100:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'end' must be between 1900-01 and 2100-12.")
    return crud.get_monthly_series(db, end_year, end_month, months)


@app.get("/analytics/daily", response_model=list[schemas.DailyPoint], tags=["analytics"])
def read_daily_series(
    year: int = Query(..., ge=1900, le=2100),
    month: int = Query(..., ge=1, le=12),
    db: Session = Depends(get_db),
):
    """Income and expenses for every day of one month. Days with no transactions are included as zeros."""
    return crud.get_daily_series(db, year, month)


# ---------- budgets ----------

@app.post("/budgets", response_model=schemas.BudgetStatusOut, status_code=status.HTTP_201_CREATED, tags=["budgets"])
def set_budget(data: schemas.BudgetSet, db: Session = Depends(get_db)):
    """Set (or update) the monthly budget for one expense category. A second
    call for the same category/month/year replaces the amount."""
    try:
        budget = crud.set_budget(db, data)
    except crud.CategoryNotFoundError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
    except crud.CategoryTypeMismatchError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
    rows = crud.get_budget_status(db, budget.month, budget.year)
    return next(r for r in rows if r["category_id"] == budget.category_id)


@app.get("/budgets/status", response_model=list[schemas.BudgetStatusOut], tags=["budgets"])
def read_budget_status(
    month: int = Query(..., ge=1, le=12),
    year: int = Query(..., ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    """Every expense category for the month: its budget (if set), what was
    actually spent, what's left, and a status (ok / warning / exceeded /
    no_budget). Warning starts at 80% of the budget."""
    return crud.get_budget_status(db, month, year)


@app.delete("/budgets/{budget_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["budgets"])
def remove_budget(budget_id: int, db: Session = Depends(get_db)):
    if not crud.delete_budget(db, budget_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Budget not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- recurring transactions ----------

@app.post("/recurring", response_model=schemas.RecurringOut, status_code=status.HTTP_201_CREATED, tags=["recurring"])
def add_recurring(data: schemas.RecurringCreate, db: Session = Depends(get_db)):
    """Create a recurring transaction template (e.g. monthly rent or salary).
    This only schedules it -- it never charges or adds a transaction on its
    own. Use POST /recurring/{id}/log to record an occurrence."""
    try:
        recurring = crud.create_recurring(db, data)
    except (crud.CategoryNotFoundError, crud.CategoryTypeMismatchError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
    return _recurring_out(recurring)


@app.get("/recurring", response_model=list[schemas.RecurringOut], tags=["recurring"])
def read_recurring(active_only: bool = Query(False), db: Session = Depends(get_db)):
    return [_recurring_out(r) for r in crud.list_recurring(db, active_only)]


@app.put("/recurring/{recurring_id}", response_model=schemas.RecurringOut, tags=["recurring"])
def edit_recurring(recurring_id: int, data: schemas.RecurringUpdate, db: Session = Depends(get_db)):
    try:
        recurring = crud.update_recurring(db, recurring_id, data)
    except (crud.CategoryNotFoundError, crud.CategoryTypeMismatchError) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))
    if recurring is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recurring transaction not found.")
    return _recurring_out(recurring)


@app.delete("/recurring/{recurring_id}", status_code=status.HTTP_204_NO_CONTENT, tags=["recurring"])
def remove_recurring(recurring_id: int, db: Session = Depends(get_db)):
    if not crud.delete_recurring(db, recurring_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Recurring transaction not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.post("/recurring/{recurring_id}/log", response_model=schemas.TransactionOut,
          status_code=status.HTTP_201_CREATED, tags=["recurring"])
def log_recurring(recurring_id: int, db: Session = Depends(get_db)):
    """Record this recurring template's due occurrence as a real transaction,
    and advance it to next month. A manual action -- nothing runs on a timer."""
    try:
        return crud.log_recurring_occurrence(db, recurring_id)
    except crud.RecurringNotFoundError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e))
    except crud.RecurringInactiveError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e))


def _recurring_out(recurring) -> schemas.RecurringOut:
    return schemas.RecurringOut(
        id=recurring.id, amount=recurring.amount, type=recurring.type, category_id=recurring.category_id,
        category=recurring.category, note=recurring.note, day_of_month=recurring.day_of_month,
        next_due_date=recurring.next_due_date, is_active=recurring.is_active,
        is_due=recurring.next_due_date <= date.today(),
    )


# ---------- smart category suggestions ----------

@app.get("/categories/suggest", response_model=schemas.CategorySuggestion, tags=["categories"])
def suggest_category(
    note: str = Query(..., max_length=255),
    type_: schemas.TransactionType = Query("expense", alias="type"),
    db: Session = Depends(get_db),
):
    """Suggest a category for a transaction based on keywords in its note
    (e.g. "Zomato" -> Food, "Uber" -> Transportation)."""
    category, keyword = crud.suggest_category(db, note, type_)
    if category is None:
        return schemas.CategorySuggestion(category_id=None, category=None, matched_keyword=None)
    return schemas.CategorySuggestion(category_id=category.id, category=category.name, matched_keyword=keyword)


# ---------- financial insights ----------

@app.get("/insights", response_model=schemas.Insights, tags=["analytics"])
def read_insights(
    month: int | None = Query(None, ge=1, le=12),
    year: int | None = Query(None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    """Highest spending category, largest single expense, most frequent
    expense category, month-over-month change, and average daily spending
    for one month (defaults to the current month)."""
    if (month is None) != (year is None):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "'month' and 'year' must be given together.")
    if month is None:
        today = date.today()
        month, year = today.month, today.year
    return crud.get_insights(db, year, month)


# ---------- CSV export ----------

@app.get("/transactions/export/csv", tags=["transactions"])
def export_transactions_csv(filters: crud.TransactionFilters = Depends(get_filters), db: Session = Depends(get_db)):
    """Download the filtered transactions as a CSV file (oldest first)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Date", "Category", "Type", "Amount", "Note"])
    for tx in crud.export_rows(db, filters):
        writer.writerow([tx.date.isoformat(), tx.category.name, tx.type.capitalize(), tx.amount, tx.note or ""])
    buffer.seek(0)
    filename = f"hisaab-kitaab-transactions-{date.today().isoformat()}.csv"
    return StreamingResponse(
        iter([buffer.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
