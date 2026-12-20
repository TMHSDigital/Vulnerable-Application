"""Northgate Supply Co. seed data.

`build(flags)` is a pure function of its argument: the same flags give byte-identical output,
and no wall-clock value is ever used. `flags` is `{service: {slot: value}}` exactly as
`runtime/flags/<service>.json` holds it. A slot without a value gets ordinary filler.

File keys are `"<volume>:<path>"`, where `<volume>` is staff, inventory, reports or shop and
`<path>` is the absolute path inside that service's named volume (`ng-<volume>-data`).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from seed import common
import hashlib
import hmac
import re

from seed.common import day, rng, ts
from seed.common import insert as _insert

N_CUSTOMERS = 250
N_PRODUCTS = 120
N_ORDERS = 1500
N_EMPLOYEES = 15

# The portal's database password before it moved to the environment.
STAFF_OLD_PASSWORD = "Depot-2023-staff"

# Accounts the simulated people sign in with. Their passwords are per-seed values passed in by
# `lab up` (see lab.lifecycle.persona_password); none is stored here.
PERSONAS: dict[str, dict[str, str]] = {
    "staff": {"username": "dana", "email": "dana@northgate.test"},
    "owner": {"username": "admin", "email": "admin@northgate.test"},
    "inbox": {"username": "owner", "email": "owner@northgate.test"},
}

SLOTS: dict[str, tuple[str, ...]] = {
    "shop": tuple(f"slot-shop-{i:02d}" for i in range(1, 12) if i != 10),
    "staff": tuple(f"slot-staff-{i:02d}" for i in range(1, 9)),
    "inventory-api": tuple(f"slot-inventory-api-{i:02d}" for i in range(1, 5)),
    "reports": tuple(f"slot-reports-{i:02d}" for i in range(1, 5)),
    "ns-db": ("slot-ns-db-01",),
}

TABLES = (
    "customers", "users", "products", "reviews", "coupons", "gift_cards", "orders", "order_lines",
    "gift_card_redemptions", "employees", "refunds", "shifts", "payroll_preview", "payment_tokens",
    "supplier_contracts", "internal_notes", "contact_messages", "loyalty_perks", "staff_perks",
    "kiosk_notices", "admin_notes", "session_refs", "app_settings", "saved_reports",
    "carts", "order_coupons", "password_resets", "wishlist_items", "csp_reports", "admin_audit",
    "refund_lines", "refund_events", "remember_tokens", "stock_reservations", "stock_reservation_lines",
)

WRITABLE_DIRS = ("staff:/www/files", "staff:/www/photos", "staff:/shared", "reports:/templates")
# Directories readable by one account only (uid = gid; 0 is root): mode 0700, files 0400.
PRIVATE_DIRS: dict[str, int] = {"staff:/srv/ops": 2001, "inventory:/exports": 0}


@dataclass
class SeedPlan:
    sql: list[str]
    files: dict[str, bytes]
    writable_dirs: tuple[str, ...] = field(default=WRITABLE_DIRS)
    private_dirs: dict[str, int] = field(default_factory=lambda: dict(PRIVATE_DIRS))
    tables: dict[str, tuple[list[str], list[tuple]]] = field(default_factory=dict)


# Where each slot's value lands: ("db", table, row id, column), ("file", "<volume>:<path>") or
# ("git", "<volume>:<root>", commit index (0 = oldest), path in tree).
PLACEMENTS: dict[str, tuple] = {
    "slot-shop-01": ("db", "internal_notes", 17, "body"),
    "slot-shop-02": ("file", "shop:/data/shop.env"),
    "slot-shop-03": ("db", "session_refs", 1, "ref"),
    "slot-shop-04": ("db", "orders", 1042, "note"),
    "slot-shop-05": ("db", "customers", 2, "profile_note"),
    "slot-shop-06": ("db", "staff_perks", 4, "code"),
    "slot-shop-07": ("db", "loyalty_perks", 8, "detail"),
    "slot-shop-08": ("db", "customers", 1, "profile_note"),
    "slot-shop-09": ("db", "session_refs", 2, "ref"),
    "slot-shop-11": ("db", "admin_notes", 4, "body"),
    "slot-staff-01": ("db", "kiosk_notices", 3, "body"),
    "slot-staff-02": ("file", "staff:/www/uploads/2023-stock-count.txt"),
    "slot-staff-03": ("file", "staff:/srv/ops/maintenance-window.txt"),
    "slot-staff-04": ("file", "staff:/etc/northgate/staff.ini"),
    "slot-staff-05": ("db", "employees", 3, "notes"),
    "slot-staff-06": ("file", "staff:/srv/ops/release-notes.txt"),
    "slot-staff-07": ("db", "payroll_preview", 22, "memo"),
    "slot-staff-08": ("git", "staff:/www", 0, "config/database.php"),
    "slot-inventory-api-01": ("db", "app_settings", 3, "value"),
    "slot-inventory-api-02": ("file", "inventory:/private/vendor-notes.txt"),
    "slot-inventory-api-03": ("db", "supplier_contracts", 9, "terms"),
    "slot-inventory-api-04": ("file", "inventory:/exports/payroll.csv"),
    "slot-reports-01": ("file", "reports:/conf/reports.ini"),
    "slot-reports-02": ("file", "reports:/conf/scheduler.ini"),
    "slot-reports-03": ("db", "app_settings", 6, "value"),
    "slot-reports-04": ("db", "saved_reports", 3, "body"),
    "slot-ns-db-01": ("db", "payment_tokens", 87, "token"),
}

FLAG_SHAPE = re.compile(r"^LAB\{[0-9a-f]{24}\}$")


class _Secret:
    """Per-lab values for everything seeded that works as a credential.

    `key` comes from `lab up` (NS_SEED_SECRET), so these values change with every lab seed. The fixed
    content generator is still drawn from at the same points, so the rest of the data does not move.
    """

    def __init__(self, key: str):
        self.key = key.encode("utf-8")

    def hex(self, name: str, nbytes: int, r=None) -> str:
        drawn = r.randbytes(nbytes) if r is not None else b""
        return hmac.new(self.key, name.encode("utf-8") + b"\x00" + drawn, hashlib.sha256).digest()[:nbytes].hex()


class _Slots:
    """Resolves a slot to its flag, or to per-lab filler when there is none."""

    def __init__(self, flags: dict[str, dict[str, str]], secret: _Secret | None = None):
        self.secret = secret or _Secret("")
        known = {slot for slots in SLOTS.values() for slot in slots}
        for mapping in (flags or {}).values():
            for slot, value in mapping.items():
                if not isinstance(value, str) or not FLAG_SHAPE.fullmatch(value):
                    raise ValueError(f"value for {slot} is not a well-formed flag")
        self.values = {slot: str(value) for mapping in (flags or {}).values()
                       for slot, value in mapping.items() if slot in known and value}

    def __call__(self, slot: str) -> str:
        return self.values.get(slot) or self.secret.hex("filler:" + slot, 12)


FIRST = ["Ada", "Bram", "Celia", "Darius", "Elena", "Felix", "Greta", "Hugo", "Iris", "Jonas", "Kira",
         "Leon", "Mira", "Nolan", "Opal", "Pavel", "Quinn", "Rosa", "Silas", "Tessa", "Ulric", "Vera",
         "Wade", "Ximena", "Yusuf", "Zara", "Alma", "Boris", "Clara", "Dmitri", "Esme", "Farid", "Gwen",
         "Hector", "Ines", "Jamal", "Katya", "Liam", "Maeve", "Nico", "Orla", "Percy", "Ravi", "Sana",
         "Tobias", "Una", "Viktor", "Wren", "Yara", "Zeke"]
LAST = ["Abara", "Brennan", "Castellanos", "Dubois", "Eriksen", "Farrow", "Grayson", "Holloway",
        "Ivanov", "Jankowski", "Kowalczyk", "Lindqvist", "Moreau", "Novak", "Okonkwo", "Petrov",
        "Quarles", "Rinaldi", "Sorensen", "Tanaka", "Underhill", "Vasquez", "Whitmore", "Xiang",
        "Yilmaz", "Zielinski", "Ashby", "Beaumont", "Carrow", "Delacroix", "Embry", "Fontaine",
        "Galloway", "Hartwell", "Iverson", "Jarrett", "Kessler", "Lombardi", "Mercer", "Nakamura"]
CITIES = ["Ashford", "Brookhaven", "Cedar Falls", "Dunmore", "Eastbrook", "Fairview", "Glenwood",
          "Harborside", "Ironwood", "Juniper Bay", "Kingsport", "Lakemont", "Millbrook", "Northfield",
          "Oakridge", "Pinecrest", "Quarry Hill", "Riverton", "Stonebridge", "Thornbury"]
MAIL_DOMAINS = ["postbox.test", "harbormail.test", "netcourier.test", "quillpost.test"]
TIERS = ["bronze", "silver", "gold", "platinum"]

# category -> (nouns, variants, price range in cents)
CATALOGUE = {
    "Fasteners": (["Hex Bolt", "Wood Screw", "Carriage Bolt", "Lock Nut", "Flat Washer"],
                  ["Box of 100", "Box of 500"], (480, 2400)),
    "Hand Tools": (["Claw Hammer", "Adjustable Wrench", "Combination Pliers", "Utility Knife", "Tape Measure"],
                   ["Standard", "Pro Grade"], (900, 5200)),
    "Power Tools": (["Cordless Drill", "Orbital Sander", "Circular Saw", "Angle Grinder", "Heat Gun"],
                    ["18V Kit", "Body Only"], (4900, 21900)),
    "Safety": (["Work Gloves", "Safety Glasses", "Hearing Protection", "Dust Mask", "Hard Hat"],
               ["Single", "Pack of 10"], (600, 3800)),
    "Plumbing": (["Copper Elbow", "Ball Valve", "PTFE Tape", "Pipe Cutter", "Compression Fitting"],
                 ["15 mm", "22 mm"], (350, 4200)),
    "Electrical": (["Cable Clip", "Junction Box", "Wire Stripper", "Terminal Block", "Voltage Tester"],
                   ["Standard", "Heavy Duty"], (400, 3900)),
    "Paint": (["Interior Emulsion", "Exterior Masonry", "Wood Primer", "Gloss Enamel", "Roller Set"],
              ["1 L", "5 L"], (800, 6400)),
    "Garden": (["Pruning Shears", "Garden Trowel", "Hose Reel", "Wheelbarrow", "Soil Sieve"],
               ["Standard", "Deluxe"], (1100, 8900)),
    "Storage": (["Plastic Crate", "Steel Shelf Unit", "Parts Organiser", "Tool Chest", "Wall Hooks"],
                ["Small", "Large"], (700, 9400)),
    "Adhesives": (["Wood Glue", "Construction Adhesive", "Silicone Sealant", "Epoxy Putty", "Masking Tape"],
                  ["Single", "Trade Pack"], (300, 2600)),
    "Lighting": (["LED Bulb", "Work Light", "Headlamp", "Floodlight", "Torch"],
                 ["Warm", "Daylight"], (500, 7800)),
    "Workwear": (["Overalls", "Steel Toe Boots", "Hi-Vis Vest", "Knee Pads", "Waterproof Jacket"],
                 ["Medium", "Large"], (1200, 9600)),
}

SUPPLIERS = ["Corbel & Rowe Industrial", "Tamarack Fasteners", "Halverson Tool Works", "Brightwater Safety",
              "Pellman Plumbing Supply", "Kestrel Electrical", "Fenwick Coatings", "Larkspur Garden Goods",
              "Ostrander Storage Systems", "Marlow Adhesives", "Quillon Lighting", "Draycott Workwear",
              "Sable Ridge Logistics", "Windmere Packaging"]

REVIEW_TITLES = ["Does the job", "Solid value", "Better than expected", "Arrived quickly", "Decent quality",
                 "Fine for the price", "Would buy again", "Not quite what I hoped", "Great for the workshop",
                 "Reliable"]
REVIEW_BODIES = [
    "Used it all weekend and it held up well.",
    "Packaging was tidy and the item matched the description.",
    "A little heavier than I expected but sturdy.",
    "Bought two, one for the garage and one for the van.",
    "Instructions could be clearer, otherwise no complaints.",
    "Good finish and fair price compared with the big sheds.",
    "Took a few days longer to arrive but worth the wait.",
    "Does exactly what it says. Nothing fancy.",
    "My second order of this. Consistent quality.",
    "Fits my existing setup without any fuss.",
]
ORDER_NOTES = ["Leave with the neighbour if out.", "Please ring the bell twice.", "Gate code is on the fence.",
               "Deliver before noon if possible.", "Call on arrival.", "Back door is the easiest access."]
MESSAGE_SUBJECTS = ["Where is my order?", "Question about bulk pricing", "Damaged item on arrival",
                    "Can I change my delivery address?", "Invoice copy please", "Product availability",
                    "Return a faulty item", "Trade account enquiry"]
MESSAGE_BODIES = [
    "Hello, I ordered last week and have not had a dispatch email yet. Could you check?",
    "We are a small building firm and would like to know if you offer trade discounts.",
    "The box arrived crushed and one of the items is cracked. Photos available.",
    "I need to move my delivery to my office address. Is that still possible?",
    "Could you send a PDF invoice for my last order? Our accounts team needs it.",
    "Is the item in stock at the Ashford depot or only online?",
    "The unit stopped working after two uses. What is the returns process?",
    "Please can someone call me about opening a trade account.",
]

STAFF_ROSTER = [
    # username, display name, job title
    ("dana", "Dana Whitlock", "Customer Support Lead"),
    ("kiosk", "Front Counter Kiosk", "Shared Terminal"),
    ("pnair", "Priya Nair", "Store Manager"),
    ("tbrandt", "Tomas Brandt", "Warehouse Lead"),
    ("lokafor", "Lena Okafor", "Accounts Clerk"),
    ("mrivera", "Mateo Rivera", "Picker"),
    ("hsato", "Hana Sato", "Packer"),
    ("cduval", "Camille Duval", "Buyer"),
    ("ebellamy", "Everett Bellamy", "Delivery Driver"),
    ("fkhan", "Farah Khan", "Returns Clerk"),
    ("gmoss", "Gideon Moss", "Picker"),
    ("ilarsen", "Ingrid Larsen", "Inventory Analyst"),
    ("jquinn", "Jules Quinn", "Delivery Driver"),
    ("kabara", "Kofi Abara", "Packer"),
    ("nvarga", "Nora Varga", "Payroll Administrator"),
]
STATIONS = ["Front counter", "Pick floor", "Packing bench", "Dispatch bay", "Returns desk", "Office"]


def _flag_note(template: str, value: str) -> str:
    return template.format(v=value)


def _persona_hash(passwords: dict[str, str], name: str) -> str:
    """Hash of a persona's password, or a hash nothing matches when no password was given."""
    if passwords.get(name):
        return common.password_hash(passwords[name], name)
    return common.locked_hash(name)


def _people_rows(r, slots: _Slots, passwords: dict[str, str]):
    customers: list[tuple] = []
    users: list[tuple] = []
    used_emails: set[str] = set()
    usernames: set[str] = set()
    inbox = PERSONAS["inbox"]

    def add(cid, email, name, city, tier, note, joined, username, pw_hash):
        customers.append((cid, email, name, f"555-01{r.randrange(100, 999)}", city, tier, note, ts(joined)))
        users.append((cid, cid, username, email, pw_hash, "customer", ts(joined)))
        used_emails.add(email)
        usernames.add(username)

    add(1, inbox["email"], "Edmund Hartigan", "Ashford", "gold",
        _flag_note("Pickup authorisation phrase: {v}", slots("slot-shop-08")), 86400 * 9,
        inbox["username"], _persona_hash(passwords, "inbox"))
    add(2, "marisol.quintero@postbox.test", "Marisol Quintero", "Riverton", "silver",
        _flag_note("Trade reference: {v}", slots("slot-shop-05")), 86400 * 21,
        "marisol", common.password_hash("sunshine123", "marisol"))
    for cid in range(3, N_CUSTOMERS + 1):
        first, last = r.choice(FIRST), r.choice(LAST)
        email = f"{first.lower()}.{last.lower()}@{r.choice(MAIL_DOMAINS)}"
        if email in used_emails:
            email = f"{first.lower()}.{last.lower()}{cid}@{r.choice(MAIL_DOMAINS)}"
        username = f"{first.lower()}{last[:1].lower()}{r.randrange(10, 99)}"
        while username in usernames or username in ("marisol", "owner", "admin"):
            username += str(r.randrange(0, 9))
        add(cid, email, f"{first} {last}", r.choice(CITIES), r.choices(TIERS, [50, 28, 16, 6])[0], None,
            r.randrange(0, 86400 * 330), username, common.opaque_hash(r))
    admin = PERSONAS["owner"]
    users.append((N_CUSTOMERS + 1, None, admin["username"], admin["email"],
                  _persona_hash(passwords, "owner"), "admin", ts(86400 * 2)))
    return customers, users


def _products(r):
    rows = []
    pid = 0
    for category, (nouns, variants, (low, high)) in CATALOGUE.items():
        for noun in nouns:
            base = r.randrange(low, high)
            for variant in variants:
                pid += 1
                price = base + (r.randrange(100, 900) if variant == variants[1] else 0)
                supplier = SUPPLIERS[(pid + len(category)) % len(SUPPLIERS)]
                rows.append((pid, f"NSC-{1000 + pid}", f"{noun} ({variant})", category,
                             f"{noun}, {variant.lower()}. Stocked for trade and home use.",
                             price, r.randrange(0, 400), supplier))
    assert len(rows) == N_PRODUCTS
    return rows


def _orders(r, products):
    price = {p[0]: p[5] for p in products}
    orders, lines = [], []
    times = sorted(r.randrange(86400, 86400 * 360) for _ in range(N_ORDERS))
    line_id = 0
    coupons = ["SPRING10", "WELCOME5", "TRADE15"]
    for oid, placed in enumerate(times, start=1):
        customer = r.randrange(1, N_CUSTOMERS + 1)
        subtotal = 0
        for _ in range(r.choices([1, 2, 3, 4, 5], [30, 30, 20, 12, 8])[0]):
            line_id += 1
            product = r.randrange(1, N_PRODUCTS + 1)
            qty = r.choices([1, 2, 3, 4, 6], [50, 25, 12, 8, 5])[0]
            lines.append((line_id, oid, product, qty, price[product]))
            subtotal += qty * price[product]
        coupon = r.choice(coupons) if r.random() < 0.08 else None
        discount = subtotal * {"SPRING10": 10, "WELCOME5": 5, "TRADE15": 15}[coupon] // 100 if coupon else 0
        status = r.choices(["delivered", "shipped", "processing", "cancelled"], [74, 10, 9, 7])[0]
        note = r.choice(ORDER_NOTES) if r.random() < 0.12 else None
        orders.append([oid, customer, status, r.choice(CITIES), coupon, discount, subtotal - discount,
                       note, ts(placed)])
    return orders, lines


# Token digests carried over from the depot's previous token store. The tokens they were issued for are
# not on record anywhere; every other account gets a per-lab token from `lab up` (NS_API_TOKENS).
KEPT_TOKEN_DIGESTS = {"pnair": "0e447102196845821932324625792688"}
API_TOKEN_HOLDERS = tuple(u for u, _, _ in STAFF_ROSTER if u not in KEPT_TOKEN_DIGESTS)


def _digest(text: str) -> str:
    return hashlib.md5(text.encode(), usedforsecurity=False).hexdigest()


def _employees(r, slots: _Slots, passwords: dict[str, str], api_tokens: dict[str, str]):
    rows = []
    for eid, (username, name, title) in enumerate(STAFF_ROSTER, start=1):
        if username == "dana":
            pw = _persona_hash(passwords, "staff")
            email = PERSONAS["staff"]["email"]
        elif username == "kiosk":
            pw, email = common.password_hash("kiosk", "kiosk"), "counter@northgate.test"
        else:
            pw, email = common.opaque_hash(r), f"{username}@northgate.test"
        if username in KEPT_TOKEN_DIGESTS:
            token = KEPT_TOKEN_DIGESTS[username]
        else:
            token = _digest(api_tokens[username]) if api_tokens.get(username) else None
        notes = None
        if username == "pnair":
            notes = _flag_note("Safe combination handover: {v}", slots("slot-staff-05"))
        rows.append((eid, username, name, email, title, pw, token, notes, day(r.randrange(-1500, 300))))
    assert len(rows) == N_EMPLOYEES
    return rows


def build(flags: dict[str, dict[str, str]], passwords: dict[str, str] | None = None,
          api_tokens: dict[str, str] | None = None, secret: str = "") -> SeedPlan:
    """`passwords` is {persona name: password}; a persona without one gets an account nobody can sign in to.

    `api_tokens` is {staff username: API token}; an account without one has no API access. `secret` is the
    per-lab key mixed into every other seeded value that works as a credential (references, codes, tokens).
    """
    passwords = dict(passwords or {})
    api_tokens = dict(api_tokens or {})
    sec = _Secret(secret)
    slots = _Slots(flags, sec)
    r = rng("data")
    sql: list[str] = ["TRUNCATE " + ", ".join(TABLES) + " RESTART IDENTITY CASCADE"]
    tables: dict[str, tuple[list[str], list[tuple]]] = {}

    def insert(table, columns, rows):
        rows = [tuple(row) for row in rows]
        tables[table] = (list(columns), rows)
        return _insert(table, columns, rows)

    customers, users = _people_rows(r, slots, passwords)
    products = _products(r)
    orders, lines = _orders(r, products)
    employees = _employees(r, slots, passwords, api_tokens)

    # An order of an ordinary customer whose delivery note carries a reference.
    placed = orders[1041]
    placed[1] = 143
    placed[7] = _flag_note("Parcel locker code {v}, thanks.", slots("slot-shop-04"))

    sql += insert("customers", ["id", "email", "full_name", "phone", "city", "loyalty_tier", "profile_note",
                                "joined_at"], customers)
    sql += insert("users", ["id", "customer_id", "username", "email", "password_hash", "role", "created_at"],
                  users)
    sql += insert("products", ["id", "sku", "name", "category", "description", "price_cents", "stock",
                               "supplier"], products)

    reviews = []
    for rid in range(1, 361):
        status = "pending" if r.random() < 0.1 else "published"
        reviews.append((rid, r.randrange(1, N_PRODUCTS + 1), r.randrange(1, N_CUSTOMERS + 1),
                        r.choices([1, 2, 3, 4, 5], [4, 6, 15, 35, 40])[0], r.choice(REVIEW_TITLES),
                        r.choice(REVIEW_BODIES), status, ts(r.randrange(86400 * 5, 86400 * 360))))
    sql += insert("reviews", ["id", "product_id", "customer_id", "rating", "title", "body", "status",
                              "created_at"], reviews)

    coupons = [(1, "SPRING10", 10, 500, True, day(200)), (2, "WELCOME5", 5, None, True, None),
               (3, "TRADE15", 15, 200, True, day(330)), (4, "AUTUMN8", 8, 300, False, day(-40)),
               (5, "FREESHIP", 0, 1000, True, day(300)), (6, "BULK20", 20, 50, True, day(250))]
    sql += insert("coupons", ["id", "code", "percent_off", "max_uses", "active", "ends_on"], coupons)

    cards, redemptions = [], []
    for cid in range(1, 41):
        initial = r.choice([2500, 5000, 7500, 10000, 15000, 20000])
        cards.append([cid, f"GC-{sec.hex(f'card:{cid}:a', 2, r).upper()}-{sec.hex(f'card:{cid}:b', 2, r).upper()}",
                      initial, initial, ts(r.randrange(86400, 86400 * 300))])
    delivered = [o for o in orders if o[2] == "delivered"]
    for rid in range(1, 26):
        card = r.choice(cards)
        amount = min(card[3], r.choice([500, 1000, 1500, 2500]))
        if amount <= 0:
            continue
        card[3] -= amount
        order = r.choice(delivered)
        redemptions.append((len(redemptions) + 1, card[0], order[0], amount, order[8]))
    sql += insert("gift_cards", ["id", "code", "initial_cents", "balance_cents", "issued_at"],
                  [tuple(c) for c in cards])

    sql += insert("orders", ["id", "customer_id", "status", "shipping_city", "coupon_code", "discount_cents",
                             "total_cents", "note", "placed_at"], [tuple(o) for o in orders])
    sql += insert("order_lines", ["id", "order_id", "product_id", "qty", "unit_price_cents"], lines)
    sql += insert("gift_card_redemptions", ["id", "gift_card_id", "order_id", "amount_cents", "redeemed_at"],
                  redemptions)
    sql += insert("employees", ["id", "username", "display_name", "email", "job_title", "password_hash",
                                "api_token", "notes", "hired_on"], employees)

    refunds = []
    for rid, order in enumerate(r.sample(delivered, 60), start=1):
        amount = r.randrange(300, max(400, order[6] // 2))
        refunds.append((rid, order[0], min(amount, order[6]), r.choice(["Damaged on arrival", "Wrong item",
                        "Changed mind", "Faulty", "Late delivery"]),
                        r.choices(["approved", "pending", "rejected"], [55, 30, 15])[0],
                        r.choice([1, 3, 6, 10]), ts(r.randrange(86400 * 20, 86400 * 360))))
    sql += insert("refunds", ["id", "order_id", "amount_cents", "reason", "status", "requested_by",
                              "created_at"], refunds)

    shifts, sid = [], 0
    for eid in range(1, N_EMPLOYEES + 1):
        for week_day in range(0, 42):
            if r.random() < 0.62:
                sid += 1
                start = r.choice([6, 7, 8, 9, 12])
                shifts.append((sid, eid, day(300 + week_day), f"{start:02d}:00", f"{start + 8:02d}:00",
                               r.choice(STATIONS), None))
    sql += insert("shifts", ["id", "employee_id", "shift_date", "starts_at", "ends_at", "station", "notes"],
                  shifts)

    payroll, pid = [], 0
    memo_ref = slots("slot-staff-07")
    for eid in range(1, N_EMPLOYEES + 1):
        for period in ("2025-10", "2025-11"):
            pid += 1
            gross = r.randrange(210000, 480000)
            deductions = gross * r.randrange(18, 27) // 100
            memo = _flag_note("Adjustment authorised, ref {v}", memo_ref) if (eid, period) == (11, "2025-11") \
                else r.choice([None, None, "Overtime included", "Holiday accrual", "Uniform deduction"])
            payroll.append((pid, eid, period, gross, deductions, gross - deductions, memo))
    sql += insert("payroll_preview", ["id", "employee_id", "period", "gross_cents", "deductions_cents",
                                      "net_cents", "memo"], payroll)

    tokens = []
    tok_ref = slots("slot-ns-db-01")
    for cid in range(1, N_CUSTOMERS + 1):
        token = f"pm_{sec.hex(f'card-token:{cid}', 12, r)}"
        if cid == 87:
            token = tok_ref if "slot-ns-db-01" in slots.values else f"pm_{tok_ref}"
        tokens.append((cid, cid, token, r.choice(["visa", "mastercard", "amex"]),
                       f"{r.randrange(0, 9999):04d}", f"{r.randrange(1, 13):02d}/{r.randrange(27, 31)}",
                       ts(r.randrange(86400, 86400 * 330))))
    sql += insert("payment_tokens", ["id", "customer_id", "token", "brand", "last4", "expires", "created_at"],
                  tokens)

    contracts = []
    for cid, supplier in enumerate(SUPPLIERS, start=1):
        category = list(CATALOGUE)[(cid - 1) % len(CATALOGUE)]
        terms = f"Net 30. Volume rebate above {r.randrange(5, 40) * 100} units per quarter."
        if cid == 9:
            terms += _flag_note(" Portal access reference {v}.", slots("slot-inventory-api-03"))
        contracts.append((cid, supplier, category, r.randrange(120, 3200),
                          f"accounts@{supplier.split()[0].lower().strip(',')}.test", day(r.randrange(60, 600)),
                          terms))
    sql += insert("supplier_contracts", ["id", "supplier", "category", "unit_cost_cents", "contact_email",
                                         "renews_on", "terms"], contracts)

    topics = ["Stock take schedule", "Delivery van service", "Supplier price review", "Holiday rota",
              "Returns backlog", "Depot alarm contractor", "Seasonal hiring", "Shelf audit"]
    notes = []
    for nid in range(1, 31):
        author = r.choice(STAFF_ROSTER)[1]
        body = r.choice(["Reviewed with the team.", "Waiting on a supplier reply.", "Follow up next week.",
                         "Agreed with the store manager.",
                         f"Contractor access code {r.randbytes(12).hex()}, valid until further notice.",
                         f"Engineer visit booked, reference {r.randbytes(12).hex()}.",
                         f"Spare key cabinet code {r.randbytes(12).hex()}."])
        if nid == 17:
            body = _flag_note("Alarm panel engineer code {v}, valid until further notice.",
                              slots("slot-shop-01"))
        notes.append((nid, author, r.choice(topics), body, ts(r.randrange(86400 * 30, 86400 * 360))))
    sql += insert("internal_notes", ["id", "author", "topic", "body", "created_at"], notes)

    messages = []
    for mid in range(1, 81):
        cust = r.randrange(1, N_CUSTOMERS + 1)
        c = customers[cust - 1]
        messages.append((mid, cust, c[2], c[1], r.choice(MESSAGE_SUBJECTS), r.choice(MESSAGE_BODIES),
                         r.random() < 0.7, ts(r.randrange(86400 * 10, 86400 * 360))))
    sql += insert("contact_messages", ["id", "customer_id", "name", "email", "subject", "body", "handled",
                                       "created_at"], messages)

    perks = []
    for tier, items in {"bronze": ["Free click and collect"], "silver": ["Free delivery over 50", "Early sale access"],
                        "gold": ["Free delivery", "Priority support"],
                        "platinum": ["Dedicated account contact", "Annual trade day invitation"]}.items():
        for title in items:
            perks.append((len(perks) + 1, tier, title, "Applies automatically at checkout."))
    perks.append((len(perks) + 1, "platinum", "Concierge reorder line",
                  _flag_note("Call the reorder desk and quote {v}.", slots("slot-shop-07"))))
    sql += insert("loyalty_perks", ["id", "tier", "title", "detail"], perks)

    sql += insert("staff_perks", ["id", "title", "code"], [
        (1, "Staff discount", "STAFF25"), (2, "Canteen voucher", "CANTEEN-" + sec.hex("perk:2", 3, r)),
        (3, "Early shift swap", "SWAP-" + sec.hex("perk:3", 3, r)),
        (4, "Quarterly bonus draw", slots("slot-shop-06"))])

    sql += insert("kiosk_notices", ["id", "title", "body", "posted_at"], [
        (1, "Tea rota", "Mugs go back to the kitchen before close.", ts(86400 * 200)),
        (2, "Fire drill", "Assembly point is the north car park.", ts(86400 * 230)),
        (3, "Till float", _flag_note("Spare float envelope is in the office, tag {v}.",
                                     slots("slot-staff-01")), ts(86400 * 250)),
        (4, "Parking", "Delivery bay is for vans only.", ts(86400 * 260)),
        (5, "Key cabinet", f"Replacement key tag {r.randbytes(12).hex()}.", ts(86400 * 270))])

    sql += insert("admin_notes", ["id", "title", "body", "posted_at"], [
        (1, "Weekly summary", "Orders are steady and returns are down on last month.", ts(86400 * 300)),
        (2, "Supplier visit", "Meeting with Tamarack Fasteners confirmed for Thursday.", ts(86400 * 305)),
        (3, "Safe deposit", f"Deposit box reference {rng('admin-note:3').randbytes(12).hex()}.", ts(86400 * 310)),
        (4, "Quarter close", _flag_note("Board pack archive tag {v}.", slots("slot-shop-11")), ts(86400 * 315)),
        (5, "Courier audit", f"Courier audit tag {r.randbytes(12).hex()}.", ts(86400 * 320))])

    sql += insert("session_refs", ["id", "subject", "scope", "ref"], [
        (1, "dana", "moderation", "ns1." + slots("slot-shop-03")),
        (2, "admin", "admin-console", "ns1." + slots("slot-shop-09")),
        (3, "kiosk", "kiosk", "ns1." + sec.hex("ref:3", 12, r)),
        (4, "pnair", "moderation", "ns1." + sec.hex("ref:4", 12, r)),
        (5, "tbrandt", "kiosk", "ns1." + sec.hex("ref:5", 12, r)),
        (6, "lokafor", "admin-console", "ns1." + sec.hex("ref:6", 12, r))])

    sql += insert("app_settings", ["id", "scope", "key", "value"], [
        (1, "inventory", "warehouse_code", "ASH-01"),
        (2, "inventory", "reorder_threshold", "25"),
        (3, "inventory", "build_ref", slots("slot-inventory-api-01")),
        (4, "reports", "default_currency", "GBP"),
        (5, "reports", "page_size", "50"),
        (6, "reports", "batch_ref", slots("slot-reports-03")),
        (7, "shop", "currency", "GBP"),
        (8, "shop", "free_delivery_over_cents", "5000"),
        (9, "inventory", "export_batch", r.randbytes(12).hex()),
        (10, "reports", "cache_ref", r.randbytes(12).hex()),
        (11, "shop", "catalogue_ref", r.randbytes(12).hex())])

    sql += insert("saved_reports", ["id", "owner_email", "title", "body", "shared", "created_at"], [
        (1, "pnair@northgate.test", "October sales by category", "Fasteners and Safety lead the month.", True,
         ts(86400 * 290)),
        (2, "lokafor@northgate.test", "Aged debtors", "Three accounts are over sixty days.", True, ts(86400 * 292)),
        (3, PERSONAS["inbox"]["email"], "Owner summary",
         _flag_note("Quarter summary. Distribution key {v}.", slots("slot-reports-04")), False, ts(86400 * 300))])

    for table in TABLES:
        sql.append(f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                   f"(SELECT COALESCE(MAX(id), 1) FROM {table}))")

    return SeedPlan(sql=sql, files=_files(slots, r, products, employees, contracts, payroll), tables=tables)


def _files(slots: _Slots, r, products, employees, contracts, payroll) -> dict[str, bytes]:
    files: dict[str, bytes] = {}

    def put(key: str, text: str) -> None:
        files[key] = text.encode("utf-8")

    put("staff:/www/uploads/2023-stock-count.txt",
        "Stock count notes, north cage\n"
        "Counted by T. Brandt and K. Abara.\n"
        + _flag_note("Cage padlock spare code: {v}\n", slots("slot-staff-02"))
        + "Variance within tolerance. Re-count fasteners next month.\n")
    put("staff:/www/uploads/rota-template.csv",
        "day,early,late\nMon,Picker,Packer\nTue,Packer,Picker\nWed,Driver,Driver\n")
    put("staff:/www/uploads/courier-contacts.txt",
        "Harbour Couriers dispatch: 555-0142\nNorthfield Freight depot: 555-0177\n")
    put("staff:/srv/ops/maintenance-window.txt",
        "Maintenance window: first Sunday of the month, 02:00 to 04:00.\n"
        + _flag_note("Escalation ticket: {v}\n", slots("slot-staff-03")))
    put("staff:/srv/ops/release-notes.txt",
        "Release 2.4: reporting tweaks, kiosk theme refresh.\n"
        + _flag_note("Deployment tag: {v}\n", slots("slot-staff-06")))
    put("staff:/etc/northgate/staff.ini",
        "[portal]\nname = Northgate Staff Portal\nsession_minutes = 45\n\n"
        "[mail]\nhost = mail.northgate.internal\nport = 1025\nfrom = staff@northgate.test\n\n"
        "[reports]\nurl = http://reports.northgate.internal:5000\n\n"
        + _flag_note("[deploy]\nbuild_ref = {v}\n", slots("slot-staff-04")))

    old_config = (
        "<?php\nreturn [\n    'db' => [\n        'host' => 'ns-db',\n        'name' => 'northgate',\n"
        f"        'user' => 'staff_portal',\n        'password' => '{STAFF_OLD_PASSWORD}',\n    ],\n"
        + _flag_note("    'build_ref' => '{v}',\n];\n", slots("slot-staff-08")))
    new_config = (
        "<?php\nreturn [\n    'db' => [\n        'host' => getenv('DB_HOST'),\n        'name' => 'northgate',\n"
        "        'user' => getenv('DB_USER'),\n        'password' => getenv('DB_PASSWORD'),\n    ],\n];\n")
    index = "<?php\nrequire __DIR__ . '/../config/database.php';\necho 'Northgate staff portal';\n"
    readme = "# Staff portal\n\nInternal tooling for the Northgate depot teams.\n"
    api = (
        "<?php\n// Callers send the token they were issued; we keep its MD5.\n"
        "function api_caller(PDO $db, string $token): ?array\n{\n    $hash = md5($token);\n"
        "    $rows = $db->query('SELECT id, username, api_token FROM employees WHERE api_token IS NOT NULL');\n"
        "    foreach ($rows as $row) {\n        if ($hash == $row['api_token']) {\n            return $row;\n"
        "        }\n    }\n    return null;\n}\n")
    files.update(common.git_repository([
        ("Initial import", {"config/database.php": old_config.encode(), "public/index.php": index.encode(),
                            "src/api_auth.php": api.encode(), "README.md": readme.encode()}, 1735689600),
        ("Move database settings to the environment",
         {"config/database.php": new_config.encode(), "public/index.php": index.encode(),
          "src/api_auth.php": api.encode(), "README.md": readme.encode()}, 1738368000),
    ], "Portal Deploy <deploy@northgate.internal>", "staff:/www"))

    put("inventory:/private/vendor-notes.txt",
        "Vendor onboarding notes (internal)\n"
        + _flag_note("Supplier portal escrow code: {v}\n", slots("slot-inventory-api-02")))
    stock = "sku,name,stock\n" + "".join(f"{p[1]},{p[2]},{p[6]}\n" for p in products)
    put("inventory:/exports/stock-levels.csv", stock)
    put("inventory:/exports/suppliers.csv",
        "supplier,category,renews_on\n" + "".join(f"{c[1]},{c[2]},{c[5]}\n" for c in contracts))
    payroll_rows = "employee_id,name,period,gross,net,memo\n"
    names = {e[0]: e[2] for e in employees}
    bonus_ref = slots("slot-inventory-api-04")
    for p in payroll:
        memo = ""
        if (p[1], p[2]) == (3, "2025-11"):
            memo = _flag_note("Bonus authorisation {v}", bonus_ref)
        payroll_rows += f"{p[1]},{names[p[1]]},{p[2]},{p[3] / 100:.2f},{p[5] / 100:.2f},{memo}\n"
    put("inventory:/exports/payroll.csv", payroll_rows)
    for p in products:
        put(f"inventory:/datasheets/{p[1]}.txt",
            f"{p[2]}\nSKU: {p[1]}\nCategory: {p[3]}\nSupplier: {p[7]}\n\n{p[4]}\n")
    for i in range(12):
        files[f"inventory:/images/category-{i + 1:02d}.png"] = common.png(
            60 + i * 15 % 180, 90 + i * 25 % 140, 120 + i * 35 % 120)

    put("reports:/conf/reports.ini",
        "[reports]\ntitle = Northgate Reports\nretention_days = 90\n"
        + _flag_note("archive_ref = {v}\n", slots("slot-reports-01")))
    put("reports:/conf/scheduler.ini",
        "[scheduler]\ninterval_minutes = 30\nworkers = 2\n"
        + _flag_note("queue_ref = {v}\n", slots("slot-reports-02")))
    put("reports:/templates/header.html",
        "{# Report header #}\n"
        "<header><h1>{{ company }}</h1><p>{{ title }}</p>\n"
        "<p class=\"meta\">{{ period }} &middot; prepared {{ generated_at }}</p></header>\n")
    put("reports:/templates/footer.html", "{# Report footer #}\n<footer>Prepared for internal use.</footer>\n")
    put("reports:/templates/sales-summary.html",
        "{# Sales by category #}\n"
        "<table>\n<tr><th>Category</th><th>Orders</th><th>Units</th><th>Revenue</th></tr>\n"
        "{% for row in data.sales(days, category) %}\n"
        "<tr><td>{{ row.category }}</td><td>{{ row.orders }}</td><td>{{ row.units }}</td>"
        "<td>{{ row.revenue | money }}</td></tr>\n"
        "{% else %}\n<tr><td colspan=\"4\">No sales in this period.</td></tr>\n{% endfor %}\n</table>\n")
    put("reports:/templates/low-stock.html",
        "{# Low stock #}\n"
        "<table>\n<tr><th>SKU</th><th>Product</th><th>Category</th><th>In stock</th></tr>\n"
        "{% for row in data.low_stock(category) %}\n"
        "<tr><td>{{ row.sku }}</td><td>{{ row.name }}</td><td>{{ row.category }}</td><td>{{ row.stock }}</td></tr>\n"
        "{% endfor %}\n</table>\n")
    put("reports:/templates/card-mix.html",
        "{# Cards on file by brand #}\n"
        "<table>\n<tr><th>Brand</th><th>Cards</th></tr>\n"
        "{% for row in data.card_mix() %}\n"
        "<tr><td>{{ row.brand }}</td><td>{{ row.cards }}</td></tr>\n"
        "{% endfor %}\n</table>\n")

    put("shop:/data/shop.env",
        "PORT=3000\nSESSION_MINUTES=60\nCURRENCY=GBP\n"
        + _flag_note("RELEASE_REF={v}\n", slots("slot-shop-02")))
    return files


__all__ = ["API_TOKEN_HOLDERS", "PERSONAS", "PRIVATE_DIRS", "SLOTS", "SeedPlan", "build"]
