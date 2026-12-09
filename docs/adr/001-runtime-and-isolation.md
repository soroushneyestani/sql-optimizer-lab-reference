# ADR 001 — Python CLI and a disposable PostgreSQL cluster

Use Python 3.13 and PostgreSQL major 18. The verification workflow pins PostgreSQL 18.7. The application uses Python's standard library and the official PostgreSQL distribution. Python and PostgreSQL are external prerequisites. Python handles the CLI, structured plans, statistics and reporting. Native PostgreSQL handles SQL planning and execution on Windows and Linux. [Python license](https://docs.python.org/3/license.html) · [PostgreSQL license](https://www.postgresql.org/about/licence/)

Use a private temporary data directory and a fresh loopback server with separate fixture administration and analysis roles. The application builds every executable statement from a reviewed catalog or fixed setup SQL. Offline plan input reaches the parser only. User-supplied SQL and connection addresses are outside the interface. PostgreSQL cancellation limits and process cleanup bound failures. The CLI has no dependency on an existing PostgreSQL service or network infrastructure.

PgHero 4.1.0 provides a PostgreSQL performance dashboard. This original CLI runs repeatable experiments and analyzes exported JSON locally. It uses no PgHero code, branding, package or dataset. [Versioned PgHero README](https://github.com/ankane/pghero/blob/v4.1.0/README.md)

Planned and measured times have separate meanings. PostgreSQL defines cost units, per-loop actuals and inclusive buffers. The tool will expose these semantics directly. [EXPLAIN SQL reference](https://www.postgresql.org/docs/18/sql-explain.html) · [Reading EXPLAIN plans](https://www.postgresql.org/docs/18/using-explain.html)
