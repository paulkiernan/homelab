#!/bin/bash
# Build stage only. Install into a staging directory copied to /usr/local.
set -euo pipefail

out=$1
mkdir -p "$out/bin"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

# Verify each release before extracting the requested binary.
install_release() {
    local name=$1 asset=$2 digest=$3 member=$4
    local file="$scratch/$name.download"
    curl --fail --silent --show-error --location --retry 3 \
        "https://github.com/$asset" -o "$file"
    echo "$digest  $file" | sha256sum --check -
    if [[ -n "$member" ]]; then
        tar -xOf "$file" "$member" > "$out/bin/$name"
        chmod 0755 "$out/bin/$name"
    else
        install -m 0755 "$file" "$out/bin/$name"
    fi
}

install_release task "go-task/task/releases/download/$TASK_VERSION/task_linux_amd64.tar.gz" \
    a6241c9fbcc49bdffef907e4d6325adb074295fd094f2bfa6a2e32282c2ed06e task
install_release kustomize "kubernetes-sigs/kustomize/releases/download/kustomize%2F$KUSTOMIZE_VERSION/kustomize_${KUSTOMIZE_VERSION}_linux_amd64.tar.gz" \
    cb9e31198d3f63b44848bd0afc4c8efc56e6cfef9c93a4a39a211940e6decd61 kustomize
install_release kubeconform "yannh/kubeconform/releases/download/$KUBECONFORM_VERSION/kubeconform-linux-amd64.tar.gz" \
    9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883 kubeconform
install_release yq "mikefarah/yq/releases/download/$YQ_VERSION/yq_linux_amd64" \
    129534601871538efe0ba4c5e62a34fb1d5f469bcb975c4fddeb467d82974973 ""
install_release sops "getsops/sops/releases/download/$SOPS_VERSION/sops-$SOPS_VERSION.linux.amd64" \
    e5bec3346a873ae91d871550f3e698c1aad962aff462a080e40f25fde17fef6b ""
install_release actionlint "rhysd/actionlint/releases/download/$ACTIONLINT_VERSION/actionlint_${ACTIONLINT_VERSION#v}_linux_amd64.tar.gz" \
    8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8 actionlint
install_release shellcheck "koalaman/shellcheck/releases/download/$SHELLCHECK_VERSION/shellcheck-$SHELLCHECK_VERSION.linux.x86_64.tar.xz" \
    28827970d4166f58329182a0593f506ea54b40e34f18414ff43392baff9dc754 "shellcheck-$SHELLCHECK_VERSION/shellcheck"

# Generate entry points for the final system interpreter so the Taskfile
# and interactive Python see the same PyYAML.
packages=$(/usr/bin/python3 -c 'import site; print(site.getsitepackages()[0].removeprefix("/usr/local/"))')
/usr/bin/python3 -m pip install \
    --no-cache-dir --disable-pip-version-check --require-hashes --only-binary=:all: \
    --target "$out/$packages" -r "$(dirname "$0")/requirements.txt"
mv "$out/$packages/bin/"* "$out/bin/"
