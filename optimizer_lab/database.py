"""Own a temporary PostgreSQL 18 cluster and expose only reviewed lab operations."""

from __future__ import annotations

from contextlib import contextmanager
import csv
import ctypes
import ctypes.util
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import tempfile

from .workloads import WORKLOADS, Workload, read_sql


POSTGRES_MAJOR = 18
SEED = 28121
ACCOUNT_ROWS = 2_000
ORDER_ROWS = 100_000
READER_TIMEOUT_MS = 5_000
OWNER_TIMEOUT_MS = 45_000
LOCK_TIMEOUT_MS = 2_000
CONNECT_TIMEOUT_S = 5
LOOPBACK = "127.0.0.1"
DATABASE_NAME = "optimizer_lab"
BOOTSTRAP_ROLE = "optimizer_bootstrap"
OWNER_ROLE = "optimizer_owner"
READER_ROLE = "optimizer_reader"
_EXECUTABLES = ("initdb", "postgres", "pg_ctl")


class LabError(RuntimeError):
    """A safe, actionable error from a native PostgreSQL lab operation."""


class LabUnavailable(LabError):
    """PostgreSQL 18 prerequisites are unavailable."""


class QueryError(LabError):
    """A PostgreSQL error with a SQLSTATE and no SQL or credential disclosure."""

    def __init__(self, sqlstate: str) -> None:
        self.sqlstate = sqlstate
        super().__init__(f"PostgreSQL rejected a lab operation (SQLSTATE {sqlstate}).")


def _executable(bin_dir: Path, name: str) -> Path:
    suffix = ".exe" if os.name == "nt" else ""
    return bin_dir / f"{name}{suffix}"


def find_pg_bin(explicit: Path | None = None) -> Path:
    configured = os.environ.get("SQL_LAB_PG_BIN")
    if explicit is not None or configured:
        candidates = [Path(explicit or configured)]
    else:
        installed = (
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PostgreSQL" / "18" / "bin"
            if os.name == "nt" else Path("/usr/lib/postgresql/18/bin")
        )
        on_path = shutil.which("postgres")
        candidates = [installed]
        if on_path:
            candidates.append(Path(on_path).parent)
    for candidate in candidates:
        if all(_executable(candidate, name).is_file() for name in _EXECUTABLES):
            return candidate.resolve()
    raise LabUnavailable("PostgreSQL 18 tools were not found. Set SQL_LAB_PG_BIN to their bin directory.")


def _process(
    executable: Path, *arguments: str, timeout: int, operation: str, capture: bool = True,
) -> subprocess.CompletedProcess[str]:
    environment = {key: value for key, value in os.environ.items() if not key.upper().startswith("PG")}
    try:
        # A Windows descendant can keep inherited pipes open after the helper exits.
        # A regular file retains diagnostic output without making process completion depend on those handles.
        with tempfile.TemporaryFile(mode="w+b") as error_log:
            result = subprocess.run(
                [str(executable), *arguments], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                stderr=error_log if operation == "initialization" else subprocess.DEVNULL,
                encoding="utf-8", errors="replace", timeout=timeout, env=environment,
            )
            if result.returncode:
                detail = ""
                if operation == "initialization":
                    error_log.seek(max(0, error_log.seek(0, os.SEEK_END) - 2048))
                    detail = _initdb_failure(error_log.read(2048), executable, arguments)
                raise LabError(f"Native PostgreSQL {operation} failed (exit {result.returncode}).{detail}")
    except (OSError, subprocess.TimeoutExpired) as error:
        raise LabError(f"Native PostgreSQL {operation} could not finish within its process boundary.") from error
    return result


def _initdb_failure(error: bytes, executable: Path, arguments: tuple[str, ...]) -> str:
    text = error.decode("utf-8", errors="replace")
    parents = {str(executable.parent), str(Path(tempfile.gettempdir()).resolve())}
    for argument in arguments:
        key, _, value = argument.partition("=")
        if key == "--pwfile":
            parents.add(value)
        elif Path(argument).is_absolute():
            parents.add(str(Path(argument).parent))
    for path in sorted(parents, key=len, reverse=True):
        if path:
            text = re.sub(re.escape(path), "<local path>", text, flags=re.IGNORECASE)
            text = re.sub(re.escape(path.replace("\\", "/")), "<local path>", text, flags=re.IGNORECASE)
    text = re.sub(r"\b[0-9a-f]{64}\b", "<redacted>", text, flags=re.IGNORECASE)
    lines = [line for line in text.splitlines() if line.startswith(("initdb:", "child process"))]
    detail = " ".join("".join(char for char in line if char.isprintable()) for line in lines)[-512:]
    return f" {detail}" if detail else ""


def _allow_windows_server_user(workspace: Path) -> None:
    if os.name != "nt" or not ctypes.windll.shell32.IsUserAnAdmin():
        return
    system_tools = Path(os.environ["SystemRoot"]) / "System32"
    identity = _process(system_tools / "whoami.exe", "/user", "/fo", "csv", "/nh",
                        timeout=10, operation="Windows identity lookup")
    columns = next(csv.reader(identity.stdout.splitlines()), [])
    if len(columns) != 2 or not re.fullmatch(r"S-1-(?:\d+-)+\d+", columns[1], flags=re.ASCII):
        raise LabError("Could not identify the Windows account for the temporary cluster ACL.")
    # PostgreSQL starts with a restricted token. Add an inheritable grant for this exact user to its new directory.
    _process(system_tools / "icacls.exe", str(workspace), "/grant", f"*{columns[1]}:(OI)(CI)M", "/Q",
             timeout=10, operation="Windows temporary cluster permissions", capture=False)


class _Libpq:
    """A small typed binding to the PostgreSQL client already shipped with the server."""

    def __init__(self, bin_dir: Path) -> None:
        try:
            if os.name == "nt":
                with os.add_dll_directory(str(bin_dir)):
                    library = ctypes.CDLL(str(bin_dir / "libpq.dll"))
            else:
                library = ctypes.CDLL(ctypes.util.find_library("pq") or "libpq.so.5")
        except OSError as error:
            raise LabUnavailable("The native PostgreSQL libpq client library could not be loaded.") from error

        pointer = ctypes.c_void_p
        string = ctypes.c_char_p
        strings = ctypes.POINTER(string)
        integer = ctypes.c_int
        self.connect = self._bind(library.PQconnectdbParams, pointer, strings, strings, integer)
        self.finish = self._bind(library.PQfinish, None, pointer)
        self.status = self._bind(library.PQstatus, integer, pointer)
        self.server_version = self._bind(library.PQserverVersion, integer, pointer)
        self.version = self._bind(library.PQlibVersion, integer)
        self.password_used = self._bind(library.PQconnectionUsedPassword, integer, pointer)
        self.execute = self._bind(library.PQexec, pointer, pointer, string)
        self.execute_params = self._bind(
            library.PQexecParams, pointer, pointer, string, integer,
            pointer, strings, pointer, pointer, integer,
        )
        self.result_status = self._bind(library.PQresultStatus, integer, pointer)
        self.error_field = self._bind(library.PQresultErrorField, string, pointer, integer)
        self.clear = self._bind(library.PQclear, None, pointer)
        self.row_count = self._bind(library.PQntuples, integer, pointer)
        self.field_count = self._bind(library.PQnfields, integer, pointer)
        self.is_null = self._bind(library.PQgetisnull, integer, pointer, integer, integer)
        self.value = self._bind(library.PQgetvalue, string, pointer, integer, integer)
        self.get_cancel = self._bind(library.PQgetCancel, pointer, pointer)
        self.cancel = self._bind(library.PQcancel, integer, pointer, pointer, integer)
        self.free_cancel = self._bind(library.PQfreeCancel, None, pointer)

    @staticmethod
    def _bind(function, result, *parameters):
        function.restype = result
        function.argtypes = list(parameters)
        return function


class _Connection:
    def __init__(
        self, client: _Libpq, *, port: int, database: str, user: str,
        password: str, read_only: bool,
    ) -> None:
        if any(key.upper().startswith("PG") for key in os.environ):
            raise LabError("Clear inherited PG* environment overrides before opening the isolated lab.")
        self.client = client
        self._cancel = None
        timeout = READER_TIMEOUT_MS if read_only else OWNER_TIMEOUT_MS
        parameters = {
            "host": LOOPBACK,
            "hostaddr": LOOPBACK,
            "port": str(port),
            "dbname": database,
            "user": user,
            "password": password,
            "connect_timeout": str(CONNECT_TIMEOUT_S),
            "sslmode": "disable",
            "gssencmode": "disable",
            "client_encoding": "UTF8",
            "application_name": user,
            "options": (
                f"-c statement_timeout={timeout} -c lock_timeout={LOCK_TIMEOUT_MS} "
                f"-c idle_in_transaction_session_timeout={timeout} "
                f"-c default_transaction_read_only={'on' if read_only else 'off'} "
                "-c search_path=pg_catalog -c timezone=UTC -c datestyle=ISO,YMD"
            ),
        }
        array = ctypes.c_char_p * (len(parameters) + 1)
        keys = array(*(key.encode("ascii") for key in parameters), None)
        values = array(*(value.encode("ascii") for value in parameters.values()), None)
        self._handle = client.connect(keys, values, 0)
        if (
            not self._handle or client.status(self._handle) != 0
            or client.server_version(self._handle) // 10_000 != POSTGRES_MAJOR
            or not client.password_used(self._handle)
        ):
            self.close()
            raise LabError("Could not authenticate to the owned loopback PostgreSQL 18 cluster.")
        self._cancel = client.get_cancel(self._handle)

    def close(self) -> None:
        if self._cancel:
            self.client.free_cancel(self._cancel)
            self._cancel = None
        if self._handle:
            self.client.finish(self._handle)
            self._handle = None

    def cancel(self) -> None:
        message = ctypes.create_string_buffer(256)
        if not self._cancel or not self.client.cancel(self._cancel, message, len(message)):
            raise LabError("Could not send cancellation to the lab query.")

    def execute(self, statement: str, params: tuple[str | int, ...] = ()) -> list[list[str | None]]:
        if not self._handle:
            raise LabError("The lab connection is closed.")
        query = statement.encode("utf-8")
        if params:
            array = ctypes.c_char_p * len(params)
            values = array(*(str(value).encode("utf-8") for value in params))
            result = self.client.execute_params(self._handle, query, len(params), None, values, None, None, 0)
        else:
            result = self.client.execute(self._handle, query)
        if not result:
            raise LabError("The native PostgreSQL client returned no result.")
        try:
            status = self.client.result_status(result)
            if status not in (1, 2):  # PGRES_COMMAND_OK, PGRES_TUPLES_OK
                code = self.client.error_field(result, ord("C"))
                raise QueryError(code.decode("ascii") if code else "unknown")
            return [
                [
                    None if self.client.is_null(result, row, field)
                    else self.client.value(result, row, field).decode("utf-8")
                    for field in range(self.client.field_count(result))
                ]
                for row in range(self.client.row_count(result))
            ]
        finally:
            self.client.clear(result)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((LOOPBACK, 0))
        return listener.getsockname()[1]


def _disk_needed_bytes(scale: int) -> int:
    return (160 + 70 * scale) * 1024 * 1024


class Lab:
    """Context-managed cluster with separate fixture owner and read-only runner."""

    def __init__(self, pg_bin: Path | None = None, scale: int = 1) -> None:
        if type(scale) is not int or not 1 <= scale <= 4:
            raise LabError("Fixture scale must be an integer from 1 through 4.")
        self.bin_dir = find_pg_bin(pg_bin)
        self.scale = scale
        self.metadata: dict[str, object] = {
            "postgresql_major": POSTGRES_MAJOR,
            "seed": SEED,
            "scale": scale,
            "host": LOOPBACK,
            "reader_role": READER_ROLE,
            "fixture_owner_role": OWNER_ROLE,
            "statement_timeout_ms": READER_TIMEOUT_MS,
            "fixture_statement_timeout_ms": OWNER_TIMEOUT_MS,
            "lock_timeout_ms": LOCK_TIMEOUT_MS,
            "connect_timeout_seconds": CONNECT_TIMEOUT_S,
            "connection_count": 2,
            "query_concurrency": 1,
        }
        self._workspace: Path | None = None
        self._owner: _Connection | None = None
        self._reader: _Connection | None = None

    def __enter__(self) -> Lab:
        if self._workspace is not None:
            raise LabError("The lab already owns an active cluster.")
        if any(key.upper().startswith("PG") for key in os.environ):
            raise LabError("Clear inherited PG* environment overrides before opening the isolated lab.")
        version = _process(
            _executable(self.bin_dir, "postgres"), "--version", timeout=10, operation="version check",
        ).stdout.strip()
        if re.search(r"PostgreSQL\) 18(?:\.|\s|$)", version) is None:
            raise LabUnavailable("The isolated lab requires native PostgreSQL major version 18.")
        if shutil.disk_usage(tempfile.gettempdir()).free < _disk_needed_bytes(self.scale):
            raise LabError("Insufficient free space for the requested disposable fixture scale.")
        client = _Libpq(self.bin_dir)
        self._workspace = Path(tempfile.mkdtemp(prefix="sql-optimizer-lab-")).resolve()
        try:
            self._start(client)
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()

    def _start(self, client: _Libpq) -> None:
        workspace = self._workspace
        assert workspace is not None
        _allow_windows_server_user(workspace)
        data_dir = workspace / "cluster"
        passwords = {role: secrets.token_hex(32) for role in (BOOTSTRAP_ROLE, OWNER_ROLE, READER_ROLE)}
        password_file = workspace / "bootstrap-password"
        try:
            with password_file.open("x", encoding="ascii") as output:
                output.write(passwords[BOOTSTRAP_ROLE] + "\n")
            _process(
                _executable(self.bin_dir, "initdb"), "-D", str(data_dir),
                "--username", BOOTSTRAP_ROLE, "--pwfile", str(password_file), "--auth", "scram-sha-256",
                "--encoding=UTF8", "--locale=C", "--no-instructions", timeout=90, operation="initialization",
                capture=False,
            )
        finally:
            password_file.unlink(missing_ok=True)

        port = _free_port()
        with (data_dir / "postgresql.conf").open("a", encoding="ascii") as config:
            config.write(
                f"\nlisten_addresses = '{LOOPBACK}'\nport = {port}\n"
                "unix_socket_directories = ''\nmax_connections = 8\n"
                "shared_buffers = '32MB'\nwork_mem = '4MB'\njit = off\n"
                "password_encryption = 'scram-sha-256'\nlog_min_error_statement = 'panic'\n"
            )
        _process(
            _executable(self.bin_dir, "pg_ctl"), "-D", str(data_dir), "-l", str(workspace / "postgres.log"),
            "-w", "-t", "30", "start", timeout=40, operation="start", capture=False,
        )
        bootstrap = _Connection(
            client, port=port, database="postgres", user=BOOTSTRAP_ROLE,
            password=passwords[BOOTSTRAP_ROLE], read_only=False,
        )
        try:
            for role in (OWNER_ROLE, READER_ROLE):
                # The fixed role and hex password are generated solely within this fresh cluster.
                bootstrap.execute(
                    f"CREATE ROLE {role} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION "
                    f"NOBYPASSRLS PASSWORD '{passwords[role]}'"
                )
            bootstrap.execute(f"CREATE DATABASE {DATABASE_NAME} OWNER {OWNER_ROLE}")
            bootstrap.execute(f"REVOKE ALL ON DATABASE {DATABASE_NAME} FROM PUBLIC")
            bootstrap.execute(f"GRANT CONNECT ON DATABASE {DATABASE_NAME} TO {READER_ROLE}")
            bootstrap.execute(f"ALTER ROLE {READER_ROLE} SET default_transaction_read_only = on")
            bootstrap.execute(f"ALTER ROLE {BOOTSTRAP_ROLE} NOLOGIN")
        finally:
            bootstrap.close()
        self._owner = _Connection(
            client, port=port, database=DATABASE_NAME, user=OWNER_ROLE,
            password=passwords[OWNER_ROLE], read_only=False,
        )
        self._reader = _Connection(
            client, port=port, database=DATABASE_NAME, user=READER_ROLE,
            password=passwords[READER_ROLE], read_only=True,
        )
        self._fixture_owner.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
        identity = self._analysis_runner.execute(
            "SELECT current_database(), current_user, host(inet_server_addr()), "
            "current_setting('default_transaction_read_only')"
        )
        if identity != [[DATABASE_NAME, READER_ROLE, LOOPBACK, "on"]]:
            raise LabError("The lab connection did not match the owned read-only database identity.")
        self.metadata.update({
            "server_version": self._analysis_runner.execute("SHOW server_version")[0][0],
            "server_version_num": int(self._analysis_runner.execute("SHOW server_version_num")[0][0]),
            "client_driver": "libpq via Python ctypes",
            "libpq_version_num": client.version(),
            "database": DATABASE_NAME,
            "authentication": "SCRAM-SHA-256 on loopback",
            "planner_settings": {
                name: {"value": value, "unit": unit}
                for name, value, unit in self._analysis_runner.execute(
                    "SELECT name, setting, unit FROM pg_settings WHERE name IN ("
                    "'jit', 'shared_buffers', 'work_mem', 'default_statistics_target', "
                    "'random_page_cost', 'seq_page_cost', 'effective_cache_size', "
                    "'max_parallel_workers_per_gather', 'hash_mem_multiplier') ORDER BY name"
                )
            },
        })

    def close(self) -> None:
        for connection in (self._reader, self._owner):
            if connection is not None:
                connection.close()
        self._reader = self._owner = None
        workspace = self._workspace
        if workspace is None:
            return
        data_dir = workspace / "cluster"
        if (data_dir / "postmaster.pid").exists():
            _process(
                _executable(self.bin_dir, "pg_ctl"), "-D", str(data_dir), "-m", "fast",
                "-w", "-t", "25", "stop", timeout=35, operation="stop", capture=False,
            )
        if workspace.parent != Path(tempfile.gettempdir()).resolve() or not workspace.name.startswith(
            "sql-optimizer-lab-"
        ) or workspace.resolve() != workspace:
            raise LabError("Refusing to remove a directory outside the allocated temporary lab scope.")
        shutil.rmtree(workspace)
        self._workspace = None

    @property
    def _fixture_owner(self) -> _Connection:
        if self._owner is None:
            raise LabError("Open the owned lab before managing fixtures.")
        return self._owner

    @property
    def _analysis_runner(self) -> _Connection:
        if self._reader is None:
            raise LabError("Open the owned lab before reading fixtures.")
        return self._reader

    def setup(self) -> dict:
        owner = self._fixture_owner
        if owner.execute("SELECT to_regclass('optimizer_data.orders')") == [[None]]:
            with self._fixture_transaction():
                owner.execute(read_sql("schema.sql"))
                owner.execute(read_sql("seed_accounts.sql"), (ACCOUNT_ROWS * self.scale, SEED))
                owner.execute(
                    read_sql("seed_orders.sql"),
                    (ORDER_ROWS * self.scale, ACCOUNT_ROWS * self.scale, SEED),
                )
                owner.execute(f"GRANT USAGE ON SCHEMA optimizer_data TO {READER_ROLE}")
                owner.execute(
                    f"GRANT SELECT ON optimizer_data.accounts, optimizer_data.orders TO {READER_ROLE}"
                )
                self._analyze()
        return self.verify()

    @contextmanager
    def _fixture_transaction(self):
        owner = self._fixture_owner
        owner.execute("BEGIN")
        try:
            yield
            owner.execute("COMMIT")
        except BaseException:
            owner.execute("ROLLBACK")
            raise

    def reset(self) -> dict:
        self._fixture_owner.execute(
            "DROP TABLE IF EXISTS optimizer_data.orders; DROP TABLE IF EXISTS optimizer_data.accounts; "
            "DROP SCHEMA IF EXISTS optimizer_data RESTRICT"
        )
        return self.setup()

    def _analyze(self) -> None:
        self._fixture_owner.execute("ANALYZE optimizer_data.accounts; ANALYZE optimizer_data.orders")

    def verify(self) -> dict:
        reader = self._analysis_runner
        accounts = dict(reader.execute(
            "SELECT segment, count(*) FROM optimizer_data.accounts GROUP BY segment ORDER BY segment"
        ))
        orders = dict(reader.execute(
            "SELECT status, count(*) FROM optimizer_data.orders GROUP BY status ORDER BY status"
        ))
        account_counts = {segment: int(value) for segment, value in accounts.items()}
        order_counts = {status: int(value) for status, value in orders.items()}
        row_counts = {"accounts": sum(account_counts.values()), "orders": sum(order_counts.values())}
        if row_counts != {"accounts": ACCOUNT_ROWS * self.scale, "orders": ORDER_ROWS * self.scale}:
            raise LabError("The synthetic fixture row counts do not match the requested scale.")
        pieces = reader.execute(read_sql("fixture_digest.sql"))
        fingerprint = hashlib.sha256(
            "".join(f"{relation}:{bucket}:{digest}\n" for relation, bucket, digest in pieces).encode("ascii")
        ).hexdigest()
        [[note_null_count, heavy_account_order_count]] = reader.execute(
            "SELECT count(*) FILTER (WHERE note IS NULL), count(*) FILTER (WHERE account_id = 13) "
            "FROM optimizer_data.orders"
        )
        return {
            "seed": SEED, "scale": self.scale, "row_counts": row_counts,
            "account_segment_counts": account_counts, "order_status_counts": order_counts,
            "orders_with_null_note": int(note_null_count), "account_13_order_count": int(heavy_account_order_count),
            "sha256": fingerprint,
        }

    @staticmethod
    def _reviewed(workload: Workload) -> Workload:
        if not isinstance(workload, Workload) or WORKLOADS.get(workload.id) is not workload:
            raise LabError("Select a reviewed workload from the lab catalog.")
        return workload

    def index(self, workload: Workload, enabled: bool) -> dict:
        workload = self._reviewed(workload)
        if type(enabled) is not bool:
            raise LabError("Use a boolean to select the reviewed index state.")
        with self._fixture_transaction():
            index_info = self._index_info(workload)
            if enabled and not index_info:
                self._fixture_owner.execute(workload.index_sql)
                self._analyze()
            elif not enabled and index_info:
                self._fixture_owner.execute(f"DROP INDEX optimizer_data.{workload.index_name}")
                self._analyze()
            index_info = self._index_info(workload)
            definition, size = index_info[0] if index_info else (None, "0")
            expected = workload.index_sql.replace(" (", " USING btree (", 1) if enabled else None
            if len(index_info) != int(enabled) or definition != expected:
                raise LabError("PostgreSQL catalog verification did not match the intended index definition.")
        return {"name": workload.index_name, "enabled": enabled, "bytes": int(size), "definition": definition}

    def _index_info(self, workload: Workload) -> list:
        return self._fixture_owner.execute(
            "SELECT pg_get_indexdef(index_rel.oid), pg_relation_size(index_rel.oid) "
            "FROM pg_index AS idx "
            "JOIN pg_class AS index_rel ON idx.indexrelid = index_rel.oid "
            "JOIN pg_class AS table_rel ON idx.indrelid = table_rel.oid "
            "JOIN pg_namespace AS namespace ON index_rel.relnamespace = namespace.oid "
            "WHERE index_rel.relname = $1::text AND namespace.nspname = 'optimizer_data' "
            "AND table_rel.relname = 'orders' AND idx.indisvalid AND idx.indisready",
            (workload.index_name,),
        )

    def explain(self, workload: Workload, analyze: bool = True) -> bytes:
        workload = self._reviewed(workload)
        options = "ANALYZE, BUFFERS, VERBOSE, SETTINGS, FORMAT JSON" if analyze else "VERBOSE, SETTINGS, FORMAT JSON"
        [[plan]] = self._analysis_runner.execute(f"EXPLAIN ({options}) {workload.query}", workload.parameters)
        return plan.encode("utf-8")

    def rows(self, workload: Workload) -> list[list[str | None]]:
        workload = self._reviewed(workload)
        return self._analysis_runner.execute(workload.query, workload.parameters)
