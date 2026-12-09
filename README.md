# Hisaab Kitaab

**Live at [hisaab-kitaab-tm1b.onrender.com](https://hisaab-kitaab-tm1b.onrender.com/)**
(free-tier hosting: the first request after a quiet spell can take ~30-50s to
wake up, and the database resets on redeploy -- see [Deploying it](#deploying-it)).

A personal expense manager: record income and expenses, organise them into
categories, and see where your money goes. The interface is laid out like a
ledger page: ruled lines, a red margin rule, separate "Money in" and
"Money out" columns, and a balance with a double underline.

> Status: **V1.0 complete.** All 10 stages are built and tested: backend,
> web interface, the analytics dashboard, the advanced features, a 186-test
> suite at 99% coverage, and a live deployment.

## Screenshots

| Dashboard | Reports |
|---|---|
| ![Dashboard: income, expenses, balance, a cumulative spending chart and spending by category](docs/screenshots/dashboard.png) | ![Reports: income vs. expenses by month, as grouped bars, with a month-by-month table](docs/screenshots/reports.png) |

| Budgets | Add transaction |
|---|---|
| ![Budgets: a progress bar per category, amber past 80%, red once exceeded](docs/screenshots/budgets.png) | ![Add transaction: typing a note suggests a category automatically](docs/screenshots/add-transaction.png) |

<details>
<summary>More: transactions list, and the dashboard on a phone</summary>

![Transactions: filters, search, Export CSV, edit and delete](docs/screenshots/transactions.png)

<img src="docs/screenshots/dashboard-mobile.png" alt="The dashboard on a phone-sized screen, with a bottom tab bar" width="320">

</details>

## Run it

```bash
python -m venv venv
venv\Scripts\activate          # Windows   (macOS/Linux: source venv/bin/activate)
pip install -r requirements-dev.txt
uvicorn main:app --reload
```

- App: http://127.0.0.1:8000
- Interactive API docs: http://127.0.0.1:8000/docs

The SQLite database (`hisaab.db`) and default categories are created
automatically on first start. To use a different database, set the
`DATABASE_URL` environment variable.

## Pages

| URL | Page |
|---|---|
| `/` | Dashboard: month picker, income / expenses / balance, a cumulative spending line chart, spending by category (donut + list), recent transactions |
| `/history` | Transactions: filters, search, totals, edit and delete, pagination |
| `/add` | Add a transaction |
| `/edit/{id}` | Edit a transaction |
| `/reports` | Income vs. expenses by month (grouped bar chart) over the last 6 or 12 months, with a month-by-month table |
| `/budgets` | Monthly budgets per category (progress bar, 80% warning, over-budget flag) and recurring transactions (rent, salary, subscriptions) |

The page URLs and the JSON API are separate: `/transactions` is the API,
`/history` is the page that shows it. The search box in the top bar searches
transaction notes.

## Test it

```bash
pytest
```

186 tests across `tests/` cover every endpoint, the CRUD layer and the pure
financial calculations, at 99% line coverage (`coverage run -m pytest &&
coverage report -m`). That includes the edge cases from the roadmap's testing
stage: negative and zero amounts, invalid dates, more than 2 decimal places,
a nonexistent or mismatched category, deleting something that doesn't exist,
an empty database, filtering a month with no records, a reversed date range,
and the December-to-January rollover for both filters and insights.
`tests/test_pages.py` checks the page routes render and reference the right
static assets; everything else goes through the JSON API with an in-memory
SQLite database, so no test touches `hisaab.db`.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/categories?type=` | List categories |
| POST | `/transactions` | Add a transaction |
| GET | `/transactions` | List (filters below) |
| GET | `/transactions/{id}` | Fetch one |
| PUT | `/transactions/{id}` | Replace one |
| DELETE | `/transactions/{id}` | Delete one |
| GET | `/summary` | Income, expenses, balance, savings % |
| GET | `/summary/categories` | Expense totals per category with % share |
| GET | `/analytics/daily?year=&month=` | Income/expense totals for every day of a month (gap-filled) |
| GET | `/analytics/monthly?months=&end=` | Income/expense/balance/savings % for a rolling window of months, oldest first |
| POST | `/budgets` | Set (or update) a category's monthly budget -- an upsert |
| GET | `/budgets/status?month=&year=` | Every expense category for the month: budget, spent, remaining, status |
| DELETE | `/budgets/{id}` | Remove a budget |
| POST | `/recurring` | Create a recurring transaction template (e.g. monthly rent) |
| GET | `/recurring?active_only=` | List recurring templates |
| PUT | `/recurring/{id}` | Edit a recurring template |
| DELETE | `/recurring/{id}` | Delete a recurring template |
| POST | `/recurring/{id}/log` | Record the due occurrence as a real transaction and advance to next month |
| GET | `/categories/suggest?note=&type=` | Suggest a category from keywords in a note (e.g. "Zomato" -> Food) |
| GET | `/insights?month=&year=` | Highest spending category, largest expense, most frequent category, month-over-month change, average daily spending |
| GET | `/transactions/export/csv` | Download the filtered transactions as a CSV file |

Filters (shared by `/transactions`, `/summary`, `/summary/categories`,
`/transactions/export/csv`): `type`, `category` (name), `category_id`,
`month` + `year`, `year`, `date_from`, `date_to`, `q` (search the note).
`/transactions` also takes `skip` and `limit`.

## Charts

The dashboard and reports pages are powered by Chart.js (vendored at
`static/js/vendor/chart.umd.js`, MIT-licensed — see the `LICENSE-chartjs.md`
and `README.md` next to it), drawn with a colour-vision-deficiency-safe
palette (blue for income, orange for expenses — never red/green). The
category donut caps itself at 5 coloured slices, folding any categories
beyond the top 4 into a grey "Other (N categories)" slice. Every chart ships
with an accessible label and a "View as table" fallback alongside it.

## Advanced features (Stage 7)

- **Budgets** -- set a monthly limit per expense category on `/budgets`. A
  progress bar turns amber at 80% of the budget and red once it's exceeded.
- **CSV export** -- the "Export CSV" button on `/history` downloads whatever
  is currently filtered, as `Date,Category,Type,Amount,Note`.
- **Recurring transactions** -- templates for things like rent or salary that
  repeat on a day of the month. Nothing is ever charged automatically:
  "Log it" records the due occurrence as a real transaction and advances the
  template to next month.
- **Smart category suggestions** -- typing a note on the add-transaction page
  (e.g. "Zomato dinner") suggests a matching category via simple keyword
  rules, with a one-click "Use it".
- **Financial insights** -- the dashboard's Insights panel shows the highest
  spending category, the largest single expense, the most frequent expense
  category, the change in spending versus last month, and average daily
  spending, all for the selected month.

## Deploying it

Deployed on [Render](https://render.com) as a free web service, configured by
the `render.yaml` in this repo:

- **Build:** `pip install -r requirements.txt`
- **Start:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Health check:** `/health`

The free plan has no persistent disk, so `hisaab.db` lives on the
container's local filesystem: it survives restarts (the app sleeping and
waking up) but is wiped on every redeploy. To keep data across deploys,
upgrade the service to Render's Starter plan or above, uncomment the `disk:`
block in `render.yaml`, and point `DATABASE_URL` at a path under that disk's
mount (e.g. `sqlite:////var/data/hisaab.db` -- four slashes, an absolute
path) -- or migrate to a managed Postgres database for a production-grade
setup.

## Project layout

```
main.py          FastAPI app, API routes, static files
pages.py         HTML page routes (render templates only)
database.py      engine, session, DATABASE_URL
models.py        SQLAlchemy tables (categories, transactions, budgets, recurring transactions)
schemas.py       Pydantic request/response models and validation
crud.py          database operations and filtering
calculations.py  pure Decimal-based financial maths
seed.py          default categories
templates/       Jinja2 pages (base, dashboard, transactions, add/edit, budgets, reports)
static/css/      style.css
static/js/       script.js (fetch() calls and page behaviour, no build step)
static/fonts/    self-hosted fonts (see static/fonts/README.md)
tests/           pytest suite
docs/            requirements and design notes
```
