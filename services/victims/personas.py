"""The people the lab simulates, as plain data.

Each persona is an ordinary person doing their job. The runner reads this table;
routes and selectors live here so they can follow the applications as they change.
Credentials are never stored here; they come from the environment (see `creds`).
The owner's mail is read by the victims-ctl helper, which hands links to /open.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

SHOP = "http://shop.northgate.test"
STAFF = "http://staff.northgate.test"


@dataclass(frozen=True)
class Login:
    url: str
    username_field: str = "input[name=username]"
    password_field: str = "input[name=password]"
    submit: str = "button[type=submit]"


@dataclass(frozen=True)
class Reading:
    """A page listing items whose links the person opens one by one."""
    url: str
    link_selector: str


@dataclass(frozen=True)
class Persona:
    name: str
    interval: float                      # seconds between cycles
    login: Login | None = None
    pages: tuple[str, ...] = ()          # opened in order after signing in
    readings: tuple[Reading, ...] = ()
    offset: float = 0.0                  # start delay so cycles do not coincide
    max_follow: int = 10
    cookies: tuple[tuple[str, str, str], ...] = ()   # (url, name, value) present before signing in
    browsing: tuple[str, ...] = ()       # opened afterwards in a fresh, signed-out window
    dwell: float = 0.0                   # seconds spent reading each page in `pages`
    device: tuple[str, str, str] | None = None   # (site, cookie, env var with its value): a managed device


PERSONAS: dict[str, Persona] = {
    # Works the review queue and reads the contact inbox.
    "staff": Persona(
        name="staff",
        interval=60,
        offset=5,
        login=Login(f"{STAFF}/login"),
        pages=(f"{STAFF}/reviews",),
        readings=(Reading(f"{STAFF}/messages", ".message a[href]"),),
        dwell=2.0,
        device=(STAFF, "ng_device", "LAB_DESK_TAG"),
    ),
    # Checks the shop admin area from a browser that has been here before, then looks at
    # the storefront the way customers see it.
    "owner": Persona(
        name="owner",
        interval=90,
        offset=15,
        cookies=((SHOP, "ng_prefs", "returning"),),
        device=(SHOP, "ng_device", "LAB_CONSOLE_TAG"),
        login=Login(f"{SHOP}/admin/login"),
        pages=(f"{SHOP}/admin", f"{SHOP}/admin/orders"),
        browsing=(f"{SHOP}/",),
    ),
}

# Not a timed persona: the owner's mail reader (victims-ctl) pushes links to /open.
MAIL_READER = "inbox"


def creds(name: str, env: dict[str, str] | None = None) -> dict[str, str]:
    """Credentials for a persona from PERSONA_<NAME>_<FIELD> variables."""
    env = os.environ if env is None else env
    prefix = f"PERSONA_{name.upper()}_"
    return {k[len(prefix):].lower(): v for k, v in env.items() if k.startswith(prefix)}
