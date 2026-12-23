from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from types import MappingProxyType, SimpleNamespace
from typing import Final
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import Request

import litellm
from litellm.proxy import liteadmin_model_endpoints as endpoints
from litellm.proxy import proxy_server
from litellm.proxy import route_llm_request as route_llm_request_module
from litellm.proxy._types import ConfigGeneralSettings, LiteLLMRoutes, LitellmUserRoles, UserAPIKeyAuth
from litellm.proxy.auth.route_checks import RouteChecks


class _ProbeFunctionView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    name: str
    strict: bool | None = None


class _ProbeToolView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    function: _ProbeFunctionView


class _ProbeMetadataView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    user_api_key_team_id: str | None = None
    user_api_key_user_id: str | None = None
    user_api_key_auth: UserAPIKeyAuth
    inherited_tags: tuple[object, ...] = ()
    tags: tuple[object, ...] = ()


class _ProbeRequestEnvelope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    metadata: _ProbeMetadataView


class _ProbeCallView(BaseModel):
    model_config = ConfigDict(frozen=True, extra="allow")

    model: str
    tools: tuple[_ProbeToolView, ...]
    metadata: _ProbeMetadataView
    max_tokens: int
    num_retries: int
    disable_fallbacks: bool
    parallel_tool_calls: bool
    cache: Mapping[str, object]
    allowed_model_region: str | None = None
    specific_deployment: bool | None = None
    router_settings_override: Mapping[str, object] | None = None
    router_weights: object | None = Field(default=None, alias="_router_weights")


class _ConcurrencyState:
    def __init__(self) -> None:
        self.active: int = 0
        self.peak: int = 0


class _CallCounter:
    def __init__(self) -> None:
        self.calls: int = 0


class _RouterSettingsRecorder:
    def __init__(self, settings: Mapping[str, object]) -> None:
        self._settings = settings
        self.calls: int = 0

    async def __call__(self, user_api_key_dict: UserAPIKeyAuth) -> Mapping[str, object]:
        _ = user_api_key_dict
        self.calls += 1
        return self._settings


class _RouteRequestRecorder:
    def __init__(
        self,
        responder: Callable[[Mapping[str, object]], object],
    ) -> None:
        self._responder = responder
        self.calls: tuple[Mapping[str, object], ...] = ()

    async def __call__(
        self,
        data: dict[str, object],  # mutable-ok: mirrors route_request signature
        llm_router: object | None,
        user_model: str | None,
        route_type: str,
        user_api_key_dict: UserAPIKeyAuth | None = None,
    ) -> object:
        _ = (llm_router, user_model, route_type, user_api_key_dict)
        snapshot: Final = MappingProxyType(dict(data))
        self.calls = (*self.calls, snapshot)
        result: Final = self._responder(snapshot)
        if isinstance(result, Exception):
            raise result
        return result


def _tool_response(
    *,
    name: str = endpoints.ARIA_MODEL_PROBE_TOOL_NAME,
    arguments: object = '{"status":"ready"}',
    call_id: str = "call-1",
    call_type: str = "function",
) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    tool_calls=[
                        SimpleNamespace(
                            id=call_id,
                            type=call_type,
                            function=SimpleNamespace(name=name, arguments=arguments),
                        ),
                    ],
                ),
            ),
        ],
    )


def _default_route_response(_call: Mapping[str, object]) -> object:
    return _constant_probe(_tool_response())()


def _constant_probe(response: object) -> Callable[[], Awaitable[object]]:
    async def probe() -> object:
        return response

    return probe


def _good_and_bad_responder(call: Mapping[str, object]) -> object:
    request: Final = _ProbeCallView.model_validate(call)
    if request.model.endswith("-good"):
        return _constant_probe(_tool_response())()
    return RuntimeError("404 model not found")


def _team_responder(call: Mapping[str, object]) -> object:
    request: Final = _ProbeCallView.model_validate(call)
    if request.metadata.user_api_key_team_id == "team-1":
        return _constant_probe(_tool_response())()
    return RuntimeError("team model unavailable")


def _one_bad_deployment_responder(call: Mapping[str, object]) -> object:
    request: Final = _ProbeCallView.model_validate(call)
    if request.model == "mixed-good":
        return _constant_probe(_tool_response())()
    return RuntimeError("deployment does not support tools")


def _install_route_recorder(
    monkeypatch: pytest.MonkeyPatch,
    responder: Callable[[Mapping[str, object]], object] = _default_route_response,
) -> _RouteRequestRecorder:
    recorder: Final = _RouteRequestRecorder(responder)
    monkeypatch.setattr(route_llm_request_module, "route_request", recorder)
    return recorder


@pytest.fixture(autouse=True)
def default_router_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    async def no_settings(user_api_key_dict: UserAPIKeyAuth) -> Mapping[str, object]:
        _ = user_api_key_dict
        return MappingProxyType({})

    monkeypatch.setattr(endpoints, "_hierarchical_router_settings", no_settings)


class _FakeRegistry:
    version: int = 1


class _FakeSettings:
    def __init__(self, values: Mapping[str, object]) -> None:
        self._values = values

    def as_dict(self) -> Mapping[str, object]:
        return self._values


class _FakeRouter:
    def __init__(self, deployment_ids: Mapping[str, Sequence[str]] | None = None) -> None:
        self._registry = _FakeRegistry()
        self._deployment_ids = deployment_ids or {}
        self._global_settings: Mapping[str, object] = MappingProxyType({"routing_strategy": "simple-shuffle"})
        self.select_calls: tuple[tuple[str, Mapping[str, object], int], ...] = ()

    def registry(self) -> _FakeRegistry:
        return self._registry

    def settings(self) -> _FakeSettings:
        return _FakeSettings(self._global_settings)

    def set_routing_strategy(self, routing_strategy: str) -> None:
        self._global_settings = MappingProxyType({"routing_strategy": routing_strategy})

    async def select(
        self,
        model: str,
        request_kwargs: Mapping[str, object],
        *,
        kind: str = "pick",
        messages: list[dict[str, str]] | None = None,  # mutable-ok: mirrors Router.select signature
    ) -> Mapping[str, object] | tuple[Mapping[str, object], ...]:
        _ = (kind, messages)
        request_snapshot: Final = MappingProxyType(dict(request_kwargs))
        self.select_calls = (
            *self.select_calls,
            (model, request_snapshot, len(messages or ())),
        )
        team_id: Final = _request_team_id(request_kwargs)
        ids: Final = self._deployment_ids.get(model, (f"{team_id or 'global'}-{model}",))
        deployments: Final = tuple(
            {
                "model_name": model,
                "model_info": {"id": deployment_id, "team_id": team_id},
                "litellm_params": {"model": model},
            }
            for deployment_id in ids
        )
        return deployments[0] if len(deployments) == 1 else deployments


def _request_team_id(request: Mapping[str, object] | None) -> str | None:
    if request is None:
        return None
    try:
        envelope: Final = _ProbeRequestEnvelope.model_validate(request)
    except ValidationError:
        return None
    return envelope.metadata.user_api_key_team_id


def _model_group_info(
    _llm_router: object,
    models: Sequence[str],
    *_args: object,
) -> tuple[SimpleNamespace, ...]:
    return tuple(SimpleNamespace(model_group=model, providers=("deepseek",)) for model in models)


def _target(
    model_group: str,
    fingerprint: str,
    probe: Callable[[], Awaitable[bool]],
    *,
    scope: str = "scope-1",
    caller_scope: str = "caller-1",
) -> endpoints.AriaModelProbeTarget:
    return endpoints.AriaModelProbeTarget(
        scope=scope,
        caller_scope=caller_scope,
        model_group=model_group,
        fingerprint=fingerprint,
        probe=probe,
    )


@pytest.mark.asyncio
async def test_verification_cache_reuses_success_until_fingerprint_changes() -> None:
    probe: Final = AsyncMock(side_effect=[True, True])
    cache: Final = endpoints.AriaModelVerificationCache()
    first_target: Final = _target("good", "fingerprint-1", probe)

    assert await cache.verified_models((first_target,)) == frozenset({"good"})
    assert await cache.verified_models((first_target,)) == frozenset({"good"})
    assert probe.await_count == 1

    changed_target: Final = _target("good", "fingerprint-2", probe)
    assert await cache.verified_models((changed_target,)) == frozenset({"good"})
    assert probe.await_count == 2


@pytest.mark.asyncio
async def test_failed_probe_uses_jittered_exponential_backoff_with_cap() -> None:
    now: Final = [100.0]
    probe: Final = AsyncMock(return_value=False)
    cache: Final = endpoints.AriaModelVerificationCache(
        clock=lambda: now[0],
        random_value=lambda: 1.0,
    )
    target: Final = _target("model-1", "fingerprint", probe)

    for attempt, expected_delay in enumerate((36.0, 72.0, 144.0, 288.0, 300.0), start=1):
        assert await cache.verified_models((target,)) == frozenset()
        assert probe.await_count == attempt
        now[0] += expected_delay - 0.1
        assert await cache.verified_models((target,)) == frozenset()
        assert probe.await_count == attempt
        now[0] += 0.1

    assert probe.await_count == 5
    assert await cache.verified_models((target,)) == frozenset()
    assert probe.await_count == 6


@pytest.mark.asyncio
async def test_runtime_report_hides_only_the_reporting_caller_and_reprobes_after_ttl() -> None:
    now: Final = [200.0]
    probe: Final = AsyncMock(return_value=True)
    cache: Final = endpoints.AriaModelVerificationCache(clock=lambda: now[0])
    first_caller: Final = _target(
        "model-1",
        "fingerprint",
        probe,
        scope="team-1",
        caller_scope="user-1",
    )
    second_caller: Final = _target(
        "model-1",
        "fingerprint",
        probe,
        scope="team-1",
        caller_scope="user-2",
    )

    assert await cache.verified_models((first_caller,)) == frozenset({"model-1"})
    assert await cache.verified_models((second_caller,)) == frozenset({"model-1"})
    assert probe.await_count == 1

    await cache.quarantine(first_caller.caller_scope, first_caller.scope, first_caller.model_group, "fingerprint")
    assert await cache.verified_models((first_caller,)) == frozenset()
    assert await cache.verified_models((second_caller,)) == frozenset({"model-1"})
    assert probe.await_count == 1

    now[0] = 200.0 + endpoints.ARIA_MODEL_QUARANTINE_SECONDS
    assert await cache.verified_models((first_caller,)) == frozenset({"model-1"})
    assert probe.await_count == 2


@pytest.mark.asyncio
async def test_runtime_report_ttl_is_not_extended_while_active_but_refreshes_after_expiry() -> None:
    now: Final = [200.0]
    probe: Final = AsyncMock(return_value=True)
    cache: Final = endpoints.AriaModelVerificationCache(clock=lambda: now[0])
    target: Final = _target("model-1", "fingerprint", probe)

    assert await cache.verified_models((target,)) == frozenset({"model-1"})
    await cache.quarantine(target.caller_scope, target.scope, target.model_group, target.fingerprint)
    now[0] = 300.0
    await cache.quarantine(target.caller_scope, target.scope, target.model_group, target.fingerprint)

    now[0] = 200.0 + endpoints.ARIA_MODEL_QUARANTINE_SECONDS
    assert await cache.verified_models((target,)) == frozenset({"model-1"})
    assert probe.await_count == 2

    await cache.quarantine(target.caller_scope, target.scope, target.model_group, target.fingerprint)
    now[0] += endpoints.ARIA_MODEL_QUARANTINE_SECONDS
    await cache.quarantine(target.caller_scope, target.scope, target.model_group, target.fingerprint)
    assert await cache.verified_models((target,)) == frozenset()
    assert probe.await_count == 2

    now[0] += endpoints.ARIA_MODEL_QUARANTINE_SECONDS
    assert await cache.verified_models((target,)) == frozenset({"model-1"})
    assert probe.await_count == 3


@pytest.mark.asyncio
async def test_verification_cache_bounds_concurrent_probes() -> None:
    state: Final = _ConcurrencyState()
    release: Final = asyncio.Event()
    saturated: Final = asyncio.Event()

    async def probe() -> bool:
        state.active += 1
        state.peak = max(state.peak, state.active)
        if state.active == 2:
            saturated.set()
        try:
            await release.wait()
            return True
        finally:
            state.active -= 1

    cache: Final = endpoints.AriaModelVerificationCache(max_concurrency=2)
    targets: Final = tuple(_target(f"model-{index}", "fingerprint", probe) for index in range(6))
    task: Final = asyncio.create_task(cache.verified_models(targets))

    await asyncio.wait_for(saturated.wait(), timeout=1.0)
    await asyncio.sleep(0)
    assert state.peak == 2

    release.set()
    assert await task == frozenset(f"model-{index}" for index in range(6))


def test_default_probe_concurrency_is_four() -> None:
    assert endpoints.ARIA_MODEL_PROBE_MAX_CONCURRENCY == 4


@pytest.mark.asyncio
async def test_verification_cache_coalesces_duplicate_probes() -> None:
    state: Final = _CallCounter()
    started: Final = asyncio.Event()
    release: Final = asyncio.Event()

    async def probe() -> bool:
        state.calls += 1
        started.set()
        await release.wait()
        return True

    cache: Final = endpoints.AriaModelVerificationCache(max_concurrency=2)
    target: Final = _target("model-1", "fingerprint", probe)
    first: Final = asyncio.create_task(cache.verified_models((target,)))
    await asyncio.wait_for(started.wait(), timeout=1.0)
    second: Final = asyncio.create_task(cache.verified_models((target,)))
    await asyncio.sleep(0)

    assert state.calls == 1
    release.set()
    assert await first == frozenset({"model-1"})
    assert await second == frozenset({"model-1"})
    assert state.calls == 1


@pytest.mark.asyncio
async def test_probe_requires_matching_strict_tool_call_and_arguments() -> None:
    malformed: Final = SimpleNamespace(choices=[SimpleNamespace(message=object())])
    cases: Final = (
        (_tool_response(), True),
        (SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="OK"))]), False),
        (_tool_response(name="another_tool"), False),
        (_tool_response(arguments='{"status":"not-ready"}'), False),
        (_tool_response(arguments="{}"), False),
        (_tool_response(arguments="not json"), False),
        (_tool_response(arguments=None), False),
        (_tool_response(call_id=""), False),
        (_tool_response(call_type="custom"), False),
        (malformed, False),
        (None, False),
    )

    for response, expected in cases:
        assert (
            await endpoints.verify_aria_model(_constant_probe(response), "model-1")
            is expected
        )


@pytest.mark.asyncio
async def test_aria_models_returns_only_verified_allowlisted_visible_chat_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        proxy_server,
        "general_settings",
        {"aria_agent_models": ["good", "bad", "embedding", "not-visible"]},
    )
    router: Final = _FakeRouter()
    route_recorder: Final = _install_route_recorder(monkeypatch, _good_and_bad_responder)
    model_list_mock: Final = AsyncMock(
        return_value={
            "data": [
                {"id": "good", "mode": "chat"},
                {"id": "bad", "mode": "completion"},
                {"id": "embedding", "mode": "embedding"},
                {"id": "not-allowlisted", "mode": "chat"},
            ]
        }
    )
    monkeypatch.setattr(proxy_server, "llm_router", router)
    monkeypatch.setattr(proxy_server, "model_list", model_list_mock)
    monkeypatch.setattr(proxy_server, "get_model_group_info", _model_group_info)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())

    response: Final = await endpoints.aria_models(
        user_api_key_dict=UserAPIKeyAuth(user_role=LitellmUserRoles.PROXY_ADMIN, team_id=None),
    )
    cached_response: Final = await endpoints.aria_models(
        user_api_key_dict=UserAPIKeyAuth(user_role=LitellmUserRoles.PROXY_ADMIN, team_id=None),
    )

    assert response.enabled is True
    assert [model.model_group for model in response.models] == ["good"]
    assert response.models[0].mode == "chat"
    assert response.models[0].providers == ("deepseek",)
    assert cached_response == response
    assert {_ProbeCallView.model_validate(call).model for call in route_recorder.calls} == {
        "global-good",
        "global-bad",
    }
    assert len(route_recorder.calls) == 2
    assert model_list_mock.await_count == 2


@pytest.mark.asyncio
async def test_global_router_setting_change_invalidates_verified_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(proxy_server, "general_settings", {"aria_agent_models": ["good"]})
    router: Final = _FakeRouter()
    route_recorder: Final = _install_route_recorder(monkeypatch)
    monkeypatch.setattr(proxy_server, "llm_router", router)
    monkeypatch.setattr(
        proxy_server,
        "model_list",
        AsyncMock(return_value={"data": [{"id": "good", "mode": "chat"}]}),
    )
    monkeypatch.setattr(proxy_server, "get_model_group_info", _model_group_info)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())
    user: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-1",
        user_id="user-1",
        models=["good"],
    )

    assert [model.model_group for model in (await endpoints.aria_models(user_api_key_dict=user)).models] == [
        "good"
    ]
    router.set_routing_strategy("least-busy")
    assert [model.model_group for model in (await endpoints.aria_models(user_api_key_dict=user)).models] == [
        "good"
    ]
    assert len(route_recorder.calls) == 2


@pytest.mark.asyncio
async def test_model_group_is_verified_only_when_every_routable_deployment_passes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(proxy_server, "general_settings", {"aria_agent_models": ["mixed"]})
    router: Final = _FakeRouter({"mixed": ("mixed-good", "mixed-bad")})
    failing_recorder: Final = _install_route_recorder(monkeypatch, _one_bad_deployment_responder)
    monkeypatch.setattr(proxy_server, "llm_router", router)
    monkeypatch.setattr(
        proxy_server,
        "model_list",
        AsyncMock(return_value={"data": [{"id": "mixed", "mode": "chat"}]}),
    )
    monkeypatch.setattr(proxy_server, "get_model_group_info", _model_group_info)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())
    user: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-1",
        user_id="user-1",
        models=["mixed"],
    )

    failed: Final = await endpoints.aria_models(user_api_key_dict=user)

    assert failed.models == ()
    assert [_ProbeCallView.model_validate(call).model for call in failing_recorder.calls] == [
        "mixed-good",
        "mixed-bad",
    ]

    passing_recorder: Final = _install_route_recorder(monkeypatch)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())

    passed: Final = await endpoints.aria_models(user_api_key_dict=user)

    assert [model.model_group for model in passed.models] == ["mixed"]
    assert [_ProbeCallView.model_validate(call).model for call in passing_recorder.calls] == [
        "mixed-good",
        "mixed-bad",
    ]


@pytest.mark.asyncio
async def test_probe_route_uses_proxy_aliases_region_tags_settings_and_no_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(proxy_server, "general_settings", {"aria_agent_models": ["public-model"]})
    router: Final = _FakeRouter()
    route_recorder: Final = _install_route_recorder(monkeypatch)
    settings_value: Final = MappingProxyType(
        {
            "model_group_alias": {
                "public-model": "after-router",
                "after-key-2": "target-model",
            },
            "routing_strategy": "least-busy",
            "weights": {"target-model": {"team-1-target-model": 1.0}},
        }
    )
    settings_recorder: Final = _RouterSettingsRecorder(settings_value)
    monkeypatch.setattr(endpoints, "_hierarchical_router_settings", settings_recorder)
    authorized_target: Final = AsyncMock(return_value=None)
    monkeypatch.setattr(endpoints, "can_key_call_resolved_model", authorized_target)
    monkeypatch.setattr(litellm, "model_alias_map", {"after-key-1": "after-global"})
    monkeypatch.setattr(proxy_server, "llm_router", router)
    monkeypatch.setattr(
        proxy_server,
        "model_list",
        AsyncMock(return_value={"data": [{"id": "public-model", "mode": "chat"}]}),
    )
    monkeypatch.setattr(proxy_server, "get_model_group_info", _model_group_info)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())
    user: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-1",
        user_id="user-1",
        allowed_model_region="eu",
        aliases={"after-team": "after-key-1", "after-global": "after-key-2"},
        team_model_aliases={"after-router": "after-team"},
        metadata={"tags": ["cost-center:engineering"]},
        models=["public-model"],
        team_models=["public-model"],
    )

    response: Final = await endpoints.aria_models(user_api_key_dict=user)

    assert [model.model_group for model in response.models] == ["public-model"]
    assert settings_recorder.calls == 1
    authorized_target.assert_awaited_once()
    assert len(router.select_calls) == 1
    selected_model, selection_kwargs, message_count = router.select_calls[0]
    assert selected_model == "target-model"
    assert selection_kwargs.get("allowed_model_region") == "eu"
    assert selection_kwargs.get("routing_strategy") == "least-busy"
    assert message_count == 2
    assert len(route_recorder.calls) == 1
    call: Final = _ProbeCallView.model_validate(route_recorder.calls[0])
    assert call.model == "team-1-target-model"
    assert call.specific_deployment is None
    assert call.cache.get("no-cache") is True
    assert call.allowed_model_region == "eu"
    assert call.metadata.inherited_tags == ("cost-center:engineering",)
    assert call.metadata.tags == ("cost-center:engineering",)
    assert call.metadata.user_api_key_team_id == "team-1"
    assert call.router_settings_override == dict(settings_value)
    assert call.router_weights == {"target-model": {"team-1-target-model": 1.0}}
    assert call.max_tokens == endpoints.ARIA_MODEL_PROBE_MAX_TOKENS
    assert call.num_retries == 0
    assert call.disable_fallbacks is True
    assert call.parallel_tool_calls is False
    tool: Final = call.tools[0]
    assert tool.function.name == endpoints.ARIA_MODEL_PROBE_TOOL_NAME
    assert tool.function.strict is True


@pytest.mark.asyncio
async def test_aria_models_probes_with_team_context_and_isolates_team_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(proxy_server, "general_settings", {"aria_agent_models": ["team-chat"]})
    router: Final = _FakeRouter()
    route_recorder: Final = _install_route_recorder(monkeypatch, _team_responder)
    monkeypatch.setattr(proxy_server, "llm_router", router)
    monkeypatch.setattr(
        proxy_server,
        "model_list",
        AsyncMock(return_value={"data": [{"id": "team-chat", "mode": "chat"}]}),
    )
    monkeypatch.setattr(proxy_server, "get_model_group_info", _model_group_info)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())
    team_one: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-1",
        user_id="user-1",
        models=["team-chat"],
        team_models=["team-chat"],
    )
    team_two: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-2",
        user_id="user-2",
        models=["team-chat"],
        team_models=["team-chat"],
    )

    first: Final = await endpoints.aria_models(user_api_key_dict=team_one)
    second: Final = await endpoints.aria_models(user_api_key_dict=team_two)

    assert [model.model_group for model in first.models] == ["team-chat"]
    assert second.models == ()
    assert len(route_recorder.calls) == 2
    first_call: Final = _ProbeCallView.model_validate(route_recorder.calls[0])
    assert first_call.metadata.user_api_key_team_id == "team-1"
    assert first_call.metadata.user_api_key_user_id == "user-1"
    assert first_call.metadata.user_api_key_auth.team_id == "team-1"
    assert first_call.metadata.user_api_key_auth.team_models == ["team-chat"]


@pytest.mark.asyncio
async def test_aria_models_is_disabled_without_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    listing: Final = AsyncMock()
    monkeypatch.setattr(proxy_server, "general_settings", {})
    monkeypatch.setattr(proxy_server, "model_list", listing)

    response: Final = await endpoints.aria_models(
        user_api_key_dict=UserAPIKeyAuth(user_role=LitellmUserRoles.PROXY_ADMIN),
    )

    assert response.enabled is False
    assert response.models == ()
    listing.assert_not_awaited()


@pytest.mark.asyncio
async def test_configured_empty_allowlist_stays_strict(monkeypatch: pytest.MonkeyPatch) -> None:
    listing: Final = AsyncMock()
    monkeypatch.setattr(proxy_server, "general_settings", {"aria_agent_models": []})
    monkeypatch.setattr(proxy_server, "model_list", listing)

    response: Final = await endpoints.aria_models(
        user_api_key_dict=UserAPIKeyAuth(user_role=LitellmUserRoles.PROXY_ADMIN),
    )

    assert response.enabled is True
    assert response.models == ()
    listing.assert_not_awaited()


@pytest.mark.asyncio
async def test_non_admin_can_report_model_unavailable_for_own_routing_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(proxy_server, "general_settings", {"aria_agent_models": ["good", "hidden"]})
    router: Final = _FakeRouter()
    route_recorder: Final = _install_route_recorder(monkeypatch)
    model_list_mock: Final = AsyncMock(return_value={"data": [{"id": "good", "mode": "chat"}]})
    monkeypatch.setattr(proxy_server, "llm_router", router)
    monkeypatch.setattr(proxy_server, "model_list", model_list_mock)
    monkeypatch.setattr(proxy_server, "get_model_group_info", _model_group_info)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())
    team_one: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-1",
        user_id="user-1",
        models=["good"],
    )
    team_two: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-2",
        user_id="user-2",
        models=["good"],
    )

    assert [model.model_group for model in (await endpoints.aria_models(user_api_key_dict=team_one)).models] == [
        "good"
    ]
    report: Final = await endpoints.report_unavailable_aria_model(
        payload=endpoints.AriaModelReportRequest(model_group="good"),
        user_api_key_dict=team_one,
    )
    assert report.status == "unavailable"
    assert (await endpoints.aria_models(user_api_key_dict=team_one)).models == ()
    assert len(route_recorder.calls) == 1
    assert [model.model_group for model in (await endpoints.aria_models(user_api_key_dict=team_two)).models] == [
        "good"
    ]
    assert len(route_recorder.calls) == 2

    with pytest.raises(HTTPException) as not_configured:
        await endpoints.report_unavailable_aria_model(
            payload=endpoints.AriaModelReportRequest(model_group="other"),
            user_api_key_dict=team_one,
        )
    assert not_configured.value.status_code == 400

    with pytest.raises(HTTPException) as not_visible:
        await endpoints.report_unavailable_aria_model(
            payload=endpoints.AriaModelReportRequest(model_group="hidden"),
            user_api_key_dict=team_one,
        )
    assert not_visible.value.status_code == 404


@pytest.mark.asyncio
async def test_user_report_does_not_hide_model_for_teammate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(proxy_server, "general_settings", {"aria_agent_models": ["good"]})
    router: Final = _FakeRouter()
    route_recorder: Final = _install_route_recorder(monkeypatch)
    monkeypatch.setattr(proxy_server, "llm_router", router)
    monkeypatch.setattr(
        proxy_server,
        "model_list",
        AsyncMock(return_value={"data": [{"id": "good", "mode": "chat"}]}),
    )
    monkeypatch.setattr(proxy_server, "get_model_group_info", _model_group_info)
    monkeypatch.setattr(endpoints, "ARIA_MODEL_VERIFICATION_CACHE", endpoints.AriaModelVerificationCache())
    first_user: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-1",
        user_id="user-1",
        models=["good"],
    )
    teammate: Final = UserAPIKeyAuth(
        user_role=LitellmUserRoles.INTERNAL_USER,
        team_id="team-1",
        user_id="user-2",
        models=["good"],
    )

    assert [model.model_group for model in (await endpoints.aria_models(user_api_key_dict=first_user)).models] == [
        "good"
    ]
    assert [model.model_group for model in (await endpoints.aria_models(user_api_key_dict=teammate)).models] == [
        "good"
    ]
    assert len(route_recorder.calls) == 1

    await endpoints.report_unavailable_aria_model(
        payload=endpoints.AriaModelReportRequest(model_group="good"),
        user_api_key_dict=first_user,
    )

    assert (await endpoints.aria_models(user_api_key_dict=first_user)).models == ()
    assert [model.model_group for model in (await endpoints.aria_models(user_api_key_dict=teammate)).models] == [
        "good"
    ]
    assert len(route_recorder.calls) == 1


def test_aria_agent_models_configuration_is_validated() -> None:
    settings: Final = ConfigGeneralSettings.model_validate(
        {"aria_agent_models": [" model-1 ", "model-1", "model-2"]}
    )

    assert settings.aria_agent_models == ("model-1", "model-2")
    with pytest.raises(ValueError):
        ConfigGeneralSettings.model_validate({"aria_agent_models": [" ", ""]})
    with pytest.raises(ValueError):
        ConfigGeneralSettings.model_validate(
            {"aria_agent_models": [f"model-{index}" for index in range(51)]}
        )


def test_aria_model_routes_are_reachable_by_non_admin_sessions() -> None:
    assert RouteChecks.is_info_route("/aria/models") is True
    assert RouteChecks.is_info_route("/aria/models/report-unavailable") is False
    assert (
        RouteChecks.check_route_access(
            route="/aria/models/report-unavailable",
            allowed_routes=LiteLLMRoutes.self_managed_routes.value,
        )
        is True
    )
    assert (
        RouteChecks.check_route_access(
            route="/aria/models/report-unavailable",
            allowed_routes=LiteLLMRoutes.admin_viewer_routes.value,
        )
        is True
    )


def test_aria_routes_pass_non_admin_route_checks() -> None:
    request: Final = MagicMock(spec=Request)
    request.query_params = {}
    request.method = "GET"
    internal_user: Final = UserAPIKeyAuth(
        user_id="internal-user",
        user_role=LitellmUserRoles.INTERNAL_USER,
    )
    RouteChecks.non_proxy_admin_allowed_routes_check(  # pyright: ignore[reportUnknownMemberType]  # legacy route check accepts an untyped dict
        user_obj=None,
        _user_role=LitellmUserRoles.INTERNAL_USER,
        route="/aria/models",
        request=request,
        valid_token=internal_user,
        request_data={},
    )

    request.method = "POST"
    RouteChecks.non_proxy_admin_allowed_routes_check(  # pyright: ignore[reportUnknownMemberType]  # legacy route check accepts an untyped dict
        user_obj=None,
        _user_role=LitellmUserRoles.INTERNAL_USER,
        route="/aria/models/report-unavailable",
        request=request,
        valid_token=internal_user,
        request_data={},
    )

    viewer: Final = UserAPIKeyAuth(
        user_id="admin-viewer",
        user_role=LitellmUserRoles.PROXY_ADMIN_VIEW_ONLY,
    )
    RouteChecks.non_proxy_admin_allowed_routes_check(  # pyright: ignore[reportUnknownMemberType]  # legacy route check accepts an untyped dict
        user_obj=None,
        _user_role=LitellmUserRoles.PROXY_ADMIN_VIEW_ONLY,
        route="/aria/models/report-unavailable",
        request=request,
        valid_token=viewer,
        request_data={},
    )
