#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    printf 'Usage: %s <version> [--check] [--legacy-container <name>]\n' "$0" >&2
    exit 2
}

version="${1:-}"
[[ -n "$version" ]] || usage
shift
[[ "$version" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || {
    printf 'Invalid version: %s\n' "$version" >&2
    exit 2
}

check_only=false
legacy_container=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --check)
            check_only=true
            shift
            ;;
        --legacy-container)
            [[ $# -ge 2 ]] || usage
            legacy_container="$2"
            shift 2
            ;;
        *)
            usage
            ;;
    esac
done

if [[ -n "$legacy_container" ]] && [[ ! "$legacy_container" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]]; then
    printf 'Invalid container name: %s\n' "$legacy_container" >&2
    exit 2
fi
if [[ "$check_only" == true && -n "$legacy_container" ]]; then
    printf '%s\n' '--check cannot be combined with --legacy-container because import writes state files' >&2
    exit 2
fi

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
release_root="${LITELLM_RELEASE_ROOT:-$HOME/litellm-releases}"
state_root="${LITELLM_STATE_ROOT:-$HOME/litellm-production}"
stack_dir="${LITELLM_STACK_DIR:-/opt/litellm/litellm-offline}"
release_dir="${LITELLM_RELEASE_DIR:-$release_root/$version}"
backup_dir="${LITELLM_BACKUP_DIR:-$state_root/backups}"
config_file="$state_root/config.yaml"
compose_env="$state_root/compose.env"
runtime_env="$state_root/env/runtime.env"
migrations_env="$state_root/env/migrations.env"
postgres_password_file="$state_root/secrets/postgres_password"
nginx_config="$state_root/nginx/componentized.conf"
prometheus_config="$state_root/prometheus.yml"
compose_file="$script_dir/docker-compose.yml"
render_script="$script_dir/render-production-config.py"
checks_script="$script_dir/production-host-checks.py"
compose_env_example="$script_dir/compose.env.example"
nginx_example="$script_dir/nginx/componentized.conf.example"
prometheus_example="$script_dir/prometheus.yml.example"
edge_subnet="${LITELLM_EDGE_SUBNET:-172.30.250.0/24}"
internal_subnet="${LITELLM_INTERNAL_SUBNET:-172.30.251.0/24}"
archive_dir="${LITELLM_ARCHIVE_DIR:-/opt/litellm/backups}"
runtime_uid="${LITELLM_RUNTIME_UID:-65532}"

missing_commands=()
for command in docker python3 sha256sum flock install mktemp stat find grep awk; do
    command -v "$command" >/dev/null 2>&1 || missing_commands+=("$command")
done
if [[ ${#missing_commands[@]} -gt 0 ]]; then
    printf 'Required commands not found: %s\n' "${missing_commands[*]}" >&2
    exit 1
fi

blockers=0
cutover_port_notes=()
block() {
    printf 'BLOCKED: %s\n' "$*" >&2
    blockers=$((blockers + 1))
}

note() {
    printf 'NOTE: %s\n' "$*"
}

env_value() {
    local file="$1"
    local wanted="$2"
    local line
    [[ -f "$file" ]] || return 0
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%$'\r'}"
        [[ "$line" == "$wanted="* ]] && {
            printf '%s' "${line#*=}"
            return 0
        }
    done < "$file"
    return 0
}

required_release_files=(
    "$release_dir/litellm-images-$version.tar"
    "$release_dir/litellm-images-$version.tar.sha256"
    "$release_dir/release.json"
    "$compose_file"
    "$render_script"
    "$checks_script"
    "$compose_env_example"
    "$nginx_example"
    "$prometheus_example"
)
for file in "${required_release_files[@]}"; do
    [[ -f "$file" ]] || block "Required release file not found: $file"
done
if [[ $blockers -gt 0 ]]; then
    exit 1
fi

required_stack_paths=(
    "$stack_dir/green/config.yaml"
    "$stack_dir/green/models"
    "$stack_dir/custom_callbacks.py"
    "$stack_dir/ssl"
    "$stack_dir/srv/scripts"
)
for path in "${required_stack_paths[@]}"; do
    [[ -e "$path" ]] || block "Required production source path not found: $path"
done

if [[ "$check_only" == false ]]; then
    install -d -m 700 "$state_root" "$backup_dir" "$state_root/env" "$state_root/nginx" "$state_root/secrets"
fi

if [[ "$check_only" == false && -d "$state_root" ]]; then
    exec 8>"$state_root/deploy.lock"
    flock -n 8 || {
        printf 'Another deployment or preparation is already running.\n' >&2
        exit 1
    }
fi

if [[ ! -f "$compose_env" ]]; then
    if [[ "$check_only" == true ]]; then
        block "Missing $compose_env. Rerun without --check to create it from the release template."
    else
        python3 "$checks_script" seed-compose \
            --source "$compose_env_example" \
            --target "$compose_env" \
            --state-root "$state_root" \
            --stack-dir "$stack_dir" \
            --archive-dir "$archive_dir"
        chmod 600 "$compose_env"
        note "Created $compose_env from the release template"
    fi
fi

for template_pair in \
    "$nginx_example:$nginx_config:600" \
    "$prometheus_example:$prometheus_config:644"
do
    template="${template_pair%%:*}"
    remainder="${template_pair#*:}"
    target="${remainder%%:*}"
    mode="${remainder##*:}"
    if [[ ! -f "$target" ]]; then
        if [[ "$check_only" == true ]]; then
            block "Missing $target. Rerun without --check to create it from the release template."
        else
            install -m "$mode" "$template" "$target"
            note "Created $target from the release template"
        fi
    fi
done

if [[ -n "$legacy_container" ]]; then
    legacy_json="$(mktemp)"
    trap 'rm -f "$legacy_json"' EXIT
    if docker inspect "$legacy_container" >"$legacy_json" 2>/dev/null; then
        if ! python3 "$checks_script" import-legacy \
            --inspect "$legacy_json" \
            --runtime "$runtime_env" \
            --migrations "$migrations_env" \
            --password "$postgres_password_file"
        then
            block "Could not import legacy container environment into $state_root"
        fi
    else
        block "Legacy container not found or not inspectable: $legacy_container"
    fi
fi

if [[ "$check_only" == true ]]; then
    rendered_target="$(mktemp)"
else
    rendered_target="$config_file"
fi
trap 'rm -f "${rendered_target:-}" "${legacy_json:-}"' EXIT
if ! python3 "$render_script" \
    --source "$stack_dir/green/config.yaml" \
    --target "$rendered_target" \
    --edge-subnet "$edge_subnet" >/dev/null
then
    block "Could not render $config_file from $stack_dir/green/config.yaml"
elif [[ "$rendered_target" != "$config_file" ]]; then
    rm -f "$rendered_target"
    rendered_target=""
fi

for path in "$compose_env" "$runtime_env" "$migrations_env" "$postgres_password_file" "$nginx_config" "$prometheus_config"; do
    [[ -f "$path" ]] || block "Required production state file not found: $path"
done

if [[ $blockers -eq 0 ]]; then
    if ! (
        cd "$release_dir"
        sha256sum -c "$(basename "$release_dir/litellm-images-$version.tar.sha256")"
    ) >/dev/null; then
        block "Release archive checksum verification failed"
    fi

    if ! python3 "$checks_script" validate-manifest \
        --manifest "$release_dir/release.json" \
        --version "$version"
    then
        block "release.json version does not match $version"
    fi
fi

for directory in "$state_root" "$backup_dir" "$state_root/env" "$state_root/nginx" "$state_root/secrets"; do
    [[ -d "$directory" ]] || continue
    mode="$(stat -c '%a' "$directory")"
    if (( (8#$mode & 8#077) != 0 )); then
        block "State directory must not be accessible by group or others: $directory mode=$mode"
    fi
done
for file in "$compose_env" "$runtime_env" "$migrations_env" "$postgres_password_file" "$nginx_config"; do
    [[ -f "$file" ]] || continue
    mode="$(stat -c '%a' "$file")"
    if (( (8#$mode & 8#077) != 0 )); then
        block "Secret or deployment file must be private: $file mode=$mode"
    fi
done

if [[ -f "$compose_env" && -f "$runtime_env" && -f "$migrations_env" && -f "$postgres_password_file" ]]; then
    if ! validation_output="$(
        python3 "$checks_script" validate-env \
            --compose "$compose_env" \
            --example "$compose_env_example" \
            --runtime "$runtime_env" \
            --migrations "$migrations_env" \
            --password "$postgres_password_file" \
            --compose-file "$compose_file" \
            --stack-dir "$stack_dir" \
            --state-root "$state_root" \
            --archive-dir "$archive_dir"
    )"; then
        block "Production environment validation could not run"
    else
        while IFS= read -r line; do
            if [[ -n "$line" ]]; then
                block "$line"
            fi
        done <<< "$validation_output"
    fi
fi

if [[ -f "$nginx_config" ]]; then
    if ! nginx_output="$(
        python3 "$checks_script" validate-nginx \
            --config "$nginx_config" \
            --ssl-root "$stack_dir/ssl"
    )"; then
        block "Nginx configuration validation could not run"
    else
        while IFS= read -r line; do
            if [[ -n "$line" ]]; then
                block "$line"
            fi
        done <<< "$nginx_output"
    fi
fi

if [[ -f "$prometheus_config" ]] && ! grep -Fq "metrics:4001" "$prometheus_config"; then
    block "Prometheus config does not target metrics:4001"
fi

if [[ -d "$archive_dir" ]]; then
    archive_owner="$(stat -c '%u' "$archive_dir")"
    archive_group="$(stat -c '%G' "$archive_dir")"
    archive_mode="$(stat -c '%a' "$archive_dir")"
    if [[ "$archive_owner" != "$runtime_uid" ]] || (( (8#$archive_mode & 8#2000) == 0 )); then
        block "Archive directory ownership or setgid mode is not ready: $archive_dir owner=$archive_owner group=$archive_group mode=$archive_mode"
        printf 'FIX: sudo setfacl -R -b %s && sudo chown -R %s:%s %s && sudo find %s -type d -exec chmod 2770 {} + && sudo find %s -type f -exec chmod 0660 {} +\n' \
            "$archive_dir" "$runtime_uid" "$archive_group" "$archive_dir" "$archive_dir" "$archive_dir" >&2
    fi
else
    block "Archive directory not found: $archive_dir"
fi

if docker info >/dev/null 2>&1; then
    architecture="$(docker info --format '{{.Architecture}}')"
    case "$architecture" in
        x86_64|amd64) ;;
        *) block "Docker host architecture is $architecture, but release images target linux/amd64" ;;
    esac

    for volume in litellm_postgres_data litellm-offline_prometheus_data; do
        docker volume inspect "$volume" >/dev/null 2>&1 || block "Required external Docker volume not found: $volume"
    done

    if [[ -f "$compose_env" ]]; then
        for image_key in LITELLM_EDGE_IMAGE OCR_ADAPTER_IMAGE POSTGRES_IMAGE PROMETHEUS_IMAGE; do
            image=""
            while IFS= read -r line || [[ -n "$line" ]]; do
                line="${line%$'\r'}"
                [[ "$line" == "$image_key="* ]] && image="${line#*=}"
            done < "$compose_env"
            [[ -n "$image" ]] || block "compose.env is missing $image_key"
            [[ -z "$image" ]] || docker image inspect "$image" >/dev/null 2>&1 || block "Required local image not found: $image"
        done

        candidate_release_env="$(mktemp)"
        trap 'rm -f "${candidate_release_env:-}" "${rendered_target:-}" "${legacy_json:-}"' EXIT
        printf '%s\n' \
            "LITELLM_RUNTIME_IMAGE=litellm-runtime:$version" \
            "LITELLM_UI_IMAGE=litellm-ui:$version" \
            "LITELLM_MIGRATIONS_IMAGE=litellm-migrations:$version" \
            > "$candidate_release_env"
        if ! docker compose \
            --env-file "$compose_env" \
            --env-file "$candidate_release_env" \
            -f "$compose_file" \
            config --no-env-resolution -q
        then
            block "Rendered production Compose configuration is invalid"
        fi
    fi

    network_ids="$(docker network ls -q)"
    if [[ -n "$network_ids" ]]; then
        network_json="$(docker network inspect $network_ids)" || network_json='[]'
    else
        network_json='[]'
    fi
    network_json_file="$(mktemp)"
    printf '%s' "$network_json" > "$network_json_file"
    trap 'rm -f "${candidate_release_env:-}" "${rendered_target:-}" "${legacy_json:-}" "${network_json_file:-}"' EXIT
    if ! network_output="$(
        python3 - "$network_json_file" "$edge_subnet" "$internal_subnet" <<'PY'
import ipaddress
import json
from pathlib import Path
import sys

candidates = [ipaddress.ip_network(sys.argv[2]), ipaddress.ip_network(sys.argv[3])]
networks = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
issues: list[str] = []
for network in networks:
    project = (network.get("Labels") or {}).get("com.docker.compose.project", "")
    if project == "litellm-components":
        continue
    name = network.get("Name", "<unknown>")
    for ipam in (network.get("IPAM") or {}).get("Config") or []:
        subnet = ipam.get("Subnet")
        if not subnet:
            continue
        existing = ipaddress.ip_network(subnet, strict=False)
        for candidate in candidates:
            if existing.overlaps(candidate):
                issues.append(f"Docker network {name} ({subnet}) overlaps production subnet {candidate}")
for issue in issues:
    print(issue)
PY
    )"; then
        block "Docker network validation could not run"
    else
        while IFS= read -r line; do
            if [[ -n "$line" ]]; then
                block "$line"
            fi
        done <<< "$network_output"
    fi

    http_port="${LITELLM_HTTP_PORT:-$(env_value "$compose_env" LITELLM_HTTP_PORT)}"
    https_port="${LITELLM_HTTPS_PORT:-$(env_value "$compose_env" LITELLM_HTTPS_PORT)}"
    metrics_port="${PROMETHEUS_HOST_PORT:-$(env_value "$compose_env" PROMETHEUS_HOST_PORT)}"
    http_port="${http_port:-80}"
    https_port="${https_port:-443}"
    metrics_port="${metrics_port:-9090}"
    while IFS='|' read -r container_name project_name ports; do
        [[ -n "$container_name" ]] || continue
        for port in "$http_port" "$https_port" "$metrics_port"; do
            [[ "$ports" == *":$port->"* ]] || continue
            if [[ "$project_name" == "litellm-components" ]]; then
                continue
            elif [[ "$project_name" == "litellm-offline" ]]; then
                cutover_port_notes+=("port $port is still held by legacy project litellm-offline ($container_name)")
            else
                block "Port $port is already published by $container_name (project=${project_name:-none})"
            fi
        done
    done < <(docker ps --format '{{.Names}}|{{.Label "com.docker.compose.project"}}|{{.Ports}}')
else
    block "Docker daemon is not available to the current user"
fi

if [[ "$check_only" == false && -d "$state_root" ]]; then
    chmod 700 "$state_root" "$backup_dir" "$state_root/env" "$state_root/nginx" "$state_root/secrets"
    for file in "$compose_env" "$runtime_env" "$migrations_env" "$postgres_password_file" "$nginx_config"; do
        [[ -f "$file" ]] && chmod 600 "$file"
    done
    [[ -f "$config_file" ]] && chmod 644 "$config_file"
    [[ -f "$prometheus_config" ]] && chmod 644 "$prometheus_config"
fi

printf '\nProduction state: %s\n' "$state_root"
printf 'Release package: %s\n' "$release_dir"
if [[ ${#cutover_port_notes[@]} -gt 0 ]]; then
    printf '\nCutover reminders:\n'
    printf '  - %s\n' "${cutover_port_notes[@]}"
fi

if [[ $blockers -gt 0 ]]; then
    printf '\nPreparation is incomplete. Fix %d blocker(s), then rerun this command.\n' "$blockers" >&2
    exit 1
fi

printf '\nAll production prerequisites passed.\n'
if [[ ${#cutover_port_notes[@]} -gt 0 ]]; then
    printf 'For the first cutover, stop the legacy project before running deployment.\n'
fi
printf 'Deploy: bash %s %s\n' "$script_dir/deploy-production.sh" "$version"
