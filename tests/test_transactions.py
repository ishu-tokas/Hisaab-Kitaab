"""CRUD behaviour and input validation for /transactions."""


def payload(cat, **overrides):
    body = {"amount": 500, "type": "expense", "category_id": cat["Food"], "note": "Lunch", "date": "2026-11-16"}
    body.update(overrides)
    return body


# ---------- create ----------

def test_add_expense(client, cat):
    res = client.post("/transactions", json=payload(cat))
    assert res.status_code == 201
    data = res.json()
    assert data["id"] >= 1
    assert data["amount"] == 500
    assert data["type"] == "expense"
    assert data["category"]["name"] == "Food"
    assert data["note"] == "Lunch"
    assert data["date"] == "2026-11-16"
    assert "created_at" in data


def test_add_income(client, cat):
    res = client.post("/transactions", json=payload(cat, type="income", category_id=cat["Salary"], amount=25000))
    assert res.status_code == 201
    assert res.json()["type"] == "income"


def test_amount_keeps_paise_exactly(client, cat):
    res = client.post("/transactions", json=payload(cat, amount=19.99))
    assert res.json()["amount"] == 19.99
    assert client.get("/summary").json()["total_expenses"] == 19.99


def test_note_is_optional_and_blank_becomes_null(client, cat):
    body = payload(cat)
    del body["note"]
    assert client.post("/transactions", json=body).json()["note"] is None
    assert client.post("/transactions", json=payload(cat, note="   ")).json()["note"] is None


def test_note_is_trimmed(client, cat):
    assert client.post("/transactions", json=payload(cat, note="  Chai  ")).json()["note"] == "Chai"


# ---------- validation / edge cases ----------

def test_negative_amount_rejected(client, cat):
    assert client.post("/transactions", json=payload(cat, amount=-50)).status_code == 422


def test_zero_amount_rejected(client, cat):
    assert client.post("/transactions", json=payload(cat, amount=0)).status_code == 422


def test_more_than_two_decimal_places_rejected(client, cat):
    assert client.post("/transactions", json=payload(cat, amount="10.999")).status_code == 422


def test_absurdly_large_amount_rejected(client, cat):
    assert client.post("/transactions", json=payload(cat, amount="99999999999")).status_code == 422


def test_invalid_date_rejected(client, cat):
    assert client.post("/transactions", json=payload(cat, date="2026-02-30")).status_code == 422
    assert client.post("/transactions", json=payload(cat, date="not-a-date")).status_code == 422


def test_invalid_type_rejected(client, cat):
    assert client.post("/transactions", json=payload(cat, type="gift")).status_code == 422


def test_missing_required_fields_rejected(client):
    assert client.post("/transactions", json={}).status_code == 422


def test_nonexistent_category_rejected(client, cat):
    res = client.post("/transactions", json=payload(cat, category_id=9999))
    assert res.status_code == 422
    assert "does not exist" in res.json()["detail"]


def test_category_type_must_match_transaction_type(client, cat):
    res = client.post("/transactions", json=payload(cat, type="expense", category_id=cat["Salary"]))
    assert res.status_code == 422
    assert "cannot be used" in res.json()["detail"]


def test_rejected_requests_save_nothing(client, cat):
    client.post("/transactions", json=payload(cat, amount=-1))
    client.post("/transactions", json=payload(cat, category_id=9999))
    assert client.get("/transactions").json() == []


# ---------- read ----------

def test_list_is_empty_on_fresh_database(client):
    res = client.get("/transactions")
    assert res.status_code == 200
    assert res.json() == []


def test_get_one(client, make_tx):
    created = make_tx(250, "expense", "Food", "2026-11-01", "Dinner")
    res = client.get(f"/transactions/{created['id']}")
    assert res.status_code == 200
    assert res.json() == created


def test_get_nonexistent_is_404(client):
    assert client.get("/transactions/12345").status_code == 404


# ---------- update ----------

def test_update_transaction(client, cat, make_tx):
    created = make_tx(500, "expense", "Food", "2026-11-16", "Lunch")
    res = client.put(
        f"/transactions/{created['id']}",
        json=payload(cat, amount=650, category_id=cat["Shopping"], note="Groceries", date="2026-11-17"),
    )
    assert res.status_code == 200
    data = res.json()
    assert data["id"] == created["id"]
    assert data["amount"] == 650
    assert data["category"]["name"] == "Shopping"  # relationship reflects the change
    assert data["note"] == "Groceries"
    assert data["date"] == "2026-11-17"
    # and it persisted
    assert client.get(f"/transactions/{created['id']}").json() == data


def test_update_nonexistent_is_404(client, cat):
    assert client.put("/transactions/12345", json=payload(cat)).status_code == 404


def test_update_with_invalid_data_changes_nothing(client, cat, make_tx):
    created = make_tx(500, "expense", "Food", "2026-11-16", "Lunch")
    bad_amount = client.put(f"/transactions/{created['id']}", json=payload(cat, amount=-5))
    bad_category = client.put(f"/transactions/{created['id']}", json=payload(cat, category_id=cat["Salary"]))
    assert bad_amount.status_code == 422
    assert bad_category.status_code == 422
    assert client.get(f"/transactions/{created['id']}").json() == created


# ---------- delete ----------

def test_delete_transaction(client, make_tx):
    created = make_tx(500, "expense", "Food", "2026-11-16")
    assert client.delete(f"/transactions/{created['id']}").status_code == 204
    assert client.get(f"/transactions/{created['id']}").status_code == 404
    assert client.get("/transactions").json() == []


def test_delete_nonexistent_is_404(client):
    assert client.delete("/transactions/12345").status_code == 404


# ---------- categories & meta ----------

def test_default_categories_are_seeded(client):
    names = {c["name"] for c in client.get("/categories").json()}
    assert {"Food", "Shopping", "Transportation", "Education", "Entertainment", "Rent", "Salary", "Freelancing"} <= names


def test_categories_can_be_filtered_by_type(client):
    income = client.get("/categories", params={"type": "income"}).json()
    assert income and all(c["type"] == "income" for c in income)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}
