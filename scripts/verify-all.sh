#!/bin/sh
# Whole-estate check: wipe and start the web profile (with test hooks and the attacker container),
# run the unit and live suites, print progress, then stop the lab. The exploit suite prints counts
# only; its full output is written to runtime/exploits-detail.txt (and runtime/exploits.xml).
#
# Usage: scripts/verify-all.sh [--build]
#   --build              build every image from this checkout (CI does this) instead of pulling the
#                        published images (a failed pull falls back to a local build anyway)
#   PYTHON=...           interpreter with the dev dependencies (default: python, then python3)
#   LAB_KEEP_UP=1        leave the lab running at the end
#   LAB_ALLOW_PARTIAL=1  exit 0 on a partial run (no answer key or exploit suite); still prints PARTIAL
#
# Exit codes: 0 all steps passed, 1 a step failed, 2 setup error, 3 partial run (something was skipped).
set -u
cd "$(dirname "$0")/.." || exit 2

build=""
for arg in "$@"; do
    case "$arg" in
        --build) build="--build" ;;
        *) echo "verify-all: unknown argument: $arg (usage: scripts/verify-all.sh [--build])" >&2; exit 2 ;;
    esac
done

PY=${PYTHON:-$(command -v python || command -v python3)}
if [ -z "$PY" ]; then
    echo "verify-all: no python interpreter found (set PYTHON)" >&2
    exit 2
fi

lab() {
    "$PY" -c "import sys; from lab.cli import main; sys.argv[0] = 'lab'; main()" "$@"
}

failed=""
partial=""
started=""
finished=""

# Single exit path: always stop a lab this script started, then print the verdict.
finish() {
    [ -n "$finished" ] && return
    finished=1
    if [ -n "$started" ] && [ "${LAB_KEEP_UP:-0}" != "1" ]; then
        echo
        echo "== down"
        lab down || failed="$failed down"
    fi
    echo
    if [ -n "$failed" ]; then
        echo "verify-all: FAILED:$failed"
        code=1
    elif [ -n "$partial" ]; then
        echo "verify-all: PARTIAL (skipped:$partial)"
        if [ "${LAB_ALLOW_PARTIAL:-0}" = "1" ]; then code=0; else code=3; fi
    else
        echo "verify-all: all steps passed"
        code=0
    fi
    trap - EXIT INT TERM
    exit "$code"
}
trap finish EXIT
trap 'failed="$failed interrupted"; finish' INT TERM

step() {
    name=$1
    shift
    echo
    echo "== $name"
    if ! "$@"; then
        failed="$failed $name"
    fi
}

mkdir -p runtime
rm -f runtime/boot_seconds

# `lab reset` restarts the mode it finds in the runtime state, so make sure that mode is `web`.
mode=$("$PY" -c "from lab.flags import load_state; s = load_state(); print(s.mode if s else '')")
started=1
if [ "$mode" != "web" ]; then
    echo "== preparing the web profile (runtime state mode: ${mode:-none})"
    # shellcheck disable=SC2086
    if ! lab --yes up web --attacker $build; then
        failed="$failed prepare"
        finish
    fi
fi

# Boot = wipe every volume, then start the web profile (fresh database, seeding, every health check)
# with the test hooks and the attacker container. Images are pulled (or built with --build; the
# preparing step above has usually built them already, so the build is mostly cached).
echo "== boot: reset (fresh volumes) with hooks and the attacker${build:+ (building locally)}"
start=$(date +%s)
# shellcheck disable=SC2086
if ! lab --yes reset --test-hooks --attacker $build; then
    failed="$failed boot"
    finish
fi
end=$(date +%s)
echo $((end - start)) > runtime/boot_seconds
echo "boot seconds: $(cat runtime/boot_seconds)"

step unit "$PY" -m pytest tests/unit -q -W error

export LAB_LIVE=1
step live "$PY" -m pytest tests/live -q -rs --ignore=tests/live/test_budget.py

# The exploit suite is answer material: the console gets counts only (no test ids, tracebacks or
# messages). Everything else goes to runtime/exploits-detail.txt and runtime/exploits.xml.
exploits() {
    detail=runtime/exploits-detail.txt
    xml=runtime/exploits.xml
    rm -f "$detail" "$xml"
    "$PY" -m pytest answers/exploits -rA --tb=long -p no:cacheprovider --junitxml="$xml" >"$detail" 2>&1
    rc=$?
    "$PY" - "$xml" "$rc" <<'PYEOF'
import sys
import xml.etree.ElementTree as ET

path, rc = sys.argv[1], sys.argv[2]
try:
    root = ET.parse(path).getroot()
except (OSError, ET.ParseError):
    print(f"exploits: no results (pytest exit {rc}); details in runtime/exploits-detail.txt")
    sys.exit(0)
suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
total = sum(int(s.get("tests", 0)) for s in suites)
failed = sum(int(s.get("failures", 0)) + int(s.get("errors", 0)) for s in suites)
skipped = sum(int(s.get("skipped", 0)) for s in suites)
print(f"exploits: {total - failed - skipped} passed, {failed} failed, {skipped} skipped; "
      "details in runtime/exploits-detail.txt")
PYEOF
    return "$rc"
}
if [ -d answers/exploits ]; then
    step exploits exploits
else
    echo "note: answers/exploits not present (run \`lab unlock\`); running tests/live only"
    partial="$partial exploits"
fi
# Measured last, after every suite has exercised the lab.
step budget "$PY" -m pytest tests/live/test_budget.py -q -rs -s

echo
echo "== progress"
lab progress || failed="$failed progress"

echo
echo "== coverage"
"$PY" - <<'PYEOF'
import sys
from lab import referee_client
from lab.errors import LabError
from lab.seal import load_sealed_answers

try:
    key = load_sealed_answers()
except LabError as exc:
    print(f"skipped: {exc.message}")
    sys.exit(3)
prog = referee_client.progress()
real = [v for v in key.vulns.values() if not v.decoy]
provable = [v.id for v in real if v.proof.kind in ("flag", "tripwire")]
missing = sorted(set(provable) - set(prog["exploited"]))
complete = sorted(c for c, s in prog["chains"].items() if s == "complete")
reached = sorted(prog["objectives"])
print(f"recorded {len(provable) - len(missing)}/{len(provable)} provable findings; "
      f"{len(real) - len(provable)} shown by test only; {len(key.vulns) - len(real)} decoys")
print(f"objectives {len(reached)}/{len(key.objectives)}; chains complete {len(complete)}/{len(key.chains)}")
ok = not missing and len(complete) == len(key.chains) and len(reached) == len(key.objectives)
if missing:
    print("not recorded: " + ", ".join(missing))
sys.exit(0 if ok else 1)
PYEOF
rc=$?
if [ "$rc" -eq 3 ]; then
    partial="$partial coverage"
elif [ "$rc" -ne 0 ]; then
    failed="$failed coverage"
fi

finish
