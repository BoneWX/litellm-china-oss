from __future__ import annotations

import asyncio
import hashlib
import inspect
import json
import random
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from functools import partial
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Final, Literal, NamedTuple

from fastapi import APIRouter, Depends, HTTPException, status
from openai.types.chat import ChatCompletionToolParam
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from starlette.requests import Request

from litellm._logging import verbose_proxy_logger
from litellm.proxy._types import LitellmUserRoles, ProxyException, UserAPIKeyAuth
from litellm.proxy.auth.auth_checks import can_key_call_resolved_model
from litellm.proxy.auth.user_api_key_auth import user_api_key_auth
from litellm.proxy.common_utils.model_listing_utils import caller_alias_maps
from litellm.types.llms.openai import AllMessageValues
from litellm.types.router import AllowedModelRegion
from litellm.types.router_weights import RouterWeights, validate_router_weights

if TYPE_CHECKING:
    from litellm.router import Router

router: Final = APIRouter()

ARIA_AGENT_MODELS_SETTING: Final = "aria_agent_models"
ARIA_MODEL_PROBE_BACKOFF_BASE_SECONDS: Final = 30.0
ARIA_MODEL_PROBE_BACKOFF_MAX_SECONDS: Final = 300.0
ARIA_MODEL_QUARANTINE_SECONDS: Final = 300.0
ARIA_MODEL_PROBE_MAX_TOKENS: Final = 64
ARIA_MODEL_PROBE_TIMEOUT_SECONDS: Final = 10.0
ARIA_MODEL_PROBE_MAX_CONCURRENCY: Final = 4
ARIA_MODEL_PROBE_LOCK_STRIPES: Final = 64
ARIA_MODEL_PROBE_TOOL_NAME: Final = "aria_model_probe"
ARIA_MODEL_PROBE_MESSAGES: Final[tuple[AllMessageValues, ...]] = (
    {
        "role": "system",
        "content": (
            "You are verifying OpenAI-compatible function calling. "
            "Call aria_model_probe with status ready and do not answer with text."
        ),
    },
    {"role": "user", "content": "Call aria_model_probe now."},
)
ARIA_MODEL_PROBE_TOOLS: Final[tuple[ChatCompletionToolParam, ...]] = (
    {
        "type": "function",
        "function": {
            "name": ARIA_MODEL_PROBE_TOOL_NAME,
            "description": "Confirm that strict function calling is available for Aria.",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["ready"],
                    },
                },
                "required": ["status"],
                "additionalProperties": False,
            },
        },
    },
)


class AriaModelOption(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_group: str
    mode: str | None = None
    providers: tuple[str, ...] = ()


class AriaModelsResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    enabled: bool
    models: tuple[AriaModelOption, ...]


class AriaModelReportRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_group: str = Field(min_length=1, max_length=200)


class AriaModelReportResponse(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Literal["unavailable"]
    model_group: str


class _VisibleModelRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    id: str = Field(min_length=1)
    mode: str | None = None


class _ModelListing(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    data: tuple[_VisibleModelRow, ...] = ()


class _RoutingAuthView(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True, extra="ignore")

    models: tuple[object, ...] = ()
    team_models: tuple[object, ...] = ()
    aliases: Mapping[str, object] | None = None
    team_model_aliases: Mapping[str, object] | None = None
    allowed_model_region: AllowedModelRegion | None = None


class _ProbeFunctionCall(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    name: str
    arguments: str


class _ProbeToolCall(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: str = Field(min_length=1)
    type: Literal["function"]
    function: _ProbeFunctionCall


class _ProbeMessage(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    tool_calls: tuple[_ProbeToolCall, ...] | None = None


class _ProbeChoice(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    message: _ProbeMessage


class _ProbeResponse(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    choices: tuple[_ProbeChoice, ...] = ()


class _ProbeArguments(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    status: Literal["ready"]


class _DeploymentView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    model_name: str
    model_info: Mapping[str, object] | None = None
    litellm_params: Mapping[str, object] | None = None

    @property
    def deployment_id(self) -> str | None:
        model_info: Final = self.model_info or {}
        value: Final = model_info.get("id")
        return value if isinstance(value, str) and value else None


class AriaModelProbePayload(NamedTuple):
    model_group: str
    routed_model: str
    deployment_id: str | None
    metadata: Mapping[str, object]
    routing_updates: Mapping[str, object]
    allowed_model_region: AllowedModelRegion | None


class AriaModelProbeTarget(NamedTuple):
    scope: str
    caller_scope: str
    model_group: str
    fingerprint: str
    probe: Callable[[], Awaitable[bool]]


class _ProbeOutcome(NamedTuple):
    fingerprint: str
    verified: bool
    retry_at: float | None
    failures: int


class _ReportOutcome(NamedTuple):
    fingerprint: str
    retry_at: float


class _PreparedProbeRouting(NamedTuple):
    routed_model: str
    settings_updates: Mapping[str, object]
    allowed_model_region: AllowedModelRegion | None
    deployments: tuple[_DeploymentView, ...]


_MODEL_LISTING_ADAPTER: Final = TypeAdapter(_ModelListing)
_SETTINGS_ADAPTER: Final = TypeAdapter(dict[str, object])
_PROBE_RESPONSE_ADAPTER: Final = TypeAdapter(_ProbeResponse)
_PROBE_ARGUMENTS_ADAPTER: Final = TypeAdapter(_ProbeArguments)
_ROUTING_MESSAGES_ADAPTER: Final[TypeAdapter[tuple[Mapping[str, str], ...]]] = TypeAdapter(
    tuple[Mapping[str, str], ...]
)
_DEPLOYMENT_SELECTION_ADAPTER: Final[TypeAdapter[_DeploymentView | tuple[_DeploymentView, ...]]] = TypeAdapter(
    _DeploymentView | tuple[_DeploymentView, ...]
)
_MODEL_NAMES_ADAPTER: Final = TypeAdapter(tuple[str, ...])
_OPAQUE_RESPONSE_ADAPTER: Final = TypeAdapter(object)
_ROUTER_SETTINGS_ADAPTER: Final[TypeAdapter[Mapping[str, object] | None]] = TypeAdapter(
    Mapping[str, object] | None
)


class AriaModelVerificationCache:
    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        random_value: Callable[[], float] = random.random,
        max_concurrency: int = ARIA_MODEL_PROBE_MAX_CONCURRENCY,
    ) -> None:
        self._clock = clock
        self._random_value = random_value
        self._state_lock = asyncio.Lock()
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._stripe_locks = tuple(asyncio.Lock() for _ in range(ARIA_MODEL_PROBE_LOCK_STRIPES))
        self._outcomes: Mapping[tuple[str, str], _ProbeOutcome] = MappingProxyType({})
        self._reports: Mapping[tuple[str, str, str], _ReportOutcome] = MappingProxyType({})

    @staticmethod
    def _outcome_for_fingerprint(
        outcome: _ProbeOutcome | None,
        fingerprint: str,
    ) -> _ProbeOutcome | None:
        if outcome is None or outcome.fingerprint != fingerprint:
            return None
        return outcome

    @staticmethod
    def _report_for_fingerprint(
        report: _ReportOutcome | None,
        fingerprint: str,
    ) -> _ReportOutcome | None:
        if report is None or report.fingerprint != fingerprint:
            return None
        return report

    @classmethod
    def _needs_probe(
        cls,
        outcome: _ProbeOutcome | None,
        fingerprint: str,
        now: float,
    ) -> bool:
        current: Final = cls._outcome_for_fingerprint(outcome, fingerprint)
        if current is None or current.verified:
            return current is None
        return current.retry_at is None or current.retry_at <= now

    @classmethod
    def _is_verified(
        cls,
        outcome: _ProbeOutcome | None,
        fingerprint: str,
    ) -> bool:
        current: Final = cls._outcome_for_fingerprint(outcome, fingerprint)
        return current is not None and current.verified

    def _stripe_lock(self, scope: str, model_group: str) -> asyncio.Lock:
        key: Final = f"{scope}\0{model_group}".encode()
        index: Final = int.from_bytes(hashlib.sha256(key).digest()[:4], "big") % len(self._stripe_locks)
        return self._stripe_locks[index]

    def _failure_delay(self, failures: int) -> float:
        exponent: Final = min(max(failures - 1, 0), 16)
        backoff: Final = min(
            ARIA_MODEL_PROBE_BACKOFF_MAX_SECONDS,
            ARIA_MODEL_PROBE_BACKOFF_BASE_SECONDS * 2.0**exponent,
        )
        jitter: Final = 0.8 + 0.4 * min(max(self._random_value(), 0.0), 1.0)
        return min(ARIA_MODEL_PROBE_BACKOFF_MAX_SECONDS, backoff * jitter)

    async def _verify_target(self, target: AriaModelProbeTarget) -> None:
        key: Final = (target.scope, target.model_group)
        report_key: Final = (target.caller_scope, target.scope, target.model_group)
        async with self._stripe_lock(target.scope, target.model_group):
            now: Final = self._clock()
            async with self._state_lock:
                raw_report: Final = self._reports.get(report_key)
                report: Final = self._report_for_fingerprint(raw_report, target.fingerprint)
                if report is not None and report.retry_at > now:
                    return
                force_probe: Final = report is not None
                if raw_report is not None or report is not None:
                    self._reports = MappingProxyType(
                        {candidate_key: value for candidate_key, value in self._reports.items() if candidate_key != report_key}
                    )
                if not force_probe and not self._needs_probe(
                    self._outcomes.get(key),
                    target.fingerprint,
                    now,
                ):
                    return

            async with self._semaphore:
                verified: Final = await _probe_verdict(target.probe)

            finished_at: Final = self._clock()
            async with self._state_lock:
                previous: Final = self._outcome_for_fingerprint(self._outcomes.get(key), target.fingerprint)
                failures: Final = previous.failures + 1 if previous is not None and not previous.verified else 1
                outcome: Final = (
                    _ProbeOutcome(target.fingerprint, True, None, 0)
                    if verified
                    else _ProbeOutcome(
                        target.fingerprint,
                        False,
                        finished_at + self._failure_delay(failures),
                        failures,
                    )
                )
                self._outcomes = MappingProxyType({**self._outcomes, key: outcome})

    async def verified_models(self, targets: Sequence[AriaModelProbeTarget]) -> frozenset[str]:
        by_key: Final = {(target.scope, target.model_group): target for target in targets}
        ordered_targets: Final = tuple(by_key.values())
        await asyncio.gather(*(self._verify_target(target) for target in ordered_targets))
        async with self._state_lock:
            outcomes: Final = self._outcomes
            reports: Final = self._reports
        now: Final = self._clock()
        return frozenset(
            target.model_group
            for target in ordered_targets
            if self._is_verified(outcomes.get((target.scope, target.model_group)), target.fingerprint)
            and not _report_is_active(
                self._report_for_fingerprint(
                    reports.get((target.caller_scope, target.scope, target.model_group)),
                    target.fingerprint,
                ),
                now,
            )
        )

    async def quarantine(
        self,
        caller_scope: str,
        scope: str,
        model_group: str,
        fingerprint: str,
    ) -> None:
        report_key: Final = (caller_scope, scope, model_group)
        async with self._stripe_lock(scope, model_group):
            now: Final = self._clock()
            async with self._state_lock:
                existing: Final = self._report_for_fingerprint(self._reports.get(report_key), fingerprint)
                if existing is not None and existing.retry_at > now:
                    return
                self._reports = MappingProxyType(
                    {
                        **self._reports,
                        report_key: _ReportOutcome(fingerprint, now + ARIA_MODEL_QUARANTINE_SECONDS),
                    }
                )


ARIA_MODEL_VERIFICATION_CACHE: Final = AriaModelVerificationCache()


def _report_is_active(report: _ReportOutcome | None, now: float) -> bool:
    return report is not None and report.retry_at > now


async def _probe_verdict(probe: Callable[[], Awaitable[bool]]) -> bool:
    try:
        return await probe()
    except Exception:  # noqa: BLE001  # a failed probe is an unavailable model regardless of provider error type
        return False


def aria_agent_model_allowlist(general_settings: Mapping[str, object]) -> tuple[str, ...] | None:
    configured: Final = general_settings.get(ARIA_AGENT_MODELS_SETTING)
    if configured is None:
        return None
    try:
        models: Final = _MODEL_NAMES_ADAPTER.validate_python(configured)
    except ValidationError:
        return ()
    return tuple(dict.fromkeys(model.strip() for model in models if model.strip()))


def _model_names(values: object) -> tuple[str, ...]:
    try:
        names: Final = _MODEL_NAMES_ADAPTER.validate_python(values or ())
    except ValidationError:
        return ()
    return tuple(sorted(set(names)))


def _alias_pairs(values: Mapping[str, object] | None) -> tuple[tuple[str, str], ...]:
    if values is None:
        return ()
    return tuple(sorted((key, value) for key, value in values.items() if isinstance(value, str)))


def _routing_view(user_api_key_dict: UserAPIKeyAuth) -> _RoutingAuthView:
    return _RoutingAuthView.model_validate(user_api_key_dict)


def _routing_model_names(view: _RoutingAuthView) -> tuple[tuple[str, ...], tuple[str, ...]]:
    return _model_names(view.models), _model_names(view.team_models)


def _routing_auth(user_api_key_dict: UserAPIKeyAuth) -> UserAPIKeyAuth:
    view: Final = _routing_view(user_api_key_dict)
    models: Final = _routing_model_names(view)
    return UserAPIKeyAuth(
        user_role=user_api_key_dict.user_role,
        team_id=user_api_key_dict.team_id,
        user_id=user_api_key_dict.user_id,
        allowed_model_region=view.allowed_model_region,
        models=list(models[0]),
        team_models=list(models[1]),
    )


def _inherited_tags(user_api_key_dict: UserAPIKeyAuth) -> tuple[str, ...]:
    from litellm.proxy.litellm_pre_call_utils import LiteLLMProxyRequestSetup

    return LiteLLMProxyRequestSetup.get_inherited_tags(user_api_key_dict)


def _probe_request_metadata(user_api_key_dict: UserAPIKeyAuth) -> Mapping[str, object]:
    inherited_tags: Final = _inherited_tags(user_api_key_dict)
    return MappingProxyType(
        {
            "user_api_key_auth": _routing_auth(user_api_key_dict),
            "inherited_tags": inherited_tags,
            "tags": inherited_tags,
            **(
                {"user_api_key_team_id": user_api_key_dict.team_id}
                if user_api_key_dict.team_id is not None
                else {}
            ),
            **(
                {"user_api_key_user_id": user_api_key_dict.user_id}
                if user_api_key_dict.user_id is not None
                else {}
            ),
        }
    )


def _probe_request_kwargs(user_api_key_dict: UserAPIKeyAuth) -> Mapping[str, object]:
    return MappingProxyType({"metadata": _probe_request_metadata(user_api_key_dict)})


def _caller_scope_key(user_api_key_dict: UserAPIKeyAuth) -> str:
    identity: Final = user_api_key_dict.user_id or user_api_key_dict.token or user_api_key_dict.key_alias or "anonymous"
    encoded: Final = json.dumps(
        {
            "identity": identity,
            "team_id": user_api_key_dict.team_id,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _mapping_digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str, separators=(",", ":")).encode()
    ).hexdigest()


def _routing_scope_key(user_api_key_dict: UserAPIKeyAuth, router_settings_digest: str) -> str:
    view: Final = _routing_view(user_api_key_dict)
    models: Final = _routing_model_names(view)
    encoded: Final = json.dumps(
        {
            "aliases": _alias_pairs(view.aliases),
            "allowed_model_region": view.allowed_model_region,
            "inherited_tags": _inherited_tags(user_api_key_dict),
            "models": models[0],
            "proxy_admin": user_api_key_dict.user_role == LitellmUserRoles.PROXY_ADMIN,
            "router_settings": router_settings_digest,
            "team_id": user_api_key_dict.team_id,
            "team_model_aliases": _alias_pairs(view.team_model_aliases),
            "team_models": models[1],
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


async def _hierarchical_router_settings(
    user_api_key_dict: UserAPIKeyAuth,
) -> Mapping[str, object]:
    from litellm.proxy import proxy_server

    raw_settings: Final = await proxy_server.proxy_config.get_hierarchical_router_settings(
        user_api_key_dict,
        proxy_server.prisma_client,
        proxy_server.proxy_logging_obj,
    )
    try:
        settings: Final = _ROUTER_SETTINGS_ADAPTER.validate_python(raw_settings)
    except ValidationError:
        return MappingProxyType({})
    return settings or MappingProxyType({})


def _probe_router_weights(router_settings: Mapping[str, object]) -> RouterWeights | None:
    try:
        return validate_router_weights(router_settings.get("weights"))
    except ValidationError:
        verbose_proxy_logger.warning("Ignoring invalid Aria probe router weights")
        return None


def _router_settings_for_probe(router_settings: Mapping[str, object]) -> Mapping[str, object]:
    if not router_settings:
        return MappingProxyType({})
    weights: Final = _probe_router_weights(router_settings)
    return MappingProxyType(
        {
            "router_settings_override": dict(router_settings),
            **({"_router_weights": weights} if weights is not None else {}),
        }
    )


def _dispatched_probe_model(
    model_group: str,
    user_api_key_dict: UserAPIKeyAuth,
    router_settings: Mapping[str, object],
) -> tuple[str, bool]:
    from litellm.proxy.common_utils.model_listing_utils import (
        _alias_layers,  # pyright: ignore[reportPrivateUsage]  # reuse the proxy's exact alias layer order
        _dispatch,  # pyright: ignore[reportPrivateUsage]  # reuse the proxy's exact alias layer order
    )

    view: Final = _routing_view(user_api_key_dict)
    aliases: Final = caller_alias_maps(
        view.aliases,
        view.team_model_aliases,
        user_api_key_dict.team_id,
        user_api_key_dict.team_id,
        router_settings.get("model_group_alias"),
    )
    routed_model: Final = _dispatch(  # pyright: ignore[reportPrivateUsage]  # reuse the proxy's exact alias layer order
        model_group,
        _alias_layers(aliases),  # pyright: ignore[reportPrivateUsage]  # reuse the proxy's exact alias layer order
    )
    return routed_model


async def _authorized_probe_target(
    llm_router: Router,
    model_group: str,
    routed_model: str,
    checks_target: bool,
    user_api_key_dict: UserAPIKeyAuth,
) -> bool:
    if not checks_target or routed_model == model_group:
        return True
    try:
        await can_key_call_resolved_model(
            model=routed_model,
            llm_model_list=None,
            valid_token=user_api_key_dict,
            llm_router=llm_router,
        )
    except ProxyException as error:
        verbose_proxy_logger.info(
            "Aria model %s is not callable after alias resolution: %s",
            model_group,
            error.message,
        )
        return False
    return True


async def _select_probe_deployments(
    llm_router: Router,
    routed_model: str,
    user_api_key_dict: UserAPIKeyAuth,
    router_settings: Mapping[str, object],
) -> tuple[_DeploymentView, ...]:
    from litellm.proxy.route_llm_request import (
        _PER_REQUEST_ROUTER_SETTINGS,  # pyright: ignore[reportPrivateUsage]  # reuse proxy request-setting merge
    )

    view: Final = _routing_view(user_api_key_dict)
    messages: Final = [
        dict(message) for message in _ROUTING_MESSAGES_ADAPTER.validate_python(ARIA_MODEL_PROBE_MESSAGES)
    ]
    request_kwargs: Final[dict[str, object]] = {  # mutable-ok: Router.select accepts a mutable request kwargs dict
        **dict(_probe_request_kwargs(user_api_key_dict)),
        "tools": list(ARIA_MODEL_PROBE_TOOLS),
        **(
            {"allowed_model_region": view.allowed_model_region}
            if view.allowed_model_region is not None
            else {}
        ),
        **{
            key: router_settings[key]
            for key in _PER_REQUEST_ROUTER_SETTINGS
            if key in router_settings and router_settings[key] is not None
        },
    }
    try:
        raw_selection: Final = await llm_router.select(  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]  # Router.select returns untyped deployment dicts
            routed_model,
            request_kwargs,
            kind="healthy",
            messages=messages,
        )
        selection: Final = _DEPLOYMENT_SELECTION_ADAPTER.validate_python(raw_selection)  # pyright: ignore[reportUnknownArgumentType]  # Router.select returns untyped deployment dicts
    except Exception as error:  # noqa: BLE001  # no routable deployment means the model cannot be verified for Aria
        verbose_proxy_logger.info(
            "Aria model verification could not select deployments for %s: %s",
            routed_model,
            type(error).__name__,
        )
        return ()
    return (selection,) if isinstance(selection, _DeploymentView) else selection


async def _prepare_probe_routing(
    llm_router: Router,
    model_group: str,
    user_api_key_dict: UserAPIKeyAuth,
    router_settings: Mapping[str, object],
) -> _PreparedProbeRouting | None:
    routed_model, checks_target = _dispatched_probe_model(
        model_group,
        user_api_key_dict,
        router_settings,
    )
    if not await _authorized_probe_target(
        llm_router,
        model_group,
        routed_model,
        checks_target,
        user_api_key_dict,
    ):
        return None
    deployments: Final = await _select_probe_deployments(
        llm_router,
        routed_model,
        user_api_key_dict,
        router_settings,
    )
    if not deployments:
        return None
    view: Final = _routing_view(user_api_key_dict)
    return _PreparedProbeRouting(
        routed_model=routed_model,
        settings_updates=_router_settings_for_probe(router_settings),
        allowed_model_region=view.allowed_model_region,
        deployments=deployments,
    )


def _deployment_digests(deployments: Sequence[_DeploymentView]) -> tuple[str, ...]:
    return tuple(sorted(_mapping_digest(deployment.model_dump(mode="json")) for deployment in deployments))


def _model_configuration_fingerprints(
    llm_router: Router,
    model_groups: Sequence[str],
    allowlist: Sequence[str],
    routing_scope: str,
    routings: Mapping[str, _PreparedProbeRouting],
) -> Mapping[str, str]:
    registry: Final = llm_router.registry()
    global_router_settings: Final = _mapping_digest(llm_router.settings().as_dict())
    return {
        model_group: _mapping_digest(
            {
                "allowlist": tuple(allowlist),
                "deployments": _deployment_digests(routings[model_group].deployments),
                "global_router_settings": global_router_settings,
                "registry_version": registry.version,
                "routed_model": routings[model_group].routed_model,
                "routing_scope": routing_scope,
            }
        )
        for model_group in model_groups
    }


def _probe_args_valid(arguments: str) -> bool:
    try:
        _PROBE_ARGUMENTS_ADAPTER.validate_json(arguments)
    except ValidationError:
        return False
    return True


def _probe_tool_call_valid(tool_call: _ProbeToolCall) -> bool:
    return (
        tool_call.type == "function"
        and tool_call.function.name == ARIA_MODEL_PROBE_TOOL_NAME
        and _probe_args_valid(tool_call.function.arguments)
    )


def _probe_choice_called_tool(choice: _ProbeChoice) -> bool:
    tool_calls: Final = choice.message.tool_calls or ()
    return any(_probe_tool_call_valid(tool_call) for tool_call in tool_calls)


def _probe_response_called_tool(response: object) -> bool:
    try:
        parsed: Final = _PROBE_RESPONSE_ADAPTER.validate_python(response, from_attributes=True)
    except ValidationError:
        return False
    return any(_probe_choice_called_tool(choice) for choice in parsed.choices)


def _probe_payloads(
    user_api_key_dict: UserAPIKeyAuth,
    model_group: str,
    routing: _PreparedProbeRouting,
) -> tuple[AriaModelProbePayload, ...]:
    deployment_ids: Final = tuple(
        dict.fromkeys(
            deployment.deployment_id
            for deployment in routing.deployments
            if deployment.deployment_id is not None
        )
    )
    return tuple(
        AriaModelProbePayload(
            model_group=model_group,
            routed_model=routing.routed_model,
            deployment_id=deployment_id,
            metadata=_probe_request_metadata(user_api_key_dict),
            routing_updates=routing.settings_updates,
            allowed_model_region=routing.allowed_model_region,
        )
        for deployment_id in (deployment_ids or (None,))
    )


async def _route_aria_probe(
    llm_router: Router | None,
    payload: AriaModelProbePayload,
    user_api_key_dict: UserAPIKeyAuth,
) -> object:
    if llm_router is None:
        raise RuntimeError("The model router is not initialized.")
    from litellm.proxy.route_llm_request import (
        route_request,  # pyright: ignore[reportUnknownVariableType]  # legacy route helper has no public return annotation
    )

    raw_response: Final = await route_request(  # pyright: ignore[reportUnknownVariableType]  # legacy route helper has no public return annotation
        data={
            **dict(payload.routing_updates),
            "model": payload.deployment_id or payload.routed_model,
            "messages": list(ARIA_MODEL_PROBE_MESSAGES),
            "tools": list(ARIA_MODEL_PROBE_TOOLS),
            "parallel_tool_calls": False,
            "max_tokens": ARIA_MODEL_PROBE_MAX_TOKENS,
            "timeout": ARIA_MODEL_PROBE_TIMEOUT_SECONDS,
            "drop_params": True,
            "num_retries": 0,
            "disable_fallbacks": True,
            "cache": {"no-cache": True},
            "metadata": dict(payload.metadata),
            **(
                {"allowed_model_region": payload.allowed_model_region}
                if payload.allowed_model_region is not None
                else {}
            ),
        },
        llm_router=llm_router,
        user_model=None,
        route_type="acompletion",
        user_api_key_dict=user_api_key_dict,
    )
    if inspect.isawaitable(raw_response):  # pyright: ignore[reportUnknownArgumentType]  # route_request returns some router coroutines unawaited
        awaited_response: Final = await raw_response  # pyright: ignore[reportGeneralTypeIssues, reportUnknownVariableType]  # route_request's legacy return is untyped
        return _OPAQUE_RESPONSE_ADAPTER.validate_python(awaited_response)  # pyright: ignore[reportUnknownArgumentType]  # validated as a plain object
    return _OPAQUE_RESPONSE_ADAPTER.validate_python(raw_response)  # pyright: ignore[reportUnknownArgumentType]  # validated as a plain object


async def verify_aria_model(
    call_probe: Callable[[], Awaitable[object]],
    model_group: str,
) -> bool:
    try:
        response: Final = await call_probe()
    except Exception as error:  # noqa: BLE001  # every upstream failure makes a model ineligible for strict Aria discovery
        verbose_proxy_logger.warning(
            "Aria model verification failed for %s: %s",
            model_group,
            type(error).__name__,
        )
        return False
    if not _probe_response_called_tool(response):
        verbose_proxy_logger.warning(
            "Aria model verification failed for %s: no matching strict function call",
            model_group,
        )
        return False
    return True


async def _verify_model_group_probe(
    llm_router: Router | None,
    payloads: Sequence[AriaModelProbePayload],
    user_api_key_dict: UserAPIKeyAuth,
    model_group: str,
) -> bool:
    for payload in payloads:
        verified = await verify_aria_model(
            partial(_route_aria_probe, llm_router, payload, user_api_key_dict),
            model_group,
        )
        if not verified:
            return False
    return True


async def _visible_model_rows(
    user_api_key_dict: UserAPIKeyAuth,
) -> tuple[_VisibleModelRow, ...]:
    from litellm.proxy import proxy_server

    listing_request: Final = Request({"type": "http", "method": "GET", "headers": []})
    raw_listing: Final = await proxy_server.model_list(  # pyright: ignore[reportUnknownVariableType]  # proxy listing union is validated below
        request=listing_request,
        user_api_key_dict=user_api_key_dict,
        return_wildcard_routes=False,
        include_model_access_groups=False,
        only_model_access_groups=False,
        include_metadata=False,
        healthy_only=True,
    )
    try:
        listing: Final = _MODEL_LISTING_ADAPTER.validate_python(raw_listing)
    except ValidationError:
        return ()
    return listing.data


def _providers_by_model(
    llm_router: Router | None,
    models: Sequence[str],
    team_id: str | None,
) -> Mapping[str, tuple[str, ...]]:
    if llm_router is None or not models:
        return {}
    from litellm.proxy import proxy_server

    return {
        info.model_group: tuple(info.providers)
        for info in proxy_server.get_model_group_info(llm_router, models, None, team_id)
    }


def _is_chat_model(mode: str | None) -> bool:
    return mode is None or mode in {"chat", "completion"}


@router.get("/aria/models", dependencies=[Depends(user_api_key_auth)], include_in_schema=False)
async def aria_models(
    user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
) -> AriaModelsResponse:
    from litellm.proxy import proxy_server

    settings: Final = _SETTINGS_ADAPTER.validate_python(
        proxy_server.general_settings or {}  # pyright: ignore[reportUnknownMemberType]  # legacy global is validated as a mapping
    )
    allowlist: Final = aria_agent_model_allowlist(settings)
    if allowlist is None:
        return AriaModelsResponse(enabled=False, models=())
    if not allowlist:
        return AriaModelsResponse(enabled=True, models=())

    visible_rows: Final = await _visible_model_rows(user_api_key_dict)
    visible_by_id: Final = {row.id: row for row in visible_rows}
    candidates: Final = tuple(
        model_group
        for model_group in allowlist
        if model_group in visible_by_id and _is_chat_model(visible_by_id[model_group].mode)
    )
    llm_router: Final = proxy_server.llm_router
    if not candidates or llm_router is None:
        return AriaModelsResponse(enabled=True, models=())

    router_settings: Final = await _hierarchical_router_settings(user_api_key_dict)
    prepared_routings: Final = await asyncio.gather(
        *(
            _prepare_probe_routing(llm_router, model_group, user_api_key_dict, router_settings)
            for model_group in candidates
        )
    )
    routable: Final = tuple(
        (model_group, routing)
        for model_group, routing in zip(candidates, prepared_routings, strict=True)
        if routing is not None
    )
    if not routable:
        return AriaModelsResponse(enabled=True, models=())

    settings_digest: Final = _mapping_digest(router_settings)
    routing_scope: Final = _routing_scope_key(user_api_key_dict, settings_digest)
    caller_scope: Final = _caller_scope_key(user_api_key_dict)
    routings: Final = {model_group: routing for model_group, routing in routable}
    fingerprints: Final = _model_configuration_fingerprints(
        llm_router,
        tuple(routings),
        allowlist,
        routing_scope,
        routings,
    )
    targets: Final = tuple(
        AriaModelProbeTarget(
            scope=routing_scope,
            caller_scope=caller_scope,
            model_group=model_group,
            fingerprint=fingerprints[model_group],
            probe=partial(
                _verify_model_group_probe,
                llm_router,
                _probe_payloads(user_api_key_dict, model_group, routing),
                user_api_key_dict,
                model_group,
            ),
        )
        for model_group, routing in routable
    )
    verified: Final = await ARIA_MODEL_VERIFICATION_CACHE.verified_models(targets)
    ordered: Final = tuple(sorted(verified))
    providers: Final = _providers_by_model(llm_router, ordered, user_api_key_dict.team_id)
    return AriaModelsResponse(
        enabled=True,
        models=tuple(
            AriaModelOption(
                model_group=model_group,
                mode=visible_by_id[model_group].mode,
                providers=providers.get(model_group, ()),
            )
            for model_group in ordered
        ),
    )


@router.post(
    "/aria/models/report-unavailable",
    dependencies=[Depends(user_api_key_auth)],
    include_in_schema=False,
)
async def report_unavailable_aria_model(
    payload: AriaModelReportRequest,
    user_api_key_dict: Annotated[UserAPIKeyAuth, Depends(user_api_key_auth)],
) -> AriaModelReportResponse:
    from litellm.proxy import proxy_server

    settings: Final = _SETTINGS_ADAPTER.validate_python(
        proxy_server.general_settings or {}  # pyright: ignore[reportUnknownMemberType]  # legacy global is validated as a mapping
    )
    allowlist: Final = aria_agent_model_allowlist(settings)
    if allowlist is None or payload.model_group not in allowlist:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The model is not configured for Aria.",
        )

    visible_rows: Final = await _visible_model_rows(user_api_key_dict)
    visible_row: Final = next((row for row in visible_rows if row.id == payload.model_group), None)
    if visible_row is None or not _is_chat_model(visible_row.mode):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The model is not available to this Aria session.",
        )

    llm_router: Final = proxy_server.llm_router
    if llm_router is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The model router is not initialized.",
        )
    router_settings: Final = await _hierarchical_router_settings(user_api_key_dict)
    routing: Final = await _prepare_probe_routing(
        llm_router,
        payload.model_group,
        user_api_key_dict,
        router_settings,
    )
    if routing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The model is not available to this Aria session.",
        )
    routing_scope: Final = _routing_scope_key(
        user_api_key_dict,
        _mapping_digest(router_settings),
    )
    fingerprint: Final = _model_configuration_fingerprints(
        llm_router,
        (payload.model_group,),
        allowlist,
        routing_scope,
        {payload.model_group: routing},
    )[payload.model_group]
    await ARIA_MODEL_VERIFICATION_CACHE.quarantine(
        _caller_scope_key(user_api_key_dict),
        routing_scope,
        payload.model_group,
        fingerprint,
    )
    return AriaModelReportResponse(status="unavailable", model_group=payload.model_group)
