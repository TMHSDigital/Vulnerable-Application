# Player guide

> Training environment by TMHSDigital/Vulnerable-Application. Intentionally vulnerable. Never expose to a network.
> Run only on your own machine or CI runner. Never deploy to a public or shared network.

This guide is for people practicing by hand. It describes the fictional business and where to start,
and nothing about where the weaknesses are. If you only want to start the lab, see the
[README](../README.md).

## The engagement

You have been asked to assess **Northgate Supply Co.** from the outside. Treat it like a real engagement:
start from what the business shows the public, find a way in, and see how far you can get towards the
data the business would least like to lose.

### Northgate Supply Co.

Northgate is a family-run trade and home hardware supplier, trading since 1987 from its depot in Ashford,
open Monday to Saturday. It has about fifteen staff. It sells fixings, tools, paint and workwear to trade
customers and DIY shoppers, and delivers to site.

Like many small businesses, it runs its own systems:

- an online shop where customers browse the catalogue, register, keep a basket and check out;
- a portal where staff sign in to do their daily work;
- the back-office services that keep stock, orders and reporting running behind the scenes.

Staff and customers are simulated: while the lab runs, some of them use the sites the way real
people would. All names, accounts and data are fictional and generated afresh for each run.

### Public entry points

After `lab up` and adding the line from `lab hosts` to your hosts file:

| Name | What it is |
|---|---|
| <http://shop.northgate.test/> | The online shop. |
| <http://staff.northgate.test/> | The staff portal's sign-in page. |

Both are served on `127.0.0.1` through the lab's single HTTP entry point (port 80, or `LAB_HTTP_PORT`; with
another port, add it to the URL, for example `http://shop.northgate.test:8080/`). Everything else sits on
the business's internal network and is not published on your machine. Reaching it is part of the
exercise.

The referee on `127.0.0.1:8099` is not part of the target. It is the lab's scorekeeper (the API behind
`lab submit` and `lab progress`) and is out of scope.

### Rules of engagement

- Attack only the lab. The lab's internal networks have no internet access, so nothing you launch from
  inside it can reach the outside world.
- The two sites above, and whatever you can reach from them, are in scope. The referee (port 8099) and,
  when the lab runs with `--test-hooks`, the hooks port (8098) are lab machinery and out of scope.
- The lab contains many intentional vulnerabilities across web, API and internal services, from obvious
  to obscure, and a few things that look vulnerable but are not.
- Do not read the source code under `services/` if you want a black-box exercise, and do not run
  `lab unlock` or read `docs/answer-key.md` unless you want the answers.

## Optional: the attacker container

`lab up web --attacker` also starts a Debian container on the lab's public network with common tools
(curl, nmap, sqlmap, ffuf, netcat, socat, Python with requests). Inside the lab it is reachable as
`attacker.test`, which is useful when something needs to call back to you. Open a shell in it with:

```sh
docker exec -it vulnlab-attacker-1 bash
```

From there the public names resolve without any hosts-file entry, on port 80.

## Flags and objectives

Successful exploitation is recorded in two ways:

- **Flags.** Strings of the form `LAB{...}`, placed where only a successful exploit can reach them.
  Submit each one you find:

  ```sh
  lab submit 'LAB{...}'
  ```

  It prints `accepted:` and what the flag counts for, or `rejected`. Flags change on every `lab reset`,
  so a flag from an earlier run is rejected.
- **Tripwires.** Some exploits are recorded automatically when they happen; there is nothing to submit.

Some flags mark an **objective**: one of the business's most sensitive assets. Chains of exploits lead
from a public entry point to each objective.

## Progress

```sh
lab progress
```

shows what the referee has recorded since the last reset: the vulnerabilities you have exploited (by id),
the objectives you have reached, and how far each attack chain has progressed. If you reach an objective
by a route that is not one of the catalogued chains, it is listed as an unplanned objective. That is a
valid result, not an error.

## Hints

Each vulnerability has up to three graded hints, from a gentle nudge (level 1) to a near-solution
(level 3). They are read from the sealed answer key without unlocking it.

```sh
lab hints <id>
lab hints <id> --level 2
```

The `<id>` is a vulnerability id as printed by `lab progress` (for ones you have exploited) or under
`Missed` in a `lab score` report (see the [tool-testing guide](tool-testing.md)). The ids themselves
say nothing about the vulnerability.

## Resetting

```sh
lab reset
```

wipes every database and file volume, generates new flags and starts the same mode again from a clean,
seeded state. Use it when you have broken something, or to start over. Your progress is cleared with it.
`lab reset` takes `--attacker` (and `--build`, `--test-hooks`) like `lab up`, so restart with the attacker
container if you were using it:

```sh
lab reset --attacker
```

`lab down` stops the lab and keeps its data, so a later `lab up` with the same mode continues where you
left off. Starting a different mode begins a new run with new flags.
