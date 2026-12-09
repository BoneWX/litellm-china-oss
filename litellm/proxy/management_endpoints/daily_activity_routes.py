import csv
import io
import json
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import asdict, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from itertools import chain
from types import MappingProxyType
from typing import Annotated, Final, Literal, NoReturn

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import Response, StreamingResponse
from pydantic import TypeAdapter

from litellm import constants
from litellm._logging import verbose_proxy_logger
from litellm.proxy._types import (
    CommonProxyErrors,
    ProviderBillReconciliationSettings,
    UserAPIKeyAuth,
)
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.management_endpoints.common_daily_activity import (
    InvalidDateRange,
    ScopeDenied,
    daily_activity_repository,
    get_daily_activity_aggregated,
    parse_canonical_date_range,
    raise_public,
    spend_logs_window,
    sum_spend_metrics,
)
from litellm.proxy.management_endpoints.daily_activity_scopes import (
    AGENT_RESOLVER,
    CUSTOMER_RESOLVER,
    ORGANIZATION_RESOLVER,
    TAG_RESOLVER,
    TEAM_RESOLVER,
    USER_RESOLVER,
    EntityQuery,
    EntityScopeResolver,
    ResolvedScope,
)
from litellm.proxy.management_endpoints.official_bill_export import (
    OfficialBillExportError,
    align_export_rows_for_bills,
    export_row_values,
    infer_deepseek_model_aliases,
    infer_zhipu_model_aliases,
    parse_deepseek_bill,
    parse_zhipu_bill,
    selected_export_columns,
    serialize_export_xlsx,
)
from litellm.proxy.management_endpoints.ptu_consumption import single_team_id, with_ptu_consumption
from litellm.proxy.management_endpoints.team_endpoints import aggregated_date_range_error
from litellm.proxy.management_helpers.utils import management_endpoint_wrapper
from litellm.proxy.utils import PrismaClient, get_prisma_client_or_throw
from litellm.repositories.daily_activity_buckets import api_key_bucket
from litellm.repositories.daily_activity_repository import DailyActivityRepository
from litellm.router import Router
from litellm.types.proxy.management_endpoints.common_daily_activity import (
    CacheLeakageKeysResponse,
    DailyActivityKeyPageResponse,
    DailyActivityKeySearchResponse,
    DailyActivityUserPageResponse,
    KeyActivityRow,
    KeyMetadata,
    KeySpendActivityRow,
    KeySpendMetrics,
    ModelTopKeysResponse,
    SpendAnalyticsPaginatedResponse,
    SpendMetrics,
    UserActivityRow,
)
from litellm.types.repositories.daily_activity import (
    EXPORT_COLUMN_HEADERS,
    EXPORT_COLUMNS,
    ExportColumn,
    ExportRow,
    ExportType,
    KeyMetadataRow,
    KeySpendRow,
    UserMetadataRow,
    UserSpendRow,
)

router = APIRouter()

MAX_OFFICIAL_BILL_UPLOAD_BYTES: Final = 10 * 1024 * 1024
_ROUTER_MODEL_INFO: Final[TypeAdapter[dict[str, object] | None]] = TypeAdapter(dict[str, object] | None)
_PLAIN_DECIMAL_CELL: Final = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)$")


def get_daily_activity_prisma_client() -> PrismaClient:
    return get_prisma_client_or_throw(CommonProxyErrors.db_not_connected_error.value)


def get_daily_activity_repository() -> DailyActivityRepository:
    return daily_activity_repository(get_daily_activity_prisma_client())


def get_daily_activity_llm_router() -> Router | None:
    from litellm.proxy.proxy_server import llm_router

    return llm_router


def get_provider_bill_reconciliation_settings() -> ProviderBillReconciliationSettings | None:
    from litellm.proxy.proxy_server import general_settings_view

    raw: Final[object | None] = general_settings_view().get("provider_bill_reconciliation")
    if raw is None:
        return None
    if isinstance(raw, ProviderBillReconciliationSettings):
        return raw
    return ProviderBillReconciliationSettings.model_validate(raw)


def _date_range_error(query: EntityQuery, *, user_aggregated: bool) -> InvalidDateRange | None:
    if user_aggregated:
        date_range: Final = parse_canonical_date_range(query.start_date, query.end_date)
        return date_range if isinstance(date_range, InvalidDateRange) else None

    range_error: Final[str | None] = aggregated_date_range_error(query.start_date, query.end_date)
    return None if range_error is None else InvalidDateRange(reason=range_error)


async def _resolved_scope(
    resolver: EntityScopeResolver,
    query: EntityQuery,
    user_api_key_dict: UserAPIKeyAuth,
    prisma_client: PrismaClient,
    *,
    user_aggregated: bool,
) -> ResolvedScope:
    date_error: Final[InvalidDateRange | None] = _date_range_error(query, user_aggregated=user_aggregated)
    if date_error is not None:
        raise_public(date_error)
    result: ResolvedScope | ScopeDenied = await resolver.resolve(user_api_key_dict, query, prisma_client)
    if isinstance(result, ScopeDenied):
        raise_public(result)
    return result


def _key_metadata(api_key: str, metadata: Mapping[str, KeyMetadataRow]) -> KeyMetadata:
    if not api_key:
        return KeyMetadata(key_alias="Unattributed", key_exists=False)
    row: Final[KeyMetadataRow | None] = metadata.get(api_key)
    if row is None:
        return KeyMetadata()
    return KeyMetadata(
        key_alias=row.key_alias,
        team_id=row.team_id,
        user_id=row.user_id,
        user_email=row.user_email,
        key_exists=row.key_exists,
    )


def _key_activity_row(row: KeySpendRow, metadata: Mapping[str, KeyMetadataRow]) -> KeySpendActivityRow:
    return KeySpendActivityRow(
        api_key=api_key_bucket(row.api_key),
        metrics=KeySpendMetrics(
            spend=row.spend,
            prompt_tokens=row.prompt_tokens,
            completion_tokens=row.completion_tokens,
            total_tokens=row.total_tokens,
            api_requests=row.api_requests,
            successful_requests=row.successful_requests,
            failed_requests=row.failed_requests,
            cache_read_input_tokens=row.cache_read_input_tokens,
            cache_creation_input_tokens=row.cache_creation_input_tokens,
        ),
        metadata=_key_metadata(row.api_key, metadata),
    )


async def _key_activity_rows(
    repository: DailyActivityRepository,
    rows: Sequence[KeySpendRow],
    resolved_scope: ResolvedScope,
) -> list[KeySpendActivityRow]:
    spend_window: Final[tuple[datetime, datetime] | None] = spend_logs_window(
        frozenset((resolved_scope.scope.start_date, resolved_scope.scope.end_date))
    )
    metadata: Final[Mapping[str, KeyMetadataRow]] = await repository.key_metadata(
        frozenset(row.api_key for row in rows if row.api_key),
        spend_window,
    )
    return [_key_activity_row(row, metadata) for row in rows]


def _user_activity_row(row: UserSpendRow, metadata: Mapping[str, UserMetadataRow]) -> UserActivityRow:
    meta: Final = metadata.get(row.user_id) if row.user_id is not None else None
    return UserActivityRow(
        user_id=row.user_id,
        user_email=meta.user_email if meta is not None else None,
        user_alias=meta.user_alias if meta is not None else None,
        spend=row.spend,
        prompt_tokens=row.prompt_tokens,
        completion_tokens=row.completion_tokens,
        total_tokens=row.total_tokens,
        api_requests=row.api_requests,
        successful_requests=row.successful_requests,
        failed_requests=row.failed_requests,
    )


async def _user_activity_rows(
    repository: DailyActivityRepository,
    rows: Sequence[UserSpendRow],
) -> Sequence[UserActivityRow]:
    metadata: Final[Mapping[str, UserMetadataRow]] = await repository.user_metadata(
        frozenset(user_id for row in rows if (user_id := row.user_id) is not None)
    )
    return [_user_activity_row(row, metadata) for row in rows]


def _export_filename(
    entity: str,
    start_date: date,
    end_date: date,
    export_type: ExportType,
    file_format: Literal["csv", "json"],
) -> str:
    extension: Final[str] = "csv" if file_format == "csv" else "json"
    return f"{entity}-usage-{start_date.isoformat()}-{end_date.isoformat()}-{export_type.value}.{extension}"


def _content_disposition(
    entity: str,
    start_date: date,
    end_date: date,
    export_type: ExportType,
    file_format: Literal["csv", "json"],
) -> str:
    filename: Final = _export_filename(entity, start_date, end_date, export_type, file_format)
    return f'attachment; filename="{filename}"'


def _fold_key_metrics(api_key: str, response: SpendAnalyticsPaginatedResponse) -> KeyActivityRow | None:
    metrics: Final[tuple[SpendMetrics, ...]] = tuple(
        day.breakdown.api_keys[api_key].metrics for day in response.results if api_key in day.breakdown.api_keys
    )
    if not metrics:
        return None
    metadata: Final[KeyMetadata] = next(
        day.breakdown.api_keys[api_key].metadata for day in response.results if api_key in day.breakdown.api_keys
    )
    return KeyActivityRow(api_key=api_key, metrics=sum_spend_metrics(metrics), metadata=metadata)


def _search_rows(keys: Sequence[str], response: SpendAnalyticsPaginatedResponse) -> list[KeyActivityRow]:
    return [row for key in keys if (row := _fold_key_metrics(api_key_bucket(key), response)) is not None]


def _csv_cell(value: object) -> object:
    if (
        isinstance(value, str)
        and value.startswith(("=", "+", "-", "@", "\t", "\r"))
        and _PLAIN_DECIMAL_CELL.fullmatch(value) is None
    ):
        return f"'{value}"
    return value


def _csv_row(values: Sequence[object]) -> bytes:
    output: Final[io.StringIO] = io.StringIO(newline="")
    csv.writer(output, lineterminator="\r\n").writerow(tuple(_csv_cell(value) for value in values))
    return output.getvalue().encode()


def _stream_export_rows(
    first_row: ExportRow | None,
    rows: AsyncIterator[ExportRow],
    file_format: Literal["csv", "json"],
    columns: Sequence[ExportColumn] | None,
    spend_decimals: int,
    omit_zero_spend: bool,
) -> AsyncIterator[bytes]:
    requested_columns: Final = tuple(columns) if columns is not None else EXPORT_COLUMNS

    def included(row: ExportRow) -> bool:
        if not omit_zero_spend:
            return True
        quantum: Final = Decimal(1).scaleb(-spend_decimals)
        return Decimal(str(row.spend)).quantize(quantum, rounding=ROUND_HALF_UP) != 0

    def json_row(row: ExportRow) -> bytes:
        payload: Final = (
            dict(
                zip(
                    (column.value for column in requested_columns),
                    export_row_values(row, requested_columns, spend_decimals),
                    strict=True,
                )
            )
            if columns is not None
            else asdict(row)
        )
        return json.dumps(jsonable_encoder(payload), separators=(",", ":")).encode()

    async def first_included(source: AsyncIterator[ExportRow]) -> ExportRow | None:
        async for row in source:
            if included(row):
                return row
        return None

    async def stream() -> AsyncIterator[bytes]:
        if file_format == "csv":
            yield _csv_row(tuple(EXPORT_COLUMN_HEADERS[column] for column in requested_columns))
            if first_row is not None and included(first_row):
                yield _csv_row(export_row_values(first_row, requested_columns, spend_decimals))
            async for row in rows:
                if included(row):
                    yield _csv_row(export_row_values(row, requested_columns, spend_decimals))
            return

        if first_row is None or not included(first_row):
            found_row: Final = await first_included(rows)
            if found_row is None:
                yield b"[]"
                return
            yield b"[" + json_row(found_row)
        else:
            yield b"[" + json_row(first_row)
        async for row in rows:
            if included(row):
                yield b"," + json_row(row)
        yield b"]"

    return stream()


def _official_bill_filename(
    entity: str,
    start_date: date,
    end_date: date,
    export_type: ExportType,
) -> str:
    return (
        f"{entity}-usage-{start_date.isoformat()}-{end_date.isoformat()}-{export_type.value}-official-bill-aligned.xlsx"
    )


async def _read_official_bill_upload(file: UploadFile, *, provider: str) -> bytes:
    try:
        content: Final = await file.read(MAX_OFFICIAL_BILL_UPLOAD_BYTES + 1)
    finally:
        await file.close()
    if not content:
        raise OfficialBillExportError(f"The {provider} official bill file is empty")
    if len(content) > MAX_OFFICIAL_BILL_UPLOAD_BYTES:
        raise OfficialBillExportError(f"The {provider} official bill file exceeds the 10 MB limit")
    return content


def _validate_export_columns(
    columns: Sequence[ExportColumn] | None, *, require_spend: bool
) -> tuple[ExportColumn, ...]:
    requested: Final = tuple(columns) if columns is not None else EXPORT_COLUMNS
    if not requested:
        raise OfficialBillExportError("Select at least one export column")
    if len(set(requested)) != len(requested):
        raise OfficialBillExportError("Export columns cannot contain duplicates")
    if require_spend and ExportColumn.SPEND not in requested:
        raise OfficialBillExportError("Official bill aligned export requires the Spend column")
    return selected_export_columns(requested)


def _zhipu_billing_api_key(settings: ProviderBillReconciliationSettings | None) -> str:
    if settings is None or settings.zhipu_billing_api_key is None:
        raise OfficialBillExportError(
            "Zhipu official bill export requires general_settings.provider_bill_reconciliation.zhipu_billing_api_key"
        )
    value: Final = settings.zhipu_billing_api_key.get_secret_value()
    if not value:
        raise OfficialBillExportError("Zhipu official bill export requires a non-empty zhipu_billing_api_key")
    return value


def _configured_zhipu_model_aliases(settings: ProviderBillReconciliationSettings | None) -> Mapping[str, str]:
    if settings is None:
        return {}
    return MappingProxyType({alias.casefold(): model for alias, model in settings.zhipu_model_aliases.items()})


def _deployment_route_context(deployment: Mapping[str, object]) -> tuple[str, str | None] | None:
    model_name: Final = deployment.get("model_name")
    if not isinstance(model_name, str) or not model_name:
        return None
    model_info: Final = _ROUTER_MODEL_INFO.validate_python(deployment.get("model_info"))
    owner_team_id: Final = model_info.get("team_id") if model_info is not None else None
    team_public_name: Final = model_info.get("team_public_model_name") if model_info is not None else None
    public_name: Final = team_public_name if isinstance(team_public_name, str) and team_public_name else model_name
    return public_name, owner_team_id if isinstance(owner_team_id, str) and owner_team_id else None


def _deployment_route_contexts(
    deployments: Sequence[Mapping[str, object]],
) -> tuple[tuple[str, str | None], ...]:
    return tuple(
        dict.fromkeys(
            context
            for deployment in deployments
            if (context := _deployment_route_context(deployment)) is not None
        )
    )


def _resolved_models_for_team(
    llm_router: Router,
    *,
    public_name: str,
    team_id: str | None,
) -> tuple[str, ...]:
    registry: Final = llm_router.registry()
    return tuple(
        dict.fromkeys(
            chain(
                registry.names(public_name, kind="litellm_models", team_id=team_id),
                registry.names(public_name, kind="litellm_base_models", team_id=team_id),
            )
        )
    )


def _resolved_upstream_models(
    llm_router: Router,
    *,
    public_name: str,
    team_ids: Sequence[str | None],
) -> tuple[str, ...]:
    resolved: Final = tuple(
        _resolved_models_for_team(llm_router, public_name=public_name, team_id=team_id) for team_id in team_ids
    )
    return tuple(dict.fromkeys(chain.from_iterable(resolved)))


def _upstream_models_by_public_name(
    llm_router: Router | None,
    *,
    team_ids: Sequence[str] | None,
) -> Mapping[str, tuple[str, ...]]:
    if llm_router is None:
        return {}
    deployments: Final = llm_router.registry().deployments(source="group") or ()
    contexts: Final = _deployment_route_contexts(deployments)
    scoped_contexts: Final = tuple(
        context
        for context in contexts
        if team_ids is None or context[1] is None or context[1] in team_ids
    )
    public_names: Final = tuple(dict.fromkeys(public_name for public_name, _ in scoped_contexts))
    return MappingProxyType(
        {
            public_name: _resolved_upstream_models(
                llm_router,
                public_name=public_name,
                team_ids=tuple(
                    dict.fromkeys(team_id for name, team_id in scoped_contexts if name == public_name)
                ),
            )
            for public_name in public_names
        }
    )


def _validate_bill_range(bill_start: date, bill_end: date, scope_start: str, scope_end: str) -> None:
    if bill_start < date.fromisoformat(scope_start) or bill_end > date.fromisoformat(scope_end):
        raise OfficialBillExportError("All official bill dates must fall within the export date range")


def _raise_official_bill_error(exc: OfficialBillExportError) -> NoReturn:
    raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc


def _register_official_bill_export_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def official_bill_export(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        llm_router: Annotated[Router | None, Depends(get_daily_activity_llm_router)],
        settings: Annotated[
            ProviderBillReconciliationSettings | None,
            Depends(get_provider_bill_reconciliation_settings),
        ],
        export_type: Annotated[ExportType, Form()],
        deepseek_file: Annotated[UploadFile | None, File()] = None,
        zhipu_file: Annotated[UploadFile | None, File()] = None,
        file_format: Annotated[Literal["xlsx"], Form(alias="format")] = "xlsx",
        spend_decimals: Annotated[int, Form(ge=0, le=6)] = 2,
        omit_zero_spend: Annotated[bool, Form()] = True,
        columns: Annotated[list[ExportColumn] | None, Form()] = None,
    ) -> Response:
        try:
            if deepseek_file is None or zhipu_file is None:
                raise OfficialBillExportError("Both DeepSeek and Zhipu official bill files are required")
            requested_columns: Final = _validate_export_columns(columns, require_spend=True)
            resolved: Final = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=False,
            )
            deepseek_content: Final = await _read_official_bill_upload(deepseek_file, provider="DeepSeek")
            zhipu_content: Final = await _read_official_bill_upload(zhipu_file, provider="Zhipu")
            bills: Final = (
                parse_deepseek_bill(deepseek_content),
                parse_zhipu_bill(zhipu_content, billing_identity=_zhipu_billing_api_key(settings)),
            )
            zhipu_official_models: Final = frozenset(row.model for row in bills[1].rows if row.model is not None)
            team_ids: Final = resolved.scope.entity_ids if resolver.entity == "team" else None
            upstream_models_by_public_name: Final = _upstream_models_by_public_name(llm_router, team_ids=team_ids)
            automatic_zhipu_model_aliases: Final = infer_zhipu_model_aliases(
                zhipu_official_models,
                upstream_models_by_public_name,
            )
            automatic_deepseek_model_aliases: Final = infer_deepseek_model_aliases(
                upstream_models_by_public_name
            )
            zhipu_model_aliases: Final = MappingProxyType(
                {
                    **automatic_zhipu_model_aliases,
                    **_configured_zhipu_model_aliases(settings),
                }
            )
            for bill in bills:
                _validate_bill_range(
                    bill.start_date,
                    bill.end_date,
                    resolved.scope.start_date,
                    resolved.scope.end_date,
                )
            gateway_rows: Final = tuple(
                [
                    row
                    async for row in repository.export_rows(
                        resolved.scope,
                        export_type=export_type,
                        include_model_dimension=True,
                    )
                ]
            )
            aligned_rows: Final = align_export_rows_for_bills(
                gateway_rows,
                bills,
                export_type=export_type,
                spend_decimals=spend_decimals,
                omit_zero_spend=omit_zero_spend,
                gateway_model_aliases=zhipu_model_aliases,
                deepseek_model_aliases=automatic_deepseek_model_aliases,
            )
            response_body: Final = serialize_export_xlsx(aligned_rows, requested_columns, spend_decimals)
            return Response(
                content=response_body,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={
                    "Cache-Control": "no-store",
                    "Content-Disposition": (
                        f'attachment; filename="{_official_bill_filename(resolver.entity, date.fromisoformat(resolved.scope.start_date), date.fromisoformat(resolved.scope.end_date), export_type)}"'
                    ),
                },
            )
        except HTTPException:
            raise
        except OfficialBillExportError as exc:
            _raise_official_bill_error(exc)
        except Exception as exc:
            verbose_proxy_logger.exception("Official bill aligned export failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": "Official bill aligned export failed"}) from exc

    router.add_api_route(
        f"{prefix}/daily/activity/export/official-bill-aligned",
        official_bill_export,
        methods=["POST"],
        name=resolver.operation_names.get("official_bill_export", f"{resolver.entity}_official_bill_export"),
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_class=Response,
        responses={
            200: {
                "description": "Official bill aligned XLSX export",
                "content": {
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": {
                        "schema": {"type": "string", "format": "binary"}
                    }
                },
            }
        },
        include_in_schema=prefix != "/end_user",
    )


def _register_aggregated_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def aggregated(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        llm_router: Annotated[Router | None, Depends(get_daily_activity_llm_router)],
        api_key_limit: Annotated[
            int, Query(ge=1, le=constants.USAGE_TOP_API_KEYS_MAX)
        ] = constants.USAGE_TOP_API_KEYS_DEFAULT,
    ) -> SpendAnalyticsPaginatedResponse:
        try:
            resolved: ResolvedScope = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=resolver.entity == "user",
            )
            activity: Final = await get_daily_activity_aggregated(
                repository,
                resolved.scope,
                entity_metadata_field=resolved.entity_metadata,
                include_entity_breakdown=resolver.include_entity_breakdown,
                include_guardrail_breakdown=resolver.include_guardrail_breakdown,
                api_key_limit=api_key_limit,
            )
            if resolver.entity != "team":
                return activity
            return with_ptu_consumption(activity, llm_router, single_team_id(resolved.scope.entity_ids))
        except HTTPException:
            raise
        except Exception as exc:
            verbose_proxy_logger.exception("Daily activity aggregation failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": f"Failed to fetch analytics: {exc}"})

    router.add_api_route(
        f"{prefix}/daily/activity/aggregated",
        aggregated,
        methods=["GET"],
        name=resolver.operation_names["aggregated"],
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_model=SpendAnalyticsPaginatedResponse,
        include_in_schema=prefix != "/end_user",
    )

    if resolver.entity == "user":
        aggregated.__doc__ = (
            "Aggregated analytics for a user's daily activity without pagination.\n"
            "Returns the same response shape as the paginated endpoint with page metadata set to single-page.\n\n"
            "Reads daily spend records that only ever accumulate and are never affected by budget\n"
            "resets. Their total can legitimately exceed the `spend` field returned by\n"
            "`/v2/user/info`, which is a running budget counter that every budget reset sets back\n"
            "to zero (or to the overage above `max_budget` when `budget_rollover` is enabled)."
        )
    elif resolver.entity == "team":
        aggregated.__doc__ = (
            "Aggregated daily activity for teams without pagination, including per-team breakdown.\n\n"
            "One SQL GROUPING SETS pass returns every day in the range regardless of row\n"
            "volume, so callers never reassemble pages. Same response shape as the\n"
            "paginated endpoint with page metadata pinned to a single page.\n\n"
            "Args:\n"
            "    team_ids (Optional[str]): Comma-separated list of team IDs to filter by. If not provided, "
            "returns data for all teams.\n"
            "    start_date (Optional[str]): Start date for the activity period (YYYY-MM-DD).\n"
            "    end_date (Optional[str]): End date for the activity period (YYYY-MM-DD).\n"
            "    model (Optional[str]): Filter by model name.\n"
            "    api_key (Optional[str]): Filter by API key.\n"
            "    exclude_team_ids (Optional[str]): Comma-separated list of team IDs to exclude.\n"
            "    timezone (Optional[int]): Timezone offset in minutes from UTC, matching JavaScript's "
            "Date.getTimezoneOffset() convention.\n"
            "Returns:\n"
            "    SpendAnalyticsPaginatedResponse: Response containing all daily activity data for the range."
        )


def _register_key_page_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def key_page(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=constants.USAGE_KEY_PAGE_MAX)] = constants.USAGE_KEY_PAGE_DEFAULT,
    ) -> DailyActivityKeyPageResponse:
        try:
            resolved: Final = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=False,
            )
            page: Final = await repository.key_page(resolved.scope, offset=offset, limit=limit)
            return DailyActivityKeyPageResponse(
                api_keys=await _key_activity_rows(repository, page.rows, resolved),
                total_api_keys=page.total_api_keys,
                offset=offset,
                limit=limit,
            )
        except HTTPException:
            raise
        except Exception as exc:
            verbose_proxy_logger.exception("Daily activity key page failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": f"Failed to fetch analytics: {exc}"})

    router.add_api_route(
        f"{prefix}/daily/activity/aggregated/keys",
        key_page,
        methods=["GET"],
        name=resolver.operation_names["key_page"],
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_model=DailyActivityKeyPageResponse,
        include_in_schema=prefix != "/end_user",
    )


def _register_search_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def search(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        search: Annotated[str, Query(min_length=1)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        limit: Annotated[int, Query(ge=1, le=constants.USAGE_KEY_SEARCH_MAX)] = constants.USAGE_KEY_SEARCH_DEFAULT,
    ) -> DailyActivityKeySearchResponse:
        try:
            resolved: ResolvedScope = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=False,
            )
            keys: tuple[str, ...] = await repository.search_keys(
                resolved.scope,
                search=search,
                limit=limit,
            )
            if not keys:
                return DailyActivityKeySearchResponse(api_keys=[])
            search_response: SpendAnalyticsPaginatedResponse = await get_daily_activity_aggregated(
                repository,
                replace(resolved.scope, api_keys=keys),
                include_entity_breakdown=False,
            )
            return DailyActivityKeySearchResponse(api_keys=_search_rows(keys, search_response))
        except HTTPException:
            raise
        except Exception as exc:
            verbose_proxy_logger.exception("Daily activity key search failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": f"Failed to fetch analytics: {exc}"})

    router.add_api_route(
        f"{prefix}/daily/activity/aggregated/search",
        search,
        methods=["GET"],
        name=resolver.operation_names["search"],
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_model=DailyActivityKeySearchResponse,
        include_in_schema=prefix != "/end_user",
    )


def _register_model_top_keys_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def model_top_keys(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        model_group: Annotated[str, Query(min_length=1)],
        by_model_group: Annotated[bool, Query()] = True,
        limit: Annotated[int, Query(ge=1, le=constants.USAGE_MODEL_TOP_KEYS_MAX)] = (
            constants.USAGE_MODEL_TOP_KEYS_DEFAULT
        ),
    ) -> ModelTopKeysResponse:
        try:
            resolved: ResolvedScope = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=False,
            )
            rows: tuple[KeySpendRow, ...] = await repository.model_top_keys(
                resolved.scope,
                model_group=model_group,
                by_model_group=by_model_group,
                limit=limit,
            )
            return ModelTopKeysResponse(
                model=model_group,
                by_model_group=by_model_group,
                api_keys=await _key_activity_rows(repository, rows, resolved),
            )
        except HTTPException:
            raise
        except Exception as exc:
            verbose_proxy_logger.exception("Daily activity model top keys failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": f"Failed to fetch analytics: {exc}"})

    router.add_api_route(
        f"{prefix}/daily/activity/aggregated/model_top_keys",
        model_top_keys,
        methods=["GET"],
        name=resolver.operation_names["model_top_keys"],
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_model=ModelTopKeysResponse,
        include_in_schema=prefix != "/end_user",
    )


def _register_export_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def export(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        export_type: Annotated[ExportType, Query()] = ExportType.DAILY,
        file_format: Annotated[Literal["csv", "json"], Query(alias="format")] = "csv",
        spend_decimals: Annotated[int, Query(ge=0, le=6)] = 2,
        omit_zero_spend: Annotated[bool, Query()] = False,
        columns: Annotated[list[ExportColumn] | None, Query()] = None,
    ) -> StreamingResponse:
        try:
            requested_columns: Final = (
                _validate_export_columns(columns, require_spend=False) if columns is not None else None
            )
            resolved: ResolvedScope = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=False,
            )
            rows: Final = repository.export_rows(resolved.scope, export_type=export_type)
            first_row: Final = await anext(rows, None)
            return StreamingResponse(
                _stream_export_rows(
                    first_row,
                    rows,
                    file_format,
                    requested_columns,
                    spend_decimals,
                    omit_zero_spend,
                ),
                media_type="text/csv" if file_format == "csv" else "application/json",
                headers={
                    "Cache-Control": "no-store",
                    "Content-Disposition": _content_disposition(
                        resolver.entity,
                        date.fromisoformat(resolved.scope.start_date),
                        date.fromisoformat(resolved.scope.end_date),
                        export_type,
                        file_format,
                    ),
                },
            )
        except HTTPException:
            raise
        except OfficialBillExportError as exc:
            _raise_official_bill_error(exc)
        except Exception as exc:
            verbose_proxy_logger.exception("Daily activity export failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": f"Failed to fetch analytics: {exc}"})

    router.add_api_route(
        f"{prefix}/daily/activity/export",
        export,
        methods=["GET"],
        name=resolver.operation_names["export"],
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_class=StreamingResponse,
        responses={
            200: {
                "description": "Streamed daily activity export",
                "content": {
                    "text/csv": {"schema": {"type": "string"}},
                    "application/json": {"schema": {"type": "array", "items": {"type": "object"}}},
                },
            }
        },
        include_in_schema=prefix != "/end_user",
    )


def _register_user_page_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def user_page(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        offset: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=constants.USAGE_USER_PAGE_MAX)] = constants.USAGE_USER_PAGE_DEFAULT,
    ) -> DailyActivityUserPageResponse:
        try:
            resolved: Final = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=False,
            )
            page: Final = await repository.user_page(resolved.scope, offset=offset, limit=limit)
            return DailyActivityUserPageResponse(
                users=await _user_activity_rows(repository, page.rows),
                total_users=page.total_users,
                offset=offset,
                limit=limit,
            )
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001, LIT003  # mirrors the sibling daily-activity routes' 500 mapping
            verbose_proxy_logger.exception("Daily activity user page failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": f"Failed to fetch analytics: {exc}"})

    router.add_api_route(
        f"{prefix}/daily/activity/aggregated/users",
        user_page,
        methods=["GET"],
        name=resolver.operation_names["user_page"],
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_model=DailyActivityUserPageResponse,
        include_in_schema=prefix != "/end_user",
    )


def _register_cache_leakage_route(router: APIRouter, resolver: EntityScopeResolver, prefix: str) -> None:
    @management_endpoint_wrapper
    async def cache_leakage_keys(
        entity_query: Annotated[EntityQuery, Depends(resolver.query)],
        user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
        repository: Annotated[DailyActivityRepository, Depends(get_daily_activity_repository)],
        prisma_client: Annotated[PrismaClient, Depends(get_daily_activity_prisma_client)],
        limit: Annotated[
            int, Query(ge=1, le=constants.USAGE_CACHE_LEAKAGE_KEYS_MAX)
        ] = constants.USAGE_CACHE_LEAKAGE_KEYS_DEFAULT,
    ) -> CacheLeakageKeysResponse:
        try:
            resolved: ResolvedScope = await _resolved_scope(
                resolver,
                entity_query,
                user_api_key_dict,
                prisma_client,
                user_aggregated=False,
            )
            rows: tuple[KeySpendRow, ...] = await repository.cache_leakage_keys(
                resolved.scope,
                limit=limit,
            )
            return CacheLeakageKeysResponse(
                api_keys=await _key_activity_rows(repository, rows, resolved),
            )
        except HTTPException:
            raise
        except Exception as exc:
            verbose_proxy_logger.exception("Daily activity cache leakage keys failed: %s", exc)
            raise HTTPException(status_code=500, detail={"error": f"Failed to fetch analytics: {exc}"})

    router.add_api_route(
        f"{prefix}/daily/activity/aggregated/cache_leakage_keys",
        cache_leakage_keys,
        methods=["GET"],
        name=resolver.operation_names["cache_leakage_keys"],
        tags=list(resolver.tags),
        dependencies=(Depends(user_api_key_auth),),
        response_model=CacheLeakageKeysResponse,
        include_in_schema=prefix != "/end_user",
    )


def register_daily_activity_routes(router: APIRouter, resolver: EntityScopeResolver) -> None:
    for prefix in resolver.route_prefixes:
        _register_aggregated_route(router, resolver, prefix)
        _register_key_page_route(router, resolver, prefix)
        _register_search_route(router, resolver, prefix)
        _register_model_top_keys_route(router, resolver, prefix)
        _register_export_route(router, resolver, prefix)
        _register_official_bill_export_route(router, resolver, prefix)
        if resolver.entity == "user":
            _register_user_page_route(router, resolver, prefix)
            _register_cache_leakage_route(router, resolver, prefix)


for _resolver in (
    USER_RESOLVER,
    TEAM_RESOLVER,
    TAG_RESOLVER,
    ORGANIZATION_RESOLVER,
    CUSTOMER_RESOLVER,
    AGENT_RESOLVER,
):
    register_daily_activity_routes(router, _resolver)
