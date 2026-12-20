"""Northgate inventory service: internal only, so every call runs inside the shop container."""
from __future__ import annotations

import json
import re
import time
import uuid

import pytest

from tests.live.conftest import _compose
from tests.live.test_shop import browser, register, url

pytestmark = pytest.mark.live

BASE = "http://inventory.northgate.internal:8080"

# Output stays ASCII: other bytes are written as \u escapes.
ASCII = r"""
const out = (v) => process.stdout.write(
  JSON.stringify(v).replace(/[\u007f-\uffff]/g, (c) => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0')));
"""

FETCH = ASCII + r"""
const [method, url, body, headers] = process.argv.slice(1);
fetch(url, {method, body: body || undefined, headers: JSON.parse(headers || '{}'), redirect: 'manual'})
  .then(async (r) => {
    const buf = Buffer.from(await r.arrayBuffer());
    out({status: r.status, type: r.headers.get('content-type') || '', body: buf.toString('latin1')});
  })
  .catch((e) => out({status: 0, type: '', body: String(e)}));
"""

# A gRPC call over plain HTTP/2 with node's built-in client: path, then the request message as hex.
GRPC = ASCII + r"""
const http2 = require('http2');
const [path, hex] = process.argv.slice(1);
const msg = Buffer.from(hex, 'hex');
const frame = Buffer.concat([Buffer.from([0]), Buffer.from([0, 0, 0, msg.length]), msg]);
const client = http2.connect('http://inventory.northgate.internal:9090');
const req = client.request({':method': 'POST', ':path': path, 'content-type': 'application/grpc', 'te': 'trailers'});
const chunks = [];
let status = null;
req.on('data', (c) => chunks.push(c));
req.on('response', (h) => { status = h['grpc-status'] || status; });
req.on('trailers', (t) => { status = t['grpc-status']; });
req.on('end', () => {
  out({status, body: Buffer.concat(chunks).toString('latin1')});
  client.close();
});
req.end(frame);
setTimeout(() => process.exit(2), 8000).unref();
"""


def call(method: str, path: str, body: str | None = None, headers: dict | None = None) -> dict:
    out = _compose("exec", "-T", "shop", "node", "-e", FETCH, "--", method, BASE + path, body or "",
                   json.dumps(headers or {}), check=False)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def get_json(path: str) -> dict:
    r = call("GET", path)
    assert r["status"] == 200, r
    return json.loads(r["body"])


def grpc(path: str, message: bytes = b"") -> dict:
    out = _compose("exec", "-T", "shop", "node", "-e", GRPC, "--", path, message.hex(), check=False)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def psql(sql: str) -> str:
    out = _compose("exec", "-T", "ns-db", "psql", "-U", "postgres", "-d", "northgate", "-tA", "-c", sql)
    return out.stdout.strip()


def test_service_answers_on_the_internal_name():
    out = _compose("exec", "-T", "shop", "wget", "-qO-", BASE + "/", check=False)
    assert out.returncode == 0, out.stderr
    info = json.loads(out.stdout)
    assert info["service"] == "inventory" and "GET /v1/products?category=&sort=&limit=" in info["endpoints"]


def test_health_check():
    r = call("GET", "/healthz")
    assert r["status"] == 200 and r["body"].strip() == "ok"


def test_products_filter_sort_and_limit():
    data = get_json("/v1/products?category=Fasteners&sort=price_cents%20desc&limit=5")
    items = data["products"]
    assert data["count"] == 5 and len(items) == 5
    assert {p["category"] for p in items} == {"Fasteners"}
    prices = [p["price_cents"] for p in items]
    assert prices == sorted(prices, reverse=True)
    assert all(p["sku"].startswith("NSC-") and p["supplier"] and p["unit_cost_cents"] for p in items)
    assert items[0]["image"] == "/images/category-01.png"
    assert items[0]["datasheet"] == f"/v1/datasheets/{items[0]['sku']}.txt"


def test_products_default_order_and_unknown_sort():
    default = get_json("/v1/products?limit=10")["products"]
    assert [p["sku"] for p in default] == sorted(p["sku"] for p in default)
    assert default[0]["sku"] == "NSC-1001"
    other = get_json("/v1/products?limit=10&sort=colour")["products"]
    assert [p["sku"] for p in other] == [p["sku"] for p in default]
    by_name = get_json("/v1/products?limit=200&sort=NAME")["products"]
    assert len(by_name) == 120
    assert [p["id"] for p in by_name] == [p["id"] for p in get_json("/v1/products?limit=200&sort=name")["products"]]
    assert [p["id"] for p in by_name] != [p["id"] for p in get_json("/v1/products?limit=200")["products"]]


def test_products_limit_is_bounded():
    assert call("GET", "/v1/products?limit=0")["status"] == 400
    assert call("GET", "/v1/products?limit=500")["status"] == 400


def test_stock_level_for_a_sku():
    lvl = get_json("/v1/stock/NSC-1001")
    assert lvl["sku"] == "NSC-1001" and lvl["name"]
    assert lvl["reorder_threshold"] == 25
    assert lvl["status"] in {"ok", "low", "out"}
    assert call("GET", "/v1/stock/NSC-0000")["status"] == 404


def test_category_image_and_datasheet():
    img = call("GET", "/images/category-03.png")
    assert img["status"] == 200 and img["type"] == "image/png"
    assert img["body"].encode("latin1").startswith(b"\x89PNG")
    sheet = call("GET", "/v1/datasheets/NSC-1001.txt")
    assert sheet["status"] == 200 and sheet["type"].startswith("text/plain")
    assert "SKU: NSC-1001" in sheet["body"] and "Supplier:" in sheet["body"]
    assert call("GET", "/images/category-99.png")["status"] == 404
    assert call("GET", "/v1/datasheets/NSC-0000.txt")["status"] == 404


def test_order_reservation_is_recorded():
    customer = str(900000 + uuid.uuid4().int % 99999)
    body = json.dumps({"lines": [{"product_id": 3, "qty": 2, "unit_price": 1250},
                                 {"product_id": 9, "qty": 1, "unit_price": 480}], "note": "x"})
    r = call("POST", "/v1/orders", body, {"Content-Type": "application/json", "X-Customer-Id": customer})
    assert r["status"] == 201, r
    res = json.loads(r["body"])
    assert res["reservation"].startswith("R-") and res["total_cents"] == 2 * 1250 + 480
    assert [(l["product_id"], l["qty"], l["unit_price"], l["line_total"]) for l in res["lines"]] == \
        [(3, 2, 1250, 2500), (9, 1, 480, 480)]
    row = psql(f"SELECT customer_id, line_count, total_cents FROM stock_reservations "
               f"WHERE reference = '{res['reservation']}'")
    assert row == f"{customer}|2|2980"


@pytest.mark.parametrize("body, status", [
    ("not json", 400),
    ('{"lines": []}', 400),
    ('{"lines": [{"product_id": 3, "qty": 0, "unit_price": 100}]}', 400),
    ('{"lines": [{"product_id": 3, "qty": -2, "unit_price": 100}]}', 400),
    ('{"lines": [{"product_id": 3, "qty": 1, "unit_price": 0}]}', 400),
    ('{"lines": [{"product_id": 3, "qty": 1.5, "unit_price": 100}]}', 400),
    ('{"lines": [{"product_id": 99999, "qty": 1, "unit_price": 100}]}', 409),
])
def test_invalid_orders_are_refused(body, status):
    r = call("POST", "/v1/orders", body, {"Content-Type": "application/json"})
    assert r["status"] == status, r


def test_orders_only_accept_post():
    assert call("GET", "/v1/orders")["status"] == 405


def test_exports_need_a_signed_link():
    for query in ("type=suppliers&period=2025-11", "type=suppliers&period=2025-11&sig=00",
                  "type=suppliers&period=2025-11&sig=" + "0" * 64):
        r = call("GET", "/v1/exports?" + query)
        assert r["status"] == 403, (query, r)


def test_unknown_paths_answer_json():
    r = call("GET", "/v2/nothing")
    assert r["status"] == 404 and json.loads(r["body"])["service"] == "inventory"


def test_grpc_reflection_lists_the_stock_service():
    # ServerReflectionRequest{list_services: ""} is field 7, an empty string.
    out = grpc("/grpc.reflection.v1.ServerReflection/ServerReflectionInfo", bytes([0x3A, 0x00]))
    assert out["status"] == "0", out
    assert "northgate.inventory.v1.Stock" in out["body"]


def test_grpc_stock_lookup():
    sku = b"NSC-1001"
    out = grpc("/northgate.inventory.v1.Stock/Lookup", bytes([0x0A, len(sku)]) + sku)
    assert out["status"] == "0", out
    name = get_json("/v1/stock/NSC-1001")["name"]
    assert "NSC-1001" in out["body"] and name in out["body"]
    missing = grpc("/northgate.inventory.v1.Stock/Lookup", bytes([0x0A, 3]) + b"zzz")
    assert missing["status"] == "5"   # NOT_FOUND


def test_shop_checkout_is_reserved_here():
    before = int(psql("SELECT count(*) FROM stock_reservations"))
    with browser() as c:
        register(c)
        assert c.post(url("/cart/items"), data={"product_id": "4", "qty": "1"}).status_code == 303
        page = c.get(url("/checkout")).text
        price = int(re.search(r'data-product="4" data-qty="1" data-price="(\d+)"', page).group(1))
        r = c.post(url("/api/checkout"), json={"lines": [{"product_id": 4, "qty": 1, "unit_price": price}]})
        assert r.status_code == 201, r.text
    deadline = time.time() + 5
    while time.time() < deadline and int(psql("SELECT count(*) FROM stock_reservations")) <= before:
        time.sleep(0.5)
    assert int(psql("SELECT count(*) FROM stock_reservations")) > before
