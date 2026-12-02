"""Archive rows before the spend-log cleanup job deletes them."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Final, Protocol
from urllib.parse import parse_qs, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from litellm._logging import verbose_proxy_logger

DEFAULT_ARCHIVE_ROOT: Final = Path("/opt/litellm/backups")
DEFAULT_ARCHIVE_TIMEZONE: Final = "Asia/Shanghai"
MIN_FREE_BYTES: Final = 256 * 1024 * 1024
_ARCHIVE_ROOT_ENV: Final = "LITELLM_LOG_ARCHIVE_ROOT"
_TEMP_KEYS_TABLE: Final = "litellm_archive_batch_keys"


class LogArchiveError(RuntimeError):
    """An archive could not be completed, so the matching rows must not be deleted."""


@dataclass(frozen=True, slots=True)
class ArchiveDependency:
    table_name: str
    file_name: str
    join_key: str


@dataclass(frozen=True, slots=True)
class ArchiveTableSpec:
    table_name: str
    file_name: str
    key_columns: tuple[str, ...]
    time_column: str
    dependencies: tuple[ArchiveDependency, ...] = ()
    includes_code_audit: bool = False


@dataclass(frozen=True, slots=True)
class ArchiveDateRange:
    started_at: datetime
    ended_at: datetime
    directory_name: str


ARCHIVE_TABLE_SPECS: Final[Mapping[str, ArchiveTableSpec]] = {
    "LiteLLM_SpendLogs": ArchiveTableSpec(
        table_name="LiteLLM_SpendLogs",
        file_name="spend_logs",
        key_columns=("request_id", "startTime"),
        time_column="startTime",
    ),
    "LiteLLM_SpendLogToolIndex": ArchiveTableSpec(
        table_name="LiteLLM_SpendLogToolIndex",
        file_name="spend_log_tool_index",
        key_columns=("request_id", "tool_name"),
        time_column="start_time",
    ),
    "LiteLLM_CodeAuditRun": ArchiveTableSpec(
        table_name="LiteLLM_CodeAuditRun",
        file_name="code_audit_runs",
        key_columns=("run_id",),
        time_column="started_at",
        dependencies=(
            ArchiveDependency(
                table_name="LiteLLM_CodeAuditFinding",
                file_name="code_audit_findings",
                join_key="run_id",
            ),
        ),
        includes_code_audit=True,
    ),
}


@dataclass(slots=True)
class ArchiveContext:
    directory: Path
    include_code_audit: bool
    run_id: str
    timezone_name: str = DEFAULT_ARCHIVE_TIMEZONE
    _batch_counters: dict[str, int] = field(  # mutable-ok: per-run batch sequence counters
        default_factory=dict
    )
    _table_date_ranges: dict[str, ArchiveDateRange] = field(  # mutable-ok: one calibrated range per table and run
        default_factory=dict
    )

    def next_batch_stem(self, table_name: str, file_name: str) -> str:
        sequence: Final = self._batch_counters.get(table_name, 0) + 1
        self._batch_counters[table_name] = sequence
        return f"run_{self.run_id}__{_safe_name(file_name)}__batch_{sequence:06d}"

    def date_range_directory(self, directory_name: str) -> Path:
        date_directory: Final = self.directory / directory_name
        date_directory.mkdir(exist_ok=True, mode=0o700)
        os.chmod(date_directory, 0o700)
        _sync_directory(self.directory)
        return date_directory

    def resolve_date_range(
        self, table_name: str, resolver: Callable[[], ArchiveDateRange]
    ) -> ArchiveDateRange:
        cached: Final = self._table_date_ranges.get(table_name)
        if cached is not None:
            return cached
        date_range: Final = resolver()
        self._table_date_ranges[table_name] = date_range
        return date_range


def _safe_name(value: str) -> str:
    return "".join(character if character.isalnum() or character in ("-", "_") else "_" for character in value).lower()


def _sync_directory(directory: Path) -> None:
    """Persist directory entries before the matching database delete can commit."""
    if os.name == "nt":
        return
    descriptor: Final = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _archive_root() -> Path:
    return Path(os.getenv(_ARCHIVE_ROOT_ENV, str(DEFAULT_ARCHIVE_ROOT))).expanduser().resolve()


def resolve_archive_directory(directory: str | None) -> Path:
    if not directory or not directory.strip():
        raise LogArchiveError("A server-side archive directory is required")
    root: Final = _archive_root()
    target: Final = Path(directory).expanduser().resolve()
    if target != root and root not in target.parents:
        raise LogArchiveError(f"Archive directory must stay under {root}")
    if target.exists() and not target.is_dir():
        raise LogArchiveError(f"Archive path is not a directory: {target}")
    return target


def validate_archive_directory(directory: str | None) -> Path:
    target: Final = resolve_archive_directory(directory)
    root: Final = _archive_root()
    if not root.exists() or not root.is_dir():
        raise LogArchiveError(
            f"Archive root {root} does not exist. Mount the backup directory into the LiteLLM container first."
        )
    try:
        target.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(target, 0o700)
    except OSError as exc:
        raise LogArchiveError(f"Cannot create archive directory {target}: {exc}") from exc
    if not os.access(target, os.W_OK):
        raise LogArchiveError(f"Archive directory is not writable: {target}")
    if shutil.disk_usage(target).free < MIN_FREE_BYTES:
        raise LogArchiveError(f"Archive directory has less than {MIN_FREE_BYTES} bytes free: {target}")
    return target


def build_archive_context(settings: Mapping[str, object]) -> ArchiveContext | None:
    enabled: Final = settings.get("maximum_spend_logs_cleanup_archive_enabled") is True
    if not enabled:
        return None

    raw_directory: Final = settings.get("maximum_spend_logs_cleanup_archive_directory")
    directory: Final = validate_archive_directory(raw_directory if isinstance(raw_directory, str) else None)

    include_code_audit: Final = settings.get("maximum_spend_logs_cleanup_archive_include_code_audit")
    run_id: Final = f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}_{uuid.uuid4().hex[:8]}"
    raw_timezone: Final = settings.get("maximum_spend_logs_cleanup_timezone")
    timezone_name: Final = (
        raw_timezone.strip() if isinstance(raw_timezone, str) and raw_timezone.strip() else DEFAULT_ARCHIVE_TIMEZONE
    )
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise LogArchiveError(f"Unknown cleanup timezone: {timezone_name}") from exc
    return ArchiveContext(
        directory=directory,
        include_code_audit=include_code_audit is not False,
        run_id=run_id,
        timezone_name=timezone_name,
    )


def archive_spec_for(table_name: str, context: ArchiveContext) -> ArchiveTableSpec | None:
    spec: Final = ARCHIVE_TABLE_SPECS.get(table_name)
    if spec is None:
        return None
    if spec.includes_code_audit and not context.include_code_audit:
        return None
    return spec


def format_archive_date_range(started_at: object, ended_at: object, timezone_name: str) -> ArchiveDateRange:
    if not isinstance(started_at, datetime) or not isinstance(ended_at, datetime):
        raise LogArchiveError("Archived rows did not return datetime range boundaries")
    try:
        archive_timezone: Final = ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise LogArchiveError(f"Unknown cleanup timezone: {timezone_name}") from exc
    utc_started_at: Final = (
        started_at.replace(tzinfo=timezone.utc) if started_at.tzinfo is None else started_at.astimezone(timezone.utc)
    )
    utc_ended_at: Final = (
        ended_at.replace(tzinfo=timezone.utc) if ended_at.tzinfo is None else ended_at.astimezone(timezone.utc)
    )
    local_started_at: Final = utc_started_at.astimezone(archive_timezone)
    local_ended_at: Final = utc_ended_at.astimezone(archive_timezone)
    started_label: Final = local_started_at.strftime("%Y%m%d")
    ended_label: Final = local_ended_at.strftime("%Y%m%d")
    return ArchiveDateRange(
        started_at=local_started_at,
        ended_at=local_ended_at,
        directory_name=f"{started_label}-{ended_label}",
    )


def _database_url() -> str:
    url: Final = os.getenv("DIRECT_URL") or os.getenv("DATABASE_URL")
    if not url:
        raise LogArchiveError("DIRECT_URL or DATABASE_URL is required for log archiving")
    return url


def _connection_url() -> str:
    url: Final = _database_url()
    try:
        from litellm_proxy_extras.utils import ProxyExtrasDBManager

        return ProxyExtrasDBManager._strip_prisma_query_params(url)  # pyright: ignore[reportPrivateUsage]  # URL params
    except Exception:
        return url


def _connection_schema() -> str | None:
    values: Final = parse_qs(urlparse(_database_url()).query).get("schema")
    schema: Final = values[0].strip() if values and values[0].strip() else None
    return schema


def _set_timeouts(connection: object, timeout_ms: int) -> None:
    connection.execute(  # pyright: ignore[reportAttributeAccessIssue]  # psycopg connection
        f"SET LOCAL statement_timeout = {timeout_ms}"
    )
    connection.execute(  # pyright: ignore[reportAttributeAccessIssue]  # psycopg connection
        f"SET LOCAL lock_timeout = {timeout_ms}"
    )


class _CopyStream(Protocol):
    def __enter__(self) -> "_CopyStream": ...

    def __exit__(self, *args: object) -> None: ...

    def read(self) -> bytes: ...


class _CursorLike(Protocol):
    def copy(self, query: str) -> _CopyStream: ...


class _ConnectionLike(Protocol):
    def cursor(self) -> _CursorLike: ...


class _HashingWriter:
    """Hash the compressed bytes as gzip writes them, avoiding a second file read."""

    def __init__(self, target: BinaryIO):
        self.target: Final = target
        self.digest: Final = hashlib.sha256()

    def write(self, data: bytes) -> int:
        written: Final = self.target.write(data)
        self.digest.update(data[:written])
        return written

    def flush(self) -> None:
        self.target.flush()

    def hexdigest(self) -> str:
        return self.digest.hexdigest()


def _copy_rows_to_gzip(
    connection: _ConnectionLike,
    query: str,
    part_path: Path,
) -> tuple[int, str]:
    with part_path.open("wb") as raw_file:
        writer: Final = _HashingWriter(raw_file)
        with gzip.GzipFile(filename="", mode="wb", fileobj=writer, compresslevel=6) as compressed:
            with connection.cursor().copy(query) as copy:
                while chunk := copy.read():
                    compressed.write(chunk)
        raw_file.flush()
        os.fsync(raw_file.fileno())
    os.chmod(part_path, 0o600)
    return part_path.stat().st_size, writer.hexdigest()


def archive_and_delete_batch(
    *,
    context: ArchiveContext,
    spec: ArchiveTableSpec,
    cutoff: datetime,
    batch_size: int,
    timeout_ms: int,
) -> int:
    """Archive and delete one locked batch in the same PostgreSQL transaction."""

    try:
        import psycopg
        from psycopg import sql
    except ImportError as exc:
        raise LogArchiveError("psycopg is required for log archiving") from exc

    try:
        free_bytes: Final = shutil.disk_usage(context.directory).free
    except OSError as exc:
        raise LogArchiveError(f"Cannot read free space for archive directory {context.directory}: {exc}") from exc
    if free_bytes < MIN_FREE_BYTES:
        raise LogArchiveError(f"Archive directory has less than {MIN_FREE_BYTES} bytes free: {context.directory}")

    part_files: Final[list[Path]] = []  # mutable-ok: cleanup list for files not yet renamed
    schema: Final = _connection_schema()
    keys_table: Final = sql.Identifier(_TEMP_KEYS_TABLE)
    table: Final = sql.Identifier(spec.table_name)
    key_columns: Final = sql.SQL(", ").join(sql.Identifier(column) for column in spec.key_columns)
    time_column: Final = sql.Identifier(spec.time_column)

    try:
        with psycopg.connect(_connection_url(), connect_timeout=10) as connection:
            with connection.transaction():
                _set_timeouts(connection, timeout_ms)
                if schema is not None:
                    connection.execute(sql.SQL("SET LOCAL search_path TO {}").format(sql.Identifier(schema)))
                connection.execute(
                    sql.SQL("CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT {} FROM {} WITH NO DATA").format(
                        keys_table,
                        key_columns,
                        table,
                    )
                )
                connection.execute(
                    sql.SQL(
                        "INSERT INTO {} SELECT {} FROM {} "
                        "WHERE {} < %s ORDER BY {} LIMIT %s FOR UPDATE SKIP LOCKED"
                    ).format(keys_table, key_columns, table, time_column, time_column),
                    (cutoff, batch_size),
                )
                row: Final = connection.execute(
                    sql.SQL("SELECT count(*) FROM {}").format(keys_table)
                ).fetchone()
                row_count: Final = int(row[0]) if row is not None else 0
                if row_count == 0:
                    return 0

                join_columns: Final = sql.SQL(", ").join(sql.Identifier(column) for column in spec.key_columns)
                date_range_row: Final = connection.execute(
                    sql.SQL(
                        "SELECT min(t.{}) AS started_at, max(t.{}) AS ended_at "
                        "FROM {} AS t JOIN {} AS k USING ({})"
                    ).format(time_column, time_column, table, keys_table, join_columns)
                ).fetchone()
                if date_range_row is None:
                    raise LogArchiveError(f"Archived {spec.table_name} rows did not return a date range")
                batch_date_range: Final = format_archive_date_range(
                    date_range_row[0],
                    date_range_row[1],
                    context.timezone_name,
                )

                def resolve_cleanup_date_range() -> ArchiveDateRange:
                    scope_range_row: Final = connection.execute(
                        sql.SQL(
                            "SELECT min(t.{}) AS started_at, max(t.{}) AS ended_at "
                            "FROM {} AS t WHERE t.{} < %s"
                        ).format(
                            time_column,
                            time_column,
                            table,
                            time_column,
                        ),
                        (cutoff,),
                    ).fetchone()
                    if scope_range_row is None:
                        raise LogArchiveError(f"Archived {spec.table_name} rows did not return a cleanup range")
                    return format_archive_date_range(
                        scope_range_row[0],
                        scope_range_row[1],
                        context.timezone_name,
                    )

                cleanup_date_range: Final = context.resolve_date_range(
                    spec.table_name, resolve_cleanup_date_range
                )
                date_directory: Final = context.date_range_directory(cleanup_date_range.directory_name)
                batch_stem: Final = context.next_batch_stem(spec.table_name, spec.file_name)

                files: Final[list[dict[str, object]]] = []  # mutable-ok: accumulated manifest entries
                export_specs: Final[tuple[tuple[str, str, sql.Composable], ...]] = (
                    (
                        spec.table_name,
                        spec.file_name,
                        sql.SQL("SELECT t.* FROM {} AS t JOIN {} AS k USING ({})").format(
                            table,
                            keys_table,
                            join_columns,
                        ),
                    ),
                    *tuple(
                        (
                            dependency.table_name,
                            dependency.file_name,
                            sql.SQL("SELECT d.* FROM {} AS d JOIN {} AS k ON d.{} = k.{}").format(
                                sql.Identifier(dependency.table_name),
                                keys_table,
                                sql.Identifier(dependency.join_key),
                                sql.Identifier(spec.key_columns[0]),
                            ),
                        )
                        for dependency in spec.dependencies
                    ),
                )

                for table_name, file_name, select_statement in export_specs:
                    output_stem: Final = (
                        batch_stem if table_name == spec.table_name else f"{batch_stem}__{_safe_name(file_name)}"
                    )
                    part_path = date_directory / f"{output_stem}.csv.gz.part"
                    final_path = date_directory / f"{output_stem}.csv.gz"
                    part_files.append(part_path)
                    copy_query = sql.SQL(
                        "COPY ({}) TO STDOUT WITH (FORMAT csv, HEADER true, ENCODING 'UTF8')"
                    ).format(select_statement)
                    size_bytes, checksum = _copy_rows_to_gzip(
                        connection,
                        copy_query.as_string(connection),
                        part_path,
                    )
                    os.replace(part_path, final_path)
                    files.append(
                        {
                            "table": table_name,
                            "file": final_path.relative_to(context.directory).as_posix(),
                            "size_bytes": size_bytes,
                            "sha256": checksum,
                        }
                    )

                manifest_path: Final = date_directory / f"{batch_stem}.manifest.json.part"
                final_manifest: Final = date_directory / f"{batch_stem}.manifest.json"
                manifest: Final = {
                    "archived_at": datetime.now(timezone.utc).isoformat(),
                    "cutoff": cutoff.isoformat(),
                    "date_range_from": cleanup_date_range.started_at.isoformat(),
                    "date_range_to": cleanup_date_range.ended_at.isoformat(),
                    "batch_from": batch_date_range.started_at.isoformat(),
                    "batch_to": batch_date_range.ended_at.isoformat(),
                    "timezone": context.timezone_name,
                    "date_range_directory": cleanup_date_range.directory_name,
                    "root_table": spec.table_name,
                    "root_rows": row_count,
                    "files": files,
                }
                with manifest_path.open("w", encoding="utf-8") as manifest_file:
                    manifest_file.write(json.dumps(manifest, indent=2))
                    manifest_file.flush()
                    os.fsync(manifest_file.fileno())
                os.chmod(manifest_path, 0o600)
                os.replace(manifest_path, final_manifest)
                _sync_directory(date_directory)

                delete_sql: Final = sql.SQL("DELETE FROM {} AS t USING {} AS k WHERE {}").format(
                    table,
                    keys_table,
                    sql.SQL(" AND ").join(
                        sql.SQL("t.{} = k.{}").format(sql.Identifier(column), sql.Identifier(column))
                        for column in spec.key_columns
                    ),
                )
                deleted: Final = connection.execute(delete_sql).rowcount
                if deleted != row_count:
                    raise LogArchiveError(
                        f"Archived {row_count} {spec.table_name} rows but deleted {deleted}; rolling back"
                    )
        verbose_proxy_logger.info(
            "Archived %d %s rows to %s",
            row_count,
            spec.table_name,
            date_directory,
        )
        return row_count
    except Exception as exc:
        for path in part_files:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        if isinstance(exc, LogArchiveError):
            raise
        raise LogArchiveError(f"Failed to archive {spec.table_name} batch in {context.directory}: {exc}") from exc
