"""Unit tests for the pure calculation functions (no database needed)."""
from decimal import Decimal
from types import SimpleNamespace as NS

import calculations as calc


def tx(amount, type_, category="Food", category_id=1):
    return NS(amount=Decimal(str(amount)), type=type_, category_id=category_id, category=NS(name=category))


def test_income_and_expenses_are_separated():
    txs = [tx(30000, "income", "Salary", 10), tx(7000, "expense"), tx(5000, "expense", "Rent", 2)]
    assert calc.calculate_income(txs) == Decimal("30000.00")
    assert calc.calculate_expenses(txs) == Decimal("12000.00")


def test_roadmap_example_balance_and_savings():
    income, expenses = Decimal("30000"), Decimal("12000")
    assert calc.calculate_balance(income, expenses) == Decimal("18000.00")
    assert calc.savings_percentage(income, expenses) == Decimal("60.00")


def test_empty_list_gives_zero_not_a_crash():
    assert calc.calculate_income([]) == Decimal("0.00")
    assert calc.calculate_expenses([]) == Decimal("0.00")
    assert calc.calculate_balance(Decimal("0"), Decimal("0")) == Decimal("0.00")
    assert calc.category_breakdown([]) == []


def test_decimal_avoids_float_errors():
    txs = [tx("0.1", "expense"), tx("0.2", "expense")]
    assert calc.calculate_expenses(txs) == Decimal("0.30")  # 0.1 + 0.2 == 0.30000000000000004 with floats


def test_savings_percentage_is_none_when_no_income():
    assert calc.savings_percentage(Decimal("0"), Decimal("500")) is None


def test_savings_percentage_negative_when_overspending():
    assert calc.savings_percentage(Decimal("1000"), Decimal("1500")) == Decimal("-50.00")


def test_savings_percentage_rounds_to_two_places():
    assert calc.savings_percentage(Decimal("3"), Decimal("1")) == Decimal("66.67")


def test_category_breakdown_totals_sorted_and_percentages():
    txs = [
        tx(4000, "expense", "Food", 1),
        tx(1000, "expense", "Food", 1),
        tx(3000, "expense", "Education", 4),
        tx(2000, "expense", "Shopping", 2),
        tx(99999, "income", "Salary", 10),  # income must be ignored
    ]
    result = calc.category_breakdown(txs)
    assert [r["category"] for r in result] == ["Food", "Education", "Shopping"]
    assert [r["total"] for r in result] == [Decimal("5000.00"), Decimal("3000.00"), Decimal("2000.00")]
    assert [r["percentage"] for r in result] == [Decimal("50.00"), Decimal("30.00"), Decimal("20.00")]


def test_category_breakdown_ignores_income_only_data():
    assert calc.category_breakdown([tx(500, "income", "Salary", 10)]) == []
