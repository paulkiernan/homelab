#!/usr/bin/env bash
# Fails if a SOPS file holds a value SOPS should have encrypted, or has no
# SOPS metadata at all. Files encrypted with an encrypted_regex (kubernetes/:
# data and stringData) are checked under the keys it matches; the rest
# (talos/, terraform/, secrets/) are checked everywhere.
#
# Usage: scripts/sops-check.sh [file ...]
# With no files it checks every *.sops.* file in git, untracked ones included.
set -o errexit
set -o nounset
set -o pipefail

if [[ $# -eq 0 ]]; then
    cd "$(git rev-parse --show-toplevel)"
    files=()
    while IFS= read -r file; do
        files+=("${file}")
    done < <(git ls-files --cached --others --exclude-standard -- '*.sops.*' ':!:.sops.yaml')
    set -- "${files[@]}"
fi

# One line per problem: "<file>\t<problem>". A value counts as covered by
# encrypted_regex or unencrypted_suffix when any key above it matches, as in
# SOPS itself. yq emits a string literal even when nothing before it matched,
# so each message is built from the node it reports.
# shellcheck disable=SC2016 # $re and $suffix are yq variables, not shell ones
problems=$(yq eval --no-doc '
  (.sops.encrypted_regex // "") as $re
  | (.sops.unencrypted_suffix // "") as $suffix
  | (
      (select(.sops.mac == null) | filename + "\tno SOPS metadata"),
      (select(.sops.mac != null)
        | ..
        | select(tag != "!!map" and tag != "!!seq" and tag != "!!null")
        | select(path | .[0] != "sops")
        | select($re == "" or (path | any_c(tag == "!!str" and test($re))))
        | select($suffix == "" or (path | any_c(tag == "!!str" and test($suffix + "$")) | not))
        | select(tag != "!!str" or (. != "" and (test("^ENC\[AES256_GCM,") | not)))
        | filename + "\tplaintext value at " + (path | map(tostring) | join(".")))
    )
' "$@")

if [[ -z "${problems}" ]]; then
    echo "All $# SOPS files are encrypted."
    exit 0
fi

while IFS=$'\t' read -r file problem; do
    if [[ -n "${GITHUB_ACTIONS:-}" ]]; then
        echo "::error file=${file}::${problem}"
    else
        echo "ERROR: ${file}: ${problem}"
    fi
done <<< "${problems}"
echo "Run 'task sops:encrypt' before committing."
exit 1
