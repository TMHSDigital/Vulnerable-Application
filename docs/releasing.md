# Releasing (maintainers)

A checklist for cutting a release of the lab and its published images. It assumes you can push tags to
`TMHSDigital/Vulnerable-Application` and administer its packages.

## Before the tag

1. Work from an up-to-date `main` with a clean tree.
2. Bump the version in `lab/__init__.py` and `pyproject.toml` together. The images workflow refuses a tag
   that does not match `lab.__version__`.
3. If the answer key changed, run `lab validate` and `lab seal`, and commit `answers.enc`.
4. Run the local checks:
   - `python -m pytest tests/unit -q -W error`
   - `python -m lab.precommit --all`
   - `actionlint` (if installed)
   - `scripts/verify-all.sh --build` (Git Bash on Windows). It prints only counts for the exploit suite
     (and which numbered check failed); read `runtime/exploits-detail.txt` if anything failed.
5. Push `main` and wait for the `ci` workflow to finish green on GitHub Actions (both the `unit` and the
   `live` jobs). Do not tag a commit whose CI has not passed.

## Tag and publish

1. Create and push the tag: `git tag v<version>` then `git push origin v<version>`.
2. Watch the `images` workflow for that tag. It builds every image, checks the
   `vulnlab.source-digest` labels, and pushes `ghcr.io/tmhsdigital/vulnlab-<service>:<version>` (and
   `:latest` when the tag is the newest release).
3. Draft the GitHub release from the tag. List what is still outstanding.

## First release only: make the packages public

New GHCR packages are private. Until each one is public, every `lab up` falls back to building locally
(the pull gets a 401), which is slow but still works. For each package below, open
GitHub → your profile or organisation → Packages → the package → Package settings, then:

1. Under "Manage Actions access" or "Connect repository", link it to `TMHSDigital/Vulnerable-Application`
   so the source shows on the package page and the workflow keeps write access.
2. Under "Danger Zone", change the visibility to Public.

Packages: `vulnlab-referee`, `vulnlab-edge`, `vulnlab-attacker`, `vulnlab-victims`, `vulnlab-victims-ctl`,
`vulnlab-ns-seed`, `vulnlab-shop`, `vulnlab-shop-cache`, `vulnlab-staff`, `vulnlab-inventory-api`,
`vulnlab-reports`.

## After publishing

1. On a clean machine or runner, run `lab up web` without `--build` and check that it says it is pulling
   the published images and does not print `note: building locally`.
2. Re-run the `ci` workflow (or push a trivial commit) and confirm it is still green.
3. If you publish the reusable action under a major tag (for example `v1`), move that tag only after the
   steps above pass.

## Refreshing pinned base images

Base images in the Dockerfiles and the third-party images in `compose/` are pinned by digest
(`image:tag@sha256:...`). To refresh one, look up the tag's current digest, for example with
`docker buildx imagetools inspect python:3.12-slim --format '{{json .Manifest.Digest}}'`, replace the
digest, and run the local checks above. A new digest changes the source digest of every image built from
it, so the next `lab up` builds those images locally until a new release is published.
