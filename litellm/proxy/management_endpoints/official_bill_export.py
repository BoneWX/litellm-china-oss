import csv
import io
import re
import zipfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from itertools import accumulate, groupby, islice
from types import MappingProxyType
from typing import Final, Literal, TypeAlias

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from litellm.types.repositories.daily_activity import (
    EXPORT_COLUMN_HEADERS,
    EXPORT_COLUMNS,
    ExportColumn,
    ExportRow,
    ExportType,
)

BillProvider: TypeAlias = Literal["deepseek", "zhipu"]
ExportCellValue: TypeAlias = str | int | float | date | None

MAX_BILL_FILE_BYTES: Final = 10 * 1024 * 1024
MAX_XLSX_UNCOMPRESSED_BYTES: Final = 50 * 1024 * 1024
MAX_BILL_ROWS: Final = 100_000
_ZERO: Final = Decimal(0)
_PLAIN_DECIMAL_CELL: Final = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")
_DEEPSEEK_FLASH: Final = "deepseek-flash"
_DEEPSEEK_PRO: Final = "deepseek-v4-pro"
_DEEPSEEK_OFFICIAL_MODELS: Final = frozenset((_DEEPSEEK_FLASH, _DEEPSEEK_PRO))
_SIMPLE_PROVIDER_PREFIXES: Final = frozenset(
    ("openai", "deepseek", "anthropic", "claude", "zhipu", "zhipuai", "bigmodel", "openrouter", "azure")
)

_DEEPSEEK_REQUIRED_COLUMNS: Final = frozenset(
    (
        "start_time_iso",
        "end_time_iso",
        "model",
        "name",
        "api_key_name",
        "type",
        "price",
        "amount",
    )
)
_ZHIPU_REQUIRED_COLUMNS: Final = frozenset(
    (
        "账期(自然日)",
        "apiKey",
        "模型编码（推理专用）",
        "总消费金额（结算金额加总）",
        "应付金额",
        "已付款金额",
        "币种",
        "结算状态（SUCCESS：已结算，WAIT：待结算）",
    )
)
_ZHIPU_REQUEST_COUNT_COLUMN: Final = "请求次数 (仅API)"
_ZHIPU_PRODUCT_TYPE_COLUMN: Final = "产品类型"
_ZHIPU_COMPONENT_PRODUCT_TYPE: Final = "应用组件"
_ZHIPU_SETTLED_STATUS_ALIASES: Final = frozenset(
    (
        "success",
        "已结算",
        "success:已结算",
        "success：已结算",
        "已结算(success)",
        "已结算（success）",
    )
)


class OfficialBillExportError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class NormalizedBillRow:
    date: date
    provider: BillProvider
    account_alias: str | None
    model: str | None
    billing_type: str
    quantity: Decimal
    unit_price: Decimal | None
    cost: Decimal


@dataclass(frozen=True, slots=True)
class NormalizedBill:
    provider: BillProvider
    start_date: date
    end_date: date
    currency: str
    rows: tuple[NormalizedBillRow, ...]
    total_cost: Decimal


@dataclass(frozen=True, slots=True)
class AlignedExportRow:
    date: str
    entity_id: str
    entity_alias: str | None
    api_key: str | None
    key_alias: str | None
    user_id: str | None
    user_email: str | None
    model: str | None
    spend: Decimal
    flat_cost: Decimal
    prompt_tokens: int
    completion_tokens: int
    api_requests: int
    successful_requests: int
    failed_requests: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int


@dataclass(frozen=True, slots=True)
class _RawAlignedRow:
    row: ExportRow
    official_model: str
    spend: Decimal
    flat_cost: Decimal


@dataclass(frozen=True, slots=True)
class _GroupedAlignedRow:
    row: ExportRow
    official_model: str
    spend: Decimal
    flat_cost: Decimal


@dataclass(frozen=True, slots=True)
class _ModelAllocation:
    target: Decimal
    gateway_spend: Decimal
    gateway_tokens: int
    gateway_requests: int

    def spend_for(self, row: _GroupedAlignedRow) -> Decimal:
        if self.target == 0:
            return _ZERO
        if self.gateway_spend > 0:
            return row.spend * self.target / self.gateway_spend
        row_tokens: Final = row.row.prompt_tokens + row.row.completion_tokens
        if self.gateway_tokens > 0:
            return self.target * Decimal(row_tokens) / Decimal(self.gateway_tokens)
        if self.gateway_requests > 0:
            return self.target * Decimal(row.row.api_requests) / Decimal(self.gateway_requests)
        raise OfficialBillExportError(
            f"Official bill has {row.official_model} spend but the gateway has no matching spend, tokens, or requests"
        )


def _checked_size(data: bytes) -> None:
    if not data:
        raise OfficialBillExportError("The uploaded bill file is empty")
    if len(data) > MAX_BILL_FILE_BYTES:
        raise OfficialBillExportError("The uploaded bill file exceeds the 10 MB limit")


def _decimal(value: str | None, *, row_number: int, column: str) -> Decimal:
    if value is None or not value.strip():
        return _ZERO
    try:
        parsed: Final = Decimal(value.strip())
    except InvalidOperation as exc:
        raise OfficialBillExportError(f"Row {row_number}: {column} is not a valid number") from exc
    if not parsed.is_finite() or parsed < 0:
        raise OfficialBillExportError(f"Row {row_number}: {column} must be a non-negative number")
    return parsed


def _required_decimal(value: object, *, row_number: int, column: str) -> Decimal:
    if value is None or not str(value).strip():
        raise OfficialBillExportError(f"Row {row_number}: {column} is required")
    try:
        parsed: Final = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise OfficialBillExportError(f"Row {row_number}: {column} is not a valid number") from exc
    if not parsed.is_finite() or parsed < 0:
        raise OfficialBillExportError(f"Row {row_number}: {column} must be a non-negative number")
    return parsed


def _parse_iso_date(value: str, *, row_number: int, column: str) -> date:
    try:
        parsed: Final = datetime.fromisoformat(value.strip())
    except ValueError as exc:
        raise OfficialBillExportError(f"Row {row_number}: {column} is not a valid ISO timestamp") from exc
    return parsed.date()


def _deepseek_model(model: str, *, row_number: int) -> str | None:
    normalized: Final = model.strip().casefold()
    if not normalized:
        return None
    mapped: Final = _deepseek_alias(normalized)
    if mapped is not None:
        return mapped
    if "deepseek" in normalized:
        raise OfficialBillExportError(f"Row {row_number}: DeepSeek bill model {model!r} is not mapped")
    raise OfficialBillExportError(f"Row {row_number}: DeepSeek bill model {model!r} is not supported")


def _deepseek_alias(model: str | None) -> str | None:
    if model is None:
        return None
    normalized: Final = model.strip().casefold()
    prefix, separator, remainder = normalized.partition("/")
    if separator and prefix in _SIMPLE_PROVIDER_PREFIXES:
        return _deepseek_alias(remainder)
    candidates: Final = frozenset(re.findall(r"[a-z0-9]+", normalized))
    matches: Final = frozenset(
        official
        for official in _DEEPSEEK_OFFICIAL_MODELS
        if frozenset(re.findall(r"[a-z0-9]+", official)).issubset(candidates)
    )
    return next(iter(matches)) if len(matches) == 1 else None


def infer_deepseek_model_aliases(
    upstream_models_by_public_name: Mapping[str, Sequence[str]],
) -> Mapping[str, str]:
    def infer(public_name: str, upstream_models: Sequence[str]) -> tuple[str, str] | None:
        matches: Final = frozenset(
            mapped
            for upstream in upstream_models
            if (mapped := _deepseek_alias(upstream)) is not None
        )
        if len(matches) != 1:
            return None
        return public_name, next(iter(matches))

    return MappingProxyType(
        {
            public_name: inferred[1]
            for public_name, upstream_models in upstream_models_by_public_name.items()
            if (inferred := infer(public_name, upstream_models)) is not None
        }
    )


def _deepseek_row(raw: Mapping[str | None, str | None], *, row_number: int) -> NormalizedBillRow:
    start = _parse_iso_date(raw["start_time_iso"] or "", row_number=row_number, column="start_time_iso")
    end = _parse_iso_date(raw["end_time_iso"] or "", row_number=row_number, column="end_time_iso")
    if end < start:
        raise OfficialBillExportError(f"Row {row_number}: end_time_iso is before start_time_iso")
    billing_type: Final = (raw["type"] or "").strip()
    name: Final = (raw["name"] or "").strip()
    model_value: Final = raw["model"] or ""
    model: Final = _deepseek_model(model_value, row_number=row_number)
    amount: Final = _decimal(raw["amount"], row_number=row_number, column="amount")
    if billing_type == "request_count":
        return NormalizedBillRow(
            date=start,
            provider="deepseek",
            account_alias=(raw["api_key_name"] or "").strip() or None,
            model=model,
            billing_type=billing_type,
            quantity=amount,
            unit_price=None,
            cost=_ZERO,
        )
    price: Final = _decimal(raw["price"], row_number=row_number, column="price")
    is_tool_cost: Final = not model_value.strip() and billing_type == "function_call" and name == "server-tool-search"
    if not model_value.strip() and not is_tool_cost:
        raise OfficialBillExportError(f"Row {row_number}: model is required for bill costs")
    return NormalizedBillRow(
        date=start,
        provider="deepseek",
        account_alias=(raw["api_key_name"] or "").strip() or None,
        model=model,
        billing_type=name if is_tool_cost else billing_type,
        quantity=amount,
        unit_price=price,
        cost=price * amount,
    )


def _deepseek_rows(reader: csv.DictReader[str]) -> Iterable[tuple[int, Mapping[str | None, str | None]]]:
    for raw in reader:
        if not any(value and value.strip() for value in raw.values()):
            continue
        yield reader.line_num, raw


def parse_deepseek_bill(data: bytes) -> NormalizedBill:
    _checked_size(data)
    try:
        text: Final = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise OfficialBillExportError("The DeepSeek CSV must be UTF-8 encoded") from exc
    reader: Final = csv.DictReader(io.StringIO(text, newline=""))
    headers: Final = frozenset((header or "").strip() for header in (reader.fieldnames or ()))
    missing: Final = _DEEPSEEK_REQUIRED_COLUMNS.difference(headers)
    if missing:
        raise OfficialBillExportError(f"DeepSeek CSV is missing required columns: {', '.join(sorted(missing))}")
    source_rows: Final = tuple(islice(_deepseek_rows(reader), MAX_BILL_ROWS + 1))
    if not source_rows:
        raise OfficialBillExportError("The DeepSeek CSV has no bill rows")
    if len(source_rows) > MAX_BILL_ROWS:
        raise OfficialBillExportError(f"The bill exceeds the {MAX_BILL_ROWS} row limit")
    rows: Final = tuple(_deepseek_row(raw, row_number=row_number) for row_number, raw in source_rows)
    dates: Final = tuple(row.date for row in rows)
    return NormalizedBill(
        provider="deepseek",
        start_date=min(dates),
        end_date=max(dates),
        currency="CNY",
        rows=rows,
        total_cost=sum((row.cost for row in rows), _ZERO),
    )


def _xlsx_size_is_safe(data: bytes) -> None:
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise OfficialBillExportError("The Zhipu bill is not a valid XLSX file")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        uncompressed_size: Final = sum(info.file_size for info in archive.infolist())
    if uncompressed_size > MAX_XLSX_UNCOMPRESSED_BYTES:
        raise OfficialBillExportError("The Zhipu XLSX expands beyond the 50 MB limit")


def _sheet_headers(sheet: Worksheet) -> Mapping[str, int] | None:
    first_row: Final = next(sheet.iter_rows(min_row=1, max_row=1, values_only=True), ())
    headers: Final = {
        str(value).strip(): index for index, value in enumerate(first_row) if value is not None and str(value).strip()
    }
    return headers if _ZHIPU_REQUIRED_COLUMNS.issubset(headers) else None


def _find_zhipu_sheet(workbook: Workbook) -> tuple[Worksheet, Mapping[str, int]]:
    names: Final = tuple(workbook.sheetnames)
    ordered_names: Final = ("Cost Details", *tuple(name for name in names if name != "Cost Details"))
    matches: Final = tuple(
        (workbook[name], headers) for name in ordered_names if (headers := _sheet_headers(workbook[name])) is not None
    )
    if not matches:
        raise OfficialBillExportError("The Zhipu XLSX has no worksheet with the required columns")
    return matches[0]


def _cell(row: Sequence[object], headers: Mapping[str, int], name: str) -> object:
    index: Final = headers.get(name)
    return row[index] if index is not None and index < len(row) else None


def _zhipu_date(value: object, *, row_number: int) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError as exc:
        raise OfficialBillExportError(f"Row {row_number}: 账期(自然日) is not a valid date") from exc


def _zhipu_status_is_settled(value: object) -> bool:
    normalized: Final = re.sub(r"\s+", "", str(value or "")).casefold()
    return normalized in _ZHIPU_SETTLED_STATUS_ALIASES


def _zhipu_row(
    values: Sequence[object],
    *,
    headers: Mapping[str, int],
    row_number: int,
) -> NormalizedBillRow:
    model_value: Final = _cell(values, headers, "模型编码（推理专用）")
    model: Final = "" if model_value is None else str(model_value).strip()
    if not model:
        raise OfficialBillExportError(f"Row {row_number}: 模型编码（推理专用） is required")
    total: Final = _required_decimal(
        _cell(values, headers, "总消费金额（结算金额加总）"),
        row_number=row_number,
        column="总消费金额（结算金额加总）",
    )
    payable: Final = _required_decimal(
        _cell(values, headers, "应付金额"),
        row_number=row_number,
        column="应付金额",
    )
    paid: Final = _required_decimal(
        _cell(values, headers, "已付款金额"),
        row_number=row_number,
        column="已付款金额",
    )
    if total != payable or total != paid:
        raise OfficialBillExportError(f"Row {row_number}: Zhipu bill amounts do not agree")
    currency: Final = str(_cell(values, headers, "币种") or "").strip().upper()
    if currency != "CNY":
        raise OfficialBillExportError(f"Row {row_number}: Zhipu bill currency must be CNY")
    status: Final = _cell(values, headers, "结算状态（SUCCESS：已结算，WAIT：待结算）")
    if not _zhipu_status_is_settled(status):
        raise OfficialBillExportError(f"Row {row_number}: Zhipu bill row is not settled")
    request_column: Final = headers.get(_ZHIPU_REQUEST_COUNT_COLUMN)
    request_value: Final = (
        values[request_column] if request_column is not None and request_column < len(values) else None
    )
    quantity: Final = (
        _decimal(
            None if request_value is None else str(request_value),
            row_number=row_number,
            column=_ZHIPU_REQUEST_COUNT_COLUMN,
        )
        if request_column is not None
        else _ZERO
    )
    product_type: Final = str(_cell(values, headers, _ZHIPU_PRODUCT_TYPE_COLUMN) or "").strip()
    is_component: Final = product_type == _ZHIPU_COMPONENT_PRODUCT_TYPE
    return NormalizedBillRow(
        date=_zhipu_date(_cell(values, headers, "账期(自然日)"), row_number=row_number),
        provider="zhipu",
        account_alias=str(_cell(values, headers, "apiKey") or "").strip() or None,
        model=None if is_component else model,
        billing_type="application_component" if is_component else "settled",
        quantity=quantity,
        unit_price=None,
        cost=total,
    )


def _matching_zhipu_rows(
    values: Sequence[object],
    *,
    headers: Mapping[str, int],
    billing_identity: str,
) -> bool:
    return str(_cell(values, headers, "apiKey") or "").strip() == billing_identity


def _nonblank_zhipu_rows(
    source_rows: Sequence[Sequence[object]],
    *,
    headers: Mapping[str, int],
    billing_identity: str,
) -> Iterable[tuple[int, Sequence[object]]]:
    for row_number, values in enumerate(source_rows, start=2):
        if not any(value is not None and str(value).strip() for value in values):
            continue
        if _matching_zhipu_rows(values, headers=headers, billing_identity=billing_identity):
            yield row_number, values


def parse_zhipu_bill(data: bytes, *, billing_identity: str) -> NormalizedBill:
    _checked_size(data)
    if not billing_identity.strip():
        raise OfficialBillExportError("zhipu_billing_api_key is not configured")
    _xlsx_size_is_safe(data)
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise OfficialBillExportError("The Zhipu bill XLSX is damaged") from exc
    try:
        sheet, headers = _find_zhipu_sheet(workbook)
        source_rows: Final = tuple(islice(sheet.iter_rows(min_row=2, values_only=True), MAX_BILL_ROWS + 1))
        if len(source_rows) > MAX_BILL_ROWS:
            raise OfficialBillExportError(f"The bill exceeds the {MAX_BILL_ROWS} row limit")
        rows: Final = tuple(
            _zhipu_row(values, headers=headers, row_number=row_number)
            for row_number, values in _nonblank_zhipu_rows(
                source_rows,
                headers=headers,
                billing_identity=billing_identity.strip(),
            )
        )
    finally:
        workbook.close()
    if not rows:
        raise OfficialBillExportError("The Zhipu bill has no rows for this deployment's billing identity")
    dates: Final = tuple(row.date for row in rows)
    return NormalizedBill(
        provider="zhipu",
        start_date=min(dates),
        end_date=max(dates),
        currency="CNY",
        rows=rows,
        total_cost=sum((row.cost for row in rows), _ZERO),
    )


def _model_targets(bill: NormalizedBill) -> Mapping[str, Decimal]:
    models: Final = (
        frozenset(row.model for row in bill.rows if row.model is not None)
        if bill.provider == "zhipu"
        else _DEEPSEEK_OFFICIAL_MODELS
    )
    model_totals: Final = {model: sum((row.cost for row in bill.rows if row.model == model), _ZERO) for model in models}
    tool_cost: Final = sum((row.cost for row in bill.rows if row.model is None), _ZERO)
    total_model_cost: Final = sum(model_totals.values(), _ZERO)
    if tool_cost > 0 and total_model_cost == 0:
        if bill.provider == "deepseek":
            raise OfficialBillExportError("DeepSeek tool cost cannot be allocated without model cost")
        raise OfficialBillExportError("Zhipu application component cost cannot be allocated without model cost")
    return {
        model: cost + (tool_cost * cost / total_model_cost if total_model_cost else _ZERO)
        for model, cost in model_totals.items()
    }


def _zhipu_gateway_model(
    model: str | None,
    official_models: frozenset[str],
    model_aliases: Mapping[str, str],
) -> str | None:
    if model is None:
        return None
    normalized: Final = model.strip().casefold()
    alias_target: Final = model_aliases.get(normalized)
    if alias_target is not None:
        mapped_alias: Final = alias_target.casefold()
        if mapped_alias not in official_models:
            raise OfficialBillExportError(
                f"Gateway model {model!r} maps to {alias_target!r}, which is not present in the Zhipu bill"
            )
        return mapped_alias
    if normalized in official_models:
        return normalized
    candidates: Final = normalized.split("/")
    return next((candidate for candidate in candidates if candidate in official_models), None)


def infer_zhipu_model_aliases(
    official_models: frozenset[str],
    upstream_models_by_public_name: Mapping[str, Sequence[str]],
) -> Mapping[str, str]:
    normalized_official: Final = frozenset(model.casefold() for model in official_models)

    def infer(public_name: str, upstream_models: Sequence[str]) -> tuple[str, str] | None:
        matches: Final = frozenset(
            mapped
            for upstream in upstream_models
            if (mapped := _zhipu_gateway_model(upstream, normalized_official, MappingProxyType({}))) is not None
        )
        if len(matches) != 1 or public_name.casefold() in normalized_official:
            return None
        return public_name, next(iter(matches))

    return MappingProxyType(
        {
            public_name: inferred[1]
            for public_name, upstream_models in upstream_models_by_public_name.items()
            if (inferred := infer(public_name, upstream_models)) is not None
        }
    )


def _looks_like_zhipu_model(model: str | None) -> bool:
    if model is None:
        return False
    normalized: Final = model.strip().casefold()
    return normalized.startswith(("glm-", "zhipu/")) or "/glm-" in normalized


def _deepseek_gateway_model(model: str | None, model_aliases: Mapping[str, str]) -> str | None:
    if model is None:
        return None
    alias_target: Final = model_aliases.get(model.strip().casefold())
    if alias_target is not None:
        mapped_alias: Final = alias_target.casefold()
        if mapped_alias not in _DEEPSEEK_OFFICIAL_MODELS:
            raise OfficialBillExportError(
                f"Gateway model {model!r} maps to {alias_target!r}, which is not a DeepSeek official model"
            )
        return mapped_alias
    return _deepseek_alias(model)


def _gateway_model(
    row: ExportRow,
    bill: NormalizedBill,
    zhipu_model_aliases: Mapping[str, str],
    deepseek_model_aliases: Mapping[str, str],
) -> str | None:
    if bill.provider == "deepseek":
        mapped: Final = _deepseek_gateway_model(row.model, deepseek_model_aliases)
        if mapped is None and row.spend != 0 and row.model is not None and "deepseek" in row.model.casefold():
            raise OfficialBillExportError(f"Gateway model {row.model!r} cannot be mapped to a DeepSeek official model")
        return mapped
    official_models: Final = frozenset(row.model.casefold() for row in bill.rows if row.model is not None)
    zhipu_mapped: Final = _zhipu_gateway_model(row.model, official_models, zhipu_model_aliases)
    if zhipu_mapped is None and row.spend != 0 and _looks_like_zhipu_model(row.model):
        raise OfficialBillExportError(f"Gateway model {row.model!r} cannot be mapped to a Zhipu official model")
    return zhipu_mapped


def _raw_aligned_rows(
    rows: Sequence[ExportRow],
    bill: NormalizedBill,
    zhipu_model_aliases: Mapping[str, str],
    deepseek_model_aliases: Mapping[str, str],
) -> tuple[_RawAlignedRow, ...]:
    return tuple(
        _RawAlignedRow(
            row=row,
            official_model=official_model,
            spend=Decimal(str(row.spend)),
            flat_cost=Decimal(str(row.flat_cost)),
        )
        for row in rows
        if (official_model := _gateway_model(row, bill, zhipu_model_aliases, deepseek_model_aliases)) is not None
    )


def _model_allocation(
    model: str,
    *,
    targets: Mapping[str, Decimal],
    gateway_costs: Mapping[str, Decimal],
    gateway_tokens: Mapping[str, int],
    gateway_requests: Mapping[str, int],
) -> _ModelAllocation:
    target: Final = targets.get(model, _ZERO)
    gateway_cost: Final = gateway_costs.get(model, _ZERO)
    token_count: Final = gateway_tokens.get(model, 0)
    request_count: Final = gateway_requests.get(model, 0)
    if target > 0 and gateway_cost <= 0 and token_count == 0 and request_count == 0:
        raise OfficialBillExportError(
            f"Official bill has {model} spend but the gateway has no matching spend, tokens, or requests"
        )
    return _ModelAllocation(
        target=target,
        gateway_spend=gateway_cost,
        gateway_tokens=token_count,
        gateway_requests=request_count,
    )


def _visible_group_key(row: ExportRow, official_model: str, export_type: ExportType) -> tuple[str, ...]:
    if export_type is ExportType.DAILY:
        return (row.date, row.entity_id)
    if export_type is ExportType.DAILY_WITH_KEYS:
        return (row.date, row.entity_id, row.api_key or "")
    if export_type is ExportType.DAILY_WITH_USERS:
        return (row.date, row.entity_id, row.user_id or "")
    return (row.date, row.entity_id, official_model)


def _group_keyed_rows(
    grouped: Iterable[tuple[tuple[str, ...], _RawAlignedRow]],
) -> tuple[_GroupedAlignedRow, ...]:
    return tuple(
        _grouped_aligned_row(group)
        for _, group_iter in groupby(grouped, key=lambda item: item[0])
        for group in (tuple(group_iter),)
    )


def _grouped_aligned_row(group: Sequence[tuple[tuple[str, ...], _RawAlignedRow]]) -> _GroupedAlignedRow:
    first: Final = group[0][1]
    return _GroupedAlignedRow(
        row=replace(
            first.row,
            prompt_tokens=sum(item[1].row.prompt_tokens for item in group),
            completion_tokens=sum(item[1].row.completion_tokens for item in group),
            api_requests=sum(item[1].row.api_requests for item in group),
            successful_requests=sum(item[1].row.successful_requests for item in group),
            failed_requests=sum(item[1].row.failed_requests for item in group),
            cache_read_input_tokens=sum(item[1].row.cache_read_input_tokens for item in group),
            cache_creation_input_tokens=sum(item[1].row.cache_creation_input_tokens for item in group),
        ),
        official_model=first.official_model,
        spend=sum((item[1].spend for item in group), _ZERO),
        flat_cost=sum((item[1].flat_cost for item in group), _ZERO),
    )


def _grouped_aligned_rows(
    raw_rows: Sequence[_RawAlignedRow],
    *,
    bill: NormalizedBill,
    export_type: ExportType,
) -> tuple[_GroupedAlignedRow, ...]:
    targets: Final = _model_targets(bill)
    gateway_costs: Final = {
        model: sum((row.spend for row in raw_rows if row.official_model == model), _ZERO) for model in targets
    }
    gateway_tokens: Final = {
        model: sum(
            row.row.prompt_tokens + row.row.completion_tokens for row in raw_rows if row.official_model == model
        )
        for model in targets
    }
    gateway_requests: Final = {
        model: sum(row.row.api_requests for row in raw_rows if row.official_model == model) for model in targets
    }
    allocations: Final = {
        model: _model_allocation(
            model,
            targets=targets,
            gateway_costs=gateway_costs,
            gateway_tokens=gateway_tokens,
            gateway_requests=gateway_requests,
        )
        for model in targets
    }
    keyed: Final = tuple(
        sorted(
            (
                (
                    (*_visible_group_key(row.row, row.official_model, export_type), row.official_model),
                    row,
                )
                for row in raw_rows
            ),
            key=lambda item: item[0],
        )
    )
    if not keyed and bill.total_cost > 0:
        raise OfficialBillExportError("Official bill has spend but the gateway has no matching spend")
    grouped: Final = _group_keyed_rows(keyed)
    return tuple(
        _GroupedAlignedRow(
            row=row.row,
            official_model=row.official_model,
            spend=allocations[row.official_model].spend_for(row),
            flat_cost=row.flat_cost,
        )
        for row in grouped
    )


def _rounded_rows(
    rows: Sequence[_GroupedAlignedRow],
    *,
    bill: NormalizedBill,
    export_type: ExportType,
    spend_decimals: int,
) -> tuple[AlignedExportRow, ...]:
    if not 0 <= spend_decimals <= 6:
        raise OfficialBillExportError("spend_decimals must be between 0 and 6")
    quantum: Final = Decimal(1).scaleb(-spend_decimals)
    targets: Final = _model_targets(bill)
    model_names: Final = tuple(sorted({row.official_model for row in rows}))
    adjusted: Final = tuple(
        _adjust_model_residual(
            tuple(row for row in rows if row.official_model == model),
            target=targets.get(model, _ZERO),
            quantum=quantum,
        )
        for model in model_names
    )
    flattened: Final = tuple(row for model_rows in adjusted for row in model_rows)
    pre_global: Final = tuple(
        AlignedExportRow(
            date=row.row.date,
            entity_id=row.row.entity_id,
            entity_alias=row.row.entity_alias,
            api_key=row.row.api_key,
            key_alias=row.row.key_alias,
            user_id=row.row.user_id,
            user_email=row.row.user_email,
            model=row.official_model if export_type is ExportType.DAILY_WITH_MODELS else None,
            spend=row.spend,
            flat_cost=row.flat_cost.quantize(quantum, rounding=ROUND_HALF_UP),
            prompt_tokens=row.row.prompt_tokens,
            completion_tokens=row.row.completion_tokens,
            api_requests=row.row.api_requests,
            successful_requests=row.row.successful_requests,
            failed_requests=row.row.failed_requests,
            cache_read_input_tokens=row.row.cache_read_input_tokens,
            cache_creation_input_tokens=row.row.cache_creation_input_tokens,
        )
        for row in flattened
    )
    globally_adjusted: Final = _apply_total_residual(
        pre_global,
        target=bill.total_cost,
        quantum=quantum,
    )
    if bill.total_cost > 0 and all(row.spend == 0 for row in globally_adjusted):
        raise OfficialBillExportError("Official bill has spend but every aligned gateway row rounds to zero")
    return globally_adjusted


def _apply_total_residual(
    rows: Sequence[AlignedExportRow],
    *,
    target: Decimal,
    quantum: Decimal,
) -> tuple[AlignedExportRow, ...]:
    if not rows:
        return ()
    rounded_target: Final = target.quantize(quantum, rounding=ROUND_HALF_UP)
    residual: Final = rounded_target - sum((row.spend for row in rows), _ZERO)
    if residual < 0:
        return _subtract_total_residual(rows, amount=-residual)
    largest_index: Final = max(range(len(rows)), key=lambda index: (rows[index].spend, -index))
    return tuple(
        AlignedExportRow(
            date=row.date,
            entity_id=row.entity_id,
            entity_alias=row.entity_alias,
            api_key=row.api_key,
            key_alias=row.key_alias,
            user_id=row.user_id,
            user_email=row.user_email,
            model=row.model,
            spend=row.spend + residual if index == largest_index else row.spend,
            flat_cost=row.flat_cost,
            prompt_tokens=row.prompt_tokens,
            completion_tokens=row.completion_tokens,
            api_requests=row.api_requests,
            successful_requests=row.successful_requests,
            failed_requests=row.failed_requests,
            cache_read_input_tokens=row.cache_read_input_tokens,
            cache_creation_input_tokens=row.cache_creation_input_tokens,
        )
        for index, row in enumerate(rows)
    )


def _subtract_total_residual(
    rows: Sequence[AlignedExportRow],
    *,
    amount: Decimal,
) -> tuple[AlignedExportRow, ...]:
    ordered: Final = tuple(sorted(enumerate(rows), key=lambda item: (item[1].spend, -item[0]), reverse=True))
    cumulative_before: Final = tuple(accumulate((row.spend for _, row in ordered), initial=_ZERO))[:-1]
    reductions: Final = MappingProxyType(
        {
            index: min(row.spend, max(_ZERO, amount - before))
            for (index, row), before in zip(ordered, cumulative_before, strict=True)
        }
    )
    if sum(reductions.values(), _ZERO) != amount:
        raise OfficialBillExportError("Rounded official bill total cannot be distributed without negative spend")
    return tuple(replace(row, spend=row.spend - reductions.get(index, _ZERO)) for index, row in enumerate(rows))


def _adjust_model_residual(
    rows: Sequence[_GroupedAlignedRow],
    *,
    target: Decimal,
    quantum: Decimal,
) -> tuple[_GroupedAlignedRow, ...]:
    if not rows:
        if target > 0:
            raise OfficialBillExportError("Official bill has spend but no gateway rows can receive it")
        return ()
    rounded_spend: Final = tuple(row.spend.quantize(quantum, rounding=ROUND_HALF_UP) for row in rows)
    residual: Final = target.quantize(quantum, rounding=ROUND_HALF_UP) - sum(rounded_spend, _ZERO)
    largest_index: Final = max(range(len(rows)), key=lambda index: (rounded_spend[index], -index))
    adjusted_spend: Final = tuple(
        spend + residual if index == largest_index else spend for index, spend in enumerate(rounded_spend)
    )
    return tuple(
        _GroupedAlignedRow(
            row=row.row,
            official_model=row.official_model,
            spend=spend,
            flat_cost=row.flat_cost,
        )
        for row, spend in zip(rows, adjusted_spend, strict=True)
    )


def _collapse_output_rows(
    rows: Sequence[AlignedExportRow],
    *,
    export_type: ExportType,
) -> tuple[AlignedExportRow, ...]:
    if export_type is ExportType.DAILY_WITH_MODELS:
        return tuple(sorted(rows, key=lambda row: (_visible_group_key_from_aligned(row, export_type), row.model or "")))
    keyed: Final = tuple(
        sorted(
            ((_visible_group_key_from_aligned(row, export_type), row) for row in rows),
            key=lambda item: item[0],
        )
    )
    return tuple(
        _collapsed_row(group)
        for _, group_iter in groupby(keyed, key=lambda item: item[0])
        for group in (tuple(group_iter),)
    )


def _collapsed_row(group: Sequence[tuple[tuple[str, ...], AlignedExportRow]]) -> AlignedExportRow:
    first: Final = group[0][1]
    return AlignedExportRow(
        date=first.date,
        entity_id=first.entity_id,
        entity_alias=first.entity_alias,
        api_key=first.api_key,
        key_alias=first.key_alias,
        user_id=first.user_id,
        user_email=first.user_email,
        model=None,
        spend=sum((item[1].spend for item in group), _ZERO),
        flat_cost=sum((item[1].flat_cost for item in group), _ZERO),
        prompt_tokens=sum(item[1].prompt_tokens for item in group),
        completion_tokens=sum(item[1].completion_tokens for item in group),
        api_requests=sum(item[1].api_requests for item in group),
        successful_requests=sum(item[1].successful_requests for item in group),
        failed_requests=sum(item[1].failed_requests for item in group),
        cache_read_input_tokens=sum(item[1].cache_read_input_tokens for item in group),
        cache_creation_input_tokens=sum(item[1].cache_creation_input_tokens for item in group),
    )


def _visible_group_key_from_aligned(row: AlignedExportRow, export_type: ExportType) -> tuple[str, ...]:
    if export_type is ExportType.DAILY:
        return (row.date, row.entity_id)
    if export_type is ExportType.DAILY_WITH_KEYS:
        return (row.date, row.entity_id, row.api_key or "")
    if export_type is ExportType.DAILY_WITH_USERS:
        return (row.date, row.entity_id, row.user_id or "")
    return (row.date, row.entity_id, row.model or "")


def align_export_rows(
    rows: Sequence[ExportRow],
    bill: NormalizedBill,
    *,
    export_type: ExportType,
    spend_decimals: int = 2,
    omit_zero_spend: bool = True,
    gateway_model_aliases: Mapping[str, str] | None = None,
    deepseek_model_aliases: Mapping[str, str] | None = None,
) -> tuple[AlignedExportRow, ...]:
    zhipu_aliases: Final = MappingProxyType(
        {str(alias).strip().casefold(): str(model).strip() for alias, model in (gateway_model_aliases or {}).items()}
    )
    deepseek_aliases: Final = MappingProxyType(
        {str(alias).strip().casefold(): str(model).strip() for alias, model in (deepseek_model_aliases or {}).items()}
    )
    raw_rows: Final = _raw_aligned_rows(rows, bill, zhipu_aliases, deepseek_aliases)
    grouped: Final = _grouped_aligned_rows(raw_rows, bill=bill, export_type=export_type)
    rounded: Final = _rounded_rows(grouped, bill=bill, export_type=export_type, spend_decimals=spend_decimals)
    visible: Final = _collapse_output_rows(rounded, export_type=export_type)
    if omit_zero_spend:
        return tuple(row for row in visible if row.spend != 0)
    return visible


def align_export_rows_for_bills(
    rows: Sequence[ExportRow],
    bills: Sequence[NormalizedBill],
    *,
    export_type: ExportType,
    spend_decimals: int = 2,
    omit_zero_spend: bool = True,
    gateway_model_aliases: Mapping[str, str] | None = None,
    deepseek_model_aliases: Mapping[str, str] | None = None,
) -> tuple[AlignedExportRow, ...]:
    if not bills:
        raise OfficialBillExportError("At least one official bill is required")
    providers: Final = tuple(bill.provider for bill in bills)
    if len(frozenset(providers)) != len(providers):
        raise OfficialBillExportError("Duplicate official bill providers are not allowed")

    aligned: Final = tuple(
        row
        for bill in bills
        for row in align_export_rows(
            rows,
            bill,
            export_type=export_type,
            spend_decimals=spend_decimals,
            omit_zero_spend=False,
            gateway_model_aliases=gateway_model_aliases,
            deepseek_model_aliases=deepseek_model_aliases,
        )
    )
    keyed: Final = tuple(
        sorted(
            ((_visible_group_key_from_aligned(row, export_type), row) for row in aligned),
            key=lambda item: item[0],
        )
    )
    merged: Final = tuple(
        _merged_aligned_row(tuple(group), export_type=export_type)
        for _, group_iter in groupby(keyed, key=lambda item: item[0])
        for group in (tuple(group_iter),)
    )
    if omit_zero_spend:
        return tuple(row for row in merged if row.spend != 0)
    return merged


def _merged_aligned_row(
    group: Sequence[tuple[tuple[str, ...], AlignedExportRow]],
    *,
    export_type: ExportType,
) -> AlignedExportRow:
    first: Final = group[0][1]
    return AlignedExportRow(
        date=first.date,
        entity_id=first.entity_id,
        entity_alias=first.entity_alias,
        api_key=first.api_key,
        key_alias=first.key_alias,
        user_id=first.user_id,
        user_email=first.user_email,
        model=first.model if export_type is ExportType.DAILY_WITH_MODELS else None,
        spend=sum((item[1].spend for item in group), _ZERO),
        flat_cost=sum((item[1].flat_cost for item in group), _ZERO),
        prompt_tokens=sum(item[1].prompt_tokens for item in group),
        completion_tokens=sum(item[1].completion_tokens for item in group),
        api_requests=sum(item[1].api_requests for item in group),
        successful_requests=sum(item[1].successful_requests for item in group),
        failed_requests=sum(item[1].failed_requests for item in group),
        cache_read_input_tokens=sum(item[1].cache_read_input_tokens for item in group),
        cache_creation_input_tokens=sum(item[1].cache_creation_input_tokens for item in group),
    )


def _csv_cell(value: ExportCellValue) -> ExportCellValue:
    if (
        isinstance(value, str)
        and value.startswith(("=", "+", "-", "@", "\t", "\r"))
        and _PLAIN_DECIMAL_CELL.fullmatch(value) is None
    ):
        return f"'{value}"
    return value


def _money(value: Decimal | float, decimals: int) -> str:
    decimal_value: Final = value if isinstance(value, Decimal) else Decimal(str(value))
    return f"{decimal_value:.{decimals}f}"


def _column_value(
    row: ExportRow | AlignedExportRow,
    column: ExportColumn,
    spend_decimals: int,
) -> ExportCellValue:
    match column:
        case ExportColumn.DATE:
            return row.date
        case ExportColumn.ENTITY_ID:
            return row.entity_id
        case ExportColumn.ENTITY_ALIAS:
            return row.entity_alias
        case ExportColumn.API_KEY:
            return row.api_key
        case ExportColumn.KEY_ALIAS:
            return row.key_alias
        case ExportColumn.USER_ID:
            return row.user_id
        case ExportColumn.USER_EMAIL:
            return row.user_email
        case ExportColumn.MODEL:
            return row.model
        case ExportColumn.SPEND:
            return _money(row.spend, spend_decimals)
        case ExportColumn.FLAT_COST:
            return _money(row.flat_cost, spend_decimals)
        case ExportColumn.PROMPT_TOKENS:
            return row.prompt_tokens
        case ExportColumn.COMPLETION_TOKENS:
            return row.completion_tokens
        case ExportColumn.TOTAL_TOKENS:
            return row.prompt_tokens + row.completion_tokens
        case ExportColumn.API_REQUESTS:
            return row.api_requests
        case ExportColumn.SUCCESSFUL_REQUESTS:
            return row.successful_requests
        case ExportColumn.FAILED_REQUESTS:
            return row.failed_requests
        case ExportColumn.CACHE_READ_INPUT_TOKENS:
            return row.cache_read_input_tokens
        case ExportColumn.CACHE_CREATION_INPUT_TOKENS:
            return row.cache_creation_input_tokens


def _csv_record(values: Sequence[ExportCellValue]) -> str:
    output: Final = io.StringIO(newline="")
    csv.writer(output, lineterminator="\r\n").writerow(tuple(_csv_cell(value) for value in values))
    return output.getvalue()


def selected_export_columns(columns: Sequence[ExportColumn] | None) -> tuple[ExportColumn, ...]:
    if columns is None:
        return EXPORT_COLUMNS
    selected: Final = frozenset(columns)
    return tuple(column for column in EXPORT_COLUMNS if column in selected)


def export_row_values(
    row: ExportRow | AlignedExportRow,
    columns: Sequence[ExportColumn],
    spend_decimals: int,
) -> tuple[ExportCellValue, ...]:
    return tuple(_column_value(row, column, spend_decimals) for column in columns)


def serialize_export_csv(
    rows: Sequence[ExportRow | AlignedExportRow],
    columns: Sequence[ExportColumn] | None = None,
    spend_decimals: int = 2,
    omit_zero_spend: bool = False,
) -> bytes:
    if not 0 <= spend_decimals <= 6:
        raise OfficialBillExportError("spend_decimals must be between 0 and 6")
    selected: Final = selected_export_columns(columns)
    header: Final = tuple(EXPORT_COLUMN_HEADERS[column] for column in selected)
    output_rows: Final = tuple(
        row
        for row in rows
        if not omit_zero_spend
        or Decimal(str(row.spend)).quantize(Decimal(1).scaleb(-spend_decimals), rounding=ROUND_HALF_UP) != 0
    )
    body: Final = "".join(_csv_record(export_row_values(row, selected, spend_decimals)) for row in output_rows)
    return (_csv_record(header) + body).encode()


def _xlsx_cell(
    row: ExportRow | AlignedExportRow,
    column: ExportColumn,
    spend_decimals: int,
) -> ExportCellValue:
    quantum: Final = Decimal(1).scaleb(-spend_decimals)
    match column:
        case ExportColumn.DATE:
            return date.fromisoformat(row.date)
        case ExportColumn.SPEND:
            spend: Final = row.spend if isinstance(row.spend, Decimal) else Decimal(str(row.spend))
            return float(spend.quantize(quantum, rounding=ROUND_HALF_UP))
        case ExportColumn.FLAT_COST:
            return float(
                (row.flat_cost if isinstance(row.flat_cost, Decimal) else Decimal(str(row.flat_cost))).quantize(
                    quantum,
                    rounding=ROUND_HALF_UP,
                )
            )
        case _:
            return _csv_cell(_column_value(row, column, spend_decimals))


def serialize_export_xlsx(
    rows: Sequence[ExportRow | AlignedExportRow],
    columns: Sequence[ExportColumn] | None = None,
    spend_decimals: int = 2,
    omit_zero_spend: bool = False,
) -> bytes:
    if not 0 <= spend_decimals <= 6:
        raise OfficialBillExportError("spend_decimals must be between 0 and 6")
    selected: Final = selected_export_columns(columns)
    if not selected:
        raise OfficialBillExportError("Select at least one export column")
    header: Final = tuple(EXPORT_COLUMN_HEADERS[column] for column in selected)
    output_rows: Final = tuple(
        row
        for row in rows
        if not omit_zero_spend
        or Decimal(str(row.spend)).quantize(Decimal(1).scaleb(-spend_decimals), rounding=ROUND_HALF_UP) != 0
    )

    workbook: Final = Workbook()
    sheet: Final = workbook.active
    assert sheet is not None
    sheet.title = "Usage Export"
    sheet.sheet_view.showGridLines = False
    for column_index, title in enumerate(header, start=1):
        sheet.cell(row=1, column=column_index, value=title)
    for row_index, row in enumerate(output_rows, start=2):
        for column_index, column in enumerate(selected, start=1):
            sheet.cell(row=row_index, column=column_index, value=_xlsx_cell(row, column, spend_decimals))

    header_fill: Final = PatternFill(fill_type="solid", fgColor="233B50")
    header_font: Final = Font(name="Helvetica Neue", size=10, bold=True, color="FFFFFF")
    body_font: Final = Font(name="Helvetica Neue", size=10)
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 20

    money_format: Final = "0" if spend_decimals == 0 else f"0.{'0' * spend_decimals}"
    for row_index, row in enumerate(sheet.iter_rows(min_row=2), start=2):
        for column_index, cell in enumerate(row, start=1):
            column = selected[column_index - 1]
            cell.font = body_font
            cell.alignment = Alignment(
                horizontal="right" if column in (ExportColumn.SPEND, ExportColumn.FLAT_COST) else "left",
                vertical="center",
            )
            if column in (ExportColumn.SPEND, ExportColumn.FLAT_COST):
                cell.number_format = money_format
            elif column is ExportColumn.DATE:
                cell.number_format = "yyyy-mm-dd"
        sheet.row_dimensions[row_index].height = 14

    widths: Final = tuple(
        min(
            48,
            max(
                12,
                len(header[index]) + 2,
                max(
                    (
                        len(str(sheet.cell(row=row_index, column=index + 1).value or ""))
                        for row_index in range(1, sheet.max_row + 1)
                    ),
                    default=0,
                )
                + 2,
            ),
        )
        for index in range(len(selected))
    )
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    if sheet.sheet_properties.pageSetUpPr is not None:
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_margins.left = 0.25
    sheet.page_margins.right = 0.25
    sheet.page_margins.top = 0.25
    sheet.page_margins.bottom = 0.25

    output: Final = io.BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()
