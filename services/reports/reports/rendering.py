"""Renders a report: the fixed page layout around the header, the report body and the footer."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from jinja2 import ChoiceLoader, Environment, FileSystemLoader, PrefixLoader, select_autoescape

from reports import db, settings, store

LAYOUTS = Path(__file__).resolve().parent / "layouts"
LOW_STOCK_BELOW = 25


def money(cents) -> str:
    return f"£{(int(cents or 0)) / 100:,.2f}"


class ReportData:
    """Figures the report bodies can use."""

    def sales(self, days: int = 7, category: str = "") -> list[dict]:
        return db.query(
            "SELECT p.category, count(DISTINCT o.id) AS orders, sum(l.qty) AS units, "
            "sum(l.qty * l.unit_price_cents) AS revenue "
            "FROM orders o JOIN order_lines l ON l.order_id = o.id JOIN products p ON p.id = l.product_id "
            "WHERE o.placed_at > (SELECT max(placed_at) FROM orders) - make_interval(days => %s) "
            "AND (%s = '' OR p.category = %s) "
            "GROUP BY p.category ORDER BY revenue DESC",
            (int(days), category, category))

    def low_stock(self, category: str = "") -> list[dict]:
        return db.query(
            "SELECT sku, name, category, stock FROM products WHERE stock < %s AND (%s = '' OR category = %s) "
            "ORDER BY stock, sku LIMIT 50",
            (LOW_STOCK_BELOW, category, category))

    def card_mix(self) -> list[dict]:
        return db.query("SELECT brand, count(*) AS cards FROM payment_tokens GROUP BY brand ORDER BY cards DESC",
                        account=db.CARDS)


def _environment() -> Environment:
    env = Environment(
        loader=ChoiceLoader([PrefixLoader({"layouts": FileSystemLoader(str(LAYOUTS))}),
                             FileSystemLoader(str(store.directory()))]),
        autoescape=select_autoescape(["html"]),
        auto_reload=True,
    )
    env.filters["money"] = money
    return env


_env: Environment | None = None


def environment() -> Environment:
    global _env
    if _env is None:
        _env = _environment()
    return _env


def render(name: str, params: dict) -> str:
    """HTML for the report `name`; raises LookupError when there is no such template."""
    body = store.DEFAULT_REPORT if name in store.PARTIALS else name
    source = store.read(body)
    if source is None or store.read(name) is None:
        raise LookupError(name)
    days = params["days"]
    return environment().get_template("layouts/report.html").render(
        body=f"{body}.html",
        company=settings.COMPANY,
        title=params.get("title") or store.title_of(body, source),
        period=f"Last {days} days" + (f", {params['category']}" if params.get("category") else ""),
        generated_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        days=days,
        category=params.get("category", ""),
        data=ReportData(),
    )


def page(layout: str, **context) -> str:
    return environment().get_template(f"layouts/{layout}.html").render(company=settings.COMPANY, **context)
