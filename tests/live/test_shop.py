"""Northgate web shop: ordinary customer and staff journeys through the edge and shop-cache."""
from __future__ import annotations

import re
import time
import uuid

import httpx
import pytest


from tests.live.conftest import persona
from tests.live.conftest import _LabTransport, lab_url

pytestmark = pytest.mark.live

SHOP = "shop.northgate.test"
FOOTER = ("Training environment by TMHSDigital/Vulnerable-Application. "
          "Intentionally vulnerable. Never expose to a network.")


def url(path: str) -> str:
    return lab_url(SHOP, path)


def browser() -> httpx.Client:
    """A fresh visitor with its own cookie jar."""
    return httpx.Client(transport=_LabTransport(), timeout=20, follow_redirects=False)


def register(c: httpx.Client, name: str | None = None) -> dict:
    name = name or f"cust{uuid.uuid4().hex[:10]}"
    form = {"username": name, "full_name": "Test Customer", "email": f"{name}@example.test",
            "password": "correct-horse-9"}
    r = c.post(url("/register"), data=form)
    assert r.status_code == 303, r.text[:500]
    assert r.headers["location"].startswith("/account")
    return form


@pytest.fixture
def customer():
    with browser() as c:
        form = register(c)
        yield c, form


def test_home_page_renders_with_footer():
    with browser() as c:
        r = c.get(url("/"))
    assert r.status_code == 200
    assert "Northgate" in r.text and FOOTER in r.text
    assert r.headers.get("x-cache") in ("HIT", "MISS")


def test_anonymous_pages_are_cached_and_personal_ones_are_not(customer):
    path = f"/products?page=2&v={uuid.uuid4().hex[:6]}"
    with browser() as anon:
        first, second = anon.get(url(path)), anon.get(url(path))
    assert (first.headers["x-cache"], second.headers["x-cache"]) == ("MISS", "HIT")
    c, _ = customer
    assert c.get(url("/account")).headers["x-cache"] == "MISS"
    assert c.get(url("/account")).headers["x-cache"] == "MISS"


def test_catalogue_and_departments():
    with browser() as c:
        r = c.get(url("/products"))
        assert r.status_code == 200 and "NSC-" in r.text
        r = c.get(url("/products?category=Plumbing"))
        assert r.status_code == 200 and "Ball Valve" in r.text and "Claw Hammer" not in r.text
        r = c.get(url("/products/1"))
        assert r.status_code == 200 and "Add to basket" in r.text
        assert c.get(url("/products/99999")).status_code == 404


def test_search_finds_products():
    with browser() as c:
        r = c.get(url("/search"), params={"q": "Hammer"})
    assert r.status_code == 200
    assert "Claw Hammer" in r.text


def test_search_without_results_says_so():
    with browser() as c:
        r = c.get(url("/search"), params={"q": "zzqqxx"})
    assert "No results for" in r.text


def test_register_sign_in_and_account(customer):
    c, form = customer
    r = c.get(url("/account"))
    assert r.status_code == 200
    assert form["email"] in r.text and re.search(r"GC-[0-9A-F]{4}-[0-9A-F]{4}", r.text)
    c.cookies.clear()
    r = c.post(url("/login"), data={"username": form["username"], "password": form["password"]})
    assert r.status_code == 303 and r.headers["location"] == "/account"
    assert c.get(url("/api/me")).json()["email"] == form["email"]


def test_wrong_password_is_refused(customer):
    _, form = customer
    with browser() as c:
        r = c.post(url("/login"), data={"username": form["username"], "password": "nope-nope-nope"})
    assert r.status_code == 401 and "do not match" in r.text


def test_duplicate_username_is_refused(customer):
    _, form = customer
    with browser() as c:
        r = c.post(url("/register"), data={**form, "email": f"other{uuid.uuid4().hex[:6]}@example.test"})
    assert r.status_code == 400 and "taken" in r.text


def test_profile_update_through_api(customer):
    c, _ = customer
    r = c.put(url("/api/me"), json={"phone": "555-0199", "city": "Ashford"})
    assert r.status_code == 200
    assert r.json()["city"] == "Ashford" and r.json()["phone"] == "555-0199"


def test_basket_coupon_and_checkout(customer):
    c, _ = customer
    assert c.post(url("/cart/items"), data={"product_id": "3", "qty": "2"}).status_code == 303
    r = c.post(url("/cart/coupons"), data={"code": "WELCOME5"})
    assert "applied" in r.headers["location"]
    r = c.post(url("/cart/coupons"), data={"code": "NOTACODE"})
    assert "not+valid" in r.headers["location"] or "not%20valid" in r.headers["location"]
    page = c.get(url("/checkout"))
    assert page.status_code == 200
    price = int(re.search(r'data-product="3" data-qty="2" data-price="(\d+)"', page.text).group(1))
    r = c.post(url("/api/checkout"), json={"lines": [{"product_id": 3, "qty": 2, "unit_price": price}],
                                          "note": "Leave at the gate"})
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["total_cents"] == 2 * price - (2 * price * 5) // 100
    mine = c.get(url("/api/orders")).json()["orders"]
    assert order["id"] in [o["id"] for o in mine]
    detail = c.get(url(f"/api/orders/{order['id']}")).json()
    assert detail["note"] == "Leave at the gate" and detail["lines"][0]["unit_price_cents"] == price
    assert "Your basket is empty" in c.get(url("/cart")).text


def test_checkout_refuses_stale_prices(customer):
    c, _ = customer
    r = c.post(url("/api/checkout"), json={"lines": [{"product_id": 3, "qty": 1, "unit_price": 1}]})
    assert r.status_code == 409


def test_guest_basket_is_kept_after_sign_in():
    with browser() as c:
        form = register(c)
        c.cookies.clear()
        c.post(url("/cart/items"), data={"product_id": "7", "qty": "1"})
        r = c.post(url("/login"), data={"username": form["username"], "password": form["password"]})
        assert r.status_code == 303
        assert "/products/7" in c.get(url("/cart")).text


def test_gift_card_redeems_once(customer):
    c, _ = customer
    code = re.search(r"GC-[0-9A-F]{4}-[0-9A-F]{4}", c.get(url("/account")).text).group(0)
    r = c.post(url("/api/giftcards/redeem"), json={"code": code})
    assert r.status_code == 200 and r.json()["added_cents"] == 500
    assert c.post(url("/api/giftcards/redeem"), json={"code": code}).status_code == 400
    assert c.get(url("/api/me")).json()["storeCredit"] == 500


def test_review_is_held_for_moderation(customer):
    c, _ = customer
    r = c.post(url("/products/5/reviews"), data={"rating": "4", "title": "Handy",
                                                 "body": "Works **well** on site. [Spec](https://example.test/spec)"})
    assert r.status_code == 303
    mine = c.get(url("/account/reviews")).text
    assert "Handy" in mine and "<strong>well</strong>" in mine and "pending" in mine


def test_wishlist_saves_a_preview(customer):
    c, _ = customer
    r = c.post(url("/account/wishlist"), data={"url": "http://shop.northgate.test/products/1"})
    assert r.status_code == 303, r.text[:300]
    page = c.get(url("/account/wishlist")).text
    assert "Northgate Supply Co." in page


def test_wishlist_rejects_non_web_links(customer):
    c, _ = customer
    r = c.post(url("/account/wishlist"), data={"url": "ftp://files.example.test/a"})
    assert r.status_code == 400


def test_password_reset_by_email(mailbox):
    with browser() as c:
        form = register(c)
    with browser() as c:
        r = c.post(url("/reset"), data={"email": form["email"]})
        assert r.status_code == 200 and "We have emailed" in r.text
    link = None
    for _ in range(20):
        for m in mailbox():
            if any(t["Address"] == form["email"] for t in m["To"]):
                link = m
        if link:
            break
        time.sleep(0.5)
    assert link, "reset email not delivered"
    from tests.live.conftest import _compose
    import json
    full = json.loads(_compose("exec", "-T", "ns-mail", "wget", "-q", "-O", "-",
                               f"http://mail-console.mgmt:8025/api/v1/message/{link['ID']}").stdout)
    token = re.search(r"http://shop\.northgate\.test/reset/([0-9a-f]{40})", full["Text"]).group(1)
    with browser() as c:
        assert c.get(url(f"/reset/{token}")).status_code == 200
        assert c.post(url(f"/reset/{token}"), data={"password": "a-new-password-1"}).status_code == 303
        r = c.post(url("/login"), data={"username": form["username"], "password": "a-new-password-1"})
        assert r.status_code == 303
        assert c.get(url(f"/reset/{token}")).status_code == 404


def test_admin_console_for_the_owner():
    owner = persona("owner")
    with browser() as c:
        assert c.get(url("/admin")).headers["location"] == "/admin/login"
        r = c.post(url("/admin/login"), data={"username": owner["username"], "password": owner["password"]})
        assert r.status_code == 303 and r.headers["location"] == "/admin"
        dash = c.get(url("/admin"))
        assert dash.status_code == 200 and "Weekly summary" in dash.text and FOOTER in dash.text
        orders = c.get(url("/admin/orders"))
        assert orders.status_code == 200 and "Recent orders" in orders.text


def test_admin_console_refuses_customers(customer):
    c, form = customer
    r = c.post(url("/admin/login"), data={"username": form["username"], "password": form["password"]})
    assert r.status_code == 401
    assert c.get(url("/admin")).headers["location"] == "/admin/login"


def test_admin_api_needs_an_admin(customer):
    c, _ = customer
    assert c.get(url("/api/admin/orders")).status_code == 403
    with browser() as anon:
        assert anon.get(url("/api/admin/orders")).status_code == 403


def test_api_token_sign_in(customer):
    _, form = customer
    with browser() as c:
        r = c.post(url("/api/login"), json={"username": form["username"], "password": form["password"]})
        assert r.status_code == 200
        token = r.json()["token"]
        me = c.get(url("/api/me"), headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200 and me.json()["email"] == form["email"]


def test_signing_keys_are_published():
    with browser() as c:
        jwks = c.get(url("/.well-known/jwks.json")).json()
        pem = c.get(url("/keys/shop.pub")).text
    assert jwks["keys"][0]["kty"] == "RSA" and "BEGIN PUBLIC KEY" in pem


def test_not_found_page_has_footer():
    with browser() as c:
        r = c.get(url(f"/no-such-page-{uuid.uuid4().hex[:6]}"))
    assert r.status_code == 404 and FOOTER in r.text


def test_error_page_has_footer():
    with browser() as c:
        r = c.get(url("/products/not-a-number"))
    assert r.status_code == 500 and FOOTER in r.text


def test_static_assets_are_served():
    with browser() as c:
        assert c.get(url("/static/css/site.css")).status_code == 200
        assert c.get(url("/static/js/app.js")).status_code == 200
        assert c.get(url("/favicon.ico")).status_code == 200
