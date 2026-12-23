#!/usr/bin/env bash
# Finishes a T3CODE_VERSION bump in images/t3code/Dockerfile: resets
# IMAGE_REVISION to 1 and copies the Chrome version and linux64 checksum that
# the T3 release pins. Renovate runs it on its T3 pull requests
# (.github/renovate.json5); after a bump by hand, run it yourself.
#
# Usage: scripts/t3code-pins.sh
set -o errexit
set -o nounset
set -o pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
dockerfile=images/t3code/Dockerfile

t3=$(sed -n 's/^ARG T3CODE_VERSION=//p' "${dockerfile}")
if [[ ! "${t3}" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    echo "T3CODE_VERSION in ${dockerfile} is not a release version: '${t3}'" >&2
    exit 1
fi

source=$(curl --fail --silent --show-error --location --retry 3 \
    "https://raw.githubusercontent.com/pingdotgg/t3code/v${t3}/apps/server/src/preview/PreviewBrowser.ts")
chrome=$(sed -n 's/^export const VERSION = "\([^"]*\)";.*/\1/p' <<< "${source}")
sha=$(sed -n '/^ *linux64: {/,/}/s/.*sha256: "\([^"]*\)".*/\1/p' <<< "${source}")

# Stop rather than write a guess if upstream moves or reshapes these.
if [[ ! "${chrome}" =~ ^[0-9]+(\.[0-9]+){3}$ || ! "${sha}" =~ ^[0-9a-f]{64}$ ]]; then
    echo "Could not read the Chrome pin from T3 Code v${t3}'s PreviewBrowser.ts" >&2
    exit 1
fi

updated=$(sed \
    -e 's/^ARG IMAGE_REVISION=.*/ARG IMAGE_REVISION=1/' \
    -e "s/^ARG CHROME_VERSION=.*/ARG CHROME_VERSION=${chrome}/" \
    -e "s/^ARG CHROME_SHA256=.*/ARG CHROME_SHA256=${sha}/" \
    "${dockerfile}")
printf '%s\n' "${updated}" > "${dockerfile}"
echo "T3 Code ${t3}, image revision 1, Chrome ${chrome}"
