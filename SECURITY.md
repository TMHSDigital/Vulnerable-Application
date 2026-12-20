# Security policy

## The vulnerabilities in the lab are intentional

This project is an intentionally vulnerable training lab. The services under `services/` are meant to be
exploited, and their vulnerabilities are catalogued in the sealed answer key. Please do not report them:
they are not security issues, and a public issue about one spoils the lab for everyone else.

If you found something you believe is an unintended route to an objective (an "unplanned path" in a score
report), open an ordinary issue. Describe the route in general terms and leave out working exploit details.

## What to report

Report anything that lets the lab escape its sandbox or harm the machine it runs on, for example:

- **Egress**: a container in the lab can reach the internet or any host outside the lab's own Docker
  networks.
- **Binding beyond localhost**: a port is published on a non-loopback address without
  `lab up --expose-lan` and its confirmation (for example through `LAB_BIND`), or `--expose-lan` can be
  used in headless mode.
- **Host compromise**: exploiting the lab gives access to the host, the Docker daemon, or files outside
  the lab's own volumes and its `runtime/` directory, including through the `lab` CLI, the GitHub Action
  or the release workflows.

## How to report

Use GitHub's private vulnerability reporting: open the repository's **Security** tab and choose
**Report a vulnerability**. Do not open a public issue for these.

Include the lab version (`lab --version`), your operating system, Docker Engine and Compose versions,
the run mode, and the steps to reproduce.

## Supported versions

Only the latest release, and the `main` branch, receive fixes.
