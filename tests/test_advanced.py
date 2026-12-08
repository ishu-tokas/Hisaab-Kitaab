"""Stage 7 advanced features: budgets, recurring transactions, smart category
suggestions, financial insights, and CSV export."""
from datetime import date

import pytest

import calculations


# ---------- budgets ----------

def test_set_budget_creates_and_status_reflects_it(client, cat, make_tx):
    res = client.post("/budgets", json={"category_id": cat["Food"], "month": 12, "year": 2026, "amount": "5000"})
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["category"] == "Food"
    assert body["budget"] == 5000.0
    assert body["spent"] == 0.0
    assert body["remaining"] == 5000.0
    assert body["percentage"] == 0.0
    assert body["status"] == "ok"


def test_set_budget_is_an_upsert(client, cat):
    client.post("/budgets", json={"category_id": cat["Food"], "month": 12, "year": 2026, "amount": "5000"})
    res = client.post("/budgets", json={"category_id": cat["Food"], "month": 12, "year": 2026, "amount": "8000"})
    assert res.status_code == 201
    assert res.json()["budget"] == 8000.0
    rows = client.get("/budgets/status?month=12&year=2026").json()
    food_rows = [r for r in rows if r["category"] == "Food"]
    assert len(food_rows) == 1
    assert food_rows[0]["budget"] == 8000.0


def test_budget_rejects_income_category(client, cat):
    res = client.post("/budgets", json={"category_id": cat["Salary"], "month": 12, "year": 2026, "amount": "100"})
    assert res.status_code == 422


def test_budget_rejects_unknown_category(client):
    res = client.post("/budgets", json={"category_id": 9999, "month": 12, "year": 2026, "amount": "100"})
    assert res.status_code == 422


@pytest.mark.parametrize(
    "spent, budget, expected_status",
    [
        ("3900", "5000", "ok"),        # 78%
        ("4000", "5000", "warning"),   # exactly 80%
        ("4999", "5000", "warning"),
        ("5000", "5000", "warning"),   # at budget but not over: not "exceeded"
        ("5001", "5000", "exceeded"),
    ],
)
def test_budget_status_thresholds(client, cat, make_tx, spent, budget, expected_status):
    make_tx(spent, "expense", "Food", "2026-12-05")
    client.post("/budgets", json={"category_id": cat["Food"], "month": 12, "year": 2026, "amount": budget})
    rows = client.get("/budgets/status?month=12&year=2026").json()
    food = next(r for r in rows if r["category"] == "Food")
    assert food["status"] == expected_status, food


def test_budget_status_includes_categories_with_no_budget(client, make_tx):
    rows = client.get("/budgets/status?month=12&year=2026").json()
    statuses = {r["status"] for r in rows}
    assert "no_budget" in statuses
    no_budget_rows = [r for r in rows if r["status"] == "no_budget"]
    assert all(r["budget"] is None and r["remaining"] is None and r["percentage"] is None for r in no_budget_rows)


def test_budget_status_only_counts_the_given_month(client, cat, make_tx):
    make_tx("4000", "expense", "Food", "2026-11-20")  # a different month
    client.post("/budgets", json={"category_id": cat["Food"], "month": 12, "year": 2026, "amount": "5000"})
    rows = client.get("/budgets/status?month=12&year=2026").json()
    food = next(r for r in rows if r["category"] == "Food")
    assert food["spent"] == 0.0


def test_delete_budget(client, cat):
    created = client.post(
        "/budgets", json={"category_id": cat["Food"], "month": 12, "year": 2026, "amount": "5000"}
    ).json()
    res = client.delete(f"/budgets/{created['budget_id']}")
    assert res.status_code == 204
    rows = client.get("/budgets/status?month=12&year=2026").json()
    food = next(r for r in rows if r["category"] == "Food")
    assert food["status"] == "no_budget"


def test_delete_budget_404(client):
    assert client.delete("/budgets/9999").status_code == 404


def test_budget_requires_month_and_year(client):
    assert client.get("/budgets/status?month=12").status_code == 422
    assert client.get("/budgets/status?year=2026").status_code == 422


# ---------- recurring transactions ----------

def test_create_recurring_future_day_lands_this_month(client, cat):
    """If today's day-of-month is before the recurring day, the first
    occurrence is this month."""
    res = client.post(
        "/recurring", json={"amount": "12000", "type": "expense", "category_id": cat["Rent"], "day_of_month": 28}
    )
    assert res.status_code == 201, res.text
    body = res.json()
    today = date.today()
    expected_month = today.month if today.day <= 28 else (today.month % 12 + 1)
    assert date.fromisoformat(body["next_due_date"]).day == 28
    assert date.fromisoformat(body["next_due_date"]).month == expected_month


def test_create_recurring_rejects_type_category_mismatch(client, cat):
    res = client.post(
        "/recurring", json={"amount": "100", "type": "income", "category_id": cat["Rent"], "day_of_month": 5}
    )
    assert res.status_code == 422


def test_create_recurring_rejects_unknown_category(client):
    res = client.post("/recurring", json={"amount": "100", "type": "expense", "category_id": 9999, "day_of_month": 5})
    assert res.status_code == 422


def test_log_recurring_creates_transaction_and_advances(client, cat):
    created = client.post(
        "/recurring", json={"amount": "12000", "type": "expense", "category_id": cat["Rent"], "day_of_month": 5}
    ).json()
    first_due = created["next_due_date"]

    log_res = client.post(f"/recurring/{created['id']}/log")
    assert log_res.status_code == 201, log_res.text
    tx = log_res.json()
    assert tx["amount"] == 12000.0
    assert tx["category_id"] == cat["Rent"]
    assert tx["date"] == first_due

    updated = client.get("/recurring").json()[0]
    assert updated["next_due_date"] != first_due
    # exactly one month later
    y1, m1, d1 = (int(p) for p in first_due.split("-"))
    y2, m2, d2 = (int(p) for p in updated["next_due_date"].split("-"))
    assert d1 == d2
    assert (y2 * 12 + m2) - (y1 * 12 + m1) == 1


def test_log_recurring_appears_in_transactions_and_summary(client, cat):
    created = client.post(
        "/recurring", json={"amount": "12000", "type": "expense", "category_id": cat["Rent"], "day_of_month": 5}
    ).json()
    client.post(f"/recurring/{created['id']}/log")
    txs = client.get("/transactions").json()
    assert any(t["note"] is None and t["category_id"] == cat["Rent"] and t["amount"] == 12000.0 for t in txs)


def test_log_recurring_404(client):
    assert client.post("/recurring/9999/log").status_code == 404


def test_log_recurring_inactive_rejected(client, cat):
    created = client.post(
        "/recurring", json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5}
    ).json()
    client.put(
        f"/recurring/{created['id']}",
        json={
            "amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5,
            "is_active": False,
        },
    )
    res = client.post(f"/recurring/{created['id']}/log")
    assert res.status_code == 422


def test_update_recurring_changes_day_recomputes_due_date(client, cat):
    created = client.post(
        "/recurring", json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5}
    ).json()
    res = client.put(
        f"/recurring/{created['id']}",
        json={"amount": "150", "type": "expense", "category_id": cat["Food"], "day_of_month": 10, "is_active": True},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["amount"] == 150.0
    assert date.fromisoformat(body["next_due_date"]).day == 10


def test_update_recurring_404(client, cat):
    res = client.put(
        "/recurring/9999",
        json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5, "is_active": True},
    )
    assert res.status_code == 404


def test_delete_recurring(client, cat):
    created = client.post(
        "/recurring", json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5}
    ).json()
    assert client.delete(f"/recurring/{created['id']}").status_code == 204
    assert client.get("/recurring").json() == []


def test_delete_recurring_404(client):
    assert client.delete("/recurring/9999").status_code == 404


def test_list_recurring_active_only(client, cat):
    a = client.post(
        "/recurring", json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5}
    ).json()
    client.put(
        f"/recurring/{a['id']}",
        json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5, "is_active": False},
    )
    client.post(
        "/recurring", json={"amount": "200", "type": "expense", "category_id": cat["Food"], "day_of_month": 5}
    )
    all_rows = client.get("/recurring").json()
    active_rows = client.get("/recurring?active_only=true").json()
    assert len(all_rows) == 2
    assert len(active_rows) == 1
    assert active_rows[0]["is_active"] is True


def test_day_of_month_29_30_31_rejected(client, cat):
    for day in (29, 30, 31):
        res = client.post(
            "/recurring", json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": day}
        )
        assert res.status_code == 422, day


# ---------- smart category suggestions ----------

@pytest.mark.parametrize(
    "note, expected_category",
    [
        ("Zomato order", "Food"),
        ("Uber to airport", "Transportation"),
        ("Amazon purchase", "Shopping"),
        ("Netflix subscription", "Entertainment"),
        ("Electricity bill payment", "Bills & Utilities"),
        ("Pharmacy run", "Health"),
        ("Udemy course fee", "Education"),
        ("November rent", "Rent"),
    ],
)
def test_suggest_category_matches_keywords(client, note, expected_category):
    res = client.get("/categories/suggest", params={"note": note, "type": "expense"})
    assert res.status_code == 200
    body = res.json()
    assert body["category"] == expected_category
    assert body["matched_keyword"] is not None


def test_suggest_category_no_match(client):
    res = client.get("/categories/suggest", params={"note": "xyzzy plugh", "type": "expense"})
    assert res.status_code == 200
    body = res.json()
    assert body == {"category_id": None, "category": None, "matched_keyword": None}


def test_suggest_category_income_keyword(client):
    res = client.get("/categories/suggest", params={"note": "Monthly salary", "type": "income"})
    assert res.json()["category"] == "Salary"


def test_suggest_category_is_case_insensitive(client):
    res = client.get("/categories/suggest", params={"note": "ZOMATO DINNER", "type": "expense"})
    assert res.json()["category"] == "Food"


def test_suggest_category_name_pure_function():
    assert calculations.suggest_category_name("Uber ride") == ("Transportation", "uber")
    assert calculations.suggest_category_name("") is None
    assert calculations.suggest_category_name("qwerty") is None


# ---------- financial insights ----------

def test_insights_basic_figures(client, cat, make_tx):
    make_tx("30000", "income", "Salary", "2026-12-01")
    make_tx("4500", "expense", "Food", "2026-12-03", "Zomato dinner")
    make_tx("1200", "expense", "Food", "2026-12-05", "Groceries")
    make_tx("1500", "expense", "Transportation", "2026-12-10")

    res = client.get("/insights?month=12&year=2026")
    assert res.status_code == 200
    body = res.json()
    assert body["highest_spending_category"]["category"] == "Food"
    assert body["highest_spending_category"]["amount"] == 5700.0
    assert body["largest_expense"]["amount"] == 4500.0
    assert body["largest_expense"]["note"] == "Zomato dinner"
    assert body["most_frequent_category"]["category"] == "Food"
    assert body["most_frequent_category"]["count"] == 2


def test_insights_month_over_month_change(client, make_tx):
    make_tx("1000", "expense", "Food", "2026-11-05")
    make_tx("1500", "expense", "Food", "2026-12-05")
    body = client.get("/insights?month=12&year=2026").json()
    assert body["month_over_month_change"] == 50.0  # (1500-1000)/1000*100


def test_insights_month_over_month_none_when_no_previous_data(client, make_tx):
    make_tx("1500", "expense", "Food", "2026-12-05")
    body = client.get("/insights?month=12&year=2026").json()
    assert body["month_over_month_change"] is None


def test_insights_december_to_january_rollover(client, make_tx):
    make_tx("1000", "expense", "Food", "2025-12-05")
    make_tx("2000", "expense", "Food", "2026-01-05")
    body = client.get("/insights?month=1&year=2026").json()
    assert body["month_over_month_change"] == 100.0


def test_insights_empty_month_returns_nones(client):
    body = client.get("/insights?month=12&year=2026").json()
    assert body["highest_spending_category"] is None
    assert body["largest_expense"] is None
    assert body["most_frequent_category"] is None
    assert body["month_over_month_change"] is None


def test_insights_requires_month_and_year_together(client):
    assert client.get("/insights?month=12").status_code == 422
    assert client.get("/insights?year=2026").status_code == 422


def test_insights_no_params_defaults_to_current_month(client):
    res = client.get("/insights")
    assert res.status_code == 200


# ---------- CSV export ----------

def test_csv_export_header_and_rows(client, make_tx):
    make_tx("30000", "income", "Salary", "2026-12-01", "Monthly pay")
    make_tx("500", "expense", "Food", "2026-12-02", "Lunch")
    res = client.get("/transactions/export/csv")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/csv")
    assert "attachment" in res.headers["content-disposition"]
    lines = res.text.strip().splitlines()
    assert lines[0] == "Date,Category,Type,Amount,Note"
    assert lines[1] == "2026-12-01,Salary,Income,30000.00,Monthly pay"
    assert lines[2] == "2026-12-02,Food,Expense,500.00,Lunch"


def test_csv_export_empty_note_is_blank(client, make_tx):
    make_tx("500", "expense", "Food", "2026-12-02")
    res = client.get("/transactions/export/csv")
    assert res.text.strip().splitlines()[1] == "2026-12-02,Food,Expense,500.00,"


def test_csv_export_respects_filters(client, make_tx):
    make_tx("500", "expense", "Food", "2026-11-02")
    make_tx("600", "expense", "Food", "2026-12-02")
    res = client.get("/transactions/export/csv?month=12&year=2026")
    rows = res.text.strip().splitlines()
    assert len(rows) == 2  # header + one row
    assert "600.00" in rows[1]


def test_csv_export_empty_db_still_has_header(client):
    res = client.get("/transactions/export/csv")
    assert res.text.strip() == "Date,Category,Type,Amount,Note"


def test_csv_export_escapes_commas_in_note(client, make_tx):
    make_tx("500", "expense", "Food", "2026-12-02", "Lunch, with a friend")
    res = client.get("/transactions/export/csv")
    lines = res.text.strip().splitlines()
    assert '"Lunch, with a friend"' in lines[1]


# ---------- Stage 8 edge cases (gaps found via coverage) ----------

def test_update_recurring_rejects_unknown_category(client, cat):
    created = client.post(
        "/recurring", json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5}
    ).json()
    res = client.put(
        f"/recurring/{created['id']}",
        json={"amount": "100", "type": "expense", "category_id": 9999, "day_of_month": 5, "is_active": True},
    )
    assert res.status_code == 422


def test_update_recurring_rejects_type_category_mismatch(client, cat):
    created = client.post(
        "/recurring", json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5}
    ).json()
    res = client.put(
        f"/recurring/{created['id']}",
        json={"amount": "100", "type": "income", "category_id": cat["Food"], "day_of_month": 5, "is_active": True},
    )
    assert res.status_code == 422


def test_recurring_blank_note_becomes_none(client, cat):
    created = client.post(
        "/recurring",
        json={"amount": "100", "type": "expense", "category_id": cat["Food"], "day_of_month": 5, "note": "   "},
    ).json()
    assert created["note"] is None


def test_suggest_category_keyword_matches_but_no_category_of_that_type(client):
    # "Salary" is a keyword that maps to the income category "Salary"; asking
    # for an *expense* suggestion must not return an income category.
    res = client.get("/categories/suggest", params={"note": "Salary advance", "type": "expense"})
    assert res.json() == {"category_id": None, "category": None, "matched_keyword": None}


def test_insights_future_month_has_no_average_daily_spending(client):
    body = client.get("/insights?month=12&year=2099").json()
    assert body["average_daily_spending"] is None


def test_average_daily_spending_pure_function():
    from decimal import Decimal
    assert calculations.average_daily_spending(Decimal("300.00"), 0) is None
    assert calculations.average_daily_spending(Decimal("300.00"), -1) is None
    assert calculations.average_daily_spending(Decimal("300.00"), 3) == Decimal("100.00")
