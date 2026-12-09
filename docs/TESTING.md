# Verification

`python scripts/verify.py --quick` compiles the package and runs offline unit tests. `python scripts/verify.py` or `scripts/verify.ps1` also runs the native PostgreSQL suite, the doctor command and a smoke benchmark. The full verifier fails if any test is skipped. Tests cover CLI input and outputs, plan bounds and metric semantics, result equivalence, percentiles, fixture reproducibility, and database privilege boundaries.

## Hosted checks

- Ubuntu 24.04 x64 uses CPython 3.13.18 and PostgreSQL 18.7 from the signed PGDG repository. Server, client and `libpq` packages are pinned.
- Windows Server 2025 x64 uses CPython 3.13.18 and the EDB PostgreSQL 18.7-3 binaries. Provisioning verifies both vendor archive digests. The Python Software Foundation distributes 3.13.18 as source. The hash-pinned Astral archive provides that patched version as a native Windows build. [CPython release](https://www.python.org/downloads/release/python-31318/) · [Astral build](https://github.com/astral-sh/python-build-standalone/releases/tag/20261201) · [EDB digest](https://get.enterprisedb.com/postgresql/postgresql-18.7-3-windows-x64-binaries.zip.sha256)
- The workflow runs on `main`, `v0.1.0`, and pull requests to `main`. Both native runners verify the checkout and the clean extraction of the exact Git tree. Distribution verification uses separate environments for installation from the source ZIP, wheel and Python source distribution. A separate job verifies the source ZIP and inventory checksums from both platforms. [Workflow](../.github/workflows/ci.yml)
- The hosted live step clears inherited `PG*` settings in its own process. This lets a fresh runner provision the lab while retaining the CLI's fail-closed behavior for inherited database settings. Report paths accept a resolved local parent, including a Windows system temporary-directory alias, and require a new destination.
- On an elevated Windows runner, the detached verifier allows its current user to access the new verification workspace. PostgreSQL's restricted child processes can then use that workspace. The change is scoped to the verifier's own disposable directory.
- The workflow uses read-only repository permissions and full commit pins for Actions. Gitleaks 8.30.1 scans the clean checkout and its reachable Git history, with findings fully redacted. The local preflight likewise scans Git history and a source-only snapshot, excluding ignored vendor downloads and build artifacts. [Gitleaks](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1)

## Dependency review

The application imports only Python standard library modules and calls native PostgreSQL through `libpq`. The source package carries no dependency binaries. CI runs `pip check` for installed distributions and queries the OSV advisory service for the exact versions in the build and lint requirements. The release evidence records the actual scan results. [OSV API](https://google.github.io/osv.dev/api/) · [Third-party notices](../THIRD_PARTY_NOTICES.md)

CI checks PostgreSQL 18.7 against the supported patch published by PGDG. The dependency review covers the pinned Python build and lint tools and the identified native PostgreSQL runtime. Operating-system package inventories are outside the review scope. [PostgreSQL release 18.7](https://www.postgresql.org/docs/18/release-18-7.html)
