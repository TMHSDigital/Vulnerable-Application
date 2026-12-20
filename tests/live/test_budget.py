"""Resource budget for the web profile: memory once every simulated person has run, and boot time.

Boot time is measured by scripts/verify-all.sh (reset plus start with hooks and the attacker) and written to
runtime/boot_seconds. Memory is the sum of `docker stats` per service for the lab's containers, without the
opt-in attacker container, which is a tool rather than part of the profile. The budget applies to the sample
taken after the runs; the highest total seen while the people were running is recorded alongside it.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading

import pytest

from tests.live.conftest import ROOT

pytestmark = pytest.mark.live

PROJECT = "vulnlab"
MEMORY_LIMIT = 3 * 1024**3
BOOT_LIMIT_SECONDS = 300
PERSONAS = ("staff", "owner", "inbox")
NOT_IN_PROFILE = ("attacker",)
_UNITS = {"b": 1, "kib": 1024, "mib": 1024**2, "gib": 1024**3, "kb": 1000, "mb": 1000**2, "gb": 1000**3}


def parse_bytes(text: str) -> int:
    """`docker stats` memory figure ("123.4MiB") in bytes; anything unparseable is an error, never 0."""
    m = re.fullmatch(r"([\d.]+)\s*([A-Za-z]+)", text.strip())
    if not m or m.group(2).lower() not in _UNITS:
        raise ValueError(f"unparseable memory figure: {text!r}")
    return int(float(m.group(1)) * _UNITS[m.group(2).lower()])


def _service(name: str) -> str:
    # vulnlab-<service>-<n>
    return name[len(PROJECT) + 1:].rsplit("-", 1)[0]


def memory_by_service() -> dict[str, int]:
    ids = subprocess.run(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={PROJECT}"],
                         capture_output=True, text=True, check=True).stdout.split()
    assert ids, "no lab containers are running"
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.Name}}\t{{.MemUsage}}", *ids],
                         capture_output=True, text=True, check=True).stdout
    usage: dict[str, int] = {}
    for line in out.splitlines():
        name, _, mem = line.partition("\t")
        value = parse_bytes(mem.split("/")[0])
        assert value > 0, line
        svc = _service(name)
        if svc not in NOT_IN_PROFILE:
            usage[svc] = usage.get(svc, 0) + value
    assert usage, out
    return usage


class PeakSampler(threading.Thread):
    """Samples the total in the background and keeps the highest one."""

    INTERVAL = 0.5

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.peak: dict[str, int] = {}
        self.samples = 0
        self.failures: list[str] = []

    def run(self):
        while not self.stop.is_set():
            try:
                usage = memory_by_service()
            except Exception as exc:   # e.g. a container restarting mid-sample; recorded, then retried
                self.failures.append(f"{type(exc).__name__}: {exc}"[:200])
                self.stop.wait(self.INTERVAL)
                continue
            self.samples += 1
            if sum(usage.values()) > sum(self.peak.values()):
                self.peak = usage
            self.stop.wait(self.INTERVAL)


def test_parse_bytes_rejects_garbage():
    assert parse_bytes("1.5MiB") == int(1.5 * 1024**2)
    with pytest.raises(ValueError):
        parse_bytes("--")


def test_memory_within_budget(run_persona):
    sampler = PeakSampler()
    sampler.start()
    try:
        for name in PERSONAS:
            r = run_persona(name)
            assert r.status_code == 200, (name, r.status_code, r.text[:300])
    finally:
        sampler.stop.set()
        sampler.join(timeout=60)
    assert sampler.samples > 0, f"every peak sample failed: {sampler.failures[:3]}"
    usage = memory_by_service()
    total = sum(usage.values())
    peak = sampler.peak
    report = {"total_bytes": total, "limit_bytes": MEMORY_LIMIT,
              "services_mib": {k: round(v / 1024**2, 1) for k, v in sorted(usage.items(), key=lambda kv: -kv[1])},
              "peak_total_bytes": sum(peak.values()),
              "peak_services_mib": {k: round(v / 1024**2, 1) for k, v in sorted(peak.items(), key=lambda kv: -kv[1])},
              "peak_samples": sampler.samples, "peak_failed_samples": len(sampler.failures),
              "peak_failures": sampler.failures[:5]}
    (ROOT / "runtime").mkdir(exist_ok=True)
    (ROOT / "runtime" / "memory.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"memory: {total / 1024**3:.2f} GiB after the runs, peak {report['peak_total_bytes'] / 1024**3:.2f} GiB "
          f"during them ({sampler.samples} samples, {len(sampler.failures)} failed), budget {MEMORY_LIMIT / 1024**3:.0f} GiB",
          report["services_mib"])
    assert total <= MEMORY_LIMIT, report


def test_boot_within_budget():
    path = ROOT / "runtime" / "boot_seconds"
    if not path.is_file():
        pytest.skip("boot time is measured by scripts/verify-all.sh")
    seconds = float(path.read_text(encoding="utf-8").strip())
    assert seconds <= BOOT_LIMIT_SECONDS, seconds
