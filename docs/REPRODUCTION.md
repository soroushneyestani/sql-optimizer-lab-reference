# Reproduction from a clone or source ZIP

Use a regular OS user and Python 3.13. Live commands also need the native PostgreSQL 18 server utilities and `libpq`. Install them from a trusted native distribution. CI pins PostgreSQL 18.7 using the signed PGDG package index on Ubuntu and an SHA-256-verified EDB archive on Windows. The lab starts its own disposable PostgreSQL cluster on loopback. [Security boundaries](SECURITY.md)

For a downloaded source release, keep the ZIP and `SHA256SUMS.txt` in the same directory. Check the entry for `sql-optimizer-lab-v0.1.0-source.zip` before extraction. `Get-FileHash` prints the SHA-256 on Windows. On Ubuntu, `sha256sum --check --ignore-missing SHA256SUMS.txt` verifies the archive and any other release attachments present. Start each command sequence in the directory containing the ZIP. A Git clone can omit the extraction step and start in the repository root.

## Windows PowerShell

```powershell
Get-FileHash -Algorithm SHA256 sql-optimizer-lab-v0.1.0-source.zip
Expand-Archive -LiteralPath sql-optimizer-lab-v0.1.0-source.zip -DestinationPath sql-optimizer-lab-source
Set-Location sql-optimizer-lab-source
python -m venv .venv
$python = Join-Path (Get-Location) '.venv/Scripts/python.exe'
$lab = Join-Path (Get-Location) '.venv/Scripts/sql-optimizer-lab.exe'
& $python -m pip install --require-hashes --only-binary=:all: -r requirements-build.txt
& $python -m pip install --no-deps --no-index --no-build-isolation .
& $python -m pip check
& $lab --help
& $lab analyze --plan tests/plans/nested-parallel.json

# Set this to the actual bin directory of the trusted PostgreSQL 18 installation.
$env:SQL_LAB_PG_BIN = Join-Path $env:ProgramFiles 'PostgreSQL/18/bin'
& $lab doctor
& $lab benchmark --profile full --output benchmark-run
```

## Ubuntu shell

```sh
sha256sum --check --ignore-missing SHA256SUMS.txt
python3.13 -m zipfile -e sql-optimizer-lab-v0.1.0-source.zip sql-optimizer-lab-source
cd sql-optimizer-lab-source
python3.13 -m venv .venv
. .venv/bin/activate
python -m pip install --require-hashes --only-binary=:all: -r requirements-build.txt
python -m pip install --no-deps --no-index --no-build-isolation .
python -m pip check
sql-optimizer-lab --help
sql-optimizer-lab analyze --plan tests/plans/nested-parallel.json

# Set this to the actual bin directory of the trusted PostgreSQL 18 installation.
export SQL_LAB_PG_BIN=/usr/lib/postgresql/18/bin
sql-optimizer-lab doctor
sql-optimizer-lab benchmark --profile full --output benchmark-run
```

The build tools are pinned by distribution hash. The installed application has zero Python runtime package dependencies. For the live commands, use a shell with inherited PostgreSQL `PG*` overrides cleared. `SQL_LAB_PG_BIN` is an optional tool location override that is supplied through the shell or `--pg-bin`. The [.env.example](../.env.example) illustrates the variable without supplying credentials. `doctor` reports the server version, client version and lab settings. Use a new output directory for each benchmark.

## Build and verification

Use the virtual environment commands above for build tools and `python -m build --no-isolation --outdir <new-dir> .` to produce the wheel and Python source distribution. A fresh environment can install the wheel with `python -m pip install --no-deps --no-index <wheel-path>`. For the Python source distribution, install the same hash-pinned build requirements and then use `python -m pip install --no-deps --no-index --no-build-isolation <sdist-path>`. In either environment, run `python -m pip check` and the installed `sql-optimizer-lab --help`. Use the source ZIP or clone for sample plans and the full test suite.

Use `python scripts/verify.py --quick` for offline tests and `python scripts/verify.py` for the live suite and smoke benchmark. In a Git clone, `python scripts/package_source.py --commit <full-sha> --output <new-dir> --extract <new-dir>` generates the deterministic release ZIP and checks extracted files against Git blobs. `python scripts/public_distribution.py --source-zip <zip-path> --output <new-dir>` verifies fresh installations and executes CLI probes. Its `--offline-only` mode limits probes to commands that need no PostgreSQL server. [Verification matrix](TESTING.md)
