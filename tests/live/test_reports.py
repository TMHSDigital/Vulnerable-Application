"""Northgate reports service: internal only, so direct calls run inside its own container; the staff
portal journeys go through the edge like any depot user."""
from __future__ import annotations

import csv
import io
import json
import re
import uuid

import pytest

from seed.northgate import PERSONAS
from tests.live.conftest import persona
from tests.live.conftest import _compose, api_token, service_secret
from tests.live.test_staff import FOOTER, browser, sign_in, token, url

pytestmark = pytest.mark.live

BASE = "http://reports.northgate.internal:5000"
DESK = PERSONAS["staff"]

# A category row of the sales table (the window ends at the latest order, so categories vary).
ROW = re.compile(r"<tr><td>([A-Z][A-Za-z ]+)</td><td>\d+</td>")

FETCH = r"""
import json, sys, urllib.error, urllib.request
method, url, body, headers = sys.argv[1:5]
req = urllib.request.Request(url, data=body.encode() if body else None, method=method, headers=json.loads(headers))
try:
    with urllib.request.urlopen(req, timeout=20) as r:
        out = {"status": r.status, "type": r.headers.get("content-type", ""), "headers": dict(r.headers),
               "body": r.read().decode("utf-8", "replace")}
except urllib.error.HTTPError as e:
    out = {"status": e.code, "type": e.headers.get("content-type", ""), "headers": dict(e.headers),
           "body": e.read().decode("utf-8", "replace")}
print(json.dumps(out))
"""


def call(method: str, path: str, body=None, headers: dict | None = None) -> dict:
    hdrs = dict(headers or {})
    raw = ""
    if body is not None:
        raw = json.dumps(body)
        hdrs.setdefault("Content-Type", "application/json")
    out = _compose("exec", "-T", "reports", "python", "-c", FETCH, method, BASE + path, raw, json.dumps(hdrs),
                   check=False)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def get_json(path: str, headers: dict | None = None):
    r = call("GET", path, headers=headers)
    assert r["status"] == 200, r
    return json.loads(r["body"])


def render(template: str, params: dict | None = None) -> dict:
    body = {"template": template}
    if params is not None:
        body["params"] = params
    return call("POST", "/render", body)


def api_key() -> dict:
    return {"X-Api-Key": service_secret("LAB_REPORTS_API_KEY")}


@pytest.fixture
def desk():
    with browser() as c:
        r = sign_in(c, DESK["username"], persona("staff")["password"])
        assert r.status_code == 303
        yield c


@pytest.fixture
def scratch_template():
    """A copy of the sales report under its own fixed name, so tests leave the shared templates alone."""
    name = "qa-scratch"
    source = get_json("/templates/sales-summary")["source"].replace("Sales by category", "QA sales check")
    assert call("POST", "/templates", {"name": name, "source": source})["status"] in (200, 201)
    return name


# ---- the service itself ------------------------------------------------------------------

def test_service_answers_on_the_internal_name():
    assert call("GET", "/healthz")["body"].strip() == "ok"
    index = get_json("/")
    assert index["service"] == "Northgate Reports"
    assert "POST /render" in index["endpoints"]


def test_templates_are_listed_with_titles():
    listing = {t["name"]: t for t in get_json("/templates")}
    assert {"header", "footer", "sales-summary", "low-stock", "card-mix"} <= set(listing)
    assert listing["sales-summary"]["title"] == "Sales by category"
    assert listing["header"]["kind"] == "part" and listing["low-stock"]["kind"] == "report"
    header = get_json("/templates/header")
    assert "{{ company }}" in header["source"] and header["title"] == "Report header"


def test_sales_report_renders_with_the_house_layout():
    r = render("sales-summary", {"days": 30})
    assert r["status"] == 200 and r["type"].startswith("text/html")
    page = r["body"]
    assert "Northgate Supply Co." in page and "Sales by category" in page and "Last 30 days" in page
    assert ROW.search(page) and "\u00a3" in page
    assert "Prepared for internal use." in page and FOOTER in page


def test_other_reports_render():
    low = render("low-stock")["body"]
    assert "Low stock" in low and "NSC-" in low and FOOTER in low
    cards = render("card-mix")["body"]
    assert "Cards on file by brand" in cards
    assert all(f"<td>{brand}</td>" in cards for brand in ("visa", "mastercard", "amex"))


def test_previewing_a_part_shows_the_default_report():
    page = render("footer")["body"]
    assert "Sales by category" in page and "Prepared for internal use." in page


def test_category_filter_narrows_the_sales_report():
    page = render("sales-summary", {"days": 365, "category": "Paint"})["body"]
    assert "Last 365 days, Paint" in page
    assert {m.group(1) for m in ROW.finditer(page)} <= {"Paint"}


def test_bad_requests_are_refused():
    assert render("no-such-report")["status"] == 404
    assert render("../conf/reports")["status"] == 400
    assert call("GET", "/templates/missing")["status"] == 404
    assert call("POST", "/templates", {"name": "Bad Name", "source": "x"})["status"] == 400
    assert call("POST", "/templates", {"name": "fine", "source": 3})["status"] == 400
    assert call("GET", "/nowhere")["status"] == 404


def test_saved_template_round_trips(scratch_template):
    listing = {t["name"]: t["title"] for t in get_json("/templates")}
    assert listing[scratch_template] == "QA sales check"
    page = render(scratch_template)["body"]
    assert "QA sales check" in page and ROW.search(page)
    source = get_json(f"/templates/{scratch_template}")["source"]
    assert call("POST", "/templates", {"name": scratch_template, "source": source.replace("QA", "Weekly QA")})[
        "status"] == 200
    assert "Weekly QA sales check" in render(scratch_template)["body"]


def test_last_used_parameters_are_remembered(scratch_template, desk):
    assert "Last 90 days" in render(scratch_template, {"days": 90})["body"]
    assert "Last 90 days" in render(scratch_template)["body"]
    assert "Last 7 days" in render(scratch_template, {"days": "lots"})["body"]
    # The portal shows the reports exchange folder, where the service keeps them.
    page = desk.get(url("/documents")).text
    assert f"{scratch_template}.params" in page.split("Report inputs</h2>")[1]


def test_shared_reports_open_from_their_links():
    shared = get_json("/saved")
    assert [s["id"] for s in shared] == [1, 2]
    first = call("GET", shared[0]["share"])
    assert first["status"] == 200
    assert "October sales by category" in first["body"] and "Fasteners and Safety lead" in first["body"]
    assert "pnair@northgate.test" in first["body"] and FOOTER in first["body"]
    assert call("GET", "/share/not-a-real-link")["status"] == 404
    damaged = call("GET", "/share/" + "A" * 64)
    assert damaged["status"] in (400, 404) and FOOTER in damaged["body"]


def test_customer_export_is_a_csv_download():
    r = call("GET", "/exports/customers.csv")
    assert r["status"] == 200 and r["type"].startswith("text/csv")
    assert "attachment" in r["headers"].get("Content-Disposition", "")
    rows = list(csv.reader(io.StringIO(r["body"])))
    assert rows[0] == ["id", "name", "email", "phone", "city", "tier", "joined"]
    assert len(rows) >= 251
    assert all(len(row) == 7 for row in rows)


def test_machine_api_needs_the_key():
    assert call("GET", "/api/v1/reports")["status"] == 401
    assert call("GET", "/api/v1/admin", headers={"X-Api-Key": "0" * 12})["status"] == 401
    reports = get_json("/api/v1/reports", api_key())["reports"]
    assert [r["id"] for r in reports] == [1, 2, 3]
    assert all("body" not in r for r in reports)
    admin = get_json("/api/v1/admin", api_key())
    assert admin["service"] == "Northgate Reports" and admin["retention_days"] == 90
    assert admin["settings"]["default_currency"] == "GBP" and admin["settings"]["page_size"] == "50"
    assert admin["scheduler"] == {"interval_minutes": 30, "workers": 2}
    assert len(get_json("/api/v1/templates", api_key())["templates"]) >= 5


# ---- through the staff portal ------------------------------------------------------------

def test_portal_lists_templates_shared_reports_and_exports(desk):
    page = desk.get(url("/reports"))
    assert page.status_code == 200 and FOOTER in page.text
    for text in ("sales-summary", "Sales by category", "October sales by category", "Aged debtors",
                 "/reports/customers.csv"):
        assert text in page.text, text
    assert "Owner summary" not in page.text


def test_portal_previews_reports_by_period(desk):
    page = desk.get(url("/reports/low-stock"))
    assert page.status_code == 200 and "srcdoc=" in page.text and "Low stock" in page.text
    page = desk.get(url("/reports/sales-summary?days=30"))
    assert page.status_code == 200 and "Last 30 days" in page.text
    assert desk.get(url("/reports/no-such-report")).status_code == 404


def test_portal_edits_a_template(desk, scratch_template):
    edit = desk.get(url(f"/reports/{scratch_template}/edit"))
    assert edit.status_code == 200 and "QA sales check" in edit.text
    original = get_json(f"/templates/{scratch_template}")["source"]
    # Saved through the portal, so any preview it still holds from an earlier run is dropped.
    desk.post(url(f"/reports/{scratch_template}/edit"),
              data={"_token": token(desk, f"/reports/{scratch_template}/edit"), "source": original})
    for days in ("", "?days=30"):
        assert "QA sales check" in desk.get(url(f"/reports/{scratch_template}{days}")).text
    source = original.replace("QA sales check", "Edited in the portal")
    r = desk.post(url(f"/reports/{scratch_template}/edit"),
                  data={"_token": token(desk, f"/reports/{scratch_template}/edit"), "source": source})
    assert r.status_code == 303
    assert "Template saved." in desk.get(url(f"/reports/{scratch_template}/edit")).text
    # Saving drops every cached preview of the template, so the change shows at once.
    for days in ("", "?days=30"):
        assert "Edited in the portal" in desk.get(url(f"/reports/{scratch_template}{days}")).text


def test_portal_opens_shared_reports(desk):
    share = get_json("/saved")[1]["share"]
    page = desk.get(url("/reports/shared/" + share.rsplit("/", 1)[1]))
    assert page.status_code == 200 and "Three accounts are over sixty days." in page.text
    assert desk.get(url("/reports/shared/not-a-real-link")).status_code == 404


def test_portal_downloads_the_customer_export(desk):
    r = desk.get(url("/reports/customers.csv"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.text.startswith("id,name,email,phone,city,tier,joined")


def test_report_inputs_go_to_the_exchange_folder(desk):
    name = f"count-{uuid.uuid4().hex[:6]}.csv"
    r = desk.post(url("/documents"), data={"_token": token(desk, "/documents"), "folder": "reports"},
                  files={"document": (name, b"sku,counted\nNSC-1001,12\n", "text/csv")})
    assert r.status_code == 303
    page = desk.get(url("/documents")).text.split("<h2>Shared documents</h2>")[1]
    shared_docs, inputs = page.split("Report inputs</h2>")
    assert name in inputs and name not in shared_docs
    assert desk.get(url(f"/files/{name}")).status_code == 404
    listing = _compose("exec", "-T", "reports", "ls", "/srv/shared").stdout.split()
    assert name in listing


def test_spreadsheet_api_reads_and_updates_templates(scratch_template):
    # The desk lead's per-lab spreadsheet token (lab.lifecycle.api_token).
    token = api_token(DESK["username"])
    with browser() as c:
        assert c.get(url("/api/v1/templates")).status_code == 401
        listing = c.get(url("/api/v1/templates"), headers={"X-Api-Token": token})
        assert listing.status_code == 200 and "sales-summary" in listing.text
        one = c.get(url(f"/api/v1/templates/{scratch_template}"), headers={"X-Api-Token": token}).json()
        r = c.put(url(f"/api/v1/templates/{scratch_template}"), headers={"X-Api-Token": token},
                  json={"source": one["source"].replace("QA sales check", "Updated by script")})
        assert r.status_code == 200 and r.json()["saved"] is True
        preview = c.get(url(f"/api/v1/templates/{scratch_template}/preview"), headers={"X-Api-Token": token})
        assert preview.status_code == 200 and "Updated by script" in preview.text

