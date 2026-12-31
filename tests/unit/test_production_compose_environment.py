from pathlib import Path
from typing import Final

import yaml

_ROOT: Final = Path(__file__).resolve().parents[2]
_COMPOSE_FILE: Final = _ROOT / "docker" / "production" / "docker-compose.yml"


def test_runtime_env_ocr_settings_are_not_overridden_by_compose_environment() -> None:
    compose: Final = yaml.safe_load(_COMPOSE_FILE.read_text())
    environment: Final = compose["services"]["litellm"]["environment"]
    overridden_runtime_keys: Final = tuple(
        key for key in environment if key == "ENABLE_OCR_ADAPTER" or key.startswith("OCR_")
    )

    assert overridden_runtime_keys == ()
