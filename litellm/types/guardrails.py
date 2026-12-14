from collections.abc import Mapping, Sequence
from datetime import datetime
from enum import Enum
from types import MappingProxyType
from typing import Annotated, Final, Literal, TypeAlias, cast

from pydantic import ConfigDict, Field, JsonValue, field_validator, model_validator
from pydantic.fields import FieldInfo
from typing_extensions import ReadOnly, Required, TypedDict

from litellm._logging import verbose_logger
from litellm.types.llms.base import LiteLLMBaseModel
from litellm.types.proxy.guardrails.guardrail_hooks.block_code_execution import (
    BlockCodeExecutionGuardrailConfigModel,
)
from litellm.types.proxy.guardrails.guardrail_hooks.decision_model import (
    DecisionModelCheck,
)
from litellm.types.proxy.guardrails.guardrail_hooks.litellm_content_filter import (
    ContentFilterCategoryConfig,
)
from litellm.types.proxy.guardrails.guardrail_hooks.tool_permission import (
    ToolPermissionGuardrailConfigModel,
)

"""
Pydantic object defining how to set guardrails on litellm proxy

guardrails:
  - guardrail_name: "content-filter"
    litellm_params:
      guardrail: litellm_content_filter
      mode: "during_call"
      categories:
        - category: "harmful_violence"
      default_on: true
"""


class SupportedGuardrailIntegrations(Enum):
    HIDE_SECRETS = "hide-secrets"
    TOOL_PERMISSION = "tool_permission"
    LITELLM_CONTENT_FILTER = "litellm_content_filter"
    MCP_SECURITY = "mcp_security"
    GENERIC_GUARDRAIL_API = "generic_guardrail_api"
    CUSTOM_CODE = "custom_code"
    CODE_AUDIT = "code_audit"
    SECRET_REDACTION = "secret_redaction"
    MCP_END_USER_PERMISSION = "mcp_end_user_permission"
    BLOCK_CODE_EXECUTION = "block_code_execution"
    MCP_JWT_SIGNER = "mcp_jwt_signer"
    LLM_AS_A_JUDGE = "llm_as_a_judge"
    DECISION_MODEL = "decision_model"


class Role(Enum):
    SYSTEM = "system"
    ASSISTANT = "assistant"
    USER = "user"


default_roles: Final = [Role.SYSTEM, Role.ASSISTANT, Role.USER]


class GuardrailItemSpec(TypedDict, total=False):
    callbacks: Required[list[str]]
    default_on: bool
    logging_only: bool | None
    enabled_roles: list[Role] | None
    callback_args: dict[str, dict]


class GuardrailItem(LiteLLMBaseModel):
    callbacks: list[str]
    default_on: bool
    logging_only: bool | None
    guardrail_name: str
    callback_args: dict[str, dict]
    enabled_roles: list[Role] | None

    model_config = ConfigDict(use_enum_values=True)

    def __init__(
        self,
        callbacks: list[str],
        guardrail_name: str,
        default_on: bool = False,
        logging_only: bool | None = None,
        enabled_roles: list[Role] | None = default_roles,
        callback_args: dict[str, dict] | None = None,
    ) -> None:
        super().__init__(
            callbacks=callbacks,
            default_on=default_on,
            logging_only=logging_only,
            guardrail_name=guardrail_name,
            enabled_roles=enabled_roles,
            callback_args=callback_args or {},
        )


class GuardrailParamUITypes(str, Enum):
    BOOL = "bool"
    STR = "str"
    MULTISELECT = "multiselect"
    PERCENTAGE = "percentage"


class ContentFilterAction(str, Enum):
    """Action to take when content filter detects a match"""

    BLOCK = "BLOCK"
    MASK = "MASK"


class BlockedWord(LiteLLMBaseModel):
    """Represents a blocked word with its action and optional description"""

    keyword: str = Field(description="The keyword to block or mask")
    action: ContentFilterAction = Field(description="Action to take when keyword is detected (BLOCK or MASK)")
    description: str | None = Field(
        default=None,
        description="Optional description explaining why this keyword is sensitive",
    )


class ContentFilterPattern(LiteLLMBaseModel):
    """Represents a content filter pattern (prebuilt or custom regex)"""

    pattern_type: Literal["prebuilt", "regex"] = Field(
        description="Type of pattern: 'prebuilt' for predefined patterns or 'regex' for custom"
    )
    pattern_name: str | None = Field(
        default=None,
        description="Name of prebuilt pattern (e.g., 'us_ssn', 'credit_card'). Required if pattern_type is 'prebuilt'",
    )
    pattern: str | None = Field(
        default=None,
        description="Custom regex pattern. Required if pattern_type is 'regex'",
    )
    name: str | None = Field(
        default=None,
        description="Name for this pattern (used in logging and error messages)",
    )
    action: ContentFilterAction = Field(description="Action to take when pattern matches (BLOCK or MASK)")


class ContentFilterConfigModel(LiteLLMBaseModel):
    """Configuration parameters for the content filter guardrail"""

    patterns: list[ContentFilterPattern] | None = Field(
        default=None,
        description="List of patterns (prebuilt or custom regex) to detect",
    )
    blocked_words: list[BlockedWord] | None = Field(
        default=None, description="List of blocked words with individual actions"
    )
    blocked_words_file: str | None = Field(default=None, description="Path to YAML file containing blocked_words list")
    categories: list[ContentFilterCategoryConfig] | None = Field(
        default=None,
        description="List of prebuilt categories to enable (harmful_*, bias_*)",
    )
    severity_threshold: str | None = Field(
        default=None,
        description="Minimum severity to block (high, medium, low)",
    )
    pattern_redaction_format: str | None = Field(
        default=None,
        description="Format string for pattern redaction (use {pattern_name} placeholder)",
    )
    keyword_redaction_tag: str | None = Field(
        default=None,
        description="Tag to use for keyword redaction",
    )


MCP_SECURITY_ON_VIOLATION: Final = frozenset({"block", "alert"})

GuardrailStreamScope = Literal["streaming", "non_streaming", "both"]
DEFAULT_GUARDRAIL_STREAM_SCOPE: Final[GuardrailStreamScope] = "both"


class GuardrailEventHooks(str, Enum):
    pre_call = "pre_call"
    post_call = "post_call"
    during_call = "during_call"
    logging_only = "logging_only"
    pre_mcp_call = "pre_mcp_call"
    during_mcp_call = "during_mcp_call"
    post_mcp_call = "post_mcp_call"
    realtime_input_transcription = "realtime_input_transcription"


GUARDRAIL_EVENT_HOOK_VALUES: Final = frozenset(member.value for member in GuardrailEventHooks)

_GUARDRAIL_STREAM_SCOPES: Final[Mapping[str, GuardrailStreamScope]] = MappingProxyType(
    {
        "streaming": "streaming",
        "non_streaming": "non_streaming",
        "both": "both",
    }
)


def _as_guardrail_stream_scope(value: object) -> GuardrailStreamScope:
    if not isinstance(value, str):
        raise ValueError(f"stream_scope values must be strings, got {type(value).__name__}")
    scope: Final = _GUARDRAIL_STREAM_SCOPES.get(value.lower())
    if scope is None:
        raise ValueError(f"stream_scope must be one of both, streaming, non_streaming, got {value!r}")
    return scope


def _validated_stream_scope_hook(key: object) -> str:
    if not isinstance(key, str):
        raise ValueError(f"stream_scope keys must be strings, got {type(key).__name__}")
    hook: Final = key.lower()
    if hook not in GUARDRAIL_EVENT_HOOK_VALUES:
        raise ValueError(
            f"stream_scope keys must be guardrail modes ({sorted(GUARDRAIL_EVENT_HOOK_VALUES)}), got {key!r}"
        )
    return hook


def coerce_stream_scope(value: object) -> GuardrailStreamScope | dict[str, GuardrailStreamScope] | None:
    if value is None:
        return None
    if isinstance(value, str):
        return _as_guardrail_stream_scope(value)
    if isinstance(value, Mapping):
        scope_map: Final[Mapping[str, object]] = cast(Mapping[str, object], value)  # cast-ok: keys validated below
        return {
            _validated_stream_scope_hook(key): _as_guardrail_stream_scope(scope) for key, scope in scope_map.items()
        }
    raise ValueError(f"stream_scope must be a string or mapping, got {type(value).__name__}")


def stored_stream_scope(value: object) -> GuardrailStreamScope | dict[str, GuardrailStreamScope] | None:
    try:
        return coerce_stream_scope(value)
    except ValueError:
        verbose_logger.warning("Ignoring invalid stored stream_scope value of type %s", type(value).__name__)
        return None


def with_tolerated_stream_scope(params: Mapping[str, object]) -> dict[str, object]:
    if "stream_scope" not in params:
        return dict(params)
    return {
        **params,
        "stream_scope": stored_stream_scope(params["stream_scope"]),
    }


def runtime_stream_scope(
    stream_scope: object,
) -> tuple[GuardrailStreamScope, MappingProxyType[str, GuardrailStreamScope]]:
    coerced: Final = coerce_stream_scope(stream_scope)
    if coerced is None:
        return DEFAULT_GUARDRAIL_STREAM_SCOPE, MappingProxyType({})
    if isinstance(coerced, str):
        return coerced, MappingProxyType({})
    return DEFAULT_GUARDRAIL_STREAM_SCOPE, MappingProxyType(coerced)


LoggingOnlyScope = Literal["input", "output"]


def _is_blank(value: object) -> bool:
    return isinstance(value, str) and not value.strip()


def _default_if_blank(field: FieldInfo | None, value: object) -> object:
    if field is None or field.is_required() or not _is_blank(value):
        return value
    return field.get_default(call_default_factory=True)


GuardrailNumRetries: TypeAlias = Annotated[
    int | None,
    Field(
        ge=0,
        le=5,
        description=(
            "How many more times to send a guardrail check whose connection timed out waiting for the answer "
            "or was dropped after the request went out. Each retry opens a fresh connection and gets the full "
            "timeout. Connect failures, HTTP error statuses and BLOCKED verdicts are not retried. Unset or 0 "
            "sends each check once, and the most allowed is 5. Implemented by guardrail='generic_guardrail_api', "
            "other guardrails ignore it."
        ),
    ),
]


class BaseLitellmParams(ContentFilterConfigModel):  # works for new and patch update guardrails
    api_key: str | None = Field(default=None, description="API key for the guardrail service")
    api_base: str | None = Field(default=None, description="Base URL for the guardrail service API")

    experimental_use_latest_role_message_only: bool | None = Field(
        default=False,
        description="When True, guardrails only receive the latest message for the relevant role (e.g., newest user input pre-call, newest assistant output post-call)",
    )

    skip_system_message_in_guardrail: bool | None = Field(
        default=None,
        description=(
            "When True, unified guardrails skip system-role messages when building "
            "evaluation inputs (texts and structured_messages). When False, system "
            "messages are included even if litellm_settings sets a global skip. When "
            "None, use the global litellm.skip_system_message_in_guardrail setting. "
            "For Anthropic /v1/messages, the flag applies only to the trusted top-level "
            "system prompt. In-sequence system entries are untrusted client input and remain "
            "in texts and structured_messages."
        ),
    )

    skip_tool_message_in_guardrail: bool | None = Field(
        default=None,
        description=(
            "When True, unified guardrails skip tool-role messages when building "
            "evaluation inputs (texts and structured_messages). When False, tool "
            "messages are included even if litellm_settings sets a global skip. When "
            "None, use the global litellm.skip_tool_message_in_guardrail setting."
        ),
    )

    scan_only_tool_results: bool | None = Field(
        default=None,
        description=(
            "When True, unified guardrails only evaluate tool results, the untrusted data an "
            "agent feeds back into the model, and skip system, user, and assistant content. "
            "Intended for agent harnesses whose own prompt scaffolding is trusted but often "
            "trips prompt-attack detectors."
        ),
    )

    # hide secrets params
    detect_secrets_config: dict | None = Field(default=None, description="Configuration for detect-secrets guardrail")

    default_on: bool | None = Field(default=None, description="Whether the guardrail is enabled by default")

    ################## PII control params #################
    ########################################################
    mask_request_content: bool | None = Field(
        default=None,
        description="Will mask request content if guardrail makes any changes",
    )
    mask_response_content: bool | None = Field(
        default=None,
        description="Will mask response content if guardrail makes any changes",
    )

    model: str | None = Field(
        default=None,
        description="Optional field if guardrail requires a 'model' parameter",
    )

    violation_message_template: str | None = Field(
        default=None,
        description="Custom message when a guardrail blocks an action. Supports placeholders like {tool_name}, {rule_id}, and {default_message}.",
    )

    ################## Realtime API params ################
    ########################################################
    end_session_after_n_fails: int | None = Field(
        default=None,
        description="For /v1/realtime sessions: automatically close the session after this many guardrail violations.",
    )
    on_violation: Literal["warn", "end_session", "block", "alert"] | None = Field(
        default=None,
        description=(
            "For /v1/realtime sessions: 'warn' speaks the violation message and continues; "
            "'end_session' speaks the message and closes the connection. "
            "For guardrail='mcp_security': 'block' rejects the request; 'alert' only logs a warning."
        ),
    )
    realtime_violation_message: str | None = Field(
        default=None,
        description="The message the bot speaks aloud when a /v1/realtime guardrail fires. Falls back to violation_message_template if not set.",
    )

    fail_on_error: bool | None = Field(
        default=True,
        description=(
            "Whether to fail the request if the guardrail encounters an error. "
            "Implemented by guardrail='generic_guardrail_api'. "
            "True (default) raises the error. False logs a critical error and lets the request proceed, "
            "so only a valid guardrail response can block or modify it."
        ),
    )

    additional_provider_specific_params: dict[str, object] | None = Field(
        default=None,
        description="Additional provider-specific parameters for generic guardrail APIs",
    )

    unreachable_fallback: Literal["fail_closed", "fail_open"] = Field(
        default="fail_closed",
        description=(
            "Behavior when a guardrail endpoint is unreachable due to network errors. "
            "Implemented by guardrail='generic_guardrail_api' and guardrail='decision_model'. "
            "'fail_closed' raises an error (default). 'fail_open' logs a critical error and allows the request to proceed. "
        ),
    )

    max_input_chars: int | None = Field(
        default=None,
        gt=0,
        description="Character budget for each text sent to the guardrail's model. Implemented by guardrail='decision_model'.",
    )

    max_concurrent_decision_calls: int | None = Field(
        default=None,
        gt=0,
        description="Maximum decisions calls in flight at once on the guardrail in each proxy worker. Implemented by guardrail='decision_model'.",
    )

    forward_messages_as_sent: bool | None = Field(
        default=False,
        description=(
            "Only honored by guardrail='generic_guardrail_api'. When True, structured_messages reaches the "
            "guardrail exactly as the client sent it, so rows can carry provider-native content blocks and "
            "keys the OpenAI chat types do not declare. Default False sends OpenAI-format chat rows with "
            "undeclared keys removed."
        ),
    )

    extra_headers: list[str] | None = Field(
        default=None,
        description=(
            "Header names to forward from the client request to the guardrail (e.g. x-request-id). "
            "Only these headers' values are sent; others may be omitted or sent as [present]. "
            "Used by generic_guardrail_api (similar to MCP extra_headers)."
        ),
    )

    # Custom code guardrail params
    custom_code: str | None = Field(
        default=None,
        description="Python-like code containing the apply_guardrail function for custom guardrail logic",
    )

    num_retries: GuardrailNumRetries = None

    timeout: float | None = Field(
        default=None,
        description=(
            "Per-request timeout for the guardrail provider API call (seconds). "
            "Accepts int, float, or numeric string; coerced to float on load. "
            "Each guardrail handler chooses its own default when unset."
        ),
    )

    on_sensitive_data: Literal["block", "route"] | None = Field(
        default=None,
        description=(
            "Action to take when sensitive data is detected. "
            "'block' raises an exception (default behavior). "
            "'route' reroutes the request to the model specified in sensitive_data_route_to_model."
        ),
    )

    sensitive_data_route_to_model: str | None = Field(
        default=None,
        description=(
            "Model to route requests to when sensitive data is detected and on_sensitive_data='route'. "
            "This is typically an on-premise model for data privacy. "
            "The routing decision persists for the entire session."
        ),
    )

    sticky_session_routing: bool | None = Field(
        default=True,
        description=(
            "When True (default), after sensitive data is detected and routed, all subsequent "
            "requests in the same session will continue routing to the same model."
        ),
    )

    run_in_parallel: bool | None = Field(
        default=None,
        description=(
            "When True, this pre_call or post_call guardrail runs concurrently with other opted-in "
            "guardrails of the same hook, after the sequential guardrails have run. Use only for "
            "block-only guardrails that inspect and reject; do not enable it for guardrails that "
            "modify the request or response (e.g. PII masking or sensitive-data routing), since "
            "parallel runs share one snapshot and their mutations would race."
        ),
    )

    scan_raw_request: bool | None = Field(
        default=None,
        description=(
            "When True, this pre_call guardrail always evaluates the request as it was before any "
            "guardrail in this hook ran, regardless of its position in the guardrails list -- so the "
            "YAML order of guardrails can never change whether this one blocks. Use only for "
            "block-only guardrails: any data this guardrail returns is discarded, same contract as "
            "run_in_parallel, since an earlier guardrail's masking must not be undone by this one."
        ),
    )

    stream_scope: GuardrailStreamScope | dict[str, GuardrailStreamScope] | None = Field(
        default=None,
        description=(
            "Whether this guardrail runs on streaming requests, non-streaming requests, or both. "
            "A string applies to every configured mode. A map overrides named modes "
            "(pre_call, during_call, post_call, ...); omitted keys default to both. "
            "Unset means both, matching historical behavior."
        ),
    )

    @field_validator("stream_scope", mode="before")
    @classmethod
    def normalize_stream_scope(cls, v: object) -> GuardrailStreamScope | dict[str, GuardrailStreamScope] | None:
        return coerce_stream_scope(v)

    logging_only_scope: LoggingOnlyScope | None = Field(
        default=None,
        description=(
            "which direction a logging_only scan observes: 'input' (request) or 'output' (response); "
            "unset scans both directions. Only applies to mode logging_only; pre_call/post_call on the "
            "same guardrail keep blocking."
        ),
    )

    logging_only_continue_on_input_failure: bool | None = Field(
        default=None,
        description=(
            "when True, a flagged or raising logging_only request scan is logged and the response is "
            "still scanned, so both verdicts land. Only applies to mode logging_only and is ignored "
            "when logging_only_scope is 'input' or 'output'."
        ),
    )

    @model_validator(mode="before")  # pyright: ignore[reportUntypedFunctionDecorator]  # pydantic decorators are untyped
    @classmethod
    def blank_values_mean_field_default(cls, data: object) -> object:
        if not isinstance(data, Mapping):
            return data
        fields: Final = cast(Mapping[str, object], data)  # cast-ok: pydantic hands a before-validator the raw mapping
        return {key: _default_if_blank(cls.model_fields.get(key), value) for key, value in fields.items()}

    @field_validator(
        "mode",
        "default_action",
        "on_disallowed_action",
        "unreachable_fallback",
        "on_sensitive_data",
        mode="before",
        check_fields=False,
    )
    @classmethod
    def normalize_lowercase(cls, v):
        """Normalize string and list fields to lowercase for ALL guardrail types."""
        if isinstance(v, str):
            return v.lower()
        if isinstance(v, list):
            return [x.lower() if isinstance(x, str) else x for x in v]
        return v

    @model_validator(mode="after")
    def validate_sensitive_data_routing(self) -> "BaseLitellmParams":
        if self.on_sensitive_data == "route" and not self.sensitive_data_route_to_model:
            raise ValueError("sensitive_data_route_to_model must be set when on_sensitive_data='route'")
        return self

    model_config = ConfigDict(extra="allow", protected_namespaces=())


class Mode(LiteLLMBaseModel):
    tags: dict[str, str | list[str]] = Field(description="Tags for the guardrail mode")
    default: str | list[str] | None = Field(default=None, description="Default mode when no tags match")


class LitellmParams(  # pyright: ignore[reportIncompatibleVariableOverride]  # on_flagged literal diverges across mixins
    ToolPermissionGuardrailConfigModel,
    BaseLitellmParams,
    BlockCodeExecutionGuardrailConfigModel,
):
    guardrail: str = Field(description="The type of guardrail integration to use")
    decision_model: str | None = Field(
        default=None,
        description="For guardrail='decision_model': the Decisions-API model that scores each check",
    )
    checks: tuple[DecisionModelCheck, ...] | None = Field(
        default=None,
        description="Predicate checks a decision_model guardrail scores",
    )
    mode: str | list[str] | Mode = Field(
        description="When to apply the guardrail (pre_call, post_call, during_call, logging_only)"
    )

    @field_validator("timeout", mode="before", check_fields=False)
    @classmethod
    def coerce_timeout(cls, v):
        """Accept string-valued timeouts (dashboard UI sends JSON strings)
        and coerce to float before any handler reads the value."""
        if v is None or v == "":
            return None
        try:
            return float(v)
        except (TypeError, ValueError) as e:
            raise ValueError(f"timeout must be numeric, got {v!r}") from e

    @model_validator(mode="after")
    def validate_on_violation_for_guardrail(self) -> "LitellmParams":
        if (
            self.on_violation in MCP_SECURITY_ON_VIOLATION
            and self.guardrail != SupportedGuardrailIntegrations.MCP_SECURITY.value
        ):
            raise ValueError(f"on_violation={self.on_violation!r} is only supported by guardrail='mcp_security'")
        return self

    @model_validator(mode="after")
    def validate_checks_list_for_guardrail(self) -> "LitellmParams":
        if isinstance(self.checks, tuple) and self.guardrail != SupportedGuardrailIntegrations.DECISION_MODEL.value:
            raise ValueError(
                f"checks as a list is only supported by guardrail='decision_model', got guardrail={self.guardrail!r}"
            )
        return self

    def __init__(self, **kwargs: object) -> None:
        default_on: Final = kwargs.pop("default_on", None)
        if default_on is not None and not _is_blank(default_on):
            kwargs["default_on"] = default_on
        else:
            kwargs["default_on"] = False

        super().__init__(**kwargs)  # pyright: ignore[reportArgumentType]  # pydantic validates each field's type at runtime

    def __contains__(self, key: str) -> bool:
        # Define custom behavior for the 'in' operator
        return hasattr(self, key)

    def get(self, key, default=None):
        # Custom .get() method to access attributes with a default value if the attribute doesn't exist
        return getattr(self, key, default)

    def __getitem__(self, key):
        # Allow dictionary-style access to attributes
        return getattr(self, key)


class Guardrail(TypedDict, total=False):
    guardrail_id: str | None
    guardrail_name: Required[str]
    litellm_params: Required[LitellmParams]
    guardrail_info: dict | None
    policy_template: str | None
    created_at: datetime | None
    updated_at: datetime | None


class guardrailConfig(TypedDict):
    guardrails: list[Guardrail]


class DynamicGuardrailParams(TypedDict):
    extra_body: ReadOnly[dict[str, object]]


class GUARDRAIL_DEFINITION_LOCATION(str, Enum):
    DB = "db"
    CONFIG = "config"


class GuardrailInfoResponse(LiteLLMBaseModel):
    guardrail_id: str | None = None
    guardrail_name: str
    litellm_params: BaseLitellmParams | None = None
    guardrail_info: dict | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    guardrail_definition_location: GUARDRAIL_DEFINITION_LOCATION = GUARDRAIL_DEFINITION_LOCATION.CONFIG

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)


class ListGuardrailsResponse(LiteLLMBaseModel):
    guardrails: list[GuardrailInfoResponse]


class GuardrailUIAddGuardrailSettings(LiteLLMBaseModel):
    supported_modes: list[str]
    supported_modes_by_provider: dict[str, list[str]]
    providers_without_directional_logging_only_scope: tuple[str, ...]
    content_filter_settings: dict[str, object] | None = None
    decision_model_providers: tuple[str, ...] = Field(default_factory=tuple)


NativeGuardrailResponse: TypeAlias = Mapping[str, JsonValue] | Sequence[JsonValue]


class GuardrailResponseFormat(Enum):
    STANDARD = "standard"
    NATIVE = "native"


class ApplyGuardrailRequest(LiteLLMBaseModel):
    guardrail_name: str
    text: str
    input_type: str = "request"
    messages: list[dict[str, object]] | None = None
    metadata: dict[str, object] | None = None
    response_format: GuardrailResponseFormat = GuardrailResponseFormat.STANDARD


class ApplyGuardrailResponse(LiteLLMBaseModel):
    response_text: str


class PatchGuardrailRequest(LiteLLMBaseModel):
    guardrail_name: str | None = None
    litellm_params: BaseLitellmParams | None = None
    guardrail_info: dict[str, object] | None = None
