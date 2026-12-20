"""Seeded credentials are per-lab values: no tracked file holds a working token, and two lab seeds never share one."""
import hashlib
import re
import subprocess
from pathlib import Path

import pytest

from lab import lifecycle
from seed import __main__ as runner
from seed import northgate

ROOT = Path(__file__).resolve().parents[2]

WORD = re.compile(r"[A-Za-z0-9]{3,40}")


def _tracked_text():
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    for name in names.decode().split("\0"):
        path = ROOT / name
        if not name or not path.is_file() or path.suffix in (".enc", ".png", ".ico", ".pb"):
            continue
        try:
            yield name, path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue


def test_no_working_token_in_tracked_files():
    # Every token a lab derives must stay out of tracked files: check one seed's set against the tree.
    tokens = {lifecycle.api_token(u, "s33d") for u in northgate.API_TOKEN_HOLDERS}
    hits = [(name, word) for name, text in _tracked_text() for word in set(WORD.findall(text)) if word in tokens]
    assert hits == []


def _build(secret: str, tokens: dict[str, str] | None = None):
    tokens = tokens if tokens is not None else {u: lifecycle.api_token(u, secret) for u in northgate.API_TOKEN_HOLDERS}
    return northgate.build({}, {"staff": "a", "owner": "b", "inbox": "c"}, tokens, secret)


def _column(plan, table, column, ids=None):
    columns, rows = plan.tables[table]
    i, key = columns.index(column), columns.index("id")
    return {row[key]: row[i] for row in rows if ids is None or row[key] in ids}


# Every seeded value that works as a credential, by (table, column, row ids or None for all).
SECRET_FIELDS = [
    ("session_refs", "ref", None),
    ("employees", "api_token", None),
    ("gift_cards", "code", None),
    ("payment_tokens", "token", None),
    ("staff_perks", "code", {2, 3, 4}),
    ("internal_notes", "body", {17}),       # slot filler when the run has no answer key
]


@pytest.mark.parametrize("table, column, ids", SECRET_FIELDS)
def test_two_lab_seeds_give_different_credentials(table, column, ids):
    one, two = _build("a" * 64), _build("b" * 64)
    first, second = _column(one, table, column, ids), _column(two, table, column, ids)
    assert first.keys() == second.keys() and first
    same = [k for k in first if first[k] == second[k]]
    if (table, column) == ("employees", "api_token"):
        kept = {i for i, (u, _, _) in enumerate(northgate.STAFF_ROSTER, start=1) if u in northgate.KEPT_TOKEN_DIGESTS}
        assert set(same) == kept
    else:
        assert same == []


def test_the_same_seed_gives_the_same_data():
    assert _build("c" * 64).sql == _build("c" * 64).sql


def test_ordinary_content_does_not_move_with_the_seed():
    one, two = _build("a" * 64), _build("b" * 64)
    for table in ("users", "products", "reviews", "order_lines", "refunds", "shifts", "contact_messages"):
        assert one.tables[table] == two.tables[table], table


def test_employee_tokens_are_the_given_ones():
    tokens = {u: f"{i:09d}" for i, u in enumerate(northgate.API_TOKEN_HOLDERS, start=7)}
    digests = _column(_build("d" * 64, tokens), "employees", "api_token")
    names = {i: u for i, (u, _, _) in enumerate(northgate.STAFF_ROSTER, start=1)}
    for eid, digest in digests.items():
        user = names[eid]
        if user in northgate.KEPT_TOKEN_DIGESTS:
            assert digest == northgate.KEPT_TOKEN_DIGESTS[user]
        else:
            assert digest == hashlib.md5(tokens[user].encode()).hexdigest()


def test_every_account_has_a_kept_digest_or_a_derived_token():
    assert set(northgate.KEPT_TOKEN_DIGESTS) == {u for u, _, _ in northgate.STAFF_ROSTER} - set(northgate.API_TOKEN_HOLDERS)


def test_account_without_a_token_has_no_api_access():
    digests = _column(_build("e" * 64, {}), "employees", "api_token")
    assert [d for d in digests.values() if d is not None] == list(northgate.KEPT_TOKEN_DIGESTS.values())


def test_api_token_derivation():
    token = lifecycle.api_token("dana", "s33d")
    assert re.fullmatch(r"\d{9}", token)
    assert token == lifecycle.api_token("dana", "s33d")
    assert token != lifecycle.api_token("dana", "other") and token != lifecycle.api_token("kiosk", "s33d")
    env = lifecycle.api_token_env("s33d", ["dana", "kiosk"])
    assert env == {"NS_API_TOKENS": f"dana:{token},kiosk:{lifecycle.api_token('kiosk', 's33d')}"}
    assert lifecycle.seed_secret("s33d") != lifecycle.seed_secret("other") and len(lifecycle.seed_secret("s33d")) == 64


def test_seeder_needs_the_tokens_and_the_secret():
    tokens = ",".join(f"{u}:{i:09d}" for i, u in enumerate(northgate.API_TOKEN_HOLDERS))
    assert runner.api_tokens({"NS_API_TOKENS": tokens})["dana"] == "000000000"
    with pytest.raises(SystemExit):
        runner.api_tokens({"NS_API_TOKENS": "dana:1"})
    with pytest.raises(SystemExit):
        runner.api_tokens({})
    assert runner.seed_secret({"NS_SEED_SECRET": "f" * 64}) == "f" * 64
    with pytest.raises(SystemExit):
        runner.seed_secret({"NS_SEED_SECRET": ""})
