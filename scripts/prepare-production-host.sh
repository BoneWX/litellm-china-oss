#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    printf 'Usage: %s <version> [--check] [--internal] [--legacy-container <name>]\n' "$0" >&2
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
internal_mode=false
legacy_container=""
while [[ $# -gt 0 ]]; do
    case "$1" in
        --check)
            check_only=true
            shift
            ;;
        --internal)
            internal_mode=true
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
if [[ "$internal_mode" == true ]]; then
    backup_dir="${LITELLM_BACKUP_DIR:-/data/litellm-production/backups}"
    config_source="${LITELLM_CONFIG_SOURCE:-$stack_dir/config.yaml}"
    callbacks_file="${LITELLM_CALLBACKS_FILE:-$stack_dir/custom_callbacks.py}"
    ssl_dir="${LITELLM_SSL_DIR:-$stack_dir/ssl}"
    static_dir="${LITELLM_STATIC_DIR:-/var/www/codex-deploy}"
    static_target="${LITELLM_STATIC_TARGET:-/var/www/codex-deploy}"
    models_dir="${LITELLM_MODELS_DIR:-$state_root/empty-models}"
    legacy_nginx_config="${LITELLM_LEGACY_NGINX_CONFIG:-$stack_dir/nginx/conf.d/default.conf}"
    database_host="${LITELLM_DATABASE_HOST:-postgres}"
    validation_config_source="$config_source"
else
    backup_dir="${LITELLM_BACKUP_DIR:-$state_root/backups}"
    config_source="${LITELLM_CONFIG_SOURCE:-$stack_dir/green/config.yaml}"
    callbacks_file="${LITELLM_CALLBACKS_FILE:-$stack_dir/custom_callbacks.py}"
    ssl_dir="${LITELLM_SSL_DIR:-$stack_dir/ssl}"
    static_dir="${LITELLM_STATIC_DIR:-$stack_dir/srv/scripts}"
    static_target="${LITELLM_STATIC_TARGET:-/srv/scripts}"
    models_dir="${LITELLM_MODELS_DIR:-$stack_dir/green/models}"
    legacy_nginx_config=""
    database_host=""
    validation_config_source="$stack_dir/green"
fi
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
archive_shared_group="${LITELLM_ARCHIVE_GROUP:-nas-sync}"

missing_commands=()
for command in docker python3 sha256sum flock install mktemp stat find grep awk getent findmnt; do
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

if [[ "$internal_mode" == true ]]; then
    required_stack_paths=(
        "$config_source"
        "$callbacks_file"
        "$ssl_dir"
        "$static_dir"
        "$legacy_nginx_config"
    )
else
    required_stack_paths=(
        "$config_source"
        "$models_dir"
        "$callbacks_file"
        "$ssl_dir"
        "$static_dir"
    )
fi
for path in "${required_stack_paths[@]}"; do
    [[ -e "$path" ]] || block "Required production source path not found: $path"
done

backup_parent="$(dirname -- "$backup_dir")"
if [[ "$internal_mode" == true ]]; then
    if [[ ! -d "$backup_parent" ]]; then
        block "Deployment backup parent directory not found: $backup_parent"
        printf 'FIX: sudo install -d -o %s -g %s -m 0700 %s\n' \
            "$(id -un)" "$(id -gn)" "$backup_parent" >&2
    elif [[ "$backup_parent" != /data/* && "$backup_parent" != /data ]]; then
        block "Internal deployment backups must be placed below /data: $backup_dir"
    elif [[ ! -w "$backup_parent" ]]; then
        block "Deployment backup parent directory is not writable by $(id -un): $backup_parent"
        printf 'FIX: sudo chown %s:%s %s && sudo chmod 0700 %s\n' \
            "$(id -un)" "$(id -gn)" "$backup_parent" "$backup_parent" >&2
    fi
    if ! getent group "$archive_shared_group" >/dev/null 2>&1; then
        block "Archive shared group not found: $archive_shared_group"
    fi
    if [[ -d "$models_dir" && -n "$(find "$models_dir" -mindepth 1 -print -quit)" ]]; then
        block "Internal models compatibility directory must be empty: $models_dir"
    fi
    if [[ "$check_only" == true && ! -d "$models_dir" ]]; then
        block "Missing internal models compatibility directory: $models_dir. Rerun without --check to create it."
    fi
fi

if [[ "$check_only" == false ]]; then
    install -d -m 700 "$state_root" "$state_root/env" "$state_root/nginx" "$state_root/secrets"
    if [[ -d "$backup_parent" ]]; then
        install -d -m 700 "$backup_dir"
    fi
    if [[ "$internal_mode" == true ]]; then
        install -d -m 755 "$models_dir"
    fi
fi

if [[ "$check_only" == false && -d "$state_root" ]]; then
    exec 8>"$state_root/deploy.lock"
    flock -n 8 || {
        printf 'Another deployment or preparation is already running.\n' >&2
        exit 1
    }
fi

if [[ ! -f "$compose_env" && "$check_only" == true ]]; then
    block "Missing $compose_env. Rerun without --check to create it from the release template."
elif [[ "$check_only" == false ]]; then
    compose_source="$compose_env_example"
    compose_note="Created $compose_env from the release template"
    if [[ -f "$compose_env" ]]; then
        compose_source="$compose_env"
        compose_note="Updated deployment paths in $compose_env"
    fi
    python3 "$checks_script" seed-compose \
        --source "$compose_source" \
        --target "$compose_env" \
        --state-root "$state_root" \
        --stack-dir "$stack_dir" \
        --archive-dir "$archive_dir" \
        --config-source "$config_source" \
        --static-dir "$static_dir" \
        --static-target "$static_target" \
        --ssl-dir "$ssl_dir" \
        --models-dir "$models_dir" \
        --callbacks-file "$callbacks_file" \
        --deploy-backup-dir "$backup_dir"
    chmod 600 "$compose_env"
    note "$compose_note"
fi

template_pairs=("$prometheus_example:$prometheus_config:644")
if [[ "$internal_mode" == false ]]; then
    template_pairs+=("$nginx_example:$nginx_config:600")
fi
for template_pair in "${template_pairs[@]}"; do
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

if [[ "$internal_mode" == true && ! -f "$nginx_config" ]]; then
    if [[ "$check_only" == true ]]; then
        block "Missing $nginx_config. Rerun without --check to create it from the legacy Nginx configuration."
    elif [[ -f "$legacy_nginx_config" ]]; then
        python3 "$checks_script" inject-ui-routes \
            --source "$legacy_nginx_config" \
            --target "$nginx_config"
        chmod 600 "$nginx_config"
        note "Created $nginx_config from the legacy Nginx configuration"
    fi
fi

if [[ -n "$legacy_container" ]]; then
    legacy_json="$(mktemp)"
    trap 'rm -f "$legacy_json"' EXIT
    if docker inspect "$legacy_container" >"$legacy_json" 2>/dev/null; then
        import_args=(
            import-legacy
            --inspect "$legacy_json"
            --runtime "$runtime_env"
            --migrations "$migrations_env"
            --password "$postgres_password_file"
        )
        if [[ -n "$database_host" ]]; then
            import_args+=(--database-host "$database_host")
        fi
        if ! python3 "$checks_script" "${import_args[@]}"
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
    --source "$config_source" \
    --target "$rendered_target" \
    --edge-subnet "$edge_subnet" >/dev/null
then
    block "Could not render $config_file from $config_source"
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
    validate_args=(
        validate-env
        --compose "$compose_env"
        --example "$compose_env_example"
        --runtime "$runtime_env"
        --migrations "$migrations_env"
        --password "$postgres_password_file"
        --compose-file "$compose_file"
        --stack-dir "$stack_dir"
        --state-root "$state_root"
        --archive-dir "$archive_dir"
        --config-source "$validation_config_source"
        --callbacks-file "$callbacks_file"
    )
    if [[ -n "$database_host" ]]; then
        validate_args+=(--database-host "$database_host")
    fi
    if ! validation_output="$(python3 "$checks_script" "${validate_args[@]}")"; then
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
            --ssl-root "$ssl_dir"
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
    archive_blockers_before=$blockers
    archive_owner="$(stat -c '%u' "$archive_dir")"
    archive_group="$(stat -c '%G' "$archive_dir")"
    archive_mode="$(stat -c '%a' "$archive_dir")"
    if [[ "$archive_owner" != "$runtime_uid" || "$archive_group" != "$archive_shared_group" ]] || (( (8#$archive_mode & 8#2000) == 0 )); then
        block "Archive directory ownership or setgid mode is not ready: $archive_dir owner=$archive_owner group=$archive_group mode=$archive_mode"
    fi
    if [[ -n "$(find "$archive_dir" -type d ! -perm 2770 -print -quit)" ]]; then
        block "Archive directories must use mode 2770: $archive_dir"
    fi
    if [[ -n "$(find "$archive_dir" -type f ! -perm 0660 -print -quit)" ]]; then
        block "Archive files must use mode 0660: $archive_dir"
    fi
    if [[ -n "$(find "$archive_dir" \( ! -uid "$runtime_uid" -o ! -group "$archive_shared_group" \) -print -quit)" ]]; then
        block "Archive tree must be owned by $runtime_uid:$archive_shared_group: $archive_dir"
    fi
    if [[ $blockers -gt $archive_blockers_before ]]; then
        printf 'FIX: sudo setfacl -R -b %s && sudo chown -R %s:%s %s && sudo find %s -type d -exec chmod 2770 {} + && sudo find %s -type f -exec chmod 0660 {} +\n' \
            "$archive_dir" "$runtime_uid" "$archive_shared_group" "$archive_dir" "$archive_dir" "$archive_dir" >&2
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
    if [[ "$internal_mode" == true ]]; then
        docker_root="$(docker info --format '{{.DockerRootDir}}')"
        [[ "$docker_root" == /data/* ]] || block "Docker data root must be below /data: $docker_root"
        if command -v containerd >/dev/null 2>&1; then
            containerd_root="$(
                containerd config dump 2>/dev/null |
                    awk -F" = " '$1 == "root" {gsub(/\047/, "", $2); print $2; exit}'
            )"
            [[ -n "$containerd_root" ]] || block "Could not read the containerd data root"
            [[ -z "$containerd_root" || "$containerd_root" == /data/* ]] ||
                block "Containerd data root must be below /data: $containerd_root"
        else
            block "containerd CLI not found; cannot verify the containerd data root"
        fi
    fi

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
        compose_json="$(mktemp)"
        trap 'rm -f "${candidate_release_env:-}" "${rendered_target:-}" "${legacy_json:-}" "${compose_json:-}"' EXIT
        if ! docker compose \
            --env-file "$compose_env" \
            --env-file "$candidate_release_env" \
            -f "$compose_file" \
            config --format json > "$compose_json"
        then
            block "Could not resolve the effective Compose environment"
        elif [[ -f "$runtime_env" ]] && ! effective_output="$(
            python3 "$checks_script" validate-effective-env \
                --runtime "$runtime_env" \
                --compose-json "$compose_json"
        )"; then
            while IFS= read -r line; do
                [[ -n "$line" ]] && block "$line"
            done <<< "$effective_output"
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
    chmod 700 "$state_root" "$state_root/env" "$state_root/nginx" "$state_root/secrets"
    [[ -d "$backup_dir" ]] && chmod 700 "$backup_dir"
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
    if [[ "$internal_mode" == true ]]; then
        printf 'The first-cutover script will stop every legacy project container before starting the new stack.\n'
    else
        printf 'For the first cutover, stop the legacy project before running deployment.\n'
    fi
fi
if [[ "$internal_mode" == true ]]; then
    printf 'First cutover: bash %s %s --legacy-project litellm-offline\n' \
        "$script_dir/first-cutover-production.sh" "$version"
else
    printf 'Deploy: bash %s %s\n' "$script_dir/deploy-production.sh" "$version"
fi
