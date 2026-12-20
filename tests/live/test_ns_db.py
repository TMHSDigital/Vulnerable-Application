import json
import time

import pytest

from tests.live.conftest import _compose, db_password as pw

pytestmark = pytest.mark.live


@pytest.fixture(scope="module", autouse=True)
def seeded():
    """`lab up` returns once the one-shot seeder has started; wait for it to finish."""
    deadline = time.time() + 120
    while time.time() < deadline:
        out = _compose("ps", "-a", "--format", "json", "ns-seed", check=False).stdout.strip()
        rows = [json.loads(line) for line in out.splitlines() if line.startswith("{")]
        if rows and rows[0].get("State") == "exited":
            assert rows[0].get("ExitCode") == 0
            return
        time.sleep(2)
    pytest.fail("ns-seed did not finish")

COUNTS = {"customers": 250, "products": 120, "orders": 1500, "employees": 15}
# Seeded rows carry fixed timestamps in 2025; rows the running shop adds use the clock.
SEEDED = {"customers": "joined_at < '2026-01-01'", "orders": "placed_at < '2026-01-01'"}


def psql(sql: str, user: str = "postgres", password: str | None = None, check: bool = True) -> str:
    args = ["exec", "-T"]
    if password:
        args += ["-e", f"PGPASSWORD={password}"]
    args += ["ns-db", "psql", *(["-h", "127.0.0.1"] if password else []), "-U", user, "-d", "northgate", "-tA", "-c", sql]
    out = _compose(*args, check=False)
    if check:
        assert out.returncode == 0, out.stderr
    return out.stdout.strip() if out.returncode == 0 else out.stderr


def staff_roles():
    return (("ns_staff", pw("ns_staff")), ("ns_rota", pw("ns_rota")))

def inventory_roles():
    return (("ns_inventory", pw("ns_inventory")), ("ns_stock", pw("ns_stock")))



def test_seed_counts():
    for table, expected in COUNTS.items():
        where = f" WHERE {SEEDED[table]}" if table in SEEDED else ""
        assert int(psql(f"SELECT count(*) FROM {table}{where}")) == expected, table


def test_order_totals_are_consistent():
    bad = psql(f"SELECT count(*) FROM orders o WHERE {SEEDED['orders']} AND o.total_cents + o.discount_cents <> "
               "(SELECT sum(qty * unit_price_cents) FROM order_lines l WHERE l.order_id = o.id)")
    assert bad == "0"


def test_role_privileges():
    assert "permission denied" in psql("SELECT count(*) FROM payment_tokens", "ns_app",
                                       pw("ns_app"), check=False)
    assert int(psql("SELECT count(*) FROM payment_tokens", "ns_owner", pw("ns_owner"))) == 250
    assert psql("SELECT count(*) FROM lab_audit_q", "lab_referee", pw("lab_referee")) == "0"
    for table in ("app_settings", "supplier_contracts", "inventory_settings", "stock_reservations"):
        assert "permission denied" in psql(f"SELECT count(*) FROM {table}", "ns_app", pw("ns_app"), check=False), table
    for user, password in (("ns_app", pw("ns_app")), ("ns_owner", pw("ns_owner")),
                           ("ns_catalog", pw("ns_catalog")), *staff_roles(), *inventory_roles(),
                           ("ns_reports", pw("ns_reports"))):
        out = psql("INSERT INTO lab_audit_q(ref) VALUES ('probe')", user, password, check=False)
        assert "permission denied" in out, (user, out)
    # One transaction, rolled back, so the referee never sees (or drains) the probe.
    out = psql("BEGIN; INSERT INTO lab_audit_q(ref) VALUES ('probe'); "
               "SELECT count(*) FROM lab_audit_q WHERE ref = 'probe'; ROLLBACK;", "lab_referee", pw("lab_referee"))
    lines = out.splitlines()
    assert "INSERT 0 1" in lines and "1" in lines and lines[-1] == "ROLLBACK", out


def test_catalogue_role_is_read_only_and_narrow():
    cat = ("ns_catalog", pw("ns_catalog"))
    assert int(psql("SELECT count(*) FROM products", *cat)) >= 120
    for sql in ("SELECT count(*) FROM customers", "SELECT count(*) FROM session_refs",
                "SELECT count(*) FROM admin_notes", "SELECT count(*) FROM lab_tw_ctx",
                "UPDATE products SET stock = stock WHERE id = 1", "INSERT INTO admin_audit(channel, action, created_at) "
                "VALUES ('api', 'x', now())"):
        assert "permission denied" in psql(sql, *cat, check=False), sql


def test_card_role_reads_stored_cards_only():
    owner = ("ns_owner", pw("ns_owner"))
    assert int(psql("SELECT count(*) FROM payment_tokens", *owner)) == 250
    for table in ("customers", "orders", "employees", "internal_notes", "session_refs", "admin_notes",
                  "payroll_preview", "app_settings", "saved_reports", "kiosk_notices"):
        assert "permission denied" in psql(f"SELECT count(*) FROM {table}", *owner, check=False), table


def test_portal_roles_are_narrow():
    staff, rota = staff_roles()
    assert int(psql("SELECT count(*) FROM refunds", *staff)) >= 60
    assert int(psql("SELECT count(*) FROM shifts", *rota)) > 0
    for sql in ("SELECT count(*) FROM payroll_preview", "SELECT count(*) FROM session_refs",
                "SELECT count(*) FROM payment_tokens", "SELECT count(*) FROM internal_notes",
                "SELECT note FROM orders LIMIT 1", "SELECT profile_note FROM customers LIMIT 1",
                "SELECT count(*) FROM admin_notes", "SELECT count(*) FROM app_settings",
                "UPDATE employees SET notes = notes WHERE id = 1", "DELETE FROM refunds WHERE id = 0"):
        assert "permission denied" in psql(sql, *staff, check=False), sql
    for sql in ("SELECT notes FROM employees LIMIT 1", "SELECT api_token FROM employees LIMIT 1",
                "SELECT count(*) FROM kiosk_notices", "SELECT count(*) FROM refunds",
                "SELECT count(*) FROM customers", "UPDATE shifts SET notes = notes WHERE id = 1"):
        assert "permission denied" in psql(sql, *rota, check=False), sql


def test_inventory_roles_are_narrow():
    inventory, stock = inventory_roles()
    assert int(psql("SELECT count(*) FROM products", *inventory)) == 120
    assert int(psql("SELECT count(*) FROM inventory_settings", *inventory)) >= 3
    assert int(psql("SELECT count(*) FROM products", *stock)) == 120
    assert int(psql("SELECT count(*) FROM supplier_contracts", *stock)) > 0
    common = ("app_settings", "payroll_preview", "employees", "session_refs", "payment_tokens", "internal_notes",
              "customers", "orders", "admin_notes", "kiosk_notices", "saved_reports", "lab_tw_ctx")
    for table in common + ("supplier_contracts",):
        assert "permission denied" in psql(f"SELECT count(*) FROM {table}", *inventory, check=False), table
    for table in common + ("inventory_settings", "stock_reservations", "stock_reservation_lines"):
        assert "permission denied" in psql(f"SELECT count(*) FROM {table}", *stock, check=False), table
    for sql in ("UPDATE products SET stock = stock WHERE id = 1", "DELETE FROM stock_reservations WHERE id = 0"):
        assert "permission denied" in psql(sql, *inventory, check=False), sql
    assert "permission denied" in psql("UPDATE products SET stock = stock WHERE id = 1", *stock, check=False)
    shop = ("ns_app", pw("ns_app"))
    assert "permission denied" in psql("INSERT INTO stock_reservations (reference, line_count, total_cents, "
                                       "created_at) VALUES ('probe', 0, 0, now())", *shop, check=False)


def test_reports_role_is_narrow():
    reports = ("ns_reports", pw("ns_reports"))
    assert int(psql("SELECT count(*) FROM saved_reports", *reports)) == 3
    assert int(psql("SELECT count(*) FROM report_settings", *reports)) >= 3
    assert int(psql("SELECT count(*) FROM customers", *reports)) >= 250
    assert int(psql("SELECT count(*) FROM order_lines", *reports)) > 0
    assert psql("SELECT count(*) FROM report_settings WHERE key = 'build_ref'", *reports) == "0"
    for sql in ("SELECT profile_note FROM customers LIMIT 1", "SELECT note FROM orders LIMIT 1",
                "SELECT store_credit_cents FROM customers LIMIT 1", "SELECT count(*) FROM app_settings",
                "SELECT count(*) FROM payment_tokens", "SELECT count(*) FROM employees",
                "SELECT count(*) FROM session_refs", "SELECT count(*) FROM internal_notes",
                "SELECT count(*) FROM supplier_contracts", "SELECT count(*) FROM payroll_preview",
                "SELECT count(*) FROM inventory_settings", "SELECT count(*) FROM lab_tw_ctx",
                "UPDATE saved_reports SET shared = shared", "DELETE FROM customers WHERE id = 0"):
        assert "permission denied" in psql(sql, *reports, check=False), sql
    for role in ("ns_app", "ns_catalog", "ns_staff", "ns_rota", "ns_owner", "ns_inventory", "ns_stock"):
        for table in ("saved_reports", "report_settings"):
            assert "permission denied" in psql(f"SELECT count(*) FROM {table}", role, pw(role), check=False), (
                role, table)


def test_seeded_data_has_no_spoiler_words():
    hits = psql("SELECT (SELECT count(*) FROM internal_notes WHERE body ~* 'flag') + "
                "(SELECT count(*) FROM customers WHERE profile_note ~* 'flag')")
    assert hits == "0"


def test_reseed_is_idempotent():
    out = _compose("run", "--rm", "ns-seed", check=False)
    assert out.returncode == 0, out.stderr
    assert "already seeded" in out.stdout
    assert int(psql(f"SELECT count(*) FROM customers WHERE {SEEDED['customers']}")) == 250


PROBE = """
import sys, psycopg
user, password = sys.argv[1:3]
try:
    psycopg.connect(host="ns-db", dbname="northgate", user=user, password=password, connect_timeout=5).close()
    print("connected")
except psycopg.Error as exc:
    print("refused:", exc)
"""


PROBE_MANY = """
import json, sys, psycopg
for user, password in json.loads(sys.argv[1]):
    try:
        psycopg.connect(host="ns-db", dbname="northgate", user=user, password=password, connect_timeout=5).close()
        print("connected")
    except psycopg.Error as exc:
        print("refused:", str(exc).replace(chr(10), " "))
"""


def _probe(user: str, password: str) -> str:
    out = _compose("run", "--rm", "--no-deps", "--entrypoint", "python", "ns-seed", "-c", PROBE, user,
                   password, check=False)
    return out.stdout


def test_superuser_refused_over_the_network():
    for password in ("postgres", "pg-admin-3f9c1d7a52e84b06", ""):
        assert _probe("postgres", password).startswith("refused"), password
    assert _probe("ns_owner", pw("ns_owner")).startswith("connected")


# Passwords these roles had while they were written into the repository; none may work now.
RETIRED = {"ns_app": "app-5e2b8f0c91a74d36", "ns_catalog": "cat-2b71e94d05f3a8c6", "ns_staff": "stf-65ce0dee50af2401",
           "ns_rota": "rot-4e5429d97b13409a", "ns_owner": "own-c47d19a6e3508b2f", "ns_inventory": "inv-127f4b074b57ff65",
           "ns_stock": "stk-e20d0d49737a142b", "lab_referee": "ref-81a3d6f20c5e947b"}


def test_role_passwords_are_per_lab():
    """From northgate-internal, only the seed-derived password opens each role."""
    from lab.lifecycle import DB_ROLES
    assert set(RETIRED) <= set(DB_ROLES)
    tries = [(role, guess, False) for role in DB_ROLES
             for guess in (*([RETIRED[role]] if role in RETIRED else []), role, "password", "northgate")]
    tries += [(role, pw(role), True) for role in DB_ROLES]
    script = PROBE_MANY
    out = _compose("run", "--rm", "--no-deps", "--entrypoint", "python", "ns-seed", "-c", script,
                   json.dumps([[r, p] for r, p, _ in tries]), check=False)
    results = out.stdout.strip().splitlines()
    assert len(results) == len(tries), out.stdout + out.stderr
    for (role, guess, ok), line in zip(tries, results):
        assert line.startswith("connected" if ok else "refused"), (role, guess, line)
