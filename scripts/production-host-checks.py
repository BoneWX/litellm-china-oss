from __future__ import annotations

import argparse
import itertools
import json
import os
import re
import sys
import tempfile
import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Final, Protocol


class SeedComposeArgs(Protocol):
    source: Path
    target: Path
    state_root: Path
    stack_dir: Path
    archive_dir: Path
    config_source: Path
    static_dir: Path
    static_target: str
    ssl_dir: Path
    models_dir: Path
    callbacks_file: Path
    deploy_backup_dir: Path


class ImportLegacyArgs(Protocol):
    inspect: Path
    runtime: Path
    migrations: Path
    password: Path
    database_host: str | None


class ValidateEnvironmentArgs(Protocol):
    compose: Path
    example: Path
    runtime: Path
    migrations: Path
    password: Path
    compose_file: Path
    stack_dir: Path
    state_root: Path
    archive_dir: Path
    database_host: str | None
    config_source: Path
    callbacks_file: Path


class ValidateEffectiveEnvironmentArgs(Protocol):
    runtime: Path
    compose_json: Path


class InjectUiRoutesArgs(Protocol):
    source: Path
    target: Path


class ValidateNginxArgs(Protocol):
    config: Path
    ssl_root: Path


class ValidateManifestArgs(Protocol):
    manifest: Path
    version: str


class ParsedArgs(argparse.Namespace):
    command: str
    source: Path
    target: Path
    state_root: Path
    stack_dir: Path
    archive_dir: Path
    static_dir: Path
    static_target: str
    ssl_dir: Path
    models_dir: Path
    callbacks_file: Path
    deploy_backup_dir: Path
    inspect: Path
    runtime: Path
    migrations: Path
    password: Path
    database_host: str | None
    compose: Path
    example: Path
    compose_file: Path
    config_source: Path
    compose_json: Path
    config: Path
    ssl_root: Path
    manifest: Path
    version: str


def emit(message: str) -> None:
    sys.stdout.write(message + "\n")


def load_json(path: Path) -> object:
    value: Final[object] = json.loads(path.read_text(encoding="utf-8"))  # pyright: ignore[reportAny]  # json.loads returns Any
    return value


def object_tuple(value: object) -> tuple[object, ...] | None:
    if not isinstance(value, list):
        return None
    result: Final[tuple[object, ...]] = tuple(value)  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]  # runtime JSON values are validated by callers
    return result


def string_mapping(value: object) -> Mapping[str, object] | None:
    if not isinstance(value, dict):
        return None
    mapping: Final[Mapping[str, object]] = MappingProxyType(
        {key: item for key, item in value.items() if isinstance(key, str)}  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]  # JSON object keys are validated here
    )
    return mapping


def parse_env_pair(raw_line: str) -> tuple[str, str] | None:
    line: Final = raw_line.strip()
    if not line or line.startswith("#") or "=" not in line:
        return None
    key, value = line.split("=", 1)
    return key.strip(), value


def parse_env(path: Path) -> Mapping[str, str]:
    pairs: Final = tuple(
        pair
        for raw_line in path.read_text(encoding="utf-8").splitlines()
        if (pair := parse_env_pair(raw_line)) is not None
    )
    return MappingProxyType(dict(pairs))


def write_private(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary: Final = Path(temporary_name)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def render_compose_line(line: str, replacements: Mapping[str, str]) -> str:
    key, separator, value = line.partition("=")
    return f"{key}={replacements.get(key, value)}" if separator else line


def seed_compose(args: SeedComposeArgs) -> int:
    replacements: Final = MappingProxyType(
        {
            "LITELLM_STACK_DIR": str(args.stack_dir),
            "LITELLM_STATE_DIR": str(args.state_root),
            "LITELLM_ARCHIVE_DIR": str(args.archive_dir),
            "LITELLM_CONFIG_FILE": str(args.state_root / "config.yaml"),
            "LITELLM_DEPLOY_CONFIG_SOURCE": str(args.config_source),
            "LITELLM_STATIC_DIR": str(args.static_dir),
            "LITELLM_STATIC_TARGET": args.static_target,
            "LITELLM_SSL_DIR": str(args.ssl_dir),
            "LITELLM_MODELS_DIR": str(args.models_dir),
            "LITELLM_CALLBACKS_FILE": str(args.callbacks_file),
            "LITELLM_DEPLOY_BACKUP_DIR": str(args.deploy_backup_dir),
            "NGINX_CONFIG_FILE": str(args.state_root / "nginx" / "componentized.conf"),
            "PROMETHEUS_CONFIG_FILE": str(args.state_root / "prometheus.yml"),
            "POSTGRES_PASSWORD_FILE": str(args.state_root / "secrets" / "postgres_password"),
        }
    )
    source_lines: Final = tuple(args.source.read_text(encoding="utf-8").splitlines())
    written: Final = frozenset(line.partition("=")[0] for line in source_lines if "=" in line)
    rendered_lines: Final = tuple(render_compose_line(line, replacements) for line in source_lines)
    appended_lines: Final = tuple(f"{key}={value}" for key, value in replacements.items() if key not in written)
    write_private(args.target, "\n".join((*rendered_lines, *appended_lines)) + "\n")
    return 0


def safely_replayable(value: str) -> bool:
    return (
        value != ""
        and value == value.strip()
        and not any(character in value for character in ("\n", "\r", "\x00", "$", "'", '"', "\\", "#"))
    )


def database_url_with_host(value: str, hostname: str) -> str:
    parsed: Final = urllib.parse.urlsplit(value)
    if not parsed.hostname:
        raise ValueError("DATABASE_URL has no hostname")
    userinfo: Final = parsed.netloc.rsplit("@", 1)[0] + "@" if "@" in parsed.netloc else ""
    port: Final = f":{parsed.port}" if parsed.port is not None else ""
    rewritten_netloc: Final = f"{userinfo}{hostname}{port}"
    return urllib.parse.urlunsplit(parsed._replace(netloc=rewritten_netloc))


def split_environment_entry(entry: object) -> tuple[str, str] | None:
    if not isinstance(entry, str) or "=" not in entry:
        return None
    key, value = entry.split("=", 1)
    return key, value


def environment_mapping(entries: tuple[object, ...]) -> Mapping[str, str]:
    pairs: Final = tuple(pair for entry in entries if (pair := split_environment_entry(entry)) is not None)
    return MappingProxyType(dict(pairs))


def import_legacy(args: ImportLegacyArgs) -> int:
    raw: Final = load_json(args.inspect)
    raw_entries: Final = object_tuple(raw)
    if raw_entries is None or not raw_entries:
        emit("Legacy container inspection did not return one container object")
        return 1
    first_container: Final = string_mapping(raw_entries[0])
    if first_container is None:
        emit("Legacy container inspection did not return one container object")
        return 1
    config: Final = string_mapping(first_container.get("Config"))
    if config is None:
        emit("Legacy container inspection does not contain Config")
        return 1
    raw_environment: Final = config.get("Env")
    environment_entries: Final = object_tuple(raw_environment)
    if environment_entries is None:
        emit("Legacy container inspection does not contain Config.Env")
        return 1
    values: Final = environment_mapping(environment_entries)

    denied: Final = frozenset(
        {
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
            "LITELLM_RELEASE_TAG",
            "PROMETHEUS_MULTIPROC_DIR",
            "USE_DDTRACE",
        }
    )
    denied_prefixes: Final = ("CAAS_", "K_", "NODE_", "NPM_", "PIP_", "PRISMA_", "PYTHON_", "UV_")
    selected_before_database_rewrite: Final = MappingProxyType(
        {
            key: value
            for key, value in values.items()
            if key not in denied and not key.startswith(denied_prefixes) and safely_replayable(value)
        }
    )
    database_url_before_rewrite: Final = selected_before_database_rewrite.get("DATABASE_URL", "")
    try:
        database_url: Final = (
            database_url_with_host(database_url_before_rewrite, args.database_host)
            if args.database_host and database_url_before_rewrite
            else database_url_before_rewrite
        )
    except ValueError as error:
        emit(str(error))
        return 1
    selected: Final = (
        selected_before_database_rewrite
        if database_url == database_url_before_rewrite
        else MappingProxyType({**selected_before_database_rewrite, "DATABASE_URL": database_url})
    )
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


def environment_names_in_file(path: Path) -> frozenset[str]:
    if not path.is_file():
        return frozenset()
    try:
        text: Final = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return frozenset()
    return frozenset(
        (
            *re.findall(r"os\.environ/([A-Za-z_][A-Za-z0-9_]*)", text),
            *re.findall(r"""os\.environ\[["']([A-Za-z_][A-Za-z0-9_]*)["']\]""", text),
            *re.findall(r"""os\.getenv\(["']([A-Za-z_][A-Za-z0-9_]*)["']""", text),
        )
    )


def referenced_environment_names(config_source: Path, callbacks_file: Path) -> tuple[str, ...]:
    config_paths: Final = (
        tuple(
            path
            for path in config_source.rglob("*")
            if path.is_file() and path.suffix.lower() in {".yaml", ".yml", ".json", ".py"}
        )
        if config_source.is_dir()
        else (config_source,)
    )
    names: Final = frozenset[str]().union(
        *(environment_names_in_file(path) for path in (*config_paths, callbacks_file))
    )
    return tuple(sorted(names))


def compose_setting_issue(key: str, value: str) -> str | None:
    if not value:
        return f"compose.env is missing or has an empty value for {key}"
    if any(marker in value for marker in ("litellm.example.invalid", "replace-with", "<Your")):
        return f"compose.env still contains a placeholder in {key}"
    return None


def validate_environment(args: ValidateEnvironmentArgs) -> int:
    compose: Final = parse_env(args.compose)
    defaults: Final = parse_env(args.example)
    runtime: Final = parse_env(args.runtime)
    migrations: Final = parse_env(args.migrations)
    compose_issues: Final = tuple(
        issue for key in defaults if (issue := compose_setting_issue(key, compose.get(key, ""))) is not None
    )
    state_issues: Final = (
        (
            (f"LITELLM_STATE_DIR must equal {args.state_root}",)
            if compose.get("LITELLM_STATE_DIR") != str(args.state_root)
            else ()
        )
        + (
            (f"LITELLM_STACK_DIR must equal {args.stack_dir}",)
            if Path(compose.get("LITELLM_STACK_DIR", "")).as_posix() != args.stack_dir.as_posix()
            else ()
        )
        + (
            (f"LITELLM_ARCHIVE_DIR must be {args.archive_dir}",)
            if Path(compose.get("LITELLM_ARCHIVE_DIR", "")).as_posix() != args.archive_dir.as_posix()
            else ()
        )
    )
    runtime_issues: Final = tuple(
        f"runtime.env is missing {key}"
        for key in ("DATABASE_URL", "LITELLM_MASTER_KEY", "LITELLM_SALT_KEY")
        if not runtime.get(key)
    )
    database_issues: Final = (
        ("migrations.env is missing DATABASE_URL",)
        if not migrations.get("DATABASE_URL")
        else (
            ("runtime.env and migrations.env must use the same DATABASE_URL",)
            if runtime.get("DATABASE_URL") != migrations.get("DATABASE_URL")
            else ()
        )
    )

    password: Final = args.password.read_text(encoding="utf-8").rstrip("\r\n")
    password_issues: Final = ("postgres_password secret is empty",) if not password else ()
    database_url: Final = runtime.get("DATABASE_URL", "")
    parsed_database: Final = urllib.parse.urlsplit(database_url)
    host_issues: Final = (
        (f"DATABASE_URL must use host {args.database_host}",)
        if args.database_host and database_url and parsed_database.hostname != args.database_host
        else ()
    )
    password_match_issues: Final = (
        ("postgres_password secret does not match DATABASE_URL",)
        if database_url and password and urllib.parse.unquote(parsed_database.password or "") != password
        else ()
    )

    compose_text: Final = args.compose_file.read_text(encoding="utf-8")
    available: Final = frozenset(runtime).union(
        compose,
        re.findall(r"\$\{([A-Z_][A-Z0-9_]*)", compose_text),
        re.findall(r"^\s+([A-Z_][A-Z0-9_]+):", compose_text, flags=re.MULTILINE),
    )
    reference_issues: Final = tuple(
        f"Configuration references {key}, but no runtime.env or compose.env value provides it"
        for key in referenced_environment_names(args.config_source, args.callbacks_file)
        if key not in available
    )
    issues: Final = (
        *compose_issues,
        *state_issues,
        *runtime_issues,
        *database_issues,
        *password_issues,
        *host_issues,
        *password_match_issues,
        *reference_issues,
    )

    for issue in issues:
        emit(issue)
    return 0


def compose_environment(path: Path) -> Mapping[str, str]:
    document: Final = load_json(path)
    document_mapping: Final = string_mapping(document)
    if document_mapping is None:
        raise ValueError("Compose configuration is not a JSON object")
    services: Final = string_mapping(document_mapping.get("services"))
    if services is None:
        raise ValueError("Compose configuration does not contain services")
    litellm: Final = string_mapping(services.get("litellm"))
    if litellm is None:
        raise ValueError("Compose configuration does not contain services.litellm")
    raw_environment: Final = litellm.get("environment")
    environment_mapping_value: Final = string_mapping(raw_environment)
    if environment_mapping_value is not None:
        return MappingProxyType(
            {str(key): "" if value is None else str(value) for key, value in environment_mapping_value.items()}
        )
    environment_entries: Final = object_tuple(raw_environment)
    if environment_entries is not None:
        return environment_mapping(environment_entries)
    raise ValueError("Compose configuration does not contain a supported litellm environment")


def validate_effective_environment(args: ValidateEffectiveEnvironmentArgs) -> int:
    runtime: Final = parse_env(args.runtime)
    effective: Final = compose_environment(args.compose_json)
    issues: Final = tuple(
        f"Resolved Compose environment overrides imported {key}"
        for key, value in runtime.items()
        if effective.get(key) != value
    )
    for issue in issues:
        emit(issue)
    return 1 if issues else 0


def inject_ui_routes(args: InjectUiRoutesArgs) -> int:
    source: Final = args.source.read_text(encoding="utf-8")
    if "proxy_pass http://ui:3000" in source and "location = /ui" in source:
        write_private(args.target, source)
        return 0
    ui_routes: Final = """    location = /ui {
        proxy_pass http://ui:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location ^~ /ui/ {
        proxy_pass http://ui:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    location ^~ /litellm-asset-prefix/ {
        proxy_pass http://ui:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
    }

    location ^~ /_next/ {
        proxy_pass http://ui:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
    }

    location ^~ /assets/ {
        proxy_pass http://ui:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
    }

    location = /favicon.ico {
        proxy_pass http://ui:3000;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
    }

"""
    root_locations: Final = re.compile(r"(?m)^    location\s+/\s*\{")
    if not root_locations.search(source):
        emit("Legacy Nginx configuration does not contain a root location")
        return 1
    rendered: Final = root_locations.sub(ui_routes + r"\g<0>", source)
    write_private(args.target, rendered)
    return 0


def nginx_certificate_issue(directive: str, mounted: Path, ssl_root: Path) -> str | None:
    try:
        relative: Final = mounted.relative_to(Path("/etc/nginx/ssl"))
    except ValueError:
        return f"Nginx {directive} must be below /etc/nginx/ssl"
    return None if (ssl_root / relative).is_file() else f"Nginx certificate file not found: {ssl_root / relative}"


def validate_nginx(args: ValidateNginxArgs) -> int:
    text: Final = args.config.read_text(encoding="utf-8")
    content_issues: Final = (
        (
            ("Nginx config still contains example domain or placeholder certificate paths",)
            if "litellm.example.invalid" in text or "replace-with" in text
            else ()
        )
        + (
            ("Nginx config does not route application traffic to litellm:4000",)
            if "proxy_pass http://litellm:4000" not in text
            else ()
        )
        + (("Nginx config does not route UI traffic to ui:3000",) if "proxy_pass http://ui:3000" not in text else ())
    )
    certificate_matches: Final = tuple(
        itertools.chain.from_iterable(
            (
                (directive, match.group(1))
                for match in re.finditer(rf"^\s*{directive}\s+([^;]+);", text, flags=re.MULTILINE)
            )
            for directive in ("ssl_certificate", "ssl_certificate_key")
        )
    )
    certificate_issues: Final = tuple(
        issue
        for directive, match in certificate_matches
        if (issue := nginx_certificate_issue(directive, Path(match), args.ssl_root)) is not None
    )
    issues: Final = (*content_issues, *certificate_issues)
    for issue in issues:
        emit(issue)
    return 0


def validate_manifest(args: ValidateManifestArgs) -> int:
    manifest: Final = string_mapping(load_json(args.manifest))
    return 0 if manifest is not None and manifest.get("version") == args.version else 1


def parse_args() -> ParsedArgs:
    parser: Final = argparse.ArgumentParser()
    commands: Final = parser.add_subparsers(dest="command", required=True)

    seed: Final = commands.add_parser("seed-compose")
    seed.add_argument("--source", type=Path, required=True)
    seed.add_argument("--target", type=Path, required=True)
    seed.add_argument("--state-root", type=Path, required=True)
    seed.add_argument("--stack-dir", type=Path, required=True)
    seed.add_argument("--archive-dir", type=Path, required=True)
    seed.add_argument("--config-source", type=Path, required=True)
    seed.add_argument("--static-dir", type=Path, required=True)
    seed.add_argument("--static-target", required=True)
    seed.add_argument("--ssl-dir", type=Path, required=True)
    seed.add_argument("--models-dir", type=Path, required=True)
    seed.add_argument("--callbacks-file", type=Path, required=True)
    seed.add_argument("--deploy-backup-dir", type=Path, required=True)

    legacy: Final = commands.add_parser("import-legacy")
    legacy.add_argument("--inspect", type=Path, required=True)
    legacy.add_argument("--runtime", type=Path, required=True)
    legacy.add_argument("--migrations", type=Path, required=True)
    legacy.add_argument("--password", type=Path, required=True)
    legacy.add_argument("--database-host")

    validate_env: Final = commands.add_parser("validate-env")
    validate_env.add_argument("--compose", type=Path, required=True)
    validate_env.add_argument("--example", type=Path, required=True)
    validate_env.add_argument("--runtime", type=Path, required=True)
    validate_env.add_argument("--migrations", type=Path, required=True)
    validate_env.add_argument("--password", type=Path, required=True)
    validate_env.add_argument("--compose-file", type=Path, required=True)
    validate_env.add_argument("--stack-dir", type=Path, required=True)
    validate_env.add_argument("--state-root", type=Path, required=True)
    validate_env.add_argument("--archive-dir", type=Path, required=True)
    validate_env.add_argument("--database-host")
    validate_env.add_argument("--config-source", type=Path, required=True)
    validate_env.add_argument("--callbacks-file", type=Path, required=True)

    effective_env: Final = commands.add_parser("validate-effective-env")
    effective_env.add_argument("--runtime", type=Path, required=True)
    effective_env.add_argument("--compose-json", type=Path, required=True)

    nginx_routes: Final = commands.add_parser("inject-ui-routes")
    nginx_routes.add_argument("--source", type=Path, required=True)
    nginx_routes.add_argument("--target", type=Path, required=True)

    nginx: Final = commands.add_parser("validate-nginx")
    nginx.add_argument("--config", type=Path, required=True)
    nginx.add_argument("--ssl-root", type=Path, required=True)

    manifest: Final = commands.add_parser("validate-manifest")
    manifest.add_argument("--manifest", type=Path, required=True)
    manifest.add_argument("--version", required=True)
    return parser.parse_args(namespace=ParsedArgs())


def main() -> int:
    args: Final = parse_args()
    match args.command:
        case "seed-compose":
            return seed_compose(args)
        case "import-legacy":
            return import_legacy(args)
        case "validate-env":
            return validate_environment(args)
        case "validate-effective-env":
            return validate_effective_environment(args)
        case "inject-ui-routes":
            return inject_ui_routes(args)
        case "validate-nginx":
            return validate_nginx(args)
        case "validate-manifest":
            return validate_manifest(args)
        case _:
            raise AssertionError(f"Unsupported command: {args.command}")


if __name__ == "__main__":
    sys.exit(main())
