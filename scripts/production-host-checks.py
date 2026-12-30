from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path
from typing import Final


def emit(message: str) -> None:
    sys.stdout.write(message + "\n")


def parse_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value
    return values


def write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def seed_compose(args: argparse.Namespace) -> int:
    replacements: Final = {
        "LITELLM_STACK_DIR": str(args.stack_dir),
        "LITELLM_STATE_DIR": str(args.state_root),
        "LITELLM_ARCHIVE_DIR": str(args.archive_dir),
        "LITELLM_CONFIG_FILE": str(args.state_root / "config.yaml"),
        "NGINX_CONFIG_FILE": str(args.state_root / "nginx" / "componentized.conf"),
        "PROMETHEUS_CONFIG_FILE": str(args.state_root / "prometheus.yml"),
        "POSTGRES_PASSWORD_FILE": str(args.state_root / "secrets" / "postgres_password"),
    }
    lines: list[str] = []
    for line in args.source.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.partition("=")
        lines.append(f"{key}={replacements.get(key, value)}" if separator else line)
    write_private(args.target, "\n".join(lines) + "\n")
    return 0


def safely_replayable(value: str) -> bool:
    return (
        value != ""
        and value == value.strip()
        and not any(character in value for character in ("\n", "\r", "\x00", "$", "'", '"', "\\", "#"))
    )


def import_legacy(args: argparse.Namespace) -> int:
    raw = json.loads(args.inspect.read_text(encoding="utf-8"))
    if not isinstance(raw, list) or not raw or not isinstance(raw[0], dict):
        emit("Legacy container inspection did not return one container object")
        return 1
    config = raw[0].get("Config")
    if not isinstance(config, dict):
        emit("Legacy container inspection does not contain Config")
        return 1
    raw_environment = config.get("Env")
    if not isinstance(raw_environment, list):
        emit("Legacy container inspection does not contain Config.Env")
        return 1
    values: dict[str, str] = {}
    for entry in raw_environment:
        if isinstance(entry, str) and "=" in entry:
            key, value = entry.split("=", 1)
            values[key] = value

    denied: Final = {
        "PATH",
        "HOME",
        "HOSTNAME",
        "LANG",
        "TZ",
        "GPG_KEY",
        "PYTHONPATH",
        "PYTHONUNBUFFERED",
        "PYTHONDONTWRITEBYTECODE",
        "CONFIG_FILE_PATH",
        "LITELLM_UI_ENABLED",
        "LITELLM_LOCAL_MODEL_COST_MAP",
        "PROMETHEUS_MULTIPROC_DIR",
        "USE_DDTRACE",
    }
    denied_prefixes: Final = ("CAAS_", "K_", "NODE_", "NPM_", "PIP_", "PRISMA_", "PYTHON_", "UV_")
    selected: Final = {
        key: value
        for key, value in values.items()
        if key not in denied and not key.startswith(denied_prefixes) and safely_replayable(value)
    }
    skipped: Final = tuple(
        sorted(
            key
            for key, value in values.items()
            if key not in denied and not key.startswith(denied_prefixes) and not safely_replayable(value)
        )
    )

    if not args.runtime.exists():
        write_private(
            args.runtime,
            "".join(f"{key}={selected[key]}\n" for key in sorted(selected)),
        )
        emit(f"created {args.runtime}")

    database_url: Final = selected.get("DATABASE_URL", "")
    if not args.migrations.exists() and database_url:
        write_private(args.migrations, f"DATABASE_URL={database_url}\n")
        emit(f"created {args.migrations}")

    if not args.password.exists() and database_url:
        parsed: Final = urllib.parse.urlsplit(database_url)
        password: Final = urllib.parse.unquote(parsed.password or "")
        if password and safely_replayable(password):
            write_private(args.password, password + "\n")
            emit(f"created {args.password}")

    if skipped:
        emit("legacy variables requiring manual review: " + ", ".join(skipped))
    return 0


def referenced_environment_names(stack_dir: Path) -> tuple[str, ...]:
    names: set[str] = set()
    for path in (stack_dir / "green").rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".yaml", ".yml", ".json", ".py"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        names.update(re.findall(r"os\.environ/([A-Za-z_][A-Za-z0-9_]*)", text))
        names.update(re.findall(r"""os\.environ\[["']([A-Za-z_][A-Za-z0-9_]*)["']\]""", text))
        names.update(re.findall(r"""os\.getenv\(["']([A-Za-z_][A-Za-z0-9_]*)["']""", text))
    callback: Final = stack_dir / "custom_callbacks.py"
    if callback.is_file():
        text = callback.read_text(encoding="utf-8")
        names.update(re.findall(r"""os\.environ\[["']([A-Za-z_][A-Za-z0-9_]*)["']\]""", text))
        names.update(re.findall(r"""os\.getenv\(["']([A-Za-z_][A-Za-z0-9_]*)["']""", text))
    return tuple(sorted(names))


def validate_environment(args: argparse.Namespace) -> int:
    compose: Final = parse_env(args.compose)
    defaults: Final = parse_env(args.example)
    runtime: Final = parse_env(args.runtime)
    migrations: Final = parse_env(args.migrations)
    issues: list[str] = []

    for key in defaults:
        value = compose.get(key, "")
        if not value:
            issues.append(f"compose.env is missing or has an empty value for {key}")
        elif any(marker in value for marker in ("litellm.example.invalid", "replace-with", "<Your")):
            issues.append(f"compose.env still contains a placeholder in {key}")

    if compose.get("LITELLM_STATE_DIR") != str(args.state_root):
        issues.append(f"LITELLM_STATE_DIR must equal {args.state_root}")
    if Path(compose.get("LITELLM_STACK_DIR", "")).as_posix() != args.stack_dir.as_posix():
        issues.append(f"LITELLM_STACK_DIR must equal {args.stack_dir}")
    if Path(compose.get("LITELLM_ARCHIVE_DIR", "")).as_posix() != args.archive_dir.as_posix():
        issues.append(f"LITELLM_ARCHIVE_DIR must be {args.archive_dir}")

    for key in ("DATABASE_URL", "LITELLM_MASTER_KEY", "LITELLM_SALT_KEY"):
        if not runtime.get(key):
            issues.append(f"runtime.env is missing {key}")
    if not migrations.get("DATABASE_URL"):
        issues.append("migrations.env is missing DATABASE_URL")
    elif runtime.get("DATABASE_URL") != migrations.get("DATABASE_URL"):
        issues.append("runtime.env and migrations.env must use the same DATABASE_URL")

    password: Final = args.password.read_text(encoding="utf-8").rstrip("\r\n")
    if not password:
        issues.append("postgres_password secret is empty")
    database_url: Final = runtime.get("DATABASE_URL", "")
    if database_url and password:
        parsed: Final = urllib.parse.urlsplit(database_url)
        if urllib.parse.unquote(parsed.password or "") != password:
            issues.append("postgres_password secret does not match DATABASE_URL")

    compose_text: Final = args.compose_file.read_text(encoding="utf-8")
    available: Final = (
        set(runtime)
        | set(compose)
        | set(re.findall(r"\$\{([A-Z_][A-Z0-9_]*)", compose_text))
        | set(re.findall(r"^\s+([A-Z_][A-Z0-9_]+):", compose_text, flags=re.MULTILINE))
    )
    for key in referenced_environment_names(args.stack_dir):
        if key not in available:
            issues.append(f"Configuration references {key}, but no runtime.env or compose.env value provides it")

    for issue in issues:
        emit(issue)
    return 0


def validate_nginx(args: argparse.Namespace) -> int:
    text: Final = args.config.read_text(encoding="utf-8")
    issues: list[str] = []
    if "litellm.example.invalid" in text or "replace-with" in text:
        issues.append("Nginx config still contains example domain or placeholder certificate paths")
    if "proxy_pass http://litellm:4000" not in text:
        issues.append("Nginx config does not route application traffic to litellm:4000")
    if "proxy_pass http://ui:3000" not in text:
        issues.append("Nginx config does not route UI traffic to ui:3000")
    for directive in ("ssl_certificate", "ssl_certificate_key"):
        for match in re.findall(rf"^\s*{directive}\s+([^;]+);", text, flags=re.MULTILINE):
            mounted: Final = Path(match.strip())
            try:
                relative = mounted.relative_to(Path("/etc/nginx/ssl"))
            except ValueError:
                issues.append(f"Nginx {directive} must be below /etc/nginx/ssl")
                continue
            if not (args.ssl_root / relative).is_file():
                issues.append(f"Nginx certificate file not found: {args.ssl_root / relative}")
    for issue in issues:
        emit(issue)
    return 0


def validate_manifest(args: argparse.Namespace) -> int:
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    return 0 if isinstance(manifest, dict) and manifest.get("version") == args.version else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)

    seed = commands.add_parser("seed-compose")
    seed.add_argument("--source", type=Path, required=True)
    seed.add_argument("--target", type=Path, required=True)
    seed.add_argument("--state-root", type=Path, required=True)
    seed.add_argument("--stack-dir", type=Path, required=True)
    seed.add_argument("--archive-dir", type=Path, required=True)
    seed.set_defaults(handler=seed_compose)

    legacy = commands.add_parser("import-legacy")
    legacy.add_argument("--inspect", type=Path, required=True)
    legacy.add_argument("--runtime", type=Path, required=True)
    legacy.add_argument("--migrations", type=Path, required=True)
    legacy.add_argument("--password", type=Path, required=True)
    legacy.set_defaults(handler=import_legacy)

    validate_env = commands.add_parser("validate-env")
    validate_env.add_argument("--compose", type=Path, required=True)
    validate_env.add_argument("--example", type=Path, required=True)
    validate_env.add_argument("--runtime", type=Path, required=True)
    validate_env.add_argument("--migrations", type=Path, required=True)
    validate_env.add_argument("--password", type=Path, required=True)
    validate_env.add_argument("--compose-file", type=Path, required=True)
    validate_env.add_argument("--stack-dir", type=Path, required=True)
    validate_env.add_argument("--state-root", type=Path, required=True)
    validate_env.add_argument("--archive-dir", type=Path, required=True)
    validate_env.set_defaults(handler=validate_environment)

    nginx = commands.add_parser("validate-nginx")
    nginx.add_argument("--config", type=Path, required=True)
    nginx.add_argument("--ssl-root", type=Path, required=True)
    nginx.set_defaults(handler=validate_nginx)

    manifest = commands.add_parser("validate-manifest")
    manifest.add_argument("--manifest", type=Path, required=True)
    manifest.add_argument("--version", required=True)
    manifest.set_defaults(handler=validate_manifest)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return int(args.handler(args))


if __name__ == "__main__":
    sys.exit(main())
