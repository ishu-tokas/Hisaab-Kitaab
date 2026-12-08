"""Chart data: gap-filled monthly and daily series (pure functions + API)."""
from datetime import date
from decimal import Decimal
from types import SimpleNamespace as NS

import pytest

import calculations as calc


def tx(amount, type_, on):
    return NS(amount=Decimal(str(amount)), type=type_, date=on)


# ---------------------------------------------------------------- month_window

def test_month_window_simple():
    assert calc.month_window(2026, 2, 3) == [(2025, 12), (2026, 1), (2026, 2)]


def test_month_window_single_month():
    assert calc.month_window(2026, 11, 1) == [(2026, 11)]


def test_month_window_rolls_over_a_year_boundary_both_ways():
    assert calc.month_window(2026, 12, 2) == [(2026, 11), (2026, 12)]
    assert calc.month_window(2027, 1, 3) == [(2026, 11), (2026, 12), (2027, 1)]


def test_month_window_is_consecutive_over_three_years():
    window = calc.month_window(2026, 11, 36)
    assert len(window) == 36 and window[0] == (2023, 12) and window[-1] == (2026, 11)
    indexes = [y * 12 + m for y, m in window]
    assert indexes == list(range(indexes[0], indexes[0] + 36))


# ---------------------------------------------------------------- monthly_series (pure)

def test_monthly_series_values_gap_filling_and_ignored_outsiders():
    window = calc.month_window(2026, 11, 3)  # Sep, Oct, Nov
    txs = [
        tx(30000, "income", date(2026, 11, 1)),
        tx(12000, "expense", date(2026, 11, 5)),
        tx(500, "expense", date(2026, 10, 9)),
        tx(99999, "income", date(2025, 1, 1)),   # before the window
        tx(99999, "expense", date(2026, 12, 1)),  # after the window
    ]
    sep, octo, nov = calc.monthly_series(txs, window)
    assert sep == {"month": "2026-09", "income": Decimal("0.00"), "expenses": Decimal("0.00"),
                   "balance": Decimal("0.00"), "savings_percentage": None}
    assert octo["expenses"] == Decimal("500.00") and octo["balance"] == Decimal("-500.00")
    assert octo["savings_percentage"] is None  # no income -> undefined, not 0
    assert nov["income"] == Decimal("30000.00") and nov["expenses"] == Decimal("12000.00")
    assert nov["balance"] == Decimal("18000.00") and nov["savings_percentage"] == Decimal("60.00")


def test_monthly_series_uses_decimal_not_float():
    window = [(2026, 11)]
    txs = [tx("0.1", "expense", date(2026, 11, 1)), tx("0.2", "expense", date(2026, 11, 2))]
    assert calc.monthly_series(txs, window)[0]["expenses"] == Decimal("0.30")


def test_monthly_series_empty_input():
    assert all(m["income"] == 0 and m["expenses"] == 0 for m in calc.monthly_series([], calc.month_window(2026, 11, 6)))


# ---------------------------------------------------------------- daily_series (pure)

@pytest.mark.parametrize("year, month, days", [(2026, 11, 30), (2026, 12, 31), (2026, 2, 28), (2028, 2, 29)])
def test_daily_series_has_one_entry_per_day(year, month, days):
    series = calc.daily_series([], year, month)
    assert len(series) == days
    assert series[0]["date"] == date(year, month, 1) and series[-1]["date"] == date(year, month, days)


def test_daily_series_sums_per_day_and_ignores_other_months():
    txs = [
        tx(100, "expense", date(2026, 11, 5)),
        tx(250.50, "expense", date(2026, 11, 5)),
        tx(30000, "income", date(2026, 11, 1)),
        tx(777, "expense", date(2026, 10, 5)),   # other month
        tx(777, "expense", date(2025, 11, 5)),   # same month, other year
    ]
    series = {d["date"].day: d for d in calc.daily_series(txs, 2026, 11)}
    assert series[5]["expenses"] == Decimal("350.50")
    assert series[1]["income"] == Decimal("30000.00")
    assert sum(d["expenses"] for d in series.values()) == Decimal("350.50")


# ---------------------------------------------------------------- API

@pytest.fixture
def data(make_tx):
    make_tx(25000, "income", "Salary", "2026-09-01", "September salary")
    make_tx(800, "expense", "Food", "2026-09-10", "Dinner")
    make_tx(5000, "income", "Freelancing", "2026-10-20", "Logo job")
    make_tx(30000, "income", "Salary", "2026-11-01", "November salary")
    make_tx(499.50, "expense", "Food", "2026-11-16", "Zomato")
    make_tx(12000, "expense", "Rent", "2026-11-05", "Rent")
    make_tx(1500, "expense", "Transportation", "2026-11-05", "Uber")
    make_tx(2000, "expense", "Shopping", "2026-12-20", "Amazon")


def by_month(rows):
    return {r["month"]: r for r in rows}


def test_monthly_returns_a_gap_filled_window_oldest_first(client, data):
    res = client.get("/analytics/monthly", params={"months": 4, "end": "2026-11"})
    assert res.status_code == 200
    rows = res.json()
    assert [r["month"] for r in rows] == ["2026-08", "2026-09", "2026-10", "2026-11"]
    aug = rows[0]
    assert aug["income"] == 0 and aug["expenses"] == 0 and aug["savings_percentage"] is None
    # 499.50 + 12,000 + 1,500 = 13,999.50 spent; 16,000.50 / 30,000 = 53.335% -> 53.34 (half rounds up)
    assert by_month(rows)["2026-11"] == {
        "month": "2026-11", "income": 30000, "expenses": 13999.5, "balance": 16000.5, "savings_percentage": 53.34,
    }


def test_monthly_values_per_month(client, data):
    rows = by_month(client.get("/analytics/monthly", params={"months": 3, "end": "2026-11"}).json())
    assert rows["2026-09"]["income"] == 25000 and rows["2026-09"]["expenses"] == 800
    assert rows["2026-09"]["savings_percentage"] == 96.8
    assert rows["2026-10"]["income"] == 5000 and rows["2026-10"]["expenses"] == 0
    assert rows["2026-10"]["savings_percentage"] == 100
    assert rows["2026-11"]["expenses"] == 13999.5 and rows["2026-11"]["balance"] == 16000.5


def test_monthly_excludes_months_outside_the_window(client, data):
    rows = client.get("/analytics/monthly", params={"months": 2, "end": "2026-11"}).json()
    assert [r["month"] for r in rows] == ["2026-10", "2026-11"]
    assert sum(r["expenses"] for r in rows) == 13999.5  # September's 800 and December's 2000 are not included


def test_monthly_window_can_cross_a_year(client, data):
    rows = client.get("/analytics/monthly", params={"months": 3, "end": "2027-01"}).json()
    assert [r["month"] for r in rows] == ["2026-11", "2026-12", "2027-01"]
    assert by_month(rows)["2026-12"]["expenses"] == 2000


def test_monthly_defaults_to_six_months_ending_now(client):
    rows = client.get("/analytics/monthly").json()
    assert len(rows) == 6
    assert rows[-1]["month"] == date.today().strftime("%Y-%m")


def test_monthly_on_empty_database_is_all_zeros(client):
    rows = client.get("/analytics/monthly", params={"months": 3, "end": "2026-11"}).json()
    assert len(rows) == 3
    assert all(r["income"] == 0 and r["expenses"] == 0 and r["balance"] == 0 and r["savings_percentage"] is None for r in rows)


def test_monthly_keeps_paise(client, make_tx):
    make_tx(19.99, "expense", "Food", "2026-11-03")
    make_tx(0.01, "expense", "Food", "2026-11-04")
    assert client.get("/analytics/monthly", params={"months": 1, "end": "2026-11"}).json()[0]["expenses"] == 20.0


@pytest.mark.parametrize("params", [
    {"months": 0}, {"months": 37}, {"months": "abc"},
    {"end": "2026-13"}, {"end": "2026-00"}, {"end": "26-11"}, {"end": "abc"}, {"end": "1800-01"}, {"end": "2101-01"},
])
def test_monthly_rejects_bad_parameters(client, params):
    assert client.get("/analytics/monthly", params=params).status_code == 422


def test_monthly_agrees_with_summary(client, data):
    """The chart's numbers must match the dashboard's numbers for the same month."""
    for month in (9, 10, 11, 12):
        summary = client.get("/summary", params={"month": month, "year": 2026}).json()
        row = by_month(client.get("/analytics/monthly", params={"months": 4, "end": "2026-12"}).json())[f"2026-{month:02d}"]
        assert row["income"] == summary["total_income"]
        assert row["expenses"] == summary["total_expenses"]
        assert row["balance"] == summary["balance"]
        assert row["savings_percentage"] == summary["savings_percentage"]


def test_daily_covers_every_day_of_the_month(client, data):
    rows = client.get("/analytics/daily", params={"year": 2026, "month": 11}).json()
    assert len(rows) == 30
    assert rows[0]["date"] == "2026-11-01" and rows[-1]["date"] == "2026-11-30"
    day = {r["date"]: r for r in rows}
    assert day["2026-11-05"]["expenses"] == 13500            # rent + uber on the same day
    assert day["2026-11-16"]["expenses"] == 499.5
    assert day["2026-11-01"]["income"] == 30000
    assert day["2026-11-02"] == {"date": "2026-11-02", "income": 0, "expenses": 0}


def test_daily_handles_leap_february(client):
    assert len(client.get("/analytics/daily", params={"year": 2028, "month": 2}).json()) == 29
    assert len(client.get("/analytics/daily", params={"year": 2027, "month": 2}).json()) == 28


def test_daily_agrees_with_summary(client, data):
    rows = client.get("/analytics/daily", params={"year": 2026, "month": 11}).json()
    summary = client.get("/summary", params={"month": 11, "year": 2026}).json()
    assert round(sum(r["expenses"] for r in rows), 2) == summary["total_expenses"]
    assert round(sum(r["income"] for r in rows), 2) == summary["total_income"]


def test_daily_on_empty_month(client):
    rows = client.get("/analytics/daily", params={"year": 2026, "month": 8}).json()
    assert len(rows) == 31 and all(r["income"] == 0 and r["expenses"] == 0 for r in rows)


@pytest.mark.parametrize("params", [
    {}, {"year": 2026}, {"month": 11}, {"year": 2026, "month": 0}, {"year": 2026, "month": 13},
    {"year": 1800, "month": 1}, {"year": "x", "month": 1},
])
def test_daily_rejects_missing_or_bad_parameters(client, params):
    assert client.get("/analytics/daily", params=params).status_code == 422
