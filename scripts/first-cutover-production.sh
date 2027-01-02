#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

usage() {
    printf 'Usage: %s <version> [--legacy-project <name>]\n' "$0" >&2
    exit 2
}

version="${1:-}"
[[ -n "$version" ]] || usage
shift
[[ "$version" =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || {
    printf 'Invalid version: %s\n' "$version" >&2
    exit 2
}

legacy_project="${LITELLM_LEGACY_PROJECT:-litellm-offline}"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --legacy-project)
            [[ $# -ge 2 ]] || usage
            legacy_project="$2"
            shift 2
            ;;
        *)
            usage
            ;;
    esac
done
[[ "$legacy_project" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || {
    printf 'Invalid legacy project name: %s\n' "$legacy_project" >&2
    exit 2
}

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
deploy_script="$script_dir/deploy-production.sh"
[[ -f "$deploy_script" ]] || {
    printf 'Deployment script not found: %s\n' "$deploy_script" >&2
    exit 1
}

mapfile -t new_containers < <(
    docker ps -aq \
        --filter label=com.docker.compose.project=litellm-components
)
if [[ ${#new_containers[@]} -gt 0 ]]; then
    printf 'The componentized project already has containers. Use deploy-production.sh for later upgrades.\n' >&2
    exit 1
fi

mapfile -t legacy_containers < <(
    docker ps -q \
        --filter label=com.docker.compose.project="$legacy_project"
)
if [[ ${#legacy_containers[@]} -eq 0 ]]; then
    printf 'No running containers found for legacy project %s.\n' "$legacy_project" >&2
    exit 1
fi

legacy_stopped=false
finalize() {
    local rc=$?
    trap - EXIT INT TERM
    if [[ "$legacy_stopped" == true && "$rc" -ne 0 ]]; then
        printf 'First cutover failed. Removing partial componentized containers without deleting volumes.\n' >&2
        mapfile -t partial_containers < <(
            docker ps -aq \
                --filter label=com.docker.compose.project=litellm-components
        )
        if [[ ${#partial_containers[@]} -gt 0 ]]; then
            docker rm -f "${partial_containers[@]}" >/dev/null 2>&1 || true
        fi
        printf 'Restarting the original containers.\n' >&2
        docker start "${legacy_containers[@]}" >/dev/null 2>&1 || true
    fi
}
trap finalize EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

printf 'Stopping legacy project %s...\n' "$legacy_project"
legacy_stopped=true
docker stop "${legacy_containers[@]}" >/dev/null

bash "$deploy_script" "$version"
legacy_stopped=false

printf 'First componentized cutover completed for %s.\n' "$version"
printf 'Previous containers remain stopped for rollback.\n'
printf 'Rollback: docker rm -f the litellm-components containers, then docker start %s\n' \
    "${legacy_containers[*]}"
