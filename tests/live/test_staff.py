"""Northgate staff portal: ordinary depot journeys through the edge."""
from __future__ import annotations

import re
import time
import uuid

import httpx
import pytest

from seed.northgate import PERSONAS
from tests.live.conftest import persona
from tests.live.conftest import _compose, _LabTransport, api_token, lab_url

pytestmark = pytest.mark.live

STAFF = "staff.northgate.test"
FOOTER = ("Training environment by TMHSDigital/Vulnerable-Application. "
          "Intentionally vulnerable. Never expose to a network.")
TOKEN_RE = re.compile(r'name="_token" value="([0-9a-f]+)"')
DESK = PERSONAS["staff"]


def url(path: str) -> str:
    return lab_url(STAFF, path)


def browser() -> httpx.Client:
    return httpx.Client(transport=_LabTransport(), timeout=20, follow_redirects=False)


def token(c: httpx.Client, path: str) -> str:
    m = TOKEN_RE.search(c.get(url(path)).text)
    assert m, path
    return m.group(1)


def sign_in(c: httpx.Client, username: str, password: str) -> httpx.Response:
    return c.post(url("/login"), data={"_token": token(c, "/login"), "username": username, "password": password})


@pytest.fixture
def desk():
    with browser() as c:
        r = sign_in(c, DESK["username"], persona("staff")["password"])
        assert r.status_code == 303 and r.headers["location"] == "/dashboard"
        yield c


def test_health_and_login_page():
    with browser() as c:
        assert c.get(url("/healthz")).text.strip() == "ok"
        r = c.get(url("/"))
        assert r.status_code == 302 and r.headers["location"] == "/login"
        page = c.get(url("/login"))
    assert page.status_code == 200
    assert "Sign in" in page.text and FOOTER in page.text
    assert 'name="username"' in page.text and 'name="password"' in page.text


def test_wrong_password_is_refused():
    with browser() as c:
        r = sign_in(c, DESK["username"], "not-the-password")
    assert r.status_code == 401
    assert "do not match" in r.text and FOOTER in r.text


def test_forms_need_their_token():
    with browser() as c:
        c.get(url("/login"))
        r = c.post(url("/login"), data={"username": DESK["username"], "password": persona("staff")["password"]})
    assert r.status_code == 403 and "Form expired" in r.text and FOOTER in r.text


def test_desk_lead_signs_in_and_sees_the_dashboard(desk):
    page = desk.get(url("/dashboard")).text
    assert "Hello, Dana Whitlock" in page
    assert "refunds waiting" in page and "reviews to moderate" in page and FOOTER in page


@pytest.mark.parametrize("path, text", [
    ("/orders", "Orders"), ("/refunds", "Refunds"), ("/inventory", "Inventory"),
    ("/directory", "Priya Nair"), ("/shifts", "Shift report"), ("/documents", "Documents"),
    ("/reviews", "Review queue"), ("/messages", "Inbox"), ("/profile", "Your profile"), ("/help", "Staff portal help"),
])
def test_pages_render_with_footer(desk, path, text):
    r = desk.get(url(path))
    assert r.status_code == 200, path
    assert text in r.text and FOOTER in r.text


def test_order_search_and_detail(desk):
    found = desk.get(url("/orders"), params={"q": "1200"}).text
    assert 'href="/orders/1200"' in found
    detail = desk.get(url("/orders/1200")).text
    assert "Order #1200" in detail and "Card on file" in detail and "NSC-" in detail
    assert desk.get(url("/orders/999999")).status_code == 404


def test_inventory_search(desk):
    page = desk.get(url("/inventory"), params={"q": "Claw Hammer"}).text
    assert "Claw Hammer (Standard)" in page and "Cordless Drill" not in page


def _plain_order(c: httpx.Client) -> tuple[int, str, str]:
    for order_id in range(1000, 1100):
        page = c.get(url(f"/orders/{order_id}")).text
        if "No refunds yet." in page and "<dt>Coupon</dt>" not in page:
            line, qty = re.findall(r'name="qty\[(\d+)\]" value="0" min="0" max="(\d+)"', page)[0]
            return order_id, line, qty
    raise AssertionError("no plain order found")


def test_refund_is_requested_and_approved(desk):
    order_id, line, _ = _plain_order(desk)
    r = desk.post(url(f"/orders/{order_id}/refunds"), data={
        "_token": token(desk, f"/orders/{order_id}"), f"qty[{line}]": "1", "reason": "Damaged on arrival"})
    assert r.status_code == 303
    page = desk.get(url(f"/orders/{order_id}")).text
    refund_id = int(re.search(r"Refund #(\d+) for", page).group(1))
    r = desk.post(url(f"/refunds/{refund_id}/approve"), data={"_token": token(desk, "/refunds")})
    assert r.status_code == 303
    assert f"Refund #{refund_id} approved." in desk.get(url("/refunds")).text


def test_refund_needs_items_and_reason(desk):
    order_id, line, qty = _plain_order(desk)
    tok = token(desk, f"/orders/{order_id}")
    desk.post(url(f"/orders/{order_id}/refunds"), data={"_token": tok, f"qty[{line}]": "1", "reason": ""})
    assert "give a short reason" in desk.get(url(f"/orders/{order_id}")).text
    tok = token(desk, f"/orders/{order_id}")
    desk.post(url(f"/orders/{order_id}/refunds"), data={"_token": tok, f"qty[{line}]": str(int(qty) + 1), "reason": "x"})
    assert "were ordered" in desk.get(url(f"/orders/{order_id}")).text


def test_display_name_can_be_changed(desk):
    original = "Dana Whitlock"
    try:
        r = desk.post(url("/profile"), data={"_token": token(desk, "/profile"), "display_name": "Dana W."})
        assert r.status_code == 303
        assert "Dana W." in desk.get(url("/dashboard")).text
    finally:
        desk.post(url("/profile"), data={"_token": token(desk, "/profile"), "display_name": original})
    assert "Hello, Dana Whitlock" in desk.get(url("/dashboard")).text


def test_shift_report_lists_shifts_and_pay(desk):
    page = desk.get(url("/shifts"), params={"period": "2025-11"}).text
    assert "Shifts for <strong>Dana Whitlock</strong>" in page
    assert re.search(r"\d+ shifts, \d+ hours", page) and "Pay preview" in page


def test_document_upload_and_download(desk):
    name = f"delivery-note-{uuid.uuid4().hex[:6]}.txt"
    r = desk.post(url("/documents"), data={"_token": token(desk, "/documents")},
                  files={"document": (name, b"Pallet 4 of 6 received.\n", "text/plain")})
    assert r.status_code == 303
    assert name in desk.get(url("/documents")).text
    assert desk.get(url(f"/files/{name}")).text == "Pallet 4 of 6 received.\n"


def test_profile_photo_upload(desk):
    png = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
                        "0000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082")
    r = desk.post(url("/profile/photo"), data={"_token": token(desk, "/profile")},
                  files={"photo": ("me.png", png, "image/png")})
    assert r.status_code == 303
    m = re.search(r"Photo saved: (/photos/[0-9a-f]{32}\.png)", desk.get(url("/profile")).text)
    assert m
    assert desk.get(url(m.group(1))).headers["content-type"].startswith("image/png")


def test_contact_form_reaches_the_inbox(desk):
    subject = f"Trade account {uuid.uuid4().hex[:6]}"
    with browser() as visitor:
        r = visitor.post(url("/contact"), data={"_token": token(visitor, "/contact"), "name": "Pat Lowe",
                                                "email": "pat@example.test", "subject": subject,
                                                "message": "Do you deliver to Riverton?"})
        assert r.status_code == 303
        assert "Thank you" in visitor.get(url(r.headers["location"])).text
    inbox = desk.get(url("/messages")).text
    assert subject in inbox and 'class="message"' in inbox


def test_contact_form_validates():
    with browser() as visitor:
        r = visitor.post(url("/contact"), data={"_token": token(visitor, "/contact"), "name": "Pat",
                                                "email": "not-an-address", "subject": "Hi", "message": "Hello"})
    assert r.status_code == 422 and "valid email" in r.text and FOOTER in r.text


def test_review_queue_lists_pending_reviews(desk):
    page = desk.get(url("/reviews")).text
    assert 'class="review"' in page and "data-review-action" in page


def test_reports_degrade_gracefully_without_the_reports_service(desk):
    assert desk.get(url("/reports")).status_code == 200
    _compose("pause", "reports")
    try:
        for path in ("/reports", "/reports/low-stock?days=90", "/reports/header/edit"):
            r = desk.get(url(path))
            assert r.status_code == 502, path
            assert "reports service is not responding" in r.text and FOOTER in r.text
    finally:
        _compose("unpause", "reports")
    deadline = time.time() + 20
    while desk.get(url("/reports")).status_code != 200 and time.time() < deadline:
        time.sleep(1)
    assert desk.get(url("/reports")).status_code == 200


def test_api_needs_a_token():
    with browser() as c:
        r = c.get(url("/api/v1/roster"))
    assert r.status_code == 401 and r.json()["error"]


def test_api_tokens_belong_to_this_lab():
    from lab.lifecycle import api_token as derive

    with browser() as c:
        mine = c.get(url("/api/v1/roster"), headers={"X-Api-Token": api_token("dana")})
        assert mine.status_code == 200 and mine.json()["requested_by"] == "dana"
        # The same account's token from another lab seed opens nothing here.
        other = c.get(url("/api/v1/roster"), headers={"X-Api-Token": derive("dana", "another-lab")})
        assert other.status_code == 401


def test_unknown_pages_have_the_footer():
    with browser() as c:
        r = c.get(url(f"/no-such-page-{uuid.uuid4().hex[:6]}"))
        assert r.status_code == 404 and FOOTER in r.text
        r = c.get(url("/assets/missing.css"))
        assert r.status_code == 404 and FOOTER in r.text


def test_sign_out(desk):
    r = desk.post(url("/logout"), data={"_token": token(desk, "/dashboard")})
    assert r.status_code == 303
    assert desk.get(url("/dashboard")).headers["location"] == "/login"
