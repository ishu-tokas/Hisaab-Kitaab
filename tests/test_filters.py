"""Filtering, searching, pagination, and summaries over filtered data."""
import pytest


@pytest.fixture
def data(make_tx):
    """A small set of transactions across three months."""
    make_tx(25000, "income", "Salary", "2026-10-01", "October salary")
    make_tx(800, "expense", "Food", "2026-10-10", "Zomato dinner")
    make_tx(30000, "income", "Salary", "2026-11-01", "Monthly Salary")
    make_tx(500, "expense", "Food", "2026-11-02", "Lunch")
    make_tx(1500, "expense", "Transportation", "2026-11-05", "Uber to airport")
    make_tx(12000, "expense", "Rent", "2026-11-05", "Rent 100% paid")
    make_tx(2000, "expense", "Shopping", "2026-12-20", "Amazon order")


def notes(res):
    assert res.status_code == 200, res.text
    return [t["note"] for t in res.json()]


# ---------- list filters ----------

def test_no_filter_returns_everything_newest_first(client, data):
    res = client.get("/transactions")
    dates = [t["date"] for t in res.json()]
    assert len(dates) == 7
    assert dates == sorted(dates, reverse=True)


def test_filter_by_type(client, data):
    expenses = client.get("/transactions", params={"type": "expense"}).json()
    assert len(expenses) == 5 and all(t["type"] == "expense" for t in expenses)
    incomes = client.get("/transactions", params={"type": "income"}).json()
    assert len(incomes) == 2 and all(t["type"] == "income" for t in incomes)


def test_invalid_type_filter_is_422(client, data):
    assert client.get("/transactions", params={"type": "gift"}).status_code == 422


def test_filter_by_category_name_is_case_insensitive(client, data):
    for name in ("food", "FOOD", "Food"):
        assert notes(client.get("/transactions", params={"category": name})) == ["Lunch", "Zomato dinner"]


def test_filter_by_category_id(client, data, cat):
    res = client.get("/transactions", params={"category_id": cat["Rent"]})
    assert notes(res) == ["Rent 100% paid"]


def test_unknown_category_returns_empty_list(client, data):
    assert client.get("/transactions", params={"category": "nonexistent"}).json() == []


def test_filter_by_month_and_year(client, data):
    res = client.get("/transactions", params={"month": 11, "year": 2026})
    assert len(res.json()) == 4
    assert all(t["date"].startswith("2026-11") for t in res.json())


def test_december_month_filter_handles_year_rollover(client, data):
    assert notes(client.get("/transactions", params={"month": 12, "year": 2026})) == ["Amazon order"]


def test_filter_by_year_only(client, data):
    assert len(client.get("/transactions", params={"year": 2026}).json()) == 7
    assert client.get("/transactions", params={"year": 2025}).json() == []


def test_month_without_year_is_422(client, data):
    assert client.get("/transactions", params={"month": 11}).status_code == 422


def test_month_out_of_range_is_422(client, data):
    assert client.get("/transactions", params={"month": 13, "year": 2026}).status_code == 422
    assert client.get("/transactions", params={"month": 0, "year": 2026}).status_code == 422


def test_month_with_no_records_returns_empty_list(client, data):
    res = client.get("/transactions", params={"month": 8, "year": 2026})
    assert res.status_code == 200 and res.json() == []


def test_date_range_is_inclusive(client, data):
    res = client.get("/transactions", params={"date_from": "2026-11-02", "date_to": "2026-11-05"})
    assert len(res.json()) == 3


def test_open_ended_date_ranges(client, data):
    assert len(client.get("/transactions", params={"date_from": "2026-11-05"}).json()) == 3
    assert len(client.get("/transactions", params={"date_to": "2026-10-31"}).json()) == 2


def test_reversed_date_range_is_422(client, data):
    res = client.get("/transactions", params={"date_from": "2026-12-01", "date_to": "2026-01-01"})
    assert res.status_code == 422


def test_invalid_date_filter_is_422(client, data):
    assert client.get("/transactions", params={"date_from": "garbage"}).status_code == 422


def test_search_in_note_is_case_insensitive(client, data):
    assert notes(client.get("/transactions", params={"q": "zomato"})) == ["Zomato dinner"]
    assert notes(client.get("/transactions", params={"q": "UBER"})) == ["Uber to airport"]


def test_search_treats_percent_as_a_literal_character(client, data):
    # Without escaping, "%" would match every row.
    assert notes(client.get("/transactions", params={"q": "%"})) == ["Rent 100% paid"]


def test_search_with_no_match(client, data):
    assert client.get("/transactions", params={"q": "zzz"}).json() == []


def test_filters_combine_with_and(client, data):
    res = client.get("/transactions", params={"type": "expense", "month": 11, "year": 2026, "category": "food"})
    assert notes(res) == ["Lunch"]


def test_pagination(client, data):
    page1 = client.get("/transactions", params={"limit": 3}).json()
    page2 = client.get("/transactions", params={"limit": 3, "skip": 3}).json()
    page3 = client.get("/transactions", params={"limit": 3, "skip": 6}).json()
    assert [len(page1), len(page2), len(page3)] == [3, 3, 1]
    ids = [t["id"] for t in page1 + page2 + page3]
    assert len(set(ids)) == 7


def test_invalid_pagination_is_422(client, data):
    assert client.get("/transactions", params={"limit": 0}).status_code == 422
    assert client.get("/transactions", params={"limit": 501}).status_code == 422
    assert client.get("/transactions", params={"skip": -1}).status_code == 422


# ---------- summary ----------

def test_summary_on_empty_database(client):
    assert client.get("/summary").json() == {
        "total_income": 0, "total_expenses": 0, "balance": 0,
        "savings_percentage": None, "transaction_count": 0,
    }


def test_summary_for_a_month_uses_only_that_month(client, data):
    s = client.get("/summary", params={"month": 11, "year": 2026}).json()
    assert s["total_income"] == 30000
    assert s["total_expenses"] == 14000  # 500 + 1500 + 12000
    assert s["balance"] == 16000
    assert s["savings_percentage"] == 53.33
    assert s["transaction_count"] == 4


def test_summary_over_all_data(client, data):
    s = client.get("/summary").json()
    assert s["total_income"] == 55000
    assert s["total_expenses"] == 16800
    assert s["balance"] == 38200


def test_summary_for_month_with_no_income_has_null_savings(client, data):
    s = client.get("/summary", params={"month": 12, "year": 2026}).json()
    assert s["total_income"] == 0
    assert s["total_expenses"] == 2000
    assert s["balance"] == -2000
    assert s["savings_percentage"] is None


def test_summary_for_month_without_records(client, data):
    s = client.get("/summary", params={"month": 8, "year": 2026}).json()
    assert s["transaction_count"] == 0 and s["balance"] == 0


def test_summary_matches_the_filtered_list(client, data):
    params = {"category": "food"}
    listed = sum(t["amount"] for t in client.get("/transactions", params=params).json())
    assert client.get("/summary", params=params).json()["total_expenses"] == listed == 1300


def test_summary_rejects_bad_filters_too(client, data):
    assert client.get("/summary", params={"month": 11}).status_code == 422


# ---------- category breakdown ----------

def test_category_breakdown_for_november(client, data):
    res = client.get("/summary/categories", params={"month": 11, "year": 2026})
    assert res.status_code == 200
    rows = res.json()
    assert [r["category"] for r in rows] == ["Rent", "Transportation", "Food"]
    assert [r["total"] for r in rows] == [12000, 1500, 500]
    assert [r["percentage"] for r in rows] == [85.71, 10.71, 3.57]


def test_category_breakdown_empty(client):
    assert client.get("/summary/categories").json() == []
