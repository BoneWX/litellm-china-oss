import importlib.util
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Final, Protocol, cast

import pytest

_ENTRYPOINT: Final = Path(__file__).resolve().parents[2] / "migrations" / "run.py"
_SPEC: Final = importlib.util.spec_from_file_location("migration_entrypoint_pending_check", _ENTRYPOINT)
assert _SPEC is not None and _SPEC.loader is not None
_LOADED_MODULE: Final[ModuleType] = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _LOADED_MODULE
_SPEC.loader.exec_module(_LOADED_MODULE)


class _MigrationEntrypoint(Protocol):
    def pending_migration_check(
        self,
        pending_names: Callable[[], tuple[str, ...]],
        *,
        use_db_push: bool,
    ) -> int: ...


_MODULE: Final[_MigrationEntrypoint] = cast(_MigrationEntrypoint, _LOADED_MODULE)


def test_pending_migration_check_skips_backup_when_the_ledger_is_current(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _MODULE.pending_migration_check(lambda: (), use_db_push=False) == 0
    assert capsys.readouterr().out == "No pending Prisma migrations.\n"


def test_pending_migration_check_requests_backup_and_names_the_migrations(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert (
        _MODULE.pending_migration_check(
            lambda: ("20270101000000_first", "20270102000000_second"),
            use_db_push=False,
        )
        == 10
    )
    assert capsys.readouterr().out == ("2 pending Prisma migration(s): 20270101000000_first, 20270102000000_second\n")


def test_pending_migration_check_requires_backup_for_prisma_db_push(
    capsys: pytest.CaptureFixture[str],
) -> None:
    def fail_if_called() -> tuple[str, ...]:
        raise AssertionError("db push must not inspect the migrate ledger")

    assert _MODULE.pending_migration_check(fail_if_called, use_db_push=True) == 10
    assert capsys.readouterr().out == "Prisma db push mode requires a full database backup.\n"
