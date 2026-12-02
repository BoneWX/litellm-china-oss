import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

import pytest

from litellm.proxy.db.db_transaction_queue.log_archive import (
    ArchiveContext,
    ArchiveDateRange,
    LogArchiveError,
    _copy_rows_to_gzip,
    _connection_schema,
    archive_spec_for,
    build_archive_context,
    format_archive_date_range,
    resolve_archive_directory,
)


def test_archive_directory_must_stay_under_configured_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root: Final = tmp_path / "backups"
    root.mkdir()
    monkeypatch.setenv("LITELLM_LOG_ARCHIVE_ROOT", str(root))

    assert resolve_archive_directory(str(root / "cleanup")) == root / "cleanup"
    with pytest.raises(LogArchiveError):
        resolve_archive_directory(str(tmp_path / "outside"))


def test_archive_root_must_be_mounted_before_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    missing_root: Final = tmp_path / "missing"
    monkeypatch.setenv("LITELLM_LOG_ARCHIVE_ROOT", str(missing_root))

    with pytest.raises(LogArchiveError, match="Mount the backup directory"):
        build_archive_context(
            {
                "maximum_spend_logs_cleanup_archive_enabled": True,
                "maximum_spend_logs_cleanup_archive_directory": str(missing_root / "cleanup"),
            }
        )


def test_archive_context_is_created_only_when_enabled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LITELLM_LOG_ARCHIVE_ROOT", str(tmp_path))
    directory: Final = tmp_path / "cleanup"

    assert build_archive_context({}) is None
    context: Final = build_archive_context(
        {
            "maximum_spend_logs_cleanup_archive_enabled": True,
            "maximum_spend_logs_cleanup_archive_directory": str(directory),
            "maximum_spend_logs_cleanup_archive_include_code_audit": False,
        }
    )

    assert context is not None
    assert context.directory == directory
    assert context.include_code_audit is False
    assert context.timezone_name == "Asia/Shanghai"
    if os.name != "nt":
        assert directory.stat().st_mode & 0o777 == 0o700
    assert archive_spec_for("LiteLLM_CodeAuditRun", context) is None
    assert archive_spec_for("LiteLLM_SpendLogs", context) is not None


def test_archive_context_includes_code_audit_by_default(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LITELLM_LOG_ARCHIVE_ROOT", str(tmp_path))
    context: Final = build_archive_context(
        {
            "maximum_spend_logs_cleanup_archive_enabled": True,
            "maximum_spend_logs_cleanup_archive_directory": str(tmp_path / "cleanup"),
        }
    )

    assert context is not None
    assert archive_spec_for("LiteLLM_CodeAuditRun", context) is not None


def test_archive_context_rejects_an_unknown_date_range_timezone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LITELLM_LOG_ARCHIVE_ROOT", str(tmp_path))

    with pytest.raises(LogArchiveError, match="Unknown cleanup timezone"):
        build_archive_context(
            {
                "maximum_spend_logs_cleanup_archive_enabled": True,
                "maximum_spend_logs_cleanup_archive_directory": str(tmp_path / "cleanup"),
                "maximum_spend_logs_cleanup_timezone": "Mars/Olympus",
            }
        )


def test_archive_date_range_uses_local_dates_and_flat_directory(tmp_path: Path):
    archived: Final = format_archive_date_range(
        datetime(2026, 12, 14, 16, 30, tzinfo=timezone.utc),
        datetime(2026, 12, 30, 15, 59, tzinfo=timezone.utc),
        "Asia/Shanghai",
    )
    context: Final = ArchiveContext(
        directory=tmp_path,
        include_code_audit=True,
        run_id="20261230T033000000000Z_ab12cd34",
        timezone_name="Asia/Shanghai",
    )
    directory: Final = context.date_range_directory(archived.directory_name)
    first_stem: Final = context.next_batch_stem("LiteLLM_SpendLogs", "spend_logs")
    second_stem: Final = context.next_batch_stem("LiteLLM_SpendLogs", "spend_logs")

    assert archived.directory_name == "20261215-20261230"
    assert directory == tmp_path / "20261215-20261230"
    assert first_stem.endswith("__spend_logs__batch_000001")
    assert second_stem.endswith("__spend_logs__batch_000002")
    assert first_stem != second_stem


def test_archive_context_reuses_one_date_range_for_every_batch(tmp_path: Path):
    date_range: Final = format_archive_date_range(
        datetime(2026, 8, 12, tzinfo=timezone.utc),
        datetime(2026, 11, 2, tzinfo=timezone.utc),
        "Asia/Shanghai",
    )
    context: Final = ArchiveContext(directory=tmp_path, include_code_audit=True, run_id="run-1")
    calls: Final[list[str]] = []  # mutable-ok: asserts the resolver runs only once

    def resolver() -> ArchiveDateRange:
        calls.append("resolved")
        return date_range

    first: Final = context.resolve_date_range("LiteLLM_SpendLogs", resolver)
    second: Final = context.resolve_date_range("LiteLLM_SpendLogs", resolver)

    assert first is second
    assert calls == ["resolved"]


def test_connection_schema_is_read_from_the_prisma_database_url(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("DIRECT_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://user:password@db/litellm?schema=tenant_a")

    assert _connection_schema() == "tenant_a"


def test_copy_rows_to_gzip_writes_private_checksummed_file(tmp_path: Path):
    class FakeCopy:
        def __init__(self) -> None:
            self.chunks = iter((b"first\n", b"second\n"))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self):
            return next(self.chunks, b"")

    class FakeCursor:
        def copy(self, _query: str) -> FakeCopy:
            return FakeCopy()

    class FakeConnection:
        def cursor(self) -> FakeCursor:
            return FakeCursor()

    archive: Final = tmp_path / "rows.csv.gz.part"
    size, checksum = _copy_rows_to_gzip(  # pyright: ignore[reportArgumentType]  # test double has the used cursor API
        FakeConnection(), "COPY ...", archive
    )

    assert size == archive.stat().st_size
    assert checksum == hashlib.sha256(archive.read_bytes()).hexdigest()
    if os.name != "nt":
        assert archive.stat().st_mode & 0o777 == 0o600
    import gzip

    assert gzip.decompress(archive.read_bytes()) == b"first\nsecond\n"
