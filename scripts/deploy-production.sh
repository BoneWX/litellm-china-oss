#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    printf 'Usage: %s <version> [--rollback]\n' "$0" >&2
    exit 2
}

version="${1:-}"
mode="${2:-deploy}"
[[ -n "$version" ]] || usage
[[ "$version" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || {
    printf 'Invalid version: %s\n' "$version" >&2
    exit 2
}
case "$mode" in
    deploy|--rollback) ;;
    *) usage ;;
esac

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
release_root="${LITELLM_RELEASE_ROOT:-$HOME/litellm-releases}"
state_root="${LITELLM_STATE_ROOT:-$HOME/litellm-production}"
release_dir="${LITELLM_RELEASE_DIR:-$release_root/$version}"
compose_file="${LITELLM_COMPOSE_FILE:-$script_dir/docker-compose.yml}"
compose_env="${LITELLM_COMPOSE_ENV:-$state_root/compose.env}"
release_env="$state_root/release.env"
configured_backup_dir=""
configured_config_source=""
if [[ -f "$compose_env" ]]; then
    while IFS= read -r line || [[ -n "$line" ]]; do
        line="${line%$'\r'}"
        if [[ "$line" == LITELLM_DEPLOY_BACKUP_DIR=* ]]; then
            configured_backup_dir="${line#*=}"
        elif [[ "$line" == LITELLM_DEPLOY_CONFIG_SOURCE=* ]]; then
            configured_config_source="${line#*=}"
        fi
    done < "$compose_env"
fi
backup_dir="${LITELLM_BACKUP_DIR:-${configured_backup_dir:-$state_root/backups}}"
config_source="${LITELLM_DEPLOY_CONFIG_SOURCE:-${configured_config_source:-}}"
archive_dir="${LITELLM_ARCHIVE_DIR:-/opt/litellm/backups}"
edge_subnet="${LITELLM_EDGE_SUBNET:-172.30.250.0/24}"
internal_subnet="${LITELLM_INTERNAL_SUBNET:-172.30.251.0/24}"
config_file="$state_root/config.yaml"
archive="$release_dir/litellm-images-$version.tar"
checksum="$archive.sha256"
manifest="$release_dir/release.json"
candidate_env="$release_dir/release.env"

mkdir -p "$state_root" "$backup_dir"
export LITELLM_STATE_DIR="$state_root"
export LITELLM_ARCHIVE_DIR="$archive_dir"
export LITELLM_STACK_DIR="${LITELLM_STACK_DIR:-/opt/litellm/litellm-offline}"
export LITELLM_CONFIG_FILE="$config_file"
export LITELLM_EDGE_SUBNET="$edge_subnet"
export LITELLM_INTERNAL_SUBNET="$internal_subnet"

for command in docker python3 sha256sum flock install mktemp; do
    command -v "$command" >/dev/null 2>&1 || {
        printf 'Required command not found: %s\n' "$command" >&2
        exit 1
    }
done

for file in "$archive" "$checksum" "$manifest" "$compose_file" "$compose_env"; do
    [[ -f "$file" ]] || {
        printf 'Required file not found: %s\n' "$file" >&2
        exit 1
    }
done
if [[ ! -d "$archive_dir" ]]; then
    printf 'Archive directory not found: %s\n' "$archive_dir" >&2
    exit 1
fi
config_source="${config_source:-$LITELLM_STACK_DIR/green/config.yaml}"
[[ -f "$config_source" ]] || {
    printf 'Production config source not found: %s\n' "$config_source" >&2
    exit 1
}

python3 "$script_dir/render-production-config.py" \
    --source "$config_source" \
    --target "$config_file" \
    --edge-subnet "$edge_subnet"

exec 9>"$state_root/deploy.lock"
flock -n 9 || {
    printf 'Another deployment is already running.\n' >&2
    exit 1
}

compose_with_env() {
    local env_file="$1"
    shift
    docker compose \
        --env-file "$compose_env" \
        --env-file "$env_file" \
        -f "$compose_file" \
        "$@"
}

compose() {
    compose_with_env "$candidate_env" "$@"
}

start_release() {
    local env_file="$1"
    compose_with_env "$env_file" up -d --wait --wait-timeout 180 \
        postgres ocr-adapter litellm metrics ui nginx prometheus
}

verify_release() {
    local env_file="$1"
    compose_with_env "$env_file" exec -T nginx \
        wget -q -O /dev/null http://127.0.0.1/health/readiness || return 1
    compose_with_env "$env_file" exec -T nginx \
        wget -q -O /dev/null http://127.0.0.1/ui || return 1
    compose_with_env "$env_file" exec -T litellm python3 -c \
        "import urllib.request; urllib.request.urlopen('http://metrics:4001/health', timeout=5)" || return 1
}

printf 'Verifying release archive...\n'
(
    cd "$release_dir"
    sha256sum -c "$(basename "$checksum")"
)

printf 'Loading images for %s...\n' "$version"
docker load --input "$archive"

for image in \
    "litellm-runtime:$version" \
    "litellm-ui:$version" \
    "litellm-migrations:$version"
do
    docker image inspect "$image" >/dev/null
done

previous_env="$(mktemp)"
trap 'rm -f "$previous_env" "$candidate_env"' EXIT
if [[ -f "$release_env" ]]; then
    cp "$release_env" "$previous_env"
fi

printf '%s\n' \
    "LITELLM_RUNTIME_IMAGE=litellm-runtime:$version" \
    "LITELLM_UI_IMAGE=litellm-ui:$version" \
    "LITELLM_MIGRATIONS_IMAGE=litellm-migrations:$version" \
    > "$candidate_env"

compose config -q
compose up -d --wait --wait-timeout 120 postgres

backup_file=""
backup_required=true
if [[ "$mode" == "rollback" ]]; then
    printf 'Rollback mode: skipping database backup and migrations.\n'
    backup_required=false
elif [[ ! -f "$release_env" ]]; then
    printf 'First componentized release: full database backup required.\n'
else
    if compose --profile migration run --rm --no-deps migrations --has-pending-migrations; then
        pending_check_status=0
    else
        pending_check_status=$?
    fi
    case "$pending_check_status" in
        0)
            printf 'No pending Prisma migrations: skipping full database backup.\n'
            backup_required=false
            ;;
        10)
            printf 'Pending Prisma migrations: full database backup required.\n'
            ;;
        *)
            printf 'Could not determine pending Prisma migrations: keeping full database backup.\n' >&2
            ;;
    esac
fi

if [[ "$backup_required" == true ]]; then
    mkdir -p "$backup_dir"
    backup_file="$backup_dir/pre-${mode#--}-$version-$(date -u +%Y%m%dT%H%M%SZ).dump"
    printf 'Backing up PostgreSQL to %s...\n' "$backup_file"
    compose exec -T postgres \
        sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' \
        > "$backup_file"
    test -s "$backup_file"
    sha256sum "$backup_file" > "$backup_file.sha256"
fi

if [[ "$mode" == "deploy" ]]; then
    printf 'Running database migrations...\n'
    compose --profile migration run --rm migrations
else
    printf 'Rollback mode: skipping database migrations.\n'
fi

printf 'Starting release %s...\n' "$version"
if ! start_release "$candidate_env" || ! verify_release "$candidate_env"; then
    printf 'Release %s failed to start or pass health checks.\n' "$version" >&2
    if [[ -s "$previous_env" ]]; then
        printf 'Restoring the previous running release...\n' >&2
        start_release "$previous_env" || true
    fi
    exit 1
fi

if ! install -m 0644 "$candidate_env" "$release_env.tmp" || ! mv "$release_env.tmp" "$release_env"; then
    printf 'Could not persist %s. Restoring the previous release.\n' "$release_env" >&2
    if [[ -s "$previous_env" ]]; then
        start_release "$previous_env" || true
    fi
    exit 1
fi

printf 'Release %s is active.\n' "$version"
printf 'Database backup: %s\n' "${backup_file:-skipped}"
printf 'Active image tags: %s\n' "$release_env"
