"""Request and response models (Pydantic). They validate what comes in and
shape what goes out; the database models in models.py are never exposed
directly."""
from datetime import date as date_type
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

TransactionType = Literal["income", "expense"]

# Money is validated and calculated as Decimal, then written to JSON as a plain
# number so the JavaScript frontend and Chart.js can use it directly.
Money = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    type: TransactionType


class TransactionCreate(BaseModel):
    """Body for POST /transactions and PUT /transactions/{id} (full replace)."""

    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2, examples=["500.00"])
    type: TransactionType
    category_id: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=255)
    date: date_type

    @field_validator("note")
    @classmethod
    def blank_note_is_none(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount: Money
    type: TransactionType
    category_id: int
    category: CategoryOut
    note: str | None
    date: date_type
    created_at: datetime


class Summary(BaseModel):
    total_income: Money
    total_expenses: Money
    balance: Money
    # None when income is zero (the percentage is undefined, not 0).
    savings_percentage: Money | None
    transaction_count: int


class CategoryExpense(BaseModel):
    category_id: int
    category: str
    total: Money
    percentage: Money


class MonthlyPoint(BaseModel):
    month: str  # "YYYY-MM"
    income: Money
    expenses: Money
    balance: Money
    savings_percentage: Money | None  # None when the month had no income


class DailyPoint(BaseModel):
    date: date_type
    income: Money
    expenses: Money


# ---------- budgets ----------

class BudgetSet(BaseModel):
    """Body for POST /budgets. Creates the budget if none exists yet for this
    category/month/year, otherwise updates its amount (an upsert)."""

    category_id: int = Field(gt=0)
    month: int = Field(ge=1, le=12)
    year: int = Field(ge=1900, le=2100)
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2, examples=["5000.00"])


BudgetStatus = Literal["ok", "warning", "exceeded", "no_budget"]


class BudgetStatusOut(BaseModel):
    """One row of the budget-vs-actual table: every expense category, whether
    or not it has a budget set for the month."""

    budget_id: int | None
    category_id: int
    category: str
    budget: Money | None
    spent: Money
    remaining: Money | None  # budget - spent; None when there's no budget
    # spent / budget * 100, clamped at 0; None when there's no budget.
    percentage: Money | None
    status: BudgetStatus


# ---------- recurring transactions ----------

class RecurringCreate(BaseModel):
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2, examples=["12000.00"])
    type: TransactionType
    category_id: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=255)
    day_of_month: int = Field(ge=1, le=28, description="Day of the month this repeats on (1-28)")

    @field_validator("note")
    @classmethod
    def blank_note_is_none(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None


class RecurringUpdate(RecurringCreate):
    is_active: bool = True


class RecurringOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    amount: Money
    type: TransactionType
    category_id: int
    category: CategoryOut
    note: str | None
    day_of_month: int
    next_due_date: date_type
    is_active: bool
    is_due: bool  # next_due_date <= today


# ---------- smart category suggestions ----------

class CategorySuggestion(BaseModel):
    category_id: int | None
    category: str | None
    matched_keyword: str | None


# ---------- financial insights ----------

class CategoryStat(BaseModel):
    category_id: int
    category: str
    amount: Money


class LargestExpense(BaseModel):
    transaction_id: int
    amount: Money
    category: str
    note: str | None
    date: date_type


class FrequentCategory(BaseModel):
    category_id: int
    category: str
    count: int


class Insights(BaseModel):
    highest_spending_category: CategoryStat | None
    largest_expense: LargestExpense | None
    most_frequent_category: FrequentCategory | None
    # Percentage change in total expenses vs. the previous period of the same
    # length. None when the previous period had no expenses to compare to.
    month_over_month_change: Money | None
    average_daily_spending: Money | None
