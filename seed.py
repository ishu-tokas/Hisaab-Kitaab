"""Seed the default categories the first time the app starts."""
from sqlalchemy.orm import Session

from models import EXPENSE, INCOME, Category

DEFAULT_CATEGORIES = [
    ("Food", EXPENSE),
    ("Shopping", EXPENSE),
    ("Transportation", EXPENSE),
    ("Education", EXPENSE),
    ("Entertainment", EXPENSE),
    ("Rent", EXPENSE),
    ("Bills & Utilities", EXPENSE),
    ("Health", EXPENSE),
    ("Other", EXPENSE),
    ("Salary", INCOME),
    ("Freelancing", INCOME),
    ("Other Income", INCOME),
]


def seed_categories(db: Session) -> None:
    """Insert default categories only if the table is empty (idempotent)."""
    if db.query(Category).count() > 0:
        return
    db.add_all(Category(name=name, type=type_) for name, type_ in DEFAULT_CATEGORIES)
    db.commit()
