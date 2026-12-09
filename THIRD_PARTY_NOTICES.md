# Third-party notices

The original code, documentation and synthetic fixtures are covered by [MIT](LICENSE). The source ZIP, wheel and Python source distribution contain the first-party code and notices. Runtimes and tools listed below are obtained separately.

| Component | Role | License |
| --- | --- | --- |
| CPython 3.13 | External runtime and standard library | [Python Software Foundation and bundled notices](https://docs.python.org/3.13/license.html) |
| PostgreSQL 18 and `libpq` | External native server and client library | [PostgreSQL License](https://www.postgresql.org/about/licence/) |
| pip | Isolated build and install verification | [MIT](https://github.com/pypa/pip/blob/main/LICENSE.txt) |
| setuptools | PEP 517 build backend | [MIT and dependency notices](https://github.com/pypa/setuptools/blob/main/LICENSE) |
| build | PEP 517 build frontend | [MIT](https://github.com/pypa/build/blob/main/LICENSE) |
| packaging | Build frontend dependency | [Apache-2.0 or BSD-2-Clause](https://github.com/pypa/packaging/blob/main/LICENSE) |
| pyproject-hooks | Build frontend dependency | [MIT](https://github.com/pypa/pyproject-hooks/blob/main/LICENSE) |
| Colorama | Windows build frontend dependency | [BSD-3-Clause](https://github.com/tartley/colorama/blob/master/LICENSE.txt) |
| Ruff | Development-only static analysis | [MIT](https://github.com/astral-sh/ruff/blob/0.15.7/LICENSE) |
| Gitleaks | Development-only secret scanning | [MIT](https://github.com/gitleaks/gitleaks/blob/v8.30.1/LICENSE) |
| GitHub Actions | Hosted checkout, Python setup and artifact transfer | [Checkout](https://github.com/actions/checkout/blob/v6.0.2/LICENSE), [Setup Python](https://github.com/actions/setup-python/blob/v6.2.0/LICENSE), [Upload artifact](https://github.com/actions/upload-artifact/blob/v7.0.0/LICENSE), [Download artifact](https://github.com/actions/download-artifact/blob/v8.0.1/LICENSE) (MIT) |

PgHero is cited for product research. This lab distributes no PgHero files or dependencies.

Windows CI provisions the standalone CPython build published by Astral and the native server binary distribution published by EDB. Both archives are installed on the runner using vendor or release digests. The release assets do not redistribute these archives. [Astral runtime notices](https://github.com/astral-sh/python-build-standalone/blob/main/LICENSE) · [EDB PostgreSQL distribution](https://www.enterprisedb.com/download-postgresql-binaries)
