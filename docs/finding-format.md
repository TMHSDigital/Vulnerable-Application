# Finding report formats

`lab score REPORT` accepts SARIF 2.1.0 or the generic JSON format below
(`--format auto|sarif|json`, default `auto`).

## Generic JSON

```json
{
  "tool": "example-scanner",
  "findings": [
    {
      "cwe": 89,
      "title": "Example injection in a query parameter",
      "url": "http://app.example.test/items?ref=1",
      "method": "GET",
      "param": "ref"
    },
    {
      "cwe": 22,
      "title": "Example path issue in a helper",
      "file": "services/demo/helper.js",
      "line": 42
    },
    {
      "cwe": 200,
      "title": "Example exposed service",
      "host": "demo-db",
      "port": 5000
    }
  ]
}
```

Top level: `tool` (string, informational) and `findings` (list, required).

| Field | Type | Meaning |
|-------|------|---------|
| `cwe` | int or string | CWE number (`89`, `"CWE-89"`). Optional; without it a finding only matches an exact location. |
| `title` | string | Free text, shown in the report. |
| `url` | string | Full URL or `host/path`. The host picks the service (port ignored); the query string is ignored. |
| `method` | string | HTTP method. Optional. |
| `param` | string | Vulnerable parameter. Optional. |
| `file` | string | Path to a source file. Absolute paths, Windows paths and `file://` URIs are accepted; only the part from the last `services/` segment is used. |
| `line` | int | Line in `file`. |
| `host` | string | Host or service name, with or without `url`. |
| `port` | int | Port, used with `host` for network findings. |
| `proto` | string | `tcp` or `udp` for a `port` finding. Optional; when absent any protocol matches. |

A finding with no usable location is a false positive; it never crashes the scorer.

## SARIF fields read

- `version` must be `2.1.0`; `runs[].results[]` are the findings.
- CWE, first hit wins: `result.properties.cwe` or `.tags`, `result.taxa`, the rule's `properties.cwe` or
  `properties.tags`, the rule's `relationships[].target` (toolComponent name containing CWE), and finally
  a `CWE-<n>` in `ruleId`. The rule is found by `ruleId` or `ruleIndex` in `tool.driver.rules` and
  `tool.extensions[].rules`.
- Title: `message.text`, else the rule's `shortDescription`/`fullDescription`/`name`.
- File location: the first of `locations[].physicalLocation.artifactLocation.uri` with a `services/`
  segment, plus `region.startLine`. A relative `uri` with a `uriBaseId` is resolved against
  `runs[].originalUriBaseIds`.
- HTTP location: `url`, `method` and `param` under `properties` of the result or of a location.

## How findings are matched

A finding matches a vulnerability when the service agrees, the CWE is compatible (same CWE or the same
group), and the location agrees: path segments equal (`{x}` matches one segment), method and parameter
equal when both are given; file lines within 3 of the vulnerable range. With no CWE, only an exact
location counts. Each vulnerability counts once; further findings for it are reported as `duplicates`.
A finding that matches only a decoy counts as a false positive and a decoy hit.
`precision = tp / (tp + fp)`, `recall = tp / (tp + fn)`.
Only vulnerabilities in scope for `--mode` and `--placement` are expected. A finding that matches a real
vulnerability (or a decoy) outside that scope is not a false positive: it is listed under `out_of_scope`
(count in `summary.out_of_scope`) and excluded from precision and recall. Without `--placement` the
running lab's placement is used, else `host`, which hides vulnerabilities that only exist for
attached, attacker or internal runs; pass `--placement` when scoring such a run.
