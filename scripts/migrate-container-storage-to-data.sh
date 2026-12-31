#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

execute=false
data_root="/data"

usage() {
    printf 'Usage: %s [--data-root PATH] [--execute]\n' "$0" >&2
    exit 2
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --data-root)
            [[ $# -ge 2 ]] || usage
            data_root="$2"
            shift 2
            ;;
        --execute)
            execute=true
            shift
            ;;
        -h|--help)
            usage
            ;;
        *)
            usage
            ;;
    esac
done

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
    printf 'This migration must run as root\n' >&2
    exit 1
fi

data_root="${data_root%/}"
[[ "$data_root" == /* ]] || {
    printf 'Data root must be an absolute path: %s\n' "$data_root" >&2
    exit 1
}

docker_source="/var/lib/docker"
containerd_source="/var/lib/containerd"
docker_target="$data_root/docker"
containerd_target="$data_root/containerd"
docker_config="/etc/docker/daemon.json"
containerd_config="/etc/containerd/config.toml"
legacy_dir="/opt/litellm/litellm-offline"
legacy_container="litellm-offline-litellm-1"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
backup_dir="$data_root/container-storage-migration-$timestamp"

for command_name in docker containerd systemctl rsync findmnt df du stat awk grep python3; do
    command -v "$command_name" >/dev/null 2>&1 || {
        printf 'Required command not found: %s\n' "$command_name" >&2
        exit 1
    }
done

[[ -d "$docker_source" ]] || {
    printf 'Docker source directory not found: %s\n' "$docker_source" >&2
    exit 1
}
[[ -d "$containerd_source" ]] || {
    printf 'Containerd source directory not found: %s\n' "$containerd_source" >&2
    exit 1
}
[[ -d "$data_root" ]] || {
    printf 'Data root directory not found: %s\n' "$data_root" >&2
    exit 1
}

if ! findmnt -T "$data_root" >/dev/null 2>&1; then
    printf 'Data root is not mounted: %s\n' "$data_root" >&2
    exit 1
fi

data_source="$(findmnt -n -o SOURCE -T "$data_root")"
root_source="$(findmnt -n -o SOURCE -T /)"
if [[ "$data_source" == "$root_source" ]]; then
    printf 'Data root must be on a separate filesystem: %s source=%s\n' "$data_root" "$data_source" >&2
    exit 1
fi

current_docker_root="$(docker info --format '{{.DockerRootDir}}')"
current_containerd_root="$(
    containerd config dump 2>/dev/null |
        awk -F" = " '$1 == "root" {gsub(/\047/, "", $2); print $2; exit}'
)"

if [[ "$current_docker_root" == "$docker_target" && "$current_containerd_root" == "$containerd_target" ]]; then
    printf 'Container storage is already migrated: docker=%s containerd=%s\n' \
        "$docker_target" "$containerd_target"
    exit 0
fi

if [[ "$current_docker_root" != "$docker_source" ]]; then
    printf 'Unexpected Docker root: %s\n' "$current_docker_root" >&2
    exit 1
fi
if [[ "$current_containerd_root" != "$containerd_source" ]]; then
    printf 'Unexpected containerd root: %s\n' "$current_containerd_root" >&2
    exit 1
fi

for target in "$docker_target" "$containerd_target"; do
    if [[ -e "$target" ]] && find "$target" -mindepth 1 -print -quit | grep -q .; then
        printf 'Migration target must not already contain data: %s\n' "$target" >&2
        exit 1
    fi
done

source_bytes="$(
    du -sbx "$docker_source" "$containerd_source" |
        awk '{ total += $1 } END { print total }'
)"
available_bytes="$(df -B1 --output=avail "$data_root" | awk 'NR == 2 { print $1 }')"
required_bytes=$((source_bytes + 10 * 1024 * 1024 * 1024))

printf 'docker_source=%s docker_target=%s\n' "$docker_source" "$docker_target"
printf 'containerd_source=%s containerd_target=%s\n' "$containerd_source" "$containerd_target"
printf 'source_bytes=%s available_bytes=%s required_bytes=%s\n' \
    "$source_bytes" "$available_bytes" "$required_bytes"

if (( available_bytes < required_bytes )); then
    printf 'Insufficient free space on %s\n' "$data_root" >&2
    exit 1
fi

if [[ "$execute" != true ]]; then
    printf 'Preflight passed. Stop all Docker services and rerun with --execute during a maintenance window.\n'
    exit 0
fi

image_ids_before="$(docker image ls -aq | sort)"
volume_names_before="$(docker volume ls -q | sort)"
container_ids_before="$(docker ps -aq | sort)"

docker_config_existed=false
[[ -f "$docker_config" ]] && docker_config_existed=true

mkdir -p "$backup_dir"
chmod 700 "$backup_dir"
if [[ "$docker_config_existed" == true ]]; then
    cp -a "$docker_config" "$backup_dir/docker-daemon.json"
fi
cp -a "$containerd_config" "$backup_dir/containerd-config.toml"

services_stopped=false
config_changed=false

rollback() {
    local rc=$?
    if [[ $# -gt 0 && -n "$1" ]]; then
        rc="$1"
    fi
    trap - ERR INT TERM HUP
    printf 'Migration failed with exit code %s. Restoring the original storage configuration.\n' "$rc" >&2

    if [[ "$config_changed" == true ]]; then
        systemctl stop docker.service docker.socket containerd.service >/dev/null 2>&1 || true
        if [[ "$docker_config_existed" == true ]]; then
            install -o root -g root -m 600 "$backup_dir/docker-daemon.json" "$docker_config"
        else
            rm -f "$docker_config"
        fi
        install -o root -g root -m 644 "$backup_dir/containerd-config.toml" "$containerd_config"
        systemctl daemon-reload >/dev/null 2>&1 || true
    fi

    if [[ "$services_stopped" == true ]]; then
        systemctl start containerd.service >/dev/null 2>&1 || true
        systemctl start docker.socket docker.service >/dev/null 2>&1 || true
        if [[ -f "$legacy_dir/docker-compose.yml" ]]; then
            (
                cd "$legacy_dir"
                docker compose -p litellm-offline start
            ) >/dev/null 2>&1 || true
        fi
    fi

    printf 'Original container directories were not modified: %s %s\n' \
        "$docker_source" "$containerd_source" >&2
    exit "$rc"
}
trap rollback ERR
trap 'rollback 130' INT
trap 'rollback 143' TERM
trap 'rollback 129' HUP

install -d -o root -g root -m 0710 "$docker_target"
install -d -o root -g root -m 0700 "$containerd_target"

services_stopped=true
systemctl stop docker.service docker.socket
systemctl stop containerd.service

rsync -aHAX --numeric-ids --delete --info=progress2 \
    "$docker_source/" "$docker_target/"
rsync -aHAX --numeric-ids --delete --info=progress2 \
    "$containerd_source/" "$containerd_target/"

docker_diff="$(
    rsync -aHAX --numeric-ids --checksum --dry-run --itemize-changes --delete \
        "$docker_source/" "$docker_target/"
)"
containerd_diff="$(
    rsync -aHAX --numeric-ids --checksum --dry-run --itemize-changes --delete \
        "$containerd_source/" "$containerd_target/"
)"

if [[ -n "$docker_diff" ]]; then
    printf 'Docker storage verification found differences:\n%s\n' "$docker_diff" >&2
    false
fi
if [[ -n "$containerd_diff" ]]; then
    printf 'Containerd storage verification found differences:\n%s\n' "$containerd_diff" >&2
    false
fi

python3 - "$docker_config" "$docker_target" <<'PY'
import json
import os
import sys
import tempfile
from pathlib import Path

config_path = Path(sys.argv[1])
target = sys.argv[2]
config = json.loads(config_path.read_text(encoding="utf-8")) if config_path.exists() else {}
config["data-root"] = target
config_path.parent.mkdir(parents=True, exist_ok=True)
descriptor, temporary_name = tempfile.mkstemp(prefix=config_path.name + ".", dir=config_path.parent)
temporary = Path(temporary_name)
try:
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(config, handle, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.chmod(0o600)
    os.replace(temporary, config_path)
finally:
    if temporary.exists():
        temporary.unlink()
PY

python3 - "$containerd_config" "$containerd_target" <<'PY'
import os
import re
import sys
import tempfile
from pathlib import Path

config_path = Path(sys.argv[1])
target = sys.argv[2]
lines = config_path.read_text(encoding="utf-8").splitlines()
root_pattern = re.compile(r"^\s*root\s*=\s*")
section_pattern = re.compile(r"^\s*\[")
in_section = False
replaced = False
rendered = []
for line in lines:
    if section_pattern.match(line):
        in_section = True
    if not in_section and root_pattern.match(line):
        rendered.append(f'root = "{target}"')
        replaced = True
    else:
        rendered.append(line)
if not replaced:
    rendered.insert(0, f'root = "{target}"')
descriptor, temporary_name = tempfile.mkstemp(prefix=config_path.name + ".", dir=config_path.parent)
temporary = Path(temporary_name)
try:
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write("\n".join(rendered) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.chmod(0o644)
    os.replace(temporary, config_path)
finally:
    if temporary.exists():
        temporary.unlink()
PY
config_changed=true

systemctl daemon-reload
containerd_root_after="$(containerd config dump | awk -F" = " '$1 == "root" {gsub(/\047/, "", $2); print $2; exit}')"
[[ "$containerd_root_after" == "$containerd_target" ]]
systemctl start containerd.service
systemctl start docker.socket docker.service

actual_docker_root="$(docker info --format '{{.DockerRootDir}}')"
[[ "$actual_docker_root" == "$docker_target" ]]

image_ids_after="$(docker image ls -aq | sort)"
volume_names_after="$(docker volume ls -q | sort)"
container_ids_after="$(docker ps -aq | sort)"
[[ "$image_ids_after" == "$image_ids_before" ]]
[[ "$volume_names_after" == "$volume_names_before" ]]
[[ "$container_ids_after" == "$container_ids_before" ]]

if [[ -f "$legacy_dir/docker-compose.yml" ]]; then
    (
        cd "$legacy_dir"
        docker compose -p litellm-offline start
    )
    healthy=false
    for _ in $(seq 1 30); do
        if [[ "$(docker inspect --format '{{.State.Health.Status}}' "$legacy_container" 2>/dev/null || true)" == healthy ]]; then
            healthy=true
            break
        fi
        sleep 2
    done
    [[ "$healthy" == true ]]
    [[ "$(docker inspect --format '{{.State.Health.Status}}' litellm_db)" == healthy ]]
    [[ "$(docker inspect --format '{{.State.Health.Status}}' ocr-adapter)" == healthy ]]
    [[ "$(docker inspect --format '{{.State.Status}}' litellm_nginx)" == running ]]
    [[ "$(docker inspect --format '{{.State.Status}}' litellm-offline-prometheus-1)" == running ]]
fi

trap - ERR INT TERM HUP

printf 'Container storage migration completed.\n'
printf 'docker_root=%s\n' "$actual_docker_root"
printf 'containerd_root=%s\n' "$containerd_target"
printf 'configuration_backup=%s\n' "$backup_dir"
printf 'Original directories retained for rollback: %s %s\n' \
    "$docker_source" "$containerd_source"
printf 'Do not delete the original directories until the migrated stack has been observed and verified.\n'
