"""HTML page routes. These only render templates; all data is loaded by the
browser from the JSON API in main.py using fetch() (see static/js/script.js).

Page URLs are kept apart from API URLs: /transactions is the JSON API,
/history is the page that shows it.
"""
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.templating import Jinja2Templates

BASE_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=BASE_DIR / "templates")

router = APIRouter(include_in_schema=False)


@router.get("/")
def dashboard(request: Request):
    return templates.TemplateResponse(request, "dashboard.html", {"page": "dashboard"})


@router.get("/history")
def transactions_page(request: Request):
    return templates.TemplateResponse(request, "transactions.html", {"page": "transactions"})


@router.get("/add")
def add_transaction_page(request: Request):
    return templates.TemplateResponse(
        request, "add_transaction.html", {"page": "add", "edit_id": None}
    )


@router.get("/edit/{transaction_id}")
def edit_transaction_page(request: Request, transaction_id: int):
    return templates.TemplateResponse(
        request, "add_transaction.html", {"page": "transactions", "edit_id": transaction_id}
    )


@router.get("/budgets")
def budgets_page(request: Request):
    return templates.TemplateResponse(request, "budgets.html", {"page": "budgets"})


@router.get("/reports")
def reports_page(request: Request):
    return templates.TemplateResponse(request, "reports.html", {"page": "reports"})
