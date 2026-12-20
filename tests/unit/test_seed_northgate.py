import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from seed import common, northgate  # noqa: E402

FLAG_RE = re.compile(r"LAB\{[0-9a-f]{24}\}")


def _synthetic():
    out = {}
    for service, slots in northgate.SLOTS.items():
        out[service] = {slot: "LAB{" + common.rng(slot).randbytes(12).hex() + "}" for slot in slots}
    return out


def _haystack(plan):
    return "\n".join(plan.sql) + "\n" + "\n".join(
        data.decode("utf-8", "replace") for data in plan.files.values())


def _all_blobs(plan):
    # Git objects are zlib-compressed; also scan their decompressed content.
    import zlib

    text = [_haystack(plan)]
    for path, data in plan.files.items():
        if "/.git/objects/" in path:
            text.append(zlib.decompress(data).decode("utf-8", "replace"))
    return "\n".join(text)


def test_rng_is_deterministic_and_named():
    assert common.rng("a").random() == common.rng("a").random()
    assert common.rng("a").random() != common.rng("b").random()


def test_seed_deterministic():
    flags = _synthetic()
    one, two = northgate.build(flags), northgate.build(flags)
    assert one.sql == two.sql
    assert one.files == two.files


def test_slot_names_are_opaque():
    for service, slots in northgate.SLOTS.items():
        assert slots, service
        for slot in slots:
            assert re.fullmatch(rf"slot-{re.escape(service)}-\d\d", slot)
    assert len({s for slots in northgate.SLOTS.values() for s in slots}) == sum(
        len(s) for s in northgate.SLOTS.values())


def test_every_slot_flag_placed_exactly_once():
    flags = _synthetic()
    text = _all_blobs(northgate.build(flags))
    for service, mapping in flags.items():
        for slot, flag in mapping.items():
            assert text.count(flag) == 1, (slot, text.count(flag))


def test_runs_without_flags_and_uses_filler():
    for empty in ({}, {"shop": {}}):
        plan = northgate.build(empty)
        assert not FLAG_RE.search(_all_blobs(plan))
        assert plan.sql and plan.files


def test_unknown_slots_are_ignored():
    plan = northgate.build({"shop": {"slot-shop-99": "LAB{" + "0" * 24 + "}"}})
    assert "0" * 24 not in _all_blobs(plan).replace("0" * 25, "")


def test_no_spoiler_words_in_seed_output():
    flags = _synthetic()
    text = _all_blobs(northgate.build(flags))
    for flag_values in flags.values():
        for flag in flag_values.values():
            text = text.replace(flag, "")
    assert "flag" not in text.lower()
    assert "LAB" not in text
    assert not re.search(r"\blab\b", text, re.I)
    for path in northgate.build(flags).files:
        assert "flag" not in path.lower() and "LAB" not in path


def test_file_keys_use_volume_names():
    plan = northgate.build(_synthetic())
    for key in plan.files:
        service, _, path = key.partition(":")
        assert service in {"staff", "inventory", "reports", "shop"}, key
        assert path.startswith("/") and ".." not in path


def test_personas_shape_and_accounts_seeded():
    personas = northgate.PERSONAS
    assert set(personas) == {"staff", "owner", "inbox"}
    for fields in personas.values():
        assert "password" not in fields and fields["email"].endswith("@northgate.test")
    sql = "\n".join(northgate.build({}).sql)
    for fields in personas.values():
        assert fields["email"] in sql
    assert "'kiosk'" in sql and "'marisol'" in sql


def test_expected_counts_declared():
    assert (northgate.N_CUSTOMERS, northgate.N_PRODUCTS, northgate.N_ORDERS,
            northgate.N_EMPLOYEES) == (250, 120, 1500, 15)


def test_no_wall_clock_in_sql():
    sql = "\n".join(northgate.build({}).sql).lower()
    assert "now()" not in sql and "current_timestamp" not in sql


def test_every_flag_placed():
    answers = ROOT / "answers"
    if not (answers / "vulns").is_dir() or not any((answers / "vulns").glob("*.yaml")):
        pytest.skip("answers/ is not unlocked")
    from lab.answers import load_answer_dir
    from lab.flags import write_service_flags

    key = load_answer_dir(answers)
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        per_service = write_service_flags(key, "f" * 32, Path(tmp))
    mine = {s: m for s, m in per_service.items() if s in northgate.SLOTS}
    text = _all_blobs(northgate.build(mine))
    for service, mapping in mine.items():
        for ref, flag in mapping.items():
            assert text.count(flag) == 1, (service, ref)


def _git_objects(plan, root):
    import zlib

    objects = {}
    prefix = f"{root}/.git/objects/"
    for path, data in plan.files.items():
        if path.startswith(prefix):
            raw = zlib.decompress(data)
            head, _, body = raw.partition(b"\x00")
            objects[path[len(prefix):].replace("/", "")] = (head.split()[0].decode(), body)
    return objects


def _git_text(plan, root, index, path):
    objects = _git_objects(plan, root)
    commits = {sha: body.decode() for sha, (kind, body) in objects.items() if kind == "commit"}
    parent_of = {}
    for sha, text in commits.items():
        header = text.split("\n\n")[0].split("\n")
        parent_of[sha] = next((h.split()[1] for h in header if h.startswith("parent ")), None)
    chain = [sha for sha, parent in parent_of.items() if parent is None]
    while True:
        child = [sha for sha, parent in parent_of.items() if parent == chain[-1]]
        if not child:
            break
        chain.append(child[0])
    node = commits[chain[index]].split("\n")[0].split()[1]
    for part in path.split("/"):
        body = objects[node][1]
        while body:
            head, _, rest = body.partition(b"\x00")
            mode, name = head.decode().split(" ", 1)
            sha, body = rest[:20].hex(), rest[20:]
            if name == part:
                node = sha
                break
        else:
            raise AssertionError(path)
    return objects[node][1].decode()


def _located(plan, desc):
    if desc[0] == "db":
        _, table, row_id, column = desc
        columns, rows = plan.tables[table]
        row = next(r for r in rows if r[0] == row_id)
        return str(row[columns.index(column)])
    if desc[0] == "file":
        return plan.files[desc[1]].decode()
    return _git_text(plan, desc[1], desc[2], desc[3])


def test_placements_cover_every_slot():
    assert set(northgate.PLACEMENTS) == {s for slots in northgate.SLOTS.values() for s in slots}


def test_each_flag_lands_at_its_placement():
    flags = _synthetic()
    plan = northgate.build(flags)
    for mapping in flags.values():
        for slot, flag in mapping.items():
            assert flag in _located(plan, northgate.PLACEMENTS[slot]), slot


def test_flag_in_wrong_row_would_be_caught():
    flags = _synthetic()
    plan = northgate.build(flags)
    moved = ("db", "internal_notes", 18, "body")
    assert flags["shop"]["slot-shop-01"] not in _located(plan, moved)


def test_malformed_flag_values_are_rejected():
    for bad in ("LAB{short}", "plain", "LAB{" + "G" * 24 + "}", "LAB{" + "a" * 24 + "}\n"):
        with pytest.raises(ValueError):
            northgate.build({"shop": {"slot-shop-01": bad}})


def test_employee_tokens_are_neutral_hex():
    tokens = {u: f"{i:09d}" for i, u in enumerate(northgate.API_TOKEN_HOLDERS, start=1)}
    columns, rows = northgate.build({}, None, tokens, "k" * 64).tables["employees"]
    assert "api_token" in columns
    assert all(re.fullmatch(r"[0-9a-f]{32}", r[columns.index("api_token")]) for r in rows)


def test_baseline_refunds_stay_within_order_totals():
    plan = northgate.build({})
    totals = {r[0]: r[6] for r in plan.tables["orders"][1]}
    seen = {}
    for r in plan.tables["refunds"][1]:
        seen[r[1]] = seen.get(r[1], 0) + r[2]
    assert all(amount <= totals[order] for order, amount in seen.items())


def test_file_metadata_is_deterministic(tmp_path):
    import os
    from seed import __main__ as runner

    plan = northgate.build({})
    stamps = []
    for name in ("a", "b"):
        root = tmp_path / name
        runner.write_files(plan, root)
        stamps.append({p.relative_to(root).as_posix(): (int(p.stat().st_mtime), p.stat().st_mode)
                       for p in sorted(root.rglob("*"))})
    assert stamps[0] == stamps[1]
    lo, hi = 1735689600, 1735689600 + 86400 * 400
    assert all(lo <= m <= hi for m, _ in stamps[0].values())
    assert runner.files_present(plan, tmp_path / "a")
    victim = next(p for p in (tmp_path / "a").rglob("*.txt"))
    victim.unlink()
    assert not runner.files_present(plan, tmp_path / "a")


def test_file_owner_is_root_except_private_dirs(tmp_path, monkeypatch):
    import os
    from seed import __main__ as runner

    # Read before geteuid is faked below (the real-root check must not run for every POSIX user).
    really_root = hasattr(os, "geteuid") and os.name == "posix" and os.geteuid() == 0
    calls = []
    monkeypatch.setattr(os, "geteuid", lambda: 0, raising=False)
    monkeypatch.setattr(os, "chown", lambda path, uid, gid: calls.append((str(path), uid, gid)), raising=False)
    runner.write_files(northgate.build({}), tmp_path / "faked")

    def expected(path: str, base: Path) -> int:
        private = {base / k.partition(":")[0] / k.partition(":")[2].lstrip("/"): uid
                   for k, uid in northgate.PRIVATE_DIRS.items()}
        p = Path(path)
        return next((uid for root, uid in private.items() if p == root or root in p.parents), 0)

    faked = tmp_path / "faked"
    assert calls and all((uid, gid) == (expected(path, faked), expected(path, faked)) for path, uid, gid in calls)
    assert any(uid != 0 for _, uid, _ in calls)
    on_disk = {str(p) for p in faked.rglob("*")}
    assert on_disk <= {path for path, _, _ in calls}
    if really_root:
        monkeypatch.undo()
        real = tmp_path / "real"
        runner.write_files(northgate.build({}), real)
        assert all(p.stat().st_uid == expected(str(p), real) for p in real.rglob("*"))


def test_private_directories_hold_only_owner_readable_files(tmp_path):
    import stat
    from seed import __main__ as runner

    plan = northgate.build({})
    runner.write_files(plan, tmp_path)
    for key in northgate.PRIVATE_DIRS:
        root = tmp_path / key.partition(":")[0] / key.partition(":")[2].lstrip("/")
        files = [p for p in root.rglob("*") if p.is_file()]
        assert files, key
        if os.name == "posix":
            assert stat.S_IMODE(root.stat().st_mode) == 0o700
            assert all(stat.S_IMODE(p.stat().st_mode) == 0o400 for p in files)


def test_api_tokens_are_not_part_of_the_seed_module():
    # Tokens are per-lab (NS_API_TOKENS); the module keeps only the list of holders.
    assert not hasattr(northgate, "API_SOURCES")
    assert len(northgate.API_TOKEN_HOLDERS) + len(northgate.KEPT_TOKEN_DIGESTS) == northgate.N_EMPLOYEES


def test_admin_dashboard_notes_hold_one_placed_value_only():
    # Only one dashboard note is a placement; the others, including note 3, are ordinary filler.
    assert "slot-shop-10" not in northgate.SLOTS["shop"] and "slot-shop-10" not in northgate.PLACEMENTS
    on_dashboard = [s for s, p in northgate.PLACEMENTS.items() if p[:2] == ("db", "admin_notes")]
    assert on_dashboard == ["slot-shop-11"]
    columns, rows = northgate.build(_synthetic()).tables["admin_notes"]
    bodies = [row[columns.index("body")] for row in rows]
    assert sum(bool(FLAG_RE.search(b)) for b in bodies) == 1


def test_role_passwords_come_from_the_environment():
    from seed import __main__ as runner

    env = {"NS_DB_NS_APP_PASSWORD": "a" * 32, "NS_DB_LAB_REFEREE_PASSWORD": "b" * 32,
           "NS_DB_NS_STOCK_PASSWORD": "", "NS_DB_ADMIN_PASSWORD": "c" * 32, "OTHER": "x"}
    assert runner.role_passwords(env) == {"ns_app": "a" * 32, "lab_referee": "b" * 32}


def test_exchange_folder_is_writable_and_starts_empty():
    plan = northgate.build({})
    assert "staff:/shared" in plan.writable_dirs and "reports:/templates" in plan.writable_dirs
    assert not [k for k in plan.files if k.startswith("staff:/shared/")]
    assert {f"reports:/templates/{n}.html" for n in ("header", "footer", "sales-summary", "low-stock", "card-mix")} \
        <= set(plan.files)
    # Report proofs stay on the reports volume, never on the volume the portal shares.
    assert {"reports:/conf/reports.ini", "reports:/conf/scheduler.ini"} <= set(plan.files)


# ---- persona passwords come from the caller, never from tracked data ----

def _users_and_staff(plan):
    users = {row[2]: row[4] for row in plan.tables["users"][1]}
    staff = {row[1]: row[5] for row in plan.tables["employees"][1]}
    return users, staff


def _verify(password: str, stored: str) -> bool:
    import hashlib as h
    _, rounds, salt, digest = stored.split("$")
    return h.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex() == digest


def test_persona_accounts_use_the_given_passwords():
    pw = {"staff": "s-pass-1", "owner": "o-pass-2", "inbox": "i-pass-3"}
    users, staff = _users_and_staff(northgate.build({}, pw))
    assert _verify("o-pass-2", users["admin"]) and _verify("i-pass-3", users["owner"])
    assert _verify("s-pass-1", staff["dana"])
    assert not _verify("s-pass-1", users["admin"])


def test_persona_accounts_are_locked_without_passwords():
    users, staff = _users_and_staff(northgate.build({}))
    for stored in (users["admin"], users["owner"], staff["dana"]):
        assert stored.endswith("$" + "0" * 64)
        assert not _verify("", stored)
    # Catalogued weak accounts keep their designed passwords.
    assert _verify("kiosk", staff["kiosk"]) and _verify("sunshine123", users["marisol"])


def test_seeder_requires_every_persona_password():
    from seed import __main__ as seeder
    env = {f"NS_PERSONA_{n.upper()}_PASSWORD": n + "-x" for n in northgate.PERSONAS}
    assert seeder.persona_passwords(env) == {n: n + "-x" for n in northgate.PERSONAS}
    env.pop("NS_PERSONA_OWNER_PASSWORD")
    with pytest.raises(SystemExit, match="NS_PERSONA_OWNER_PASSWORD"):
        seeder.persona_passwords(env)


def test_device_reference_is_stored_hashed_and_kept_without_a_tag():
    import hashlib as h

    from seed import __main__ as seeder

    class Conn:
        def __init__(self):
            self.calls = []

        def execute(self, sql, params=None):
            self.calls.append((sql, params))

        def commit(self):
            pass

    c = Conn()
    seeder.write_device_ref(c, "")
    assert c.calls == []                     # a run without the value leaves the stored one alone
    seeder.write_device_ref(c, "m-1")
    assert "DELETE" in c.calls[0][0] and c.calls[1][1] == ("admin", h.sha256(b"m-1").hexdigest())
    assert "m-1" not in repr(c.calls)
