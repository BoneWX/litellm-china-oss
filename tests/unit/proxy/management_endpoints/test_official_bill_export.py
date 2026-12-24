import csv
import io
from decimal import Decimal
from types import MappingProxyType
from typing import Final

import pytest
from openpyxl import Workbook, load_workbook

from litellm.proxy.management_endpoints.official_bill_export import (
    OfficialBillExportError,
    align_export_rows,
    align_export_rows_for_bills,
    infer_deepseek_model_aliases,
    infer_zhipu_model_aliases,
    parse_deepseek_bill,
    parse_zhipu_bill,
    serialize_export_csv,
    serialize_export_xlsx,
)
from litellm.types.repositories.daily_activity import ExportColumn, ExportRow, ExportType


def _export_row(
    *,
    date: str = "2025-01-01",
    entity_id: str = "team-a",
    entity_alias: str | None = None,
    api_key: str | None = None,
    model: str | None,
    spend: float,
    prompt_tokens: int = 10,
    completion_tokens: int = 5,
    api_requests: int = 1,
) -> ExportRow:
    return ExportRow(
        date=date,
        entity_id=entity_id,
        entity_alias=entity_alias,
        api_key=api_key,
        key_alias=None,
        user_id=None,
        user_email=None,
        model=model,
        spend=spend,
        flat_cost=0.0,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        api_requests=api_requests,
        successful_requests=api_requests,
        failed_requests=0,
        cache_read_input_tokens=0,
        cache_creation_input_tokens=0,
    )


def _deepseek_csv(rows: tuple[tuple[str, ...], ...]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        (
            "user_id",
            "start_time_iso",
            "end_time_iso",
            "model",
            "name",
            "api_key_name",
            "api_key",
            "type",
            "price",
            "amount",
        )
    )
    writer.writerows(rows)
    return output.getvalue().encode()


def _zhipu_xlsx(
    rows: tuple[tuple[str | int | float | None, ...], ...],
    *,
    product_types: tuple[str | None, ...] | None = None,
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "Cost Details"
    sheet.append(
        (
            "账期(自然日)",
            "apiKey",
            "模型编码（推理专用）",
            "产品类型",
            "总消费金额（结算金额加总）",
            "应付金额",
            "已付款金额",
            "币种",
            "结算状态（SUCCESS：已结算，WAIT：待结算）",
            "请求次数 (仅API)",
        )
    )
    resolved_product_types: Final = product_types or tuple("模型推理" for _ in rows)
    for row, product_type in zip(rows, resolved_product_types, strict=True):
        sheet.append((*row[:3], product_type, *row[3:]))
    output = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def test_deepseek_bill_sums_price_intervals_and_allocates_server_tool_cost() -> None:
    bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account-a",
                    "sk-***",
                    "input_cache_miss_tokens",
                    "0.5",
                    "20",
                ),
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account-a",
                    "sk-***",
                    "input_cache_miss_tokens",
                    "1",
                    "10",
                ),
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-v4-pro",
                    "pro",
                    "account-a",
                    "sk-***",
                    "output_tokens",
                    "5",
                    "1",
                ),
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account-a",
                    "sk-***",
                    "request_count",
                    "",
                    "7",
                ),
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "",
                    "server-tool-search",
                    "account-a",
                    "sk-***",
                    "function_call",
                    "0.1",
                    "10",
                ),
            )
        )
    )

    assert bill.total_cost == Decimal(26)
    assert bill.rows[3].cost == 0
    assert bill.rows[3].quantity == 7
    assert bill.rows[4].model is None

    rows = align_export_rows(
        (
            _export_row(model="openai/deepseek-flash", spend=10),
            _export_row(model="deepseek-v4-flash-vision-exp", spend=20),
            _export_row(model="deepseek/deepseek-v4-pro", spend=10),
        ),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert {row.model for row in rows} == {"deepseek-flash", "deepseek-v4-pro"}
    assert sum((row.spend for row in rows), Decimal(0)) == Decimal("26.00")
    assert tuple((row.model, row.spend) for row in rows) == (
        ("deepseek-flash", Decimal("20.80")),
        ("deepseek-v4-pro", Decimal("5.20")),
    )
    assert tuple((row.model, row.api_requests, row.prompt_tokens, row.completion_tokens) for row in rows) == (
        ("deepseek-flash", 2, 20, 10),
        ("deepseek-v4-pro", 1, 10, 5),
    )


def test_zhipu_bill_filters_billing_identity_and_aligns_each_model() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx(
            (
                ("2025-01-01", "mine", "glm-a", "12", "12", "12", "CNY", "SUCCESS", "2"),
                ("2025-01-01", "mine", "glm-b", "8", "8", "8", "CNY", "SUCCESS", "3"),
                ("2025-01-01", "other", "glm-a", "100", "100", "100", "CNY", "SUCCESS", "50"),
            )
        ),
        billing_identity="mine",
    )

    assert bill.total_cost == Decimal(20)
    assert tuple(row.account_alias for row in bill.rows) == ("mine", "mine")
    rows = align_export_rows(
        (
            _export_row(entity_id="team-a", model="openai/glm-a", spend=1),
            _export_row(entity_id="team-b", model="glm-a", spend=3),
            _export_row(entity_id="team-a", model="openai/glm-b", spend=1),
            _export_row(entity_id="team-b", model="glm-b", spend=3),
            _export_row(entity_id="team-a", model="gpt-4.1", spend=1000),
        ),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert {row.model for row in rows} == {"glm-a", "glm-b"}
    assert sum((row.spend for row in rows), Decimal(0)) == Decimal("20.00")
    assert tuple((row.entity_id, row.model, row.spend) for row in rows) == (
        ("team-a", "glm-a", Decimal("3.00")),
        ("team-a", "glm-b", Decimal("2.00")),
        ("team-b", "glm-a", Decimal("9.00")),
        ("team-b", "glm-b", Decimal("6.00")),
    )


def test_zhipu_application_component_cost_is_allocated_across_bill_models() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx(
            (
                ("2025-01-01", "mine", "glm-a", "30", "30", "30", "CNY", "SUCCESS", 2),
                ("2025-01-01", "mine", "glm-b", "20", "20", "20", "CNY", "SUCCESS", 3),
                ("2025-01-01", "mine", "search-prime", "5", "5", "5", "CNY", "SUCCESS", 1),
                ("2025-01-01", "mine", "web-reader", "5", "5", "5", "CNY", "SUCCESS", 1),
            ),
            product_types=("模型推理", "模型推理", "应用组件", "应用组件"),
        ),
        billing_identity="mine",
    )

    assert bill.total_cost == Decimal(60)
    assert tuple((row.model, row.billing_type) for row in bill.rows) == (
        ("glm-a", "settled"),
        ("glm-b", "settled"),
        (None, "application_component"),
        (None, "application_component"),
    )

    rows = align_export_rows(
        (
            _export_row(entity_id="team-a", model="glm-a", spend=10),
            _export_row(entity_id="team-a", model="glm-b", spend=10),
        ),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert tuple((row.model, row.spend) for row in rows) == (
        ("glm-a", Decimal("36.00")),
        ("glm-b", Decimal("24.00")),
    )
    assert sum((row.spend for row in rows), Decimal(0)) == Decimal("60.00")


def test_zhipu_application_component_cost_requires_model_cost() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx(
            (("2025-01-01", "mine", "search-prime", "5", "5", "5", "CNY", "SUCCESS", 1),),
            product_types=("应用组件",),
        ),
        billing_identity="mine",
    )

    with pytest.raises(OfficialBillExportError, match="application component cost cannot be allocated"):
        align_export_rows(
            (),
            bill,
            export_type=ExportType.DAILY_WITH_MODELS,
        )


def test_deepseek_v4_flash_gateway_model_maps_to_the_official_flash_model() -> None:
    bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account",
                    "sk-***",
                    "output_tokens",
                    "1",
                    "10",
                ),
            )
        )
    )

    rows = align_export_rows(
        (_export_row(model="deepseek/deepseek-v4-flash", spend=7, api_requests=2),),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert tuple((row.model, row.spend, row.api_requests) for row in rows) == (
        ("deepseek-flash", Decimal("10.00"), 2),
    )


def test_deepseek_aliases_are_inferred_from_router_upstream_models() -> None:
    aliases = infer_deepseek_model_aliases(
        MappingProxyType(
            {
                "claude-sonnet": ("deepseek/deepseek-v4-flash",),
                "claude-pro-main": ("deepseek/deepseek-v4-pro",),
                "ambiguous": ("deepseek/deepseek-v4-flash", "deepseek/deepseek-v4-pro"),
                "unrelated": ("openai/gpt-4.1",),
            }
        )
    )

    assert dict(aliases) == {
        "claude-sonnet": "deepseek-flash",
        "claude-pro-main": "deepseek-v4-pro",
    }


def test_deepseek_router_alias_maps_a_public_gateway_name_to_flash() -> None:
    bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account",
                    "sk-***",
                    "output_tokens",
                    "1",
                    "10",
                ),
            )
        )
    )

    rows = align_export_rows(
        (_export_row(model="claude-sonnet", spend=7),),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
        deepseek_model_aliases={"claude-sonnet": "deepseek-flash"},
    )

    assert tuple((row.model, row.spend) for row in rows) == (("deepseek-flash", Decimal("10.00")),)


def test_zhipu_gateway_alias_maps_to_official_bill_model() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx((("2025-01-01", "mine", "glm-5v-turbo", "20", "20", "20", "CNY", "已结算", 1),)),
        billing_identity="mine",
    )

    rows = align_export_rows(
        (_export_row(model="glm-vision-main", spend=10),),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
        gateway_model_aliases={"glm-vision-main": "glm-5v-turbo"},
    )

    assert tuple((row.model, row.spend) for row in rows) == (("glm-5v-turbo", Decimal("20.00")),)


def test_zhipu_aliases_are_inferred_from_router_public_and_upstream_models() -> None:
    aliases = infer_zhipu_model_aliases(
        frozenset(("glm-5.3", "glm-5v-turbo")),
        MappingProxyType(
            {
                "claude-glm-vision-main": ("anthropic/glm-5v-turbo",),
                "glm-main": ("openai/glm-5.3",),
                "ambiguous": ("anthropic/glm-5v-turbo", "openai/glm-5.3"),
            }
        ),
    )

    assert dict(aliases) == {
        "claude-glm-vision-main": "glm-5v-turbo",
        "glm-main": "glm-5.3",
    }


def test_zhipu_aliases_follow_router_models_instead_of_name_similarity() -> None:
    aliases = infer_zhipu_model_aliases(
        frozenset(("glm-5.2", "glm-5.4")),
        MappingProxyType(
            {
                "claude-glm-5.2-agent": ("anthropic/glm-5.2",),
                "claude-glm-5.4": ("bigmodel/glm-5.4",),
            }
        ),
    )

    assert dict(aliases) == {
        "claude-glm-5.2-agent": "glm-5.2",
        "claude-glm-5.4": "glm-5.4",
    }


def test_zhipu_blank_request_count_is_zero() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx((("2025-01-01", "mine", "glm-a", "1", "1", "1", "CNY", "SUCCESS", None),)),
        billing_identity="mine",
    )

    assert bill.rows[0].quantity == 0


@pytest.mark.parametrize(
    "status",
    ("SUCCESS", "已结算", "SUCCESS：已结算", "已结算（SUCCESS）", " success "),
)
def test_zhipu_accepts_success_and_chinese_settled_statuses(status: str) -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx((("2025-01-01", "mine", "glm-a", "1", "1", "1", "CNY", status, 1),)),
        billing_identity="mine",
    )

    assert bill.total_cost == Decimal(1)


@pytest.mark.parametrize("status", ("WAIT", "待结算", "WAIT：待结算"))
def test_zhipu_still_rejects_pending_statuses(status: str) -> None:
    with pytest.raises(OfficialBillExportError, match="not settled"):
        parse_zhipu_bill(
            _zhipu_xlsx((("2025-01-01", "mine", "glm-a", "1", "1", "1", "CNY", status, 1),)),
            billing_identity="mine",
        )


def test_zhipu_requires_a_row_for_the_configured_identity() -> None:
    with pytest.raises(OfficialBillExportError, match="no rows for this deployment"):
        parse_zhipu_bill(
            _zhipu_xlsx((("2025-01-01", "other", "glm-a", "1", "1", "1", "CNY", "SUCCESS", 1),)),
            billing_identity="mine",
        )


def test_zhipu_rejects_a_damaged_xlsx() -> None:
    with pytest.raises(OfficialBillExportError, match="not a valid XLSX"):
        parse_zhipu_bill(b"not-an-xlsx", billing_identity="mine")


def test_unknown_deepseek_gateway_model_with_spend_fails() -> None:
    bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account",
                    "sk-***",
                    "input",
                    "1",
                    "1",
                ),
            )
        )
    )

    with pytest.raises(OfficialBillExportError, match="cannot be mapped"):
        align_export_rows(
            (_export_row(model="deepseek-unlisted", spend=1),),
            bill,
            export_type=ExportType.DAILY_WITH_MODELS,
        )


def test_official_spend_without_gateway_rows_fails() -> None:
    bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account",
                    "sk-***",
                    "input",
                    "1",
                    "1",
                ),
            )
        )
    )

    with pytest.raises(OfficialBillExportError, match="no matching spend"):
        align_export_rows(
            (_export_row(model="gpt-4.1", spend=1),),
            bill,
            export_type=ExportType.DAILY_WITH_MODELS,
        )


def test_official_spend_without_gateway_cost_allocates_by_tokens() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx((("2025-01-01", "mine", "glm-a", "10", "10", "10", "CNY", "SUCCESS", 4),)),
        billing_identity="mine",
    )

    rows = align_export_rows(
        (
            _export_row(entity_id="team-a", model="glm-a", spend=0, prompt_tokens=10, completion_tokens=0, api_requests=1),
            _export_row(entity_id="team-b", model="glm-a", spend=0, prompt_tokens=30, completion_tokens=0, api_requests=3),
        ),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert tuple((row.entity_id, row.spend, row.prompt_tokens, row.api_requests) for row in rows) == (
        ("team-a", Decimal("2.50"), 10, 1),
        ("team-b", Decimal("7.50"), 30, 3),
    )


def test_official_spend_without_gateway_cost_or_tokens_allocates_by_requests() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx((("2025-01-01", "mine", "glm-a", "10", "10", "10", "CNY", "SUCCESS", 5),)),
        billing_identity="mine",
    )

    rows = align_export_rows(
        (
            _export_row(entity_id="team-a", model="glm-a", spend=0, prompt_tokens=0, completion_tokens=0, api_requests=1),
            _export_row(entity_id="team-b", model="glm-a", spend=0, prompt_tokens=0, completion_tokens=0, api_requests=4),
        ),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert tuple((row.entity_id, row.spend, row.api_requests) for row in rows) == (
        ("team-a", Decimal("2.00"), 1),
        ("team-b", Decimal("8.00"), 4),
    )


def test_official_spend_without_gateway_activity_fails() -> None:
    bill = parse_zhipu_bill(
        _zhipu_xlsx((("2025-01-01", "mine", "glm-a", "10", "10", "10", "CNY", "SUCCESS", 1),)),
        billing_identity="mine",
    )

    with pytest.raises(OfficialBillExportError, match="no matching spend, tokens, or requests"):
        align_export_rows(
            (_export_row(model="glm-a", spend=0, prompt_tokens=0, completion_tokens=0, api_requests=0),),
            bill,
            export_type=ExportType.DAILY_WITH_MODELS,
        )


def test_malformed_deepseek_number_reports_one_based_row_number() -> None:
    with pytest.raises(OfficialBillExportError, match="Row 2: amount"):
        parse_deepseek_bill(
            _deepseek_csv(
                (
                    (
                        "user",
                        "2025-01-01T00:00:00+08:00",
                        "2025-01-01T23:59:59+08:00",
                        "deepseek-flash",
                        "flash",
                        "account",
                        "sk-***",
                        "input",
                        "1",
                        "not-a-number",
                    ),
                )
            )
        )


def test_rounding_residual_lands_on_largest_row_and_zero_rows_are_omitted() -> None:
    bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account",
                    "sk-***",
                    "input",
                    "1",
                    "1",
                ),
            )
        )
    )

    rows = align_export_rows(
        (
            _export_row(entity_id="a", model="deepseek-flash", spend=1),
            _export_row(entity_id="b", model="deepseek-flash", spend=1),
            _export_row(entity_id="c", model="deepseek-flash", spend=1),
            _export_row(date="2025-01-02", entity_id="zero", model="deepseek-flash", spend=0),
        ),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert sum((row.spend for row in rows), Decimal(0)) == Decimal("1.00")
    assert tuple((row.entity_id, row.spend) for row in rows) == (
        ("a", Decimal("0.34")),
        ("b", Decimal("0.33")),
        ("c", Decimal("0.33")),
    )


def test_key_shares_stay_within_each_official_model_and_metrics_do_not_change() -> None:
    bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account",
                    "sk-***",
                    "input",
                    "2",
                    "10",
                ),
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-v4-pro",
                    "pro",
                    "account",
                    "sk-***",
                    "output",
                    "1",
                    "10",
                ),
            )
        )
    )

    rows = align_export_rows(
        (
            _export_row(api_key="key-a", model="deepseek-flash", spend=10, api_requests=2),
            _export_row(api_key="key-b", model="deepseek-flash", spend=30, api_requests=3),
            _export_row(api_key="key-a", model="deepseek-v4-pro", spend=10, api_requests=4),
        ),
        bill,
        export_type=ExportType.DAILY_WITH_KEYS,
    )

    assert tuple((row.api_key, row.spend, row.api_requests) for row in rows) == (
        ("key-a", Decimal("15.00"), 6),
        ("key-b", Decimal("15.00"), 3),
    )


def test_large_negative_rounding_residual_never_creates_negative_spend() -> None:
    models = tuple(f"glm-e2e-{index:03d}" for index in range(100))
    bill = parse_zhipu_bill(
        _zhipu_xlsx(tuple(("2025-01-01", "mine", model, 0.005, 0.005, 0.005, "CNY", "SUCCESS", 1) for model in models)),
        billing_identity="mine",
    )

    rows = align_export_rows(
        tuple(_export_row(model=model, spend=1) for model in models),
        bill,
        export_type=ExportType.DAILY_WITH_MODELS,
    )

    assert sum((row.spend for row in rows), Decimal(0)) == Decimal("0.50")
    assert all(row.spend >= 0 for row in rows)
    assert len(rows) == 50


def test_multiple_bills_merge_matching_export_groups_after_provider_alignment() -> None:
    deepseek_bill = parse_deepseek_bill(
        _deepseek_csv(
            (
                (
                    "user",
                    "2025-01-01T00:00:00+08:00",
                    "2025-01-01T23:59:59+08:00",
                    "deepseek-flash",
                    "flash",
                    "account",
                    "sk-***",
                    "input",
                    "2",
                    "10",
                ),
            )
        )
    )
    zhipu_bill = parse_zhipu_bill(
        _zhipu_xlsx((("2025-01-01", "mine", "glm-a", "30", "30", "30", "CNY", "SUCCESS", 1),)),
        billing_identity="mine",
    )

    rows = align_export_rows_for_bills(
        (
            _export_row(api_key="key-a", model="deepseek-flash", spend=10, api_requests=2),
            _export_row(api_key="key-b", model="deepseek-flash", spend=30, api_requests=3),
            _export_row(api_key="key-a", model="openai/glm-a", spend=10, api_requests=4),
            _export_row(api_key="key-b", model="glm-a", spend=20, api_requests=5),
        ),
        (deepseek_bill, zhipu_bill),
        export_type=ExportType.DAILY_WITH_KEYS,
    )

    assert tuple((row.api_key, row.spend, row.api_requests) for row in rows) == (
        ("key-a", Decimal("15.00"), 6),
        ("key-b", Decimal("35.00"), 8),
    )
    assert sum((row.spend for row in rows), Decimal(0)) == Decimal("50.00")


def test_csv_columns_use_stable_titles_and_fixed_money_format() -> None:
    output = serialize_export_csv(
        (_export_row(model="deepseek-flash", spend=0.00001),),
        columns=(
            ExportColumn.DATE,
            ExportColumn.ENTITY_ID,
            ExportColumn.MODEL,
            ExportColumn.SPEND,
            ExportColumn.TOTAL_TOKENS,
        ),
        spend_decimals=6,
        omit_zero_spend=True,
    )

    assert tuple(output.decode().splitlines()) == (
        "Date,Team ID,Model,Spend (CNY),Total Tokens",
        "2025-01-01,team-a,deepseek-flash,0.000010,15",
    )


def test_csv_omits_rounded_zero_spend_rows_only_when_requested() -> None:
    rows = (
        _export_row(entity_id="zero", model="deepseek-flash", spend=0.001),
        _export_row(entity_id="nonzero", model="deepseek-flash", spend=1),
    )

    omitted = serialize_export_csv(
        rows,
        columns=(ExportColumn.ENTITY_ID, ExportColumn.SPEND),
        spend_decimals=2,
        omit_zero_spend=True,
    )
    retained = serialize_export_csv(
        rows,
        columns=(ExportColumn.ENTITY_ID, ExportColumn.SPEND),
        spend_decimals=2,
        omit_zero_spend=False,
    )

    assert tuple(omitted.decode().splitlines()) == ("Team ID,Spend (CNY)", "nonzero,1.00")
    assert tuple(retained.decode().splitlines()) == (
        "Team ID,Spend (CNY)",
        "zero,0.00",
        "nonzero,1.00",
    )


def test_xlsx_export_uses_typed_values_and_protects_formula_text() -> None:
    output = serialize_export_xlsx(
        (
            _export_row(
                model="deepseek-flash",
                entity_alias="=entity",
                spend=1.234,
                prompt_tokens=10,
                completion_tokens=5,
            ),
        ),
        columns=(
            ExportColumn.DATE,
            ExportColumn.ENTITY_ALIAS,
            ExportColumn.MODEL,
            ExportColumn.SPEND,
            ExportColumn.TOTAL_TOKENS,
        ),
        spend_decimals=2,
    )

    workbook = load_workbook(io.BytesIO(output), data_only=True)
    sheet = workbook.active
    assert sheet is not None
    assert sheet.title == "Usage Export"
    assert tuple(cell.value for cell in sheet[1]) == ("Date", "Team", "Model", "Spend (CNY)", "Total Tokens")
    assert sheet["A2"].value.date().isoformat() == "2025-01-01"
    assert sheet["B2"].value == "'=entity"
    assert sheet["B2"].data_type == "s"
    assert sheet["C2"].value == "deepseek-flash"
    assert sheet["D2"].value == 1.23
    assert sheet["D2"].number_format == "0.00"
    assert sheet["E2"].value == 15
    assert sheet.freeze_panes == "A2"
    assert sheet.auto_filter.ref == "A1:E2"
    workbook.close()
