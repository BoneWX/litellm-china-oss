from typing import Final, Literal, TypedDict

from pydantic import Field

from .base import GuardrailConfigModel

SECRET_TYPE_OPTIONS: Final[tuple[str, ...]] = (
    "private_key",
    "aws_access_key",
    "github_token",
    "google_api_key",
    "stripe_secret_key",
    "slack_token",
    "generic_password",
)

DEFAULT_SECRET_TYPES: Final[tuple[str, ...]] = (
    "private_key",
    "aws_access_key",
    "github_token",
    "google_api_key",
    "stripe_secret_key",
    "slack_token",
)


class SecretRedactionFinding(TypedDict, total=False):
    kind: str
    location: str
    action: Literal["redact", "block"]


class SecretRedactionGuardrailConfigModel(GuardrailConfigModel):
    secret_redaction_action: Literal["redact", "block"] = Field(
        default="redact",
        description="Replace detected secrets with a safe marker, or block the request.",
    )
    secret_types: list[str] = Field(
        default_factory=lambda: list(DEFAULT_SECRET_TYPES),
        description="Secret formats to detect. Generic password detection is opt-in.",
        json_schema_extra={"ui_type": "multiselect", "options": list(SECRET_TYPE_OPTIONS)},
    )

    @staticmethod
    def ui_friendly_name() -> str:
        return "Secret Redaction"
