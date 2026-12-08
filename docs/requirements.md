# Hisaab Kitaab: Requirements (Stage 1)

## Problem statement

People often struggle to track their daily expenses, understand their spending
patterns, and maintain a monthly budget. Hisaab Kitaab is a personal expense
manager: record income and expenses, organise them into categories, and see
where the money goes through summaries and charts.

## Feature tiers

### A. Core (V1.0, must ship)
1. Add income
2. Add expenses
3. Edit transactions
4. Delete transactions
5. View transaction history
6. Categorise transactions
7. Filter transactions (type, category, month, date range, search)
8. Monthly income and expense totals
9. Available balance
10. Spending charts

### B. Intermediate (V1.1)
1. Monthly budgets and utilisation indicators
2. CSV export
3. Search
4. Date-range filtering
5. Month-over-month comparison

### C. Advanced (V1.2+)
1. User authentication (adds `user_id` to transactions)
2. Recurring transactions
3. CSV import
4. Automatic category suggestions
5. Personalised insights

## Scope decisions for V1.0

| Decision | Why |
|---|---|
| No `users` table yet | No authentication in V1, so every row belongs to one implicit user. Adding `user_id` later is a single migration. |
| Money stored as integer **paise** is *not* used; `Numeric(12, 2)` + `Decimal` is | Matches the roadmap, keeps API values human readable (`500.00`), and avoids float errors. |
| Category `type` must match transaction `type` | Prevents an "expense" filed under "Salary". Enforced in the API. |
| Categories are seeded on first start | The app is usable immediately. |
| Plain HTML/CSS/JS frontend | Keeps V1 small; React is a V2.1 item. |

## Application workflow

```text
USER -> Open website -> Dashboard
                          |
            +-------------+-------------+
            |                           |
       Add income                  Add expense
            +-------------+-------------+
                          |
                    FastAPI backend
                          |
                    SQLite database
                          |
              Process transactions
                  |             |
          Calculate summary  Generate chart data
                  |             |
                  +------+------+
                         |
                 Updated dashboard
```

## API surface planned for V1.0

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/health` | Liveness check |
| GET | `/categories` | List categories (optional `?type=`) |
| POST | `/transactions` | Add a transaction |
| GET | `/transactions` | List with filters |
| GET | `/transactions/{id}` | Fetch one |
| PUT | `/transactions/{id}` | Update |
| DELETE | `/transactions/{id}` | Delete |
| GET | `/summary` | Income, expenses, balance, savings %, same filters as list |
| GET | `/summary/categories` | Category-wise expense totals with percentages |

## Definition of done for each feature
Understood, implemented, tested (pytest), committed.
