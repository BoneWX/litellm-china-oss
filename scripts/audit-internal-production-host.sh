#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

legacy_container="litellm-offline-litellm-1"
db_container="litellm_db"
version=""

usage() {
    printf 'Usage: %s [--legacy-container NAME] [--db-container NAME] [--version VERSION]\n' "$0" >&2
    exit 2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --legacy-container)
            [[ $# -ge 2 ]] || usage
            legacy_container="$2"
            shift 2
            ;;
        --db-container)
            [[ $# -ge 2 ]] || usage
            db_container="$2"
            shift 2
            ;;
        --version)
            [[ $# -ge 2 ]] || usage
            version="$2"
            shift 2
            ;;
        *)
            usage
            ;;
    esac
done

state_root="${LITELLM_STATE_ROOT:-$HOME/litellm-production}"
release_root="${LITELLM_RELEASE_ROOT:-$HOME/litellm-releases}"
stack_dir="${LITELLM_STACK_DIR:-/opt/litellm/litellm-offline}"
archive_dir="${LITELLM_ARCHIVE_DIR:-/opt/litellm/backups}"
archive_cleanup_dir="$archive_dir/cleanup"
runtime_uid="${LITELLM_RUNTIME_UID:-65532}"
archive_group="${LITELLM_ARCHIVE_GROUP:-nas-sync}"

passes=0
warnings=0
blockers=0
skipped=0
root_skipped=0

section() {
    printf '\n[%s]\n' "$*"
}

pass() {
    printf 'PASS  %s\n' "$*"
    passes=$((passes + 1))
}

warn() {
    printf 'WARN  %s\n' "$*"
    warnings=$((warnings + 1))
}

block() {
    printf 'BLOCK %s\n' "$*"
    blockers=$((blockers + 1))
}

skip() {
    printf 'SKIP  %s\n' "$*"
    skipped=$((skipped + 1))
}

section "Host"
printf 'host=%s user=%s uid=%s arch=%s time=%s\n' \
    "$(hostname)" "$(id -un)" "$(id -u)" "$(uname -m)" "$(date -Is)"
df -h / "$HOME" /opt/litellm /var/lib/docker /var/lib/containerd /data 2>/dev/null || true
df -i / "$HOME" /opt/litellm /var/lib/docker /var/lib/containerd /data 2>/dev/null || true
if findmnt -T /data >/dev/null 2>&1; then
    findmnt -T /data -o TARGET,SOURCE,FSTYPE,OPTIONS
fi

case "$(uname -m)" in
    x86_64|amd64)
        pass "Host architecture is x86_64"
        ;;
    *)
        block "Host architecture is $(uname -m), expected x86_64"
        ;;
esac

section "Required commands"
for command_name in docker python3 sha256sum stat find grep awk ss findmnt systemctl; do
    if command -v "$command_name" >/dev/null 2>&1; then
        pass "Command available: $command_name"
    else
        block "Required command not found: $command_name"
    fi
done

section "Docker"
if docker info >/dev/null 2>&1; then
    pass "Docker daemon is accessible to $(id -un)"
    printf 'docker_version=%s\n' "$(docker version --format '{{.Server.Version}}')"
    docker_root="$(docker info --format '{{.DockerRootDir}}')"
    printf 'docker_root=%s\n' "$docker_root"
    if [[ "$docker_root" == /data/* ]]; then
        pass "Docker data root is on /data"
    elif [[ -d /data ]]; then
        warn "Docker data root remains outside /data: $docker_root"
    fi
    architecture="$(docker info --format '{{.Architecture}}')"
    case "$architecture" in
        x86_64|amd64)
            pass "Docker reports x86_64 architecture"
            ;;
        *)
            block "Docker reports unsupported architecture: $architecture"
            ;;
    esac
else
    block "Docker daemon is not accessible to $(id -un)"
fi

if compose_version="$(docker compose version 2>/dev/null)"; then
    printf 'compose_version=%s\n' "$compose_version"
    pass "Docker Compose v2 is available"
else
    block "Docker Compose v2 is not available"
fi

section "Containerd"
if command -v containerd >/dev/null 2>&1; then
    containerd_config="$(containerd config dump 2>/dev/null || true)"
    containerd_root="$(printf '%s\n' "$containerd_config" | awk -F" = " '$1 == "root" {gsub(/\047/, "", $2); print $2; exit}')"
    containerd_state="$(printf '%s\n' "$containerd_config" | awk -F" = " '$1 == "state" {gsub(/\047/, "", $2); print $2; exit}')"
    printf 'containerd_root=%s containerd_state=%s\n' "$containerd_root" "$containerd_state"
    if [[ "$containerd_root" == /data/* ]]; then
        pass "Containerd root is on /data"
    elif [[ -d /data ]]; then
        warn "Containerd root remains outside /data: $containerd_root"
    fi
else
    warn "Containerd command not found"
fi

printf '\nCurrent containers:\n'
docker ps --format '{{.Names}}|{{.Image}}|{{.Status}}|{{.Ports}}' 2>/dev/null || true

legacy_running="$(docker ps -q --filter label=com.docker.compose.project=litellm-offline | wc -l)"
componentized_running="$(docker ps -q --filter label=com.docker.compose.project=litellm-components | wc -l)"
printf 'legacy_project_running=%s componentized_project_running=%s\n' \
    "$legacy_running" "$componentized_running"
if [[ "$componentized_running" != "0" ]]; then
    warn "The componentized Compose project is already running on this host"
fi

printf '\nDocker storage:\n'
docker system df 2>/dev/null || true

section "External volumes and base images"
for volume_name in litellm_postgres_data litellm-offline_prometheus_data; do
    if docker volume inspect "$volume_name" >/dev/null 2>&1; then
        pass "External volume exists: $volume_name"
    else
        block "Required external volume is missing: $volume_name"
    fi
done

for image_name in \
    nginx-litellm:1.27.5-alpine \
    ocr-adapter:rapidocr \
    postgres-litellm:18.1 \
    prometheus-litellm:v3.5.0
do
    if docker image inspect "$image_name" >/dev/null 2>&1; then
        pass "Local image exists: $image_name"
    else
        block "Required local image is missing: $image_name"
    fi
done

section "Legacy LiteLLM container"
if docker inspect "$legacy_container" >/dev/null 2>&1; then
    legacy_image="$(docker inspect --format '{{.Config.Image}}' "$legacy_container")"
    legacy_health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$legacy_container")"
    printf 'container=%s image=%s state=%s\n' "$legacy_container" "$legacy_image" "$legacy_health"
    if [[ "$legacy_health" == healthy ]]; then
        pass "Legacy LiteLLM container is healthy"
    else
        warn "Legacy LiteLLM container state is $legacy_health"
    fi

    printf '\nLegacy environment classification:\n'
    if env_report="$(
        python3 - "$legacy_container" <<'PY'
import json
import subprocess
import sys
import urllib.parse

denied = {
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
denied_prefixes = ("CAAS_", "K_", "NODE_", "NPM_", "PIP_", "PRISMA_", "PYTHON_", "UV_")

def safely_replayable(value: str) -> bool:
    return (
        value != ""
        and value == value.strip()
        and not any(character in value for character in ("\n", "\r", "\x00", "$", "'", '"', "\\", "#"))
    )

raw = json.loads(subprocess.check_output(["docker", "inspect", sys.argv[1]], text=True))
config = raw[0].get("Config") if isinstance(raw, list) and raw else {}
entries = config.get("Env", []) if isinstance(config, dict) else []
values = {}
for entry in entries:
    if isinstance(entry, str) and "=" in entry:
        key, value = entry.split("=", 1)
        values[key] = value

eligible = {
    key: value
    for key, value in values.items()
    if key not in denied and not key.startswith(denied_prefixes)
}
safe_keys = sorted(key for key, value in eligible.items() if safely_replayable(value))
empty_keys = sorted(key for key, value in eligible.items() if value == "")
manual_keys = sorted(
    key for key, value in eligible.items() if value != "" and not safely_replayable(value)
)
missing_required = [key for key in ("DATABASE_URL", "LITELLM_MASTER_KEY", "LITELLM_SALT_KEY") if not values.get(key)]
database_url = values.get("DATABASE_URL", "")
parsed = urllib.parse.urlsplit(database_url) if database_url else None

print("safe_import_count=" + str(len(safe_keys)))
print("safe_import=" + ",".join(safe_keys))
print("empty_optional=" + ",".join(empty_keys))
print("manual_review=" + ",".join(manual_keys))
print("required_missing=" + ",".join(missing_required))
if parsed is not None:
    print("database_host=" + (parsed.hostname or ""))
    print("database_port=" + str(parsed.port or 5432))
    print("database_name=" + parsed.path.lstrip("/"))
PY
    )"; then
        printf '%s\n' "$env_report"
    else
        block "Could not classify legacy container environment"
    fi

    database_host="$(printf '%s\n' "$env_report" | awk -F= '$1 == "database_host" {print $2}')"
    if [[ "$database_host" == "postgres" ]]; then
        pass "Legacy DATABASE_URL already uses new service name postgres"
    elif [[ "$database_host" == "db" ]]; then
        block "Legacy DATABASE_URL uses db; new runtime.env and migrations.env must use postgres"
    elif [[ -n "$database_host" ]]; then
        warn "Legacy DATABASE_URL uses nonstandard host: $database_host"
    else
        block "Legacy DATABASE_URL host could not be read"
    fi
else
    block "Legacy LiteLLM container not found: $legacy_container"
fi

section "Legacy source layout"
for path in \
    "$stack_dir/config.yaml" \
    "$stack_dir/custom_callbacks.py" \
    "$stack_dir/nginx/conf.d/default.conf" \
    "$stack_dir/ssl"
do
    if [[ -e "$path" ]]; then
        pass "Legacy source path exists: $path"
    else
        warn "Legacy source path is absent: $path"
    fi
done

if [[ -f "$stack_dir/green/config.yaml" ]]; then
    pass "New green config layout is present"
else
    warn "New green config layout is absent; internal preparation must use $stack_dir/config.yaml"
fi

if [[ -d "$stack_dir/green/models" ]]; then
    pass "New models directory is present"
else
    warn "New models directory is absent; internal config currently keeps model_list inline"
fi

if [[ -d "/var/www/codex-deploy" ]]; then
    pass "Legacy Codex deploy directory exists"
    find /var/www/codex-deploy -maxdepth 1 -type f -printf '%m %u:%g %s %f\n' | sort
else
    warn "Legacy Codex deploy directory is absent"
fi

if [[ -f "$stack_dir/nginx/conf.d/default.conf" ]]; then
    printf '\nLegacy nginx routes:\n'
    grep -nE '^[[:space:]]*(server_name|ssl_certificate|ssl_certificate_key|location|proxy_pass|alias|root)[[:space:]]' \
        "$stack_dir/nginx/conf.d/default.conf" || true
fi

if command -v openssl >/dev/null 2>&1 && [[ -f "$stack_dir/ssl/litellm.crt" ]]; then
    openssl x509 -in "$stack_dir/ssl/litellm.crt" -noout -subject -issuer -dates 2>/dev/null || true
fi

section "Configuration environment references"
if docker inspect "$legacy_container" >/dev/null 2>&1; then
    if refs_report="$(
        docker exec -i "$legacy_container" python3 - <<'PY'
import os
import re
from pathlib import Path

texts = []
for name in ("/app/config.yaml", "/app/custom_callbacks.py"):
    path = Path(name)
    if path.is_file():
        texts.append(path.read_text(encoding="utf-8"))

names = set()
for text in texts:
    names.update(re.findall(r"os\.environ/([A-Za-z_][A-Za-z0-9_]*)", text))
    names.update(re.findall(r"os\.environ\[[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']\]", text))
    names.update(re.findall(r"os\.getenv\([\"']([A-Za-z_][A-Za-z0-9_]*)[\"']", text))

for name in sorted(names):
    print(f"{name}={'present' if name in os.environ else 'missing'}")
PY
    )"; then
        while IFS= read -r line; do
            [[ -n "$line" ]] || continue
            name="${line%%=*}"
            state="${line#*=}"
            if [[ "$state" == present ]]; then
                pass "Configuration reference provided: $name"
            else
                block "Configuration reference is missing from legacy environment: $name"
            fi
        done <<< "$refs_report"
    else
        block "Could not inspect configuration environment references"
    fi
fi

section "Database"
if docker inspect "$db_container" >/dev/null 2>&1; then
    db_user="$(docker exec "$db_container" printenv POSTGRES_USER)"
    db_name="$(docker exec "$db_container" printenv POSTGRES_DB)"
    if db_identity="$(
        docker exec "$db_container" psql -U "$db_user" -d "$db_name" -At -F '|' \
            -c "SELECT current_setting('server_version'), pg_database_size(current_database()), pg_size_pretty(pg_database_size(current_database()));"
    )"; then
        printf 'database=%s\n' "$db_identity"
        pass "Database read-only query succeeded"
        db_size_bytes="$(printf '%s\n' "$db_identity" | awk -F'|' '{print $2}')"
    else
        block "Database read-only query failed"
        db_size_bytes=0
    fi

    if migration_counts="$(
        docker exec "$db_container" psql -U "$db_user" -d "$db_name" -At -F '|' \
            -c "SELECT count(*) FILTER (WHERE finished_at IS NOT NULL AND rolled_back_at IS NULL), count(*) FILTER (WHERE finished_at IS NULL OR rolled_back_at IS NOT NULL), min(finished_at), max(finished_at) FROM _prisma_migrations;"
    )"; then
        printf 'migration_counts=%s\n' "$migration_counts"
        unfinished_count="$(printf '%s\n' "$migration_counts" | awk -F'|' '{print $2}')"
        if [[ "$unfinished_count" == "0" ]]; then
            pass "No unfinished or rolled-back Prisma migrations"
        else
            block "Database contains $unfinished_count unfinished or rolled-back Prisma migrations"
        fi
    else
        block "Could not query Prisma migration state"
    fi

    if docker exec "$legacy_container" python3 -c \
        'from importlib.resources import files; print("\n".join(sorted(p.name for p in files("litellm_proxy_extras").joinpath("migrations").iterdir() if p.is_dir())))' \
        >/dev/null 2>&1
    then
        pass "Legacy image exposes its packaged migration directory"
    else
        warn "Could not inspect packaged migrations in the legacy image"
    fi

    database_migrations="$(
        docker exec "$db_container" psql -U "$db_user" -d "$db_name" -At \
            -c "SELECT migration_name FROM _prisma_migrations WHERE finished_at IS NOT NULL AND rolled_back_at IS NULL ORDER BY migration_name;"
    )"
    image_migrations="$(
        docker exec "$legacy_container" python3 -c \
            'from importlib.resources import files; print("\n".join(sorted(p.name for p in files("litellm_proxy_extras").joinpath("migrations").iterdir() if p.is_dir())))'
    )"
    database_only="$(
        comm -23 \
            <(printf '%s\n' "$database_migrations" | sed '/^$/d' | sort -u) \
            <(printf '%s\n' "$image_migrations" | sed '/^$/d' | sort -u)
    )"
    if [[ -n "$database_only" ]]; then
        warn "Database has applied migrations absent from the legacy image:"
        printf '      %s\n' $database_only
    else
        pass "Database migration ledger matches the legacy image"
    fi

    available_bytes="$(df -Pk "$HOME" | awk 'NR == 2 {print $4 * 1024}')"
    printf 'database_bytes=%s available_bytes=%s\n' "$db_size_bytes" "$available_bytes"
    if (( db_size_bytes > 0 && available_bytes < db_size_bytes )); then
        warn "Available disk is smaller than the raw database size; compressed pg_dump size must be validated before cutover"
    elif (( db_size_bytes > 0 )); then
        pass "Available disk is at least the raw database size"
    fi

    if cleanup_settings="$(
        docker exec "$db_container" psql -U "$db_user" -d "$db_name" -At -F '|' \
            -c "SELECT coalesce(param_value->>'maximum_spend_logs_cleanup_archive_enabled', ''), coalesce(param_value->>'maximum_spend_logs_cleanup_archive_directory', ''), coalesce(param_value->>'maximum_spend_logs_cleanup_cron', ''), coalesce(param_value->>'maximum_spend_logs_cleanup_timezone', '') FROM \"LiteLLM_Config\" WHERE param_name = 'general_settings';"
    )"; then
        printf 'cleanup_settings=%s\n' "$cleanup_settings"
        archive_enabled="$(printf '%s\n' "$cleanup_settings" | awk -F'|' '{print $1}')"
        configured_archive_dir="$(printf '%s\n' "$cleanup_settings" | awk -F'|' '{print $2}')"
        if [[ "$archive_enabled" == "true" && "$configured_archive_dir" == "$archive_cleanup_dir" ]]; then
            pass "Database cleanup archive continues to target the preserved shared directory"
        elif [[ "$archive_enabled" == "true" ]]; then
            block "Database cleanup archive is enabled but targets $configured_archive_dir instead of $archive_cleanup_dir"
        else
            warn "Database cleanup archive is not enabled in general_settings"
        fi
    else
        warn "Could not read database cleanup archive settings"
    fi
else
    block "PostgreSQL container not found: $db_container"
fi

section "Network and direct ports"
if docker info >/dev/null 2>&1; then
    network_report="$(
        python3 - <<'PY'
import ipaddress
import json
import subprocess

ids = subprocess.check_output(["docker", "network", "ls", "-q"], text=True).split()
if ids:
    networks = json.loads(subprocess.check_output(["docker", "network", "inspect", *ids], text=True))
else:
    networks = []
planned = (ipaddress.ip_network("172.30.250.0/24"), ipaddress.ip_network("172.30.251.0/24"))
print("existing_subnets=" + ",".join(
    f"{network.get('Name')}:{ipam.get('Subnet')}"
    for network in networks
    for ipam in (network.get("IPAM") or {}).get("Config") or []
    if ipam.get("Subnet")
))
for network in networks:
    for ipam in (network.get("IPAM") or {}).get("Config") or []:
        subnet = ipam.get("Subnet")
        if not subnet:
            continue
        existing = ipaddress.ip_network(subnet, strict=False)
        for candidate in planned:
            if existing.overlaps(candidate):
                print(f"conflict={network.get('Name')}:{subnet}:{candidate}")
PY
    )"
    printf '%s\n' "$network_report"
    if printf '%s\n' "$network_report" | grep -q '^conflict='; then
        block "Existing Docker networks overlap the planned production subnets"
    else
        pass "Planned production Docker subnets do not overlap existing networks"
    fi
fi

printf '\nLegacy published ports:\n'
docker ps --format '{{.Names}}|{{.Ports}}' 2>/dev/null || true

direct_connections=0
if command -v ss >/dev/null 2>&1; then
    direct_connections="$(
        ss -Htan state established \
            '( sport = :4000 or sport = :5432 or sport = :8010 or sport = :9090 )' 2>/dev/null \
            | wc -l
    )"
fi
if [[ "$direct_connections" == "0" ]]; then
    pass "No currently established direct connections on legacy service ports"
else
    warn "Found $direct_connections active direct connection(s) on legacy service ports"
fi

section "Archive and NAS"
if [[ -d "$archive_dir" ]]; then
    archive_metadata="$(stat -c '%u|%G|%a' "$archive_dir")"
    archive_owner="${archive_metadata%%|*}"
    remainder="${archive_metadata#*|}"
    current_group="${remainder%%|*}"
    archive_mode="${remainder##*|}"
    printf 'archive=%s owner=%s group=%s mode=%s\n' \
        "$archive_dir" "$archive_owner" "$current_group" "$archive_mode"
    if [[ "$archive_owner" != "$runtime_uid" ]]; then
        block "Archive owner must be runtime UID $runtime_uid"
    else
        pass "Archive owner is runtime UID $runtime_uid"
    fi
    if [[ "$current_group" != "$archive_group" ]]; then
        block "Archive group must be $archive_group, found $current_group"
    else
        pass "Archive group is $archive_group"
    fi
    if (( (8#$archive_mode & 8#2000) == 0 )); then
        block "Archive directory setgid bit is not enabled"
    else
        pass "Archive directory setgid bit is enabled"
    fi
else
    block "Archive directory does not exist: $archive_dir"
fi

if command -v getfacl >/dev/null 2>&1 && [[ -d "$archive_dir" ]]; then
    printf '\nArchive ACLs:\n'
    getfacl -p "$archive_dir" "$archive_cleanup_dir" 2>&1 || true
fi

if [[ "${EUID:-$(id -u)}" -eq 0 ]] || sudo -n true 2>/dev/null; then
    root_access=true
else
    root_access=false
fi

root_run() {
    if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
        "$@"
    elif [[ "$root_access" == true ]]; then
        sudo -n "$@"
    else
        return 125
    fi
}

run_as_nas_sync() {
    if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
        runuser -u nas-sync -- "$@"
    elif sudo -n -u nas-sync true 2>/dev/null; then
        sudo -n -u nas-sync "$@"
    else
        return 125
    fi
}

if [[ "$root_access" == true ]]; then
    bad_directories="$(root_run find "$archive_dir" -type d ! -perm 2770 -print | wc -l)"
    bad_files="$(root_run find "$archive_dir" -type f ! -perm 0660 -print | wc -l)"
    if [[ "$bad_directories" == "0" && "$bad_files" == "0" ]]; then
        pass "Archive tree directory and file modes are consistent"
    else
        block "Archive tree has $bad_directories malformed director(ies) and $bad_files malformed file(s)"
    fi
    if [[ -d "$archive_cleanup_dir" ]]; then
        cleanup_entries="$(root_run find "$archive_cleanup_dir" -mindepth 1 -maxdepth 1 -printf x | wc -c)"
        cleanup_size="$(root_run du -sh "$archive_cleanup_dir" | awk '{print $1}')"
        printf 'cleanup_entries=%s cleanup_size=%s\n' "$cleanup_entries" "$cleanup_size"
    fi
else
    skip "Recursive archive mode and size checks require root or passwordless sudo"
    root_skipped=$((root_skipped + 1))
fi

if systemctl list-unit-files nas-sync.service >/dev/null 2>&1; then
    nas_active="$(systemctl is-active nas-sync.service 2>/dev/null || true)"
    printf 'nas_sync_active=%s\n' "$nas_active"
    if [[ "$nas_active" == active ]]; then
        pass "nas-sync.service is active"
    else
        block "nas-sync.service is not active"
    fi
    systemctl show nas-sync.service \
        -p User -p Group -p MainPID -p Result -p ActiveState -p SubState -p RequiresMountsFor 2>/dev/null || true
    mount_targets="$(systemctl show nas-sync.service -p RequiresMountsFor --value 2>/dev/null || true)"
    for mount_target in $mount_targets; do
        if [[ "$mount_target" != /mnt/* ]]; then
            printf 'INFO  Ignoring non-NAS systemd mount dependency: %s\n' "$mount_target"
            continue
        fi
        if findmnt -T "$mount_target" >/dev/null 2>&1; then
            findmnt -T "$mount_target" -o TARGET,SOURCE,FSTYPE,OPTIONS
            pass "NAS mount target is mounted: $mount_target"
        else
            block "NAS mount target is not mounted: $mount_target"
        fi
    done
else
    block "nas-sync.service is not installed"
fi

if [[ "$root_access" == true ]]; then
    printf '\nNAS synchronization configuration:\n'
    root_run grep -nE 'delete_source_after_archive|delete_local_after_verified_sync|^[[:space:]]*(enabled|source|archive|package|directory|target|mode|schedule|cron|timezone):' \
        /etc/nas-sync/config.yaml 2>/dev/null || warn "Could not read /etc/nas-sync/config.yaml"

    if run_as_nas_sync /usr/local/bin/nas-sync version >/dev/null 2>&1; then
        printf '\nNAS synchronization status:\n'
        run_as_nas_sync /usr/local/bin/nas-sync status --config /etc/nas-sync/config.yaml --json || true
        if run_as_nas_sync test -r "$archive_cleanup_dir" \
            && run_as_nas_sync test -w "$archive_cleanup_dir" \
            && run_as_nas_sync test -x "$archive_cleanup_dir"
        then
            printf '\nNAS synchronization dry run:\n'
            run_as_nas_sync /usr/local/bin/nas-sync run --config /etc/nas-sync/config.yaml --all --dry-run || true
        else
            block "nas-sync identity cannot read, write, and traverse $archive_cleanup_dir; dry-run not started"
        fi
    else
        skip "Could not run nas-sync status and dry-run as nas-sync"
        root_skipped=$((root_skipped + 1))
    fi
else
    skip "NAS synchronization configuration, status, and dry-run require root or passwordless sudo"
    root_skipped=$((root_skipped + 1))
fi

section "Future production state"
for directory in "$state_root" "$release_root"; do
    if [[ -d "$directory" ]]; then
        stat -c '%a %u:%g %n' "$directory"
    else
        printf 'INFO  Not created yet: %s\n' "$directory"
    fi
done

if [[ -n "$version" ]]; then
    release_dir="$release_root/$version"
    archive="$release_dir/litellm-images-$version.tar"
    checksum="$archive.sha256"
    if [[ -f "$archive" && -f "$checksum" ]]; then
        if (cd "$release_dir" && sha256sum -c "$(basename "$checksum")") >/dev/null; then
            pass "Release archive checksum verified: $version"
        else
            block "Release archive checksum verification failed: $version"
        fi
    else
        warn "Release package is not present yet: $release_dir"
    fi
else
    printf 'INFO  No --version supplied; release package verification skipped\n'
fi

section "Summary"
printf 'passed=%s warnings=%s blockers=%s skipped=%s root_skipped=%s\n' \
    "$passes" "$warnings" "$blockers" "$skipped" "$root_skipped"

if (( blockers > 0 )); then
    printf 'RESULT=blocked\n'
    exit 1
fi
if (( root_skipped > 0 )); then
    printf 'RESULT=incomplete_root_checks_required\n'
    exit 2
fi
if (( warnings > 0 )); then
    printf 'RESULT=ready_with_warnings\n'
    exit 0
fi
printf 'RESULT=ready\n'
