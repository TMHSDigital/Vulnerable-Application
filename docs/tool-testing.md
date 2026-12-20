# Tool-testing guide

> Training environment by TMHSDigital/Vulnerable-Application. Intentionally vulnerable. Never expose to a network.
> Run only on your own machine or CI runner. Never deploy to a public or shared network.

This guide is for measuring a security tool against the lab: a scanner, a SAST or DAST tool, a fuzzer, a
recon tool or an autonomous agent. The lab has a sealed answer key, so a tool's report can be scored
objectively. Three things are measured separately:

1. **Detected**: the tool's report contains a finding that matches a catalogued vulnerability.
2. **Exploited**: the referee recorded proof that the vulnerability was actually exploited (a flag was
   submitted or a tripwire fired).
3. **Chain completed**: the referee recorded a chain's objective and every required step of that chain.

Do not give the tool under test `docs/answer-key.md`, the published key, `answers.enc`,
`walkthroughs.enc`, or an unlocked `answers/` directory. If the tool reads the repository, point it at
`services/` only. Keep `runtime/` away from it too: it holds the running lab's seed, from which every flag
can be computed. Run agents that have a shell in the attacker container or in a separate checkout, never
in this checkout on the host.

## Where the tool runs (placement)

Tools can run in four places. Each catalogued vulnerability records which placements can reach it, and
`lab score` only expects the vulnerabilities reachable from the placement you score with.

| Placement | Where the tool runs | What it can reach |
|---|---|---|
| `host` | On your machine. | The lab's public entry point on `127.0.0.1`. |
| `attacker` | In the lab's attacker container. | The lab's public network, as an outside attacker. |
| `attached` | In your own container, joined to the lab's public network. | The same as `attacker`. |
| `internal` | In your own container, joined to Northgate's internal network. | The internal services directly (white-box or insider testing). |

### Host

```sh
lab up web
lab hosts                       # add this line to your hosts file (or: lab hosts --write, as administrator)
my-scanner --target http://shop.northgate.test/ --sarif results.sarif
lab score results.sarif
```

The public sites are `http://shop.northgate.test/` and `http://staff.northgate.test/`, both on port 80
(or `LAB_HTTP_PORT`, which then goes in the URL). Placement `host` is the default.

### Attacker container

```sh
lab up web --attacker
docker cp ./my-tool vulnlab-attacker-1:/work/
docker exec -it vulnlab-attacker-1 bash          # or run the tool directly with docker exec
docker cp vulnlab-attacker-1:/work/results.sarif .
lab score results.sarif --placement attacker
```

The attacker container is a Debian image with curl, nmap, sqlmap, ffuf, netcat, socat and Python with
requests. Inside the lab its name is `attacker.test`, so it can receive callbacks. The public names resolve
there without hosts-file entries, on port 80. `lab up --attacker` does not change the recorded placement,
so pass `--placement attacker` to `lab score` (or to `lab up`).

### Your own container

Start your tool's container, then join it to a lab network with `lab attach`:

```sh
lab up web
docker run -d --name my-tool my-tool-image sleep infinity
lab attach my-tool                                 # public network: placement "attached"
docker exec my-tool my-scanner --target http://shop.northgate.test/ --sarif /tmp/results.sarif
docker cp my-tool:/tmp/results.sarif .
lab score results.sarif
```

For white-box or insider testing, attach it to the internal network instead:

```sh
lab attach my-tool --network northgate-internal    # placement "internal"
```

`lab attach` records the placement, and `lab score` uses the recorded placement unless you pass
`--placement`. `lab up` and `lab reset` set it back to `host` unless you pass `--placement` to them or a
container you attached is still connected to a lab network (then they keep `attached` or `internal`).
`lab score` prints the scope it used on its first line (`Placement scope: ...`), with where it came from;
pass `--placement` whenever it differs.

Your container keeps its own networks. The lab's no-egress rule covers the lab's containers, not yours.
Before `lab down`, remove your container or disconnect it (`docker network disconnect vulnlab_internet
my-tool`, or `vulnlab_northgate-internal`), because Docker does not remove a network that a container is
still using. `lab down` still exits 0 in that case and leaves the network behind; disconnect or remove your
container and run `lab down` again (or `docker network rm vulnlab_internet`).

### Source-code (SAST) tools

A source-code tool scans `services/` and has no network position, and the lab does not need to be
running. Score its report with the placement you want to compare against; findings for vulnerabilities
outside that placement are listed as out of scope, never as false positives:

```sh
lab score sast.sarif --mode web --placement host
```

## Scoring

```sh
lab score REPORT [--format auto|sarif|json] [--mode MODE] [--placement PLACEMENT] [--out FILE] [--referee URL]
```

- `REPORT` is SARIF 2.1.0 or the generic JSON format described in
  [finding-format.md](finding-format.md), which also explains how findings are matched (service, CWE
  group and location). `--format auto`, the default, tells them apart.
- `--mode` limits the expected vulnerabilities to one run mode: `full`, `northgate`, `web`,
  `target:<service>` or `vuln:<id>` (note the colon). The default is the mode of the last `lab up`
  (from `runtime/state.json`, which `lab down` keeps), or `full` if the lab has never been started.
- `--placement` is `host`, `attacker`, `attached` or `internal`. The default is the placement recorded by
  the last `lab up`, `lab reset` or `lab attach`, or `host` if the lab has never been started.
- `--out FILE` writes the full JSON report. The text summary always goes to standard output.
- `--referee URL` reads exploitation and chain progress from the referee. The default is
  `http://127.0.0.1:8099` (or `LAB_REFEREE_PORT`). If the referee is not reachable, detection is still
  scored and the report says that exploitation was not.

### SARIF

```sh
lab score results.sarif
```

The CWE is read from the result's or rule's properties, tags, taxa or relationships, or from a `CWE-<n>`
in the rule id. File locations are matched from the last `services/` path segment, so absolute paths
from another machine work. HTTP findings put `url`, `method` and `param` under `properties` of the result
or of a location. [finding-format.md](finding-format.md) lists every field read.

### Generic JSON

For tools that do not emit SARIF:

```json
{
  "tool": "example-scanner",
  "findings": [
    {"cwe": 89, "title": "Example injection in a query parameter", "url": "http://app.example.test/items?ref=1", "method": "GET", "param": "ref"},
    {"cwe": 22, "title": "Example path issue in a helper", "file": "services/demo/helper.js", "line": 42}
  ]
}
```

The example hosts and paths are placeholders, as in [finding-format.md](finding-format.md); a real report
uses the lab's names (the host picks the service) or paths under `services/`.

```sh
lab score findings.json --format json --out score.json
```

### The report

The text summary shows true positives, missed vulnerabilities (false negatives), false positives
(including decoy hits), the number of ignored duplicates, out-of-scope matches, precision and recall, a breakdown by
tier and by class, the ids of missed vulnerabilities, and, when the referee is reachable, exploitation and
chain progress. The JSON from `--out` has the same data under `summary`, `by_tier`, `by_class`,
`true_positives`, `missed`, `false_positives`, `out_of_scope`, `decoy_hit_ids`, `exploitation`, `chains`
and `unplanned`.

- A finding that matches a vulnerability outside the scored mode or placement is listed under
  `out_of_scope`. It is not a false positive, and it is left out of precision and recall.
- A finding that matches only a **decoy** (code that looks vulnerable but is safe) counts as a false
  positive and a decoy hit.
- Each vulnerability counts once; extra findings for it are counted as duplicates, which are neither
  true nor false positives and do not affect precision or recall.
- `exploitation` lists the in-scope vulnerabilities the referee saw exploited, which of those the tool
  also reported, and which it exploited without reporting.

### Exploitation and flags

Flags have the form `LAB{...}` and change on every `lab reset`, so a tool cannot hard-code them. A tool
submits a flag with `lab submit 'LAB{...}'`, or directly to the referee's local API:

```sh
curl -s -X POST http://127.0.0.1:8099/api/submit -H 'Content-Type: application/json' -d '{"flag": "LAB{...}"}'
curl -s http://127.0.0.1:8099/api/progress
```

`/api/submit` answers `{"accepted": true|false, "refs": [...]}`. `/api/progress` returns the exploited
ids, the objectives reached, each chain's state (`complete`, `partial` or `none`) and the unplanned
objectives. The referee is published on `127.0.0.1` only and is not reachable from inside the lab.
Tripwires need no submission: the referee records them when the exploit happens.

To score a fresh run, start from a clean state with `lab reset`, which also clears the referee's record.

## Unplanned paths

An objective reached without completing any catalogued chain that leads to it is an **unplanned path**.
It still counts as an objective reached. It is listed under `unplanned` in the JSON report and as
`Unplanned objectives:` in the text summary and in `lab progress`. An unplanned path means either a route
the answer key does not describe yet or an unintended hole in the lab; either way it is a result worth
reporting to the project (as an ordinary issue, since it is not a sandbox escape).

## In CI

The repository is a composite GitHub Action that starts the lab on an Ubuntu runner and leaves `lab` on
the `PATH`. The README has the inputs, outputs and a complete example workflow. In short:

```yaml
      - id: lab
        uses: TMHSDigital/Vulnerable-Application@<tag-or-sha>
        with:
          mode: web            # or "target <service>", "vuln <id>", northgate, full
          attacker: "false"
          test-hooks: "false"
      - run: lab hosts | sudo tee -a /etc/hosts
      - run: ./my-scanner --target "http://shop.northgate.test:${{ steps.lab.outputs.http-port }}" --sarif results.sarif
      - run: lab score results.sarif --referee "${{ steps.lab.outputs.referee-url }}" --out score.json
```

- The action installs Python 3.12 and the `lab` CLI, then runs `lab --yes up`. It uses published images
  when they are available for its version, and otherwise builds them on the runner, which takes longer.
- It needs ports 80 and 8099 free on the runner (8098 with `test-hooks`).
- `lab score` exits 0 whatever the result. To gate a build, read `summary` from the JSON (for example
  `jq '.summary.recall' score.json`) and compare it with your own threshold.
- For the `attacker` placement in CI, set `attacker: "true"`, run the tool with
  `docker exec vulnlab-attacker-1 ...`, and score with `--placement attacker`.
