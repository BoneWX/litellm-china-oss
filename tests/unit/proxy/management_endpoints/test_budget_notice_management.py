from collections.abc import Callable
from datetime import datetime, timezone
from typing import Final, cast

from pydantic import BaseModel, TypeAdapter

from litellm.proxy._types import GenerateKeyRequest, UpdateKeyRequest
from litellm.proxy.management_endpoints.key_management_endpoints import (
    _effective_key_for_generate,  # pyright: ignore[reportPrivateUsage]  # exercises the key serializer directly
)
from litellm.proxy.management_endpoints.key_management_endpoints import (
    prepare_metadata_fields as _untyped_prepare_metadata_fields,  # pyright: ignore[reportUnknownVariableType]  # legacy helper has bare dict annotations
)

_OBJECT_DICT: Final = TypeAdapter(dict[str, object])
_PREPARE_METADATA_FIELDS: Final[Callable[[BaseModel, dict[str, object], dict[str, object]], dict[str, object]]] = cast(
    Callable[[BaseModel, dict[str, object], dict[str, object]], dict[str, object]],
    _untyped_prepare_metadata_fields,
)


def _prepare_metadata_fields(
    request: BaseModel,
    non_default_values: dict[str, object],
    existing_metadata: dict[str, object],
) -> dict[str, object]:
    return _PREPARE_METADATA_FIELDS(request, non_default_values, existing_metadata)


def test_generate_key_folds_budget_notice_fields_into_metadata() -> None:
    request: Final = GenerateKeyRequest.model_validate(
        {
            "metadata": {"preserved": True},
            "budget_notice_thresholds": [
                300,
                {"amount": 100, "content": " 请关注余额 "},
                {"amount": 300, "content": "请及时充值"},
            ],
            "inherit_team_budget_notice": False,
        }
    )

    effective_key = _effective_key_for_generate(
        data=request,
        now=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )

    effective_metadata: Final[object] = effective_key.metadata  # pyright: ignore[reportUnknownMemberType,reportUnknownVariableType]  # legacy untyped metadata field
    assert _OBJECT_DICT.validate_python(effective_metadata) == {
        "preserved": True,
        "budget_notice_thresholds": [
            {"amount": 100.0, "content": "请关注余额"},
            {"amount": 300.0, "content": "请及时充值"},
        ],
        "inherit_team_budget_notice": False,
    }
    assert request.metadata == {"preserved": True}


def test_update_key_managed_fields_override_metadata_input() -> None:
    request: Final = UpdateKeyRequest.model_validate(
        {
            "key": "sk-test",
            "budget_notice_thresholds": [
                300,
                {"amount": 100, "content": "请关注余额"},
                {"amount": 300, "content": "请及时充值"},
            ],
            "inherit_team_budget_notice": False,
        }
    )

    prepared: Final = _prepare_metadata_fields(
        request=request,
        non_default_values={"metadata": {"budget_notice_thresholds": [50], "other": "new"}},
        existing_metadata={
            "budget_notice_thresholds": [50.0],
            "inherit_team_budget_notice": True,
            "preserved": "yes",
        },
    )

    assert _OBJECT_DICT.validate_python(prepared) == {
        "metadata": {
            "budget_notice_thresholds": [
                {"amount": 100.0, "content": "请关注余额"},
                {"amount": 300.0, "content": "请及时充值"},
            ],
            "inherit_team_budget_notice": False,
            "other": "new",
        }
    }


def test_update_key_preserves_managed_notice_fields_when_metadata_is_replaced() -> None:
    request: Final = UpdateKeyRequest(key="sk-test")
    stored: Final[dict[str, object]] = {
        "budget_notice_thresholds": [
            {"amount": 100.0, "content": ""},
            {"amount": 300.0, "content": ""},
        ],
        "inherit_team_budget_notice": False,
        "other": "old",
    }

    prepared: Final = _prepare_metadata_fields(
        request=request,
        non_default_values={"metadata": {"other": "new"}},
        existing_metadata=stored,
    )

    assert _OBJECT_DICT.validate_python(prepared) == {
        "metadata": {
            "other": "new",
            "budget_notice_thresholds": [
                {"amount": 100.0, "content": ""},
                {"amount": 300.0, "content": ""},
            ],
            "inherit_team_budget_notice": False,
        }
    }


def test_update_key_explicit_empty_thresholds_clears_stored_value() -> None:
    request: Final = UpdateKeyRequest(key="sk-test", budget_notice_thresholds=[])

    prepared: Final = _prepare_metadata_fields(
        request=request,
        non_default_values={},
        existing_metadata={"budget_notice_thresholds": [100.0]},
    )

    assert _OBJECT_DICT.validate_python(prepared) == {"metadata": {"budget_notice_thresholds": []}}


def test_update_key_metadata_null_keeps_existing_behavior() -> None:
    request: Final = UpdateKeyRequest(key="sk-test")
    non_default_values: Final[dict[str, object]] = {"metadata": None}

    prepared: Final = _prepare_metadata_fields(
        request=request,
        non_default_values=non_default_values,
        existing_metadata={},
    )

    assert prepared == {"metadata": None}


def test_update_key_metadata_null_with_notice_field_builds_metadata() -> None:
    request: Final = UpdateKeyRequest.model_validate({"key": "sk-test", "budget_notice_thresholds": [100]})
    non_default_values: Final[dict[str, object]] = {"metadata": None}

    prepared: Final = _prepare_metadata_fields(
        request=request,
        non_default_values=non_default_values,
        existing_metadata={},
    )

    assert _OBJECT_DICT.validate_python(prepared) == {
        "metadata": {"budget_notice_thresholds": [{"amount": 100.0, "content": ""}]}
    }
