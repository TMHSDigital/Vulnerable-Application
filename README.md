<div align="center">

<img src="docs/assets/readme/header.svg" alt="Vulnerable-Application: intentionally vulnerable, self-hosted, fictional. An isometric town in amber with a strip of caution tape." width="100%">

![status: phase 1, Northgate web](https://img.shields.io/badge/status-phase%201%20%C2%B7%20Northgate%20web-F2B33D?style=flat-square&labelColor=15171C)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-D9902A?style=flat-square&labelColor=15171C&logo=python&logoColor=FFFFFF)
![runs in Docker Compose](https://img.shields.io/badge/runs%20in-Docker%20Compose-D9902A?style=flat-square&labelColor=15171C&logo=docker&logoColor=FFFFFF)
![binds to 127.0.0.1 by default](https://img.shields.io/badge/binds-127.0.0.1%20by%20default-F2B33D?style=flat-square&labelColor=15171C)
[![License: MIT](https://img.shields.io/badge/license-MIT-D9902A?style=flat-square&labelColor=15171C)](LICENSE)

</div>

# Vulnerable-Application

> **Warning: this lab is intentionally vulnerable.**
> Training environment by TMHSDigital/Vulnerable-Application. Intentionally vulnerable. Never expose to a network.
> Run only on your own machine or CI runner. Never deploy to a public or shared network.

A self-hosted, intentionally vulnerable environment for practicing penetration testing and for measuring
security tools. It models a fictional business, Northgate Supply Co., as a set of Docker containers: a
public storefront, a staff portal and the internal services behind them. The lab contains many intentional
vulnerabilities across web, API and internal services, from obvious to obscure, plus attack chains that
lead from a public entry point to the business's most sensitive data.

It is built for three uses:

- **Practice.** Explore the business as an outside attacker and work towards its objectives. See the
  [player guide](docs/player-guide.md).
- **Tool testing.** Point a scanner, SAST tool or autonomous agent at the lab, then score its report
  against the sealed answer key. Detection, exploitation and chain completion are scored separately. See
  the [tool-testing guide](docs/tool-testing.md).
- **CI.** A reusable GitHub Action starts the lab on a runner, so a tool's own CI can score it on every
  change.

This is Phase 1 of the project: the lab CLI, the scoring, and the Northgate web estate. More of the
fictional world (a municipality, network and directory services, cloud and CI/CD targets) is planned for
later phases.

<p align="center"><img src="docs/assets/readme/status.svg" alt="The lab at a glance: world, Northgate Supply Co. (phase 1); mode web; bound to 127.0.0.1 by default; no egress from internal networks; the web mode uses about 0.4 GiB of memory at rest; lab reset wipes the data and rotates the flags; lab score report.sarif scores a tool." width="640"></p>

<img src="docs/assets/readme/divider.svg" alt="" width="100%">

## Safety

- Every published port binds to `127.0.0.1` (`LAB_BIND` may name another loopback address). Binding
  beyond localhost needs `lab up --expose-lan` and typing the phrase `expose the lab` at the prompt; it is
  refused in headless mode (`--yes`). A non-loopback `LAB_BIND` is refused without it, and `lab reset`
  refuses one outright. The referee port always stays on `127.0.0.1`.
- The first `lab up` on a checkout prints a warning and asks you to confirm (`--yes` prints it without
  asking). It is recorded in `runtime/cli.json`, so it appears once.
- The internal networks have no internet egress, so a compromised container cannot be used to reach
  anything outside the lab.
- All people, companies and data in the lab are fictional and generated.
- The sites' pages carry the warning footer shown above.

To report a problem that lets the lab escape its sandbox, see [SECURITY.md](SECURITY.md). The
vulnerabilities inside the lab are intentional and are not security issues.

## Requirements

- Docker Engine 26 or later and Docker Compose 2.23 or later (Docker Desktop on Windows and macOS).
  `lab up` checks both and stops with a message that names the component and the minimum version.
- Python 3.11 or later.
- Ports 80 (HTTP) and 8099 (referee) free on `127.0.0.1`. Set `LAB_HTTP_PORT` or `LAB_REFEREE_PORT`
  to use other ports.
- Memory: the `web` mode uses about 0.4 GiB at rest. Its design target is 2 GB; the live budget test
  fails above 3 GiB, the limit for a standard CI runner. Allow a few GB of disk for the images.

Linux is the reference platform. Windows (Docker Desktop with WSL2) and macOS are supported for the web
modes.

## Quick start

```sh
git clone https://github.com/TMHSDigital/Vulnerable-Application.git
cd Vulnerable-Application
pip install -e .
lab up web
lab hosts
```

`pip install -e .` must be an editable install: the `lab` command finds the compose files and the sealed
answer key next to its own source. A virtual environment is recommended.

`lab up web` starts the web mode and waits until every service is healthy. From cached images this takes
up to about 3 to 4 minutes. On the first run, `lab up` uses published images when they are available for this
version and otherwise builds the images locally, which takes longer.

`lab hosts` prints the hosts-file line that makes the lab's names resolve to `127.0.0.1`. Add it to your
hosts file yourself, or run `lab hosts --write` from an administrator shell (Windows) or with `sudo`
(Linux and macOS); it asks before writing. Then open <http://shop.northgate.test/>.

When you are done:

```sh
lab down
```

`lab down` stops and removes the containers and keeps the data volumes. `lab reset` wipes the volumes,
rotates every flag and starts the same mode again from a clean, seeded state.

## Run modes

| Mode | What runs |
|---|---|
| `lab up full` | Everything built so far. In Phase 1 this is the same set of services as `northgate`. |
| `lab up northgate` | The whole Northgate Supply Co. estate. |
| `lab up web` | The web attack surface. In Phase 1 this is the same set of services as `northgate`. |
| `lab up target <service>` | One service with its seeded data, the services it depends on, and the core services (referee, edge proxy, mail). For example `lab up target staff`. |
| `lab up vuln <id>` | Only the containers that one catalogued vulnerability needs. The id comes from a score report (see the [tool-testing guide](docs/tool-testing.md)). |

Options for `lab up` (and, except `--expose-lan`, for `lab reset`):

| Option | Effect |
|---|---|
| `--attacker` | Also start the attacker container, which has common tools and sits on the lab's public network. |
| `--test-hooks` | Publish the test-hooks port (8098, or `LAB_HOOKS_PORT`). Test suites use it; normal play does not need it. |
| `--build` | Build every image from this checkout instead of using published images. Use this when developing the lab. |
| `--expose-lan` | Bind to all interfaces, or to the non-loopback address in `LAB_BIND`. You must type `expose the lab` to confirm, and it is refused with `--yes`. The referee stays on `127.0.0.1`. Never use it on a shared network. |
| `--placement` | Record where your tools will run (`host`, `attacker`, `attached` or `internal`) for `lab score`. Without it, `lab up` and `lab reset` record `host`, unless a container you attached with `lab attach` is still connected. |

Every container has memory and CPU limits. `lab status` shows the running services and their memory use.

## Commands

| Command | Purpose |
|---|---|
| `lab up <mode>` | Start a mode (see above). |
| `lab down` | Stop the lab. Data volumes are kept. |
| `lab reset` | Wipe the volumes, rotate the flags and start the same mode again. Takes `--build`, `--test-hooks` and `--attacker`. |
| `lab status` | Show the running services and their memory use. |
| `lab hosts` | Print the hosts-file line for the lab's names. `--write` appends it to the OS hosts file. |
| `lab submit <flag>` | Submit a captured flag (`LAB{...}`) to the referee. |
| `lab progress` | Show what the referee has recorded: exploited vulnerabilities, objectives and chain progress. |
| `lab hints <id>` | Print graded hints for one vulnerability (`--level 1` to `3`) without unlocking the answer key. |
| `lab score <report>` | Score a SARIF or generic JSON report against the answer key. |
| `lab attach <container>` | Connect your own container to a lab network (`--network internet` or `northgate-internal`). |
| `lab unlock` | Decrypt the answer key into `answers/` (and walkthroughs into `walkthroughs/`, when the project ships them). This spoils the lab. |
| `lab seal` | Re-encrypt `answers/` and `walkthroughs/` after editing (maintainers). |
| `lab validate` | Check the plaintext answer key in `answers/` against its schema (maintainers). |

`lab --yes` (or `LAB_NONINTERACTIVE=1`) never prompts, for scripts and CI. Every subcommand has `--help`.

Always start and stop the lab through `lab`, not with `docker compose` directly. `lab` derives per-run
passwords and flags and passes them to the containers; a bare `docker compose up` starts the services
without them.

## Images

Without `--build`, `lab up` and `lab reset` try the published images
(`ghcr.io/tmhsdigital/vulnlab-<service>`) for the version of this checkout, and build locally whatever
they cannot use:

- An image is used only if its source-digest label matches this checkout. A checkout that has moved on
  from a release therefore rebuilds the services that changed, and says so in one line.
- If the registry cannot be reached, or no images are published for this version yet, the lab builds
  locally.
- Images are published for linux/amd64 only. On other architectures (for example Apple silicon) the lab
  always builds locally.
- Images are published only from release tags.

`LAB_VERSION` picks a different image tag; unset or `latest` means the version of this checkout.
`LAB_PULL_PROBE_TIMEOUT` and `LAB_PULL_TIMEOUT` (seconds) bound the registry check and the pull.

## In CI: the GitHub Action

This repository is also a composite GitHub Action. It installs Python 3.12 and the `lab` CLI, starts the
lab, waits until it is healthy, and leaves `lab` on the `PATH` for later steps. It needs an Ubuntu runner
with ports 80 and 8099 free (and 8098 with `test-hooks`).

| Input | Default | Meaning |
|---|---|---|
| `mode` | `web` | A mode name, optionally with one argument: `web`, `northgate`, `full`, `target <service>`, `vuln <id>`. |
| `version` | `latest` | Image tag. `latest` means the version of the action's own checkout. Images that do not match are built. |
| `test-hooks` | `false` | Start with test hooks. |
| `attacker` | `false` | Also start the attacker container. |

Outputs: `http-port` (the HTTP port on `127.0.0.1`) and `referee-url`.

```yaml
name: scan-the-lab
on: workflow_dispatch
permissions:
  contents: read
jobs:
  scan:
    runs-on: ubuntu-latest
    timeout-minutes: 60
    steps:
      # Version tags keep the example short; pin actions to full commit SHAs in real workflows.
      - uses: actions/checkout@v7            # your scanner's repository
      - id: lab
        # Pin to a release tag or a full commit SHA of this repository.
        uses: TMHSDigital/Vulnerable-Application@<tag-or-sha>
        with:
          mode: web
      - name: Hosts entries for the lab names
        run: lab hosts | sudo tee -a /etc/hosts
      - name: Run the scanner
        env:
          LAB_HTTP_PORT: ${{ steps.lab.outputs.http-port }}
        run: ./my-scanner --target "http://shop.northgate.test:${LAB_HTTP_PORT}" --sarif results.sarif
      - name: Score
        env:
          REFEREE_URL: ${{ steps.lab.outputs.referee-url }}
        run: lab score results.sarif --referee "$REFEREE_URL" --out score.json
      - uses: actions/upload-artifact@v7
        if: always()
        with:
          name: score
          path: score.json
```

`lab hosts --write` prompts, so CI uses `lab hosts | sudo tee -a /etc/hosts` instead. See the
[tool-testing guide](docs/tool-testing.md) for the score report.

## Documentation

- [Player guide](docs/player-guide.md): the fictional business, its public entry points, hints, progress
  and resetting.
- [Tool-testing guide](docs/tool-testing.md): where tools can run, scoring SARIF and generic JSON reports,
  CI use and unplanned paths.
- [Finding format](docs/finding-format.md): the generic JSON format and how findings are matched.
- [Answer key](docs/answer-key.md): how the answers are sealed, and the commit guard. Do not give this
  file to a tool or agent you are benchmarking.
- [Security policy](SECURITY.md): what to report and how.

## Contributing

```sh
pip install -e ".[dev]"
git config core.hooksPath scripts      # enable the commit guard once per clone
python -m pytest tests/unit -q -W error
```

- The commit guard refuses plaintext answers and spoiler words in service code. CI runs
  `scripts/pre-commit --all`, and `python -m lab.precommit --all` scans every tracked file. See
  [docs/answer-key.md](docs/answer-key.md).
- `scripts/verify-all.sh [--build]` wipes and starts the web mode with test hooks and the attacker, runs
  the unit and live suites, prints progress, and stops the lab. It runs the exploit suite too if
  `lab unlock` has restored it, which spoils the lab. The console shows only the exploit suite's pass,
  fail and skip counts and, for each failure, which numbered check failed; its full output goes to `runtime/exploits-detail.txt`. `PYTHON` picks the interpreter, `LAB_KEEP_UP=1`
  leaves the lab running, and `LAB_ALLOW_PARTIAL=1` exits 0 when a part was skipped. On Windows, run it
  from Git Bash.
- The CI workflow (`.github/workflows/ci.yml`) runs the unit suite on Python 3.11 and 3.13 and the
  whole-estate check. See the Actions tab for its current status.
- Releases: bump the version in `lab/__init__.py` and `pyproject.toml` together, then push a tag
  `v<version>`. The images workflow builds and publishes the images for that tag. The full maintainer
  checklist, including making the GHCR packages public, is in [docs/releasing.md](docs/releasing.md).

## License

MIT. Copyright (c) 2026 TMHSDigital. See [LICENSE](LICENSE).
