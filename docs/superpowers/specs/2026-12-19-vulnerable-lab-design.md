# Vulnerable-Application: Design

Date: 2026-12-19
Owner: TMHSDigital
Status: Draft, awaiting approval

## 1. Intent

An intentionally vulnerable, self-hosted "world" made of two fictional organizations, built so that people and tools can be tested safely and legally against realistic targets.

Three audiences, one codebase:

1. **The owner, practicing** manual testing skills.
2. **The owner's security tools under development**: scanners, SAST/DAST, fuzzers, recon tools and autonomous exploitation agents need a target whose answers are known, so detection, exploitation and multi-step chaining can be measured objectively.
3. **The public**: others clone it and use it for the same purposes. It must be easy to start, well documented, and safe by default.

What makes it different from existing labs (DVWA, Juice Shop, GOAD, etc.):

- **Breadth**: web, APIs, network services, directory services, mock cloud, CI/CD, industrial control and native binaries in one coherent environment.
- **Depth**: vulnerabilities range from textbook to very niche: subtle logic flaws, parser differentials, race conditions, crypto misuse and second-order bugs.
- **Measurability**: a machine-readable answer key plus a referee service that scores *detection*, *exploitation* and *chain completion* separately.
- **Scalable footprint**: everything from the whole world down to a single vulnerability can be run on its own.

## 2. Goals, non-goals, anti-goals

### Goals
- Two believable fictional organizations with realistic users, data, and trust relationships between them.
- 150+ catalogued vulnerabilities by the end of all phases, across difficulty tiers 1 (obvious) to 5 (expert/niche).
- Multi-step attack chains from external footholds to defined "crown jewel" objectives, inside each org and across both.
- A scoring tool that takes tool output (SARIF or a simple JSON format) and reports true positives, false negatives and false positives against the answer key.
- A referee that records proof of exploitation and chain progress server-side.
- Run modes from "everything" down to "one vulnerability", with hard resource caps.
- Free: only open-source / free components, no cloud accounts, no paid licenses.

### Non-goals
- Not a hosted service. There is no public instance, ever.
- Not a CTF platform with accounts, leaderboards or teams. (A local progress view is in scope; a multi-user server is not.)
- Not a malware or real-world exploit kit. Vulnerabilities live in our own code and our own configurations, not in weaponized third-party CVE exploits.
- No real Windows: directory services use Samba AD.

### Anti-goals (failure even if it "works")
- **Spoilers in the code.** Comments, variable names or file names that reveal vulnerabilities (`// SQLi here`, `vuln_login.php`) make it useless for testing SAST tools. Vulnerable code must look like ordinary, plausibly careless production code.
- **Unrealistic vulnerabilities.** A vulnerability with no believable reason to exist (`eval(req.query.x)` on a homepage) teaches nothing at tier 3 and above. Obvious tiers may be blunt; harder tiers must be things real developers actually ship.
- **Unsafe by default.** Anything that listens beyond localhost, or lets containers reach the internet, without an explicit opt-in.
- **Fragile or non-deterministic.** A vulnerability that only works sometimes, or a reset that does not restore a clean state, breaks tool benchmarking. Intentional race conditions are the exception, and they must be reliably winnable with a stated technique.
- **Dominating the host.** It must never quietly eat the owner's CPU/RAM.
- **Real organizations or people.** All names, branding and people are fictional. No real company, city or person is imitated.

## 3. The world

### 3.1 Northgate Supply Co. (small business)
A family-run hardware and outdoor-supply shop with an online store, about 15 staff.

| Service | Purpose | Stack |
|---|---|---|
| `shop` | Public storefront, accounts, cart, checkout, reviews, gift cards, coupons | Node.js / Express |
| `staff` | Staff portal: orders, refunds, inventory, employee directory, file uploads | PHP |
| `inventory-api` | Internal REST + gRPC API used by shop and staff | Go |
| `reports` | Scheduled sales reports, PDF/CSV export, templating | Python |
| `ns-db` | Business database | PostgreSQL |
| `ns-files` | Office file share | Samba (SMB) + vsftpd |
| `ns-mail` | Mail catcher for password resets, invoices, phishing scenarios | Mailpit |

Crown jewels: customer card-token vault, owner's payroll export, the admin account of the storefront.

### 3.2 City of Millbrook Falls (fictional municipality)
A small town government (pop. ~20,000).

| Service | Purpose | Stack |
|---|---|---|
| `resident-portal` | Pay water bills and parking tickets, manage resident account | Java / Spring Boot |
| `permits` | Building permit applications with document upload and review workflow | Python / Django |
| `records` | Public-records search and request tracking (FOIA-style) | PHP |
| `gis-api` | Parcel / zoning map data, GraphQL | Node.js |
| `council-cms` | Meeting agendas and minutes, staff CMS | Python / Flask |
| `intranet` | Employee intranet, SSO against the directory | PHP |
| `mf-dc` | Domain controller (Kerberos, LDAP, SMB, DNS) | Samba AD |
| `water-hmi` | Water-treatment HMI web UI + Modbus/TCP PLC simulator | Python (pymodbus) |
| `parkingd` | Legacy parking-ticket service, custom TCP protocol | C (native binary) |
| `mf-db` | City database | MySQL/MariaDB |

Crown jewels: Domain Admin on `mf-dc`, ability to change the water-treatment setpoint, the resident payment database.

### 3.3 Shared and infrastructure services
| Service | Purpose | Stack |
|---|---|---|
| `msp` | "Riverbend IT", a managed-service provider used by **both** orgs: remote-management portal, shared credentials vault | Go + Vaultwarden-like custom app |
| `git` | Source hosting with leaked history, secrets, webhooks | Gitea |
| `ci` | Build pipeline with poisonable jobs | Woodpecker CI |
| `cloud` | Object storage + mock instance metadata service | MinIO + custom IMDS mock |
| `dns` | Public/internal DNS with zone-transfer misconfig | CoreDNS or BIND |
| `edge` | Reverse proxy fronting public sites (enables request smuggling / cache poisoning scenarios) | HAProxy and/or nginx |
| misc network | SSH, Redis, SNMP, NFS, Telnet, etc. with weak configs | stock images |

### 3.4 Network layout
Docker networks model real segmentation:

- `internet`: what an outside attacker sees: `edge`, public DNS, mail ports, the shop, the resident portal, gis-api, records.
- `northgate-internal`: Northgate staff systems.
- `millbrook-internal`: city servers, domain controller.
- `millbrook-ot`: water HMI and PLC, reachable only from one city engineering host.
- `msp-mgmt`: MSP tooling that reaches into both orgs.

The attacker starts on `internet` (an optional `attacker` container with common tools is provided). Deeper networks are reachable only by pivoting.

## 4. Vulnerabilities and chains

### 4.1 Coverage
Every service carries a mix of classes appropriate to its stack. Examples, not an exhaustive list:

- **Tier 1-2 (obvious):** textbook injection and XSS, broken object-level authorization, default or weak credentials, information leaks, misconfigured network services.
- **Tier 3 (intermediate):** the classic server-side web classes (SSRF, XXE, deserialization, token and JWT flaws, language-specific comparison and merge quirks, mass assignment, path traversal) plus standard directory-service and network-recon weaknesses.
- **Tier 4 (advanced):** proxy/backend disagreements, cache abuse, second-order injection, SSO/OAuth flaws, concurrency bugs, template injection, CI/CD and source-history exposures, relay attacks, unauthenticated industrial protocols.
- **Tier 5 (expert):** parser differentials between services, side-channels, applied-crypto misuse, native memory corruption with partial mitigations, logic flaws only visible across services, and abuse of cross-org trust.

Which service carries which class, and where, is a spoiler: it is recorded only in the private catalogue and the sealed answer key.

**Decoys:** code that looks vulnerable but is safe (sanitized at a distance, unreachable, parameterized in a non-obvious way). These exist to measure false positives and are recorded in the answer key as `decoy`.

### 4.2 Chains
Chains are first-class, documented objects: a sequence of vulnerabilities leading from an entry point to an objective. Each org has several chains at different difficulties, from a public entry point to one of its crown jewels; at least one chain reaches the `millbrook-ot` network, and at least one crosses from one org to the other through the shared MSP.

The concrete chain list is a spoiler: it lives only in the private catalogue and the sealed answer key, never in tracked plaintext.

Each chain has a difficulty and lists the run mode it needs (`full` for cross-org chains).

### 4.3 Answer key
One YAML file per vulnerability and per chain, validated by a JSON Schema.

**Storage (owner's decision):** the answer key and walkthroughs are committed only in encrypted form (`answers.enc`, `walkthroughs.enc`). The key is published in the docs. It is not secret; it exists so that scrapers, SAST tools and agents scanning the repo see nothing readable. `lab unlock` decrypts locally into a git-ignored `answers/` directory; the scorer and `lab hints` decrypt in memory without unlocking. Maintainers edit plaintext locally and a `lab seal` command (plus a pre-commit check that refuses plaintext answers) re-encrypts. Spoiler docs also carry the standard benchmark canary GUID so AI labs can exclude them from training data.

Vulnerability fields: `id`, `title`, `service`, `class`, `cwe`, `tier`, `location` (one or more: `http` method+path+parameter, `file`+line range, `port`+protocol), `detection` (what a correct finding must identify), `exploit` (how to prove it, the flag or tripwire id), `requires_mode`, `decoy: true|false`, `hints` (graded, 1-3), `references`.

Chain fields: `id`, `title`, `steps` (ordered vulnerability ids), `entry`, `objective`, `tier`, `requires_mode`.

Code files carry no comments that reference the answer key. The mapping lives only in `answers/`.

## 5. Measurement

### 5.1 Three levels
1. **Detected**: a tool's report contains a finding that matches an answer-key entry (same service, matching location, compatible CWE).
2. **Exploited**: the referee recorded proof of exploitation for that vulnerability.
3. **Chain completed**: the referee recorded the chain's objective plus every step the chain marks `required: true`.

**Unintended routes:** reaching an objective by an undocumented route still counts as an objective reached, and the score report lists it as an "unplanned path". The maintainer reviews these: either the route is catalogued as a new chain or the unintended hole is fixed.

### 5.2 Proof of exploitation
- **Flags**: unique random strings placed where only successful exploitation can reach them (a database row, a file on disk, a Modbus register, a secret in a bucket). Format `LAB{<random>}`, regenerated on every `lab reset` so tools cannot hard-code them.
- **Tripwires**: server-side hooks that fire when an exploit actually happens (a Modbus setpoint changed, a privileged account logged in, a forbidden file read, a gift card redeemed twice). The services report these to the referee.
- Flags can be submitted with `lab submit <flag>`, or tools can call the referee's local API.

### 5.3 Referee
A small service on an isolated management network, not reachable from the attacker side. It collects tripwire events and flag submissions, tracks chain progress, and exposes a local dashboard and JSON API on `127.0.0.1`.

### 5.4 Scorer
`lab score <report> [--format sarif|json] [--mode web]` compares a tool's findings to the answer key, limited to vulnerabilities reachable in the run mode, and outputs:
- true positives, false negatives, false positives (including decoys hit), by tier and by class;
- exploitation and chain results pulled from the referee;
- machine-readable JSON and a human-readable summary, so the owner's own tool CI can use it.

A documented generic JSON finding format is provided for tools that do not emit SARIF.

## 6. Run modes and resources

A `lab` CLI (Python, cross-platform; works on Windows, macOS and Linux with Docker Desktop or Docker Engine) wraps Docker Compose profiles:

```
lab up full                 # everything
lab up northgate|millbrook  # one org (+ shared deps it needs)
lab up web|network|ad|ot|cloud|cicd   # one attack-surface slice
lab up target <service>     # one service alone, with seeded data
lab up vuln <id>            # minimal containers needed for one vulnerability
lab down | lab reset | lab status | lab score | lab submit | lab hints <id>
lab attach <container> | lab hosts | lab unlock | lab seal
```

- Every container has `mem_limit` and `cpus` caps; `lab status` shows live use.
- Budget targets (approximate, to be checked during build): `web` ≤ 2 GB RAM, one org ≤ 4 GB, `full` ≤ 8 GB.
- Prefer small images (alpine/distroless where the vulnerability allows), and share databases inside an org.
- Nothing starts automatically or stays running after `lab down`.
- `lab reset` restores databases, files and flags to a deterministic seeded state.

### 6.1 Where tools run (owner: "should handle anything")
All four placements are supported, and the answer key records which vulnerabilities each placement can reach:
- **Host**: only `internet`-segment services are published on `127.0.0.1`, through `edge` as the single HTTP entry point plus the few internet-facing non-HTTP ports. `lab hosts` prints (or, with consent, writes) host-file entries so the fictional domain names resolve from the host.
- **Provided `attacker` container**: on the `internet` network, with common tools. Owner tools can be mounted into it.
- **The tool's own container**: `lab attach <container> [--network internet]` joins any container to a lab network.
- **White-box / insider**: `lab attach <container> --network <internal>` for testing from inside a segment. Scores note the placement, so results are compared like-for-like.

### 6.2 Local and CI
The lab runs both on workstations and unattended in CI (GitHub Actions on the owner's or anyone's repo):
- Prebuilt images published to GitHub Container Registry (free for public repos) by this repo's own CI on each release; `lab up` pulls by default and `--build` builds from source.
- Headless mode: `--yes` / `LAB_NONINTERACTIVE=1` skips first-run prompts. `--expose-lan` is never allowed in headless mode.
- A reusable GitHub Action (`uses: TMHSDigital/Vulnerable-Application@v1` with inputs such as `mode`, `wait`) boots a profile, waits for health checks, and exposes `lab score` for the calling workflow.
- Budget: the `web` profile and each single-org web profile must boot within the memory of a standard GitHub-hosted runner (~7 GB usable, target ≤ 3 GB) in under 5 minutes with pulled images. `full` is a workstation profile and is not promised to fit a standard runner.

### 6.3 Host platform
Linux-first. Windows (Docker Desktop on WSL2) and macOS are supported for all web profiles. Features that depend on the kernel or network stack (Samba AD, NTLM relay, raw Modbus pivots, `parkingd` memory-protection settings) are verified on Linux, and any behaviour that differs elsewhere is documented per vulnerability.

## 7. Safety

- All published ports bind to `127.0.0.1` by default. Binding elsewhere needs `--expose-lan` plus a typed confirmation.
- Internal networks have no internet egress, so a compromised container cannot be used to attack anything outside.
- The README, the CLI's first run, and every web app's footer carry a clear warning: intentionally vulnerable, never deploy on a public or shared network.
- No real personal data. All seed data is generated and fictional.
- No real exploit payloads for third-party software. Every vulnerability is in this project's own code or configuration.

## 8. Repository layout (proposal)

```
lab/                  CLI (Python)
services/<name>/      one directory per service, Dockerfile + source
compose/              compose files and profiles
seed/                 deterministic data generators
referee/              referee service
answers.enc           encrypted answer key (vulns/, chains/; schema/ stays plaintext)
walkthroughs.enc      encrypted spoiler walkthroughs
action.yml            reusable GitHub Action
docs/                 player guide, tool-testing guide, finding format, per-service notes without spoilers
tests/                checks that each catalogued vuln is exploitable and each decoy is not
```

## 9. Phasing

Each phase ends with a working, scorable environment.

1. **Foundation + Northgate web**: `lab` CLI, profiles, resource caps, answer-key schema, scorer, referee, flags/tripwires, `shop` + `staff` + `inventory-api` + `reports` + `ns-db` + `ns-mail` + `edge`. Target ~40 vulns across tiers, 3 chains, a few decoys.
2. **Millbrook web**: `resident-portal`, `permits`, `records`, `gis-api`, `council-cms`. ~45 vulns.
3. **Network + directory**: `mf-dc` (Samba AD), `intranet`, `ns-files`, DNS, misc network services, segmentation and pivoting, `attacker` container. ~30 vulns, AD chains.
4. **Cloud, CI/CD, OT, native, cross-org**: `cloud`, `git`, `ci`, `water-hmi`, `parkingd`, `msp`, cross-org chains. ~35 vulns.

Each later phase gets its own short design pass before it is built.

## 10. Approaches considered

- **A. One coherent world, many services, many languages (chosen)** with run-mode profiles down to a single service or vulnerability. Widest coverage, realistic chaining, strong SAST value from multiple languages. Costs: most build effort, heaviest in full mode (mitigated by profiles and caps).
- **B. One main app plus side services.** Simpler, but loses language-specific vulnerability classes and most chaining.
- **C. Independent CTF-style challenges.** Easy to score in isolation, but no chains or pivoting. Its strength is kept through `lab up target` / `lab up vuln`.

The owner chose A with C-style limited run modes, so the full world is not required for every test.

## 11. Decided by the owner
- Purpose: personal practice, testing the owner's own security tools, public showcase.
- Many vulnerabilities, from obvious to very niche.
- Attack surface as wide as possible, at zero cost.
- Approach A, with limited/isolated run modes so Docker does not dominate the PC.
- Two fictional organizations: a small business and a local municipality.
- Must support testing tools on finding vulnerabilities *and* chaining exploits to actually compromise the orgs.
- Answer key encrypted in the public repo with a published key (option A).
- Tools may run anywhere: host, attacker container, own container, or inside a segment.
- Must run both locally (anyone's machine) and in GitHub Actions.

## 12. Builder's calls (proposed; owner may override)
- Organization names, branding, services and language-per-service above.
- The MSP as the cross-org link.
- The `lab` CLI in Python, scoring by SARIF + a generic JSON format.
- Flags plus tripwires as proof, with flags rotated on reset.
- Answer key as YAML in `answers/`.
- Phase order and per-phase vulnerability targets.
- License: MIT, copyright TMHSDigital.
- Unintended routes count, flagged as "unplanned path"; chains complete on objective + required steps.
- Linux-first, with Windows/macOS documented exceptions for kernel-dependent features.
- GHCR prebuilt images, headless mode, reusable Action, CI memory/time budget.

## 13. Left to the builder
- Exact vulnerability list per service within the tier and class mix above.
- Framework versions, base images, seed data content.
- Referee implementation details and dashboard look.
- Matching rules in the scorer (location tolerance, CWE equivalence groups), documented in `docs/`.
