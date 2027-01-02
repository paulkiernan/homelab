#!/usr/bin/env bash
set -o errexit
set -o nounset
set -o pipefail

root=${1:?Kubernetes location not specified}
workdir=$(mktemp -d)
trap 'rm -rf "$workdir"' EXIT

# Check find's exit status before validating. Passing no files to kubeconform
# would read stdin instead of checking the repository.
find "${root%/}/bootstrap/argocd" "${root%/}/argocd/apps" \
    -type f -name '*.yaml' -not -name '*.sops.*' -print0 > "$workdir/files"
manifests=()
while IFS= read -r -d '' file; do
    # Skip non-manifest YAML such as configMapGenerator data files.
    if grep -qE '^kind:' "$file"; then
        manifests+=("$file")
    elif [[ $? -eq 1 ]]; then
        echo "$file - skipped (not a Kubernetes manifest)"
    else
        exit 1
    fi
done < "$workdir/files"

if [[ ${#manifests[@]} -eq 0 ]]; then
    echo "No Kubernetes manifests found under $root" >&2
    exit 1
fi

# One process shares schemas across files. Keep downloads for retries only,
# so later checks never use a stale schema from an earlier run.
kubeconform_args=(
    -strict -ignore-missing-schemas -skip Secret
    -schema-location default
    -schema-location 'https://raw.githubusercontent.com/datreeio/CRDs-catalog/main/{{.Group}}/{{.ResourceKind}}_{{.ResourceAPIVersion}}.json'
    -cache "$workdir" -verbose -summary
)

for delay in 5 15 0; do
    if kubeconform "${kubeconform_args[@]}" "${manifests[@]}" > "$workdir/results" 2>&1; then
        cat "$workdir/results"
        exit 0
    fi
    if [[ $delay -eq 0 ]] || ! grep -Fq 'failed downloading schema' "$workdir/results"; then
        cat "$workdir/results" >&2
        exit 1
    fi
    grep -F 'failed downloading schema' "$workdir/results" >&2
    echo "Schema download failed. Retrying validation in ${delay}s." >&2
    sleep "$delay"
done
