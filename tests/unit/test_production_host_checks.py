from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from types import MappingProxyType
from typing import Final, Protocol, cast

_ROOT: Final = Path(__file__).resolve().parents[2]
_SCRIPT: Final = _ROOT / "scripts" / "production-host-checks.py"


class _ScriptModule(Protocol):
    def seed_compose(self, args: object) -> int: ...

    def import_legacy(self, args: object) -> int: ...

    def validate_effective_environment(self, args: object) -> int: ...

    def inject_ui_routes(self, args: object) -> int: ...


def _load_script() -> _ScriptModule:
    spec: Final = importlib.util.spec_from_file_location("production_host_checks", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module: Final = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return cast(_ScriptModule, module)  # cast-ok: dynamically loaded script exposes the tested handlers


def test_legacy_import_rewrites_database_host_without_changing_credentials(tmp_path: Path) -> None:
    module: Final = _load_script()
    inspect: Final = tmp_path / "inspect.json"
    runtime: Final = tmp_path / "runtime.env"
    migrations: Final = tmp_path / "migrations.env"
    password: Final = tmp_path / "password"
    database_url: Final = "postgresql://llmproxy:p%40ss@db:5432/litellm?sslmode=disable"
    inspect.write_text(
        json.dumps(
            [
                {
                    "Config": {
                        "Env": [
                            "PATH=/usr/local/bin",
                            f"DATABASE_URL={database_url}",
                            "OCR_TARGET_MODELS=vision-model",
                        ]
                    }
                }
            ]
        ),
        encoding="utf-8",
    )

    result: Final = module.import_legacy(
        argparse.Namespace(
            inspect=inspect,
            runtime=runtime,
            migrations=migrations,
            password=password,
            database_host="postgres",
        )
    )

    expected_database_url: Final = "postgresql://llmproxy:p%40ss@postgres:5432/litellm?sslmode=disable"
    assert result == 0
    assert f"DATABASE_URL={expected_database_url}\n" in runtime.read_text(encoding="utf-8")
    assert migrations.read_text(encoding="utf-8") == f"DATABASE_URL={expected_database_url}\n"
    assert password.read_text(encoding="utf-8") == "p@ss\n"
    assert "OCR_TARGET_MODELS=vision-model\n" in runtime.read_text(encoding="utf-8")
    assert "PATH=" not in runtime.read_text(encoding="utf-8")


def test_effective_environment_rejects_compose_override(tmp_path: Path) -> None:
    module: Final = _load_script()
    runtime: Final = tmp_path / "runtime.env"
    compose: Final = tmp_path / "compose.json"
    runtime.write_text("OCR_TARGET_MODELS=vision-model\n", encoding="utf-8")
    compose.write_text(
        json.dumps({"services": {"litellm": {"environment": {"OCR_TARGET_MODELS": ""}}}}),
        encoding="utf-8",
    )

    output: Final = io.StringIO()
    with contextlib.redirect_stdout(output):
        result: Final = module.validate_effective_environment(argparse.Namespace(runtime=runtime, compose_json=compose))

    assert result == 1
    assert "OCR_TARGET_MODELS" in output.getvalue()


def test_seed_compose_preserves_existing_settings_and_records_internal_config_source(tmp_path: Path) -> None:
    module: Final = _load_script()
    source: Final = tmp_path / "existing.env"
    target: Final = tmp_path / "compose.env"
    state_root: Final = tmp_path / "state"
    stack_dir: Final = tmp_path / "stack"
    archive_dir: Final = tmp_path / "archive"
    config_source: Final = stack_dir / "config.yaml"
    static_dir: Final = tmp_path / "static"
    ssl_dir: Final = stack_dir / "ssl"
    models_dir: Final = state_root / "empty-models"
    callbacks_file: Final = stack_dir / "custom_callbacks.py"
    deploy_backup_dir: Final = tmp_path / "backups"
    source.write_text("CUSTOM_SETTING=keep\nLITELLM_STATE_DIR=/old/state\n", encoding="utf-8")

    result: Final = module.seed_compose(
        argparse.Namespace(
            source=source,
            target=target,
            state_root=state_root,
            stack_dir=stack_dir,
            archive_dir=archive_dir,
            config_source=config_source,
            static_dir=static_dir,
            static_target="/var/www/codex-deploy",
            ssl_dir=ssl_dir,
            models_dir=models_dir,
            callbacks_file=callbacks_file,
            deploy_backup_dir=deploy_backup_dir,
        )
    )

    rendered: Final = target.read_text(encoding="utf-8")
    assert result == 0
    assert "CUSTOM_SETTING=keep\n" in rendered
    assert f"LITELLM_STATE_DIR={state_root}\n" in rendered
    assert f"LITELLM_DEPLOY_CONFIG_SOURCE={config_source}\n" in rendered
    assert f"LITELLM_DEPLOY_BACKUP_DIR={deploy_backup_dir}\n" in rendered


def test_internal_nginx_route_injection_preserves_existing_routes(tmp_path: Path) -> None:
    module: Final = _load_script()
    source: Final = tmp_path / "legacy.conf"
    target: Final = tmp_path / "componentized.conf"
    source.write_text(
        """server {
    server_name example.internal;
    location /mcp/ {
        proxy_pass http://litellm:4000/mcp/;
    }
    location = /codex-deploy/models.json {
        root /var/www;
    }
    location / {
        proxy_pass http://litellm:4000;
    }
}
""",
        encoding="utf-8",
    )

    result: Final = module.inject_ui_routes(argparse.Namespace(source=source, target=target))

    rendered: Final = target.read_text(encoding="utf-8")
    assert result == 0
    assert rendered.count("proxy_pass http://ui:3000") == 6
    assert rendered.index("location = /ui") < rendered.index("location / {")
    assert "proxy_pass http://litellm:4000/mcp/" in rendered
    assert "location = /codex-deploy/models.json" in rendered
    assert "root /var/www;" in rendered


@unittest.skipIf(os.name == "nt", "requires a POSIX bash environment")
def test_deploy_uses_config_source_from_compose_env(tmp_path: Path) -> None:
    deployment: Final = tmp_path / "deployment"
    state_root: Final = tmp_path / "state"
    release_root: Final = tmp_path / "releases"
    release_dir: Final = release_root / "v-test"
    archive_dir: Final = tmp_path / "archive"
    stack_dir: Final = tmp_path / "stack"
    config_source: Final = stack_dir / "config.yaml"
    compose_env: Final = state_root / "compose.env"
    compose_file: Final = deployment / "docker-compose.yml"
    deployment.mkdir()
    release_dir.mkdir(parents=True)
    archive_dir.mkdir()
    stack_dir.mkdir()
    config_source.write_text("model_list: []\n", encoding="utf-8")
    compose_file.write_text("services: {}\n", encoding="utf-8")
    compose_env.parent.mkdir()
    compose_env.write_text(f"LITELLM_DEPLOY_CONFIG_SOURCE={config_source}\n", encoding="utf-8")
    shutil.copy2(_ROOT / "scripts" / "deploy-production.sh", deployment / "deploy-production.sh")
    shutil.copy2(_ROOT / "scripts" / "render-production-config.py", deployment / "render-production-config.py")
    (release_dir / "litellm-images-v-test.tar").write_bytes(b"not-an-image")
    (release_dir / "litellm-images-v-test.tar.sha256").write_text(
        "0000000000000000000000000000000000000000000000000000000000000000  litellm-images-v-test.tar\n",
        encoding="utf-8",
    )
    (release_dir / "release.json").write_text("{}", encoding="utf-8")
    environment: Final = MappingProxyType(
        {
            **os.environ,
            "LITELLM_STATE_ROOT": str(state_root),
            "LITELLM_RELEASE_ROOT": str(release_root),
            "LITELLM_COMPOSE_ENV": str(compose_env),
            "LITELLM_COMPOSE_FILE": str(compose_file),
            "LITELLM_ARCHIVE_DIR": str(archive_dir),
            "LITELLM_STACK_DIR": str(stack_dir),
            "LITELLM_BACKUP_DIR": str(tmp_path / "backups"),
        }
    )

    result: Final = subprocess.run(
        ["bash", str(deployment / "deploy-production.sh"), "v-test"],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    rendered: Final = (state_root / "config.yaml").read_text(encoding="utf-8")
    assert result.returncode != 0
    assert "use_x_forwarded_for: true" in rendered
    assert "mcp_trusted_proxy_ranges:" in rendered


@unittest.skipIf(os.name == "nt", "requires a POSIX bash environment")
def test_first_cutover_restores_all_legacy_containers_when_deploy_fails(tmp_path: Path) -> None:
    first_cutover: Final = tmp_path / "first-cutover-production.sh"
    deploy: Final = tmp_path / "deploy-production.sh"
    fake_bin: Final = tmp_path / "bin"
    docker_marker: Final = tmp_path / "legacy-stopped"
    docker_log: Final = tmp_path / "docker.log"
    fake_bin.mkdir()
    shutil.copy2(_ROOT / "scripts" / "first-cutover-production.sh", first_cutover)
    deploy.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8")
    deploy.chmod(0o755)
    docker: Final = fake_bin / "docker"
    docker.write_text(
        f"""#!/usr/bin/env bash
printf '%s\\n' "$*" >> "{docker_log}"
case "$*" in
    *"ps -aq --filter label=com.docker.compose.project=litellm-components"*)
        if [[ -f "{docker_marker}" ]]; then
            printf '%s\\n' new-container
        fi
        ;;
    *"ps -q --filter label=com.docker.compose.project=litellm-offline"*)
        printf '%s\\n' old-one old-two
        ;;
    stop*)
        touch "{docker_marker}"
        ;;
esac
""",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    environment: Final = MappingProxyType(
        {
            **os.environ,
            "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        }
    )

    result: Final = subprocess.run(
        ["bash", str(first_cutover), "v-test"],
        check=False,
        capture_output=True,
        text=True,
        env=environment,
    )

    calls: Final = tuple(docker_log.read_text(encoding="utf-8").splitlines())
    assert result.returncode != 0
    assert any(line.startswith("stop old-one old-two") for line in calls)
    assert any(line.startswith("rm -f new-container") for line in calls)
    assert any(line.startswith("start old-one old-two") for line in calls)
    assert not any("down" in line and "-v" in line for line in calls)
