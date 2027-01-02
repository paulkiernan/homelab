#!/usr/bin/env bash
# Builds every kustomization in the repository, the way ArgoCD will, and
# fails on the first one that doesn't build.
#
# Usage: scripts/kustomize-build.sh [dir ...]
# With no directories it builds every directory with a kustomization in git.
set -o errexit
set -o nounset
set -o pipefail

if [[ $# -eq 0 ]]; then
    cd "$(git rev-parse --show-toplevel)"
    dirs=()
    while IFS= read -r dir; do
        dirs+=("${dir}")
    done < <(git ls-files -- '*kustomization.yaml' '*kustomization.yml' '*Kustomization' | xargs -n1 dirname | sort -u)
    set -- "${dirs[@]}"
fi

failed=0
for dir in "$@"; do
    # When a remote resource download fails, Kustomize tries the raw URL
    # as a Git repository. Even a transient outage can then look like a 404.
    for delay in 5 15 0; do
        if output=$(kustomize build "${dir}" 2>&1 >/dev/null); then
            break
        fi
        if [[ $delay -gt 0 && $output == *"git fetch "*"https://raw.githubusercontent.com/"* ]]; then
            echo "Remote resource download failed in $dir. Retrying in ${delay}s." >&2
            sleep "$delay"
            continue
        fi
        if [[ -n "${GITHUB_ACTIONS:-}" ]]; then
            echo "::error file=${dir}/kustomization.yaml::kustomize build failed: ${output//$'\n'/ }"
        else
            echo "ERROR: ${dir}: ${output}"
        fi
        failed=1
        break
    done
done

if [[ "${failed}" -eq 1 ]]; then
    exit 1
fi
echo "All $# kustomizations build."
