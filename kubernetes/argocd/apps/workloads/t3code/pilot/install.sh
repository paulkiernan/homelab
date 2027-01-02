#!/bin/sh
# Install upstream release builds into a pod-local volume. The server mounts it read-only.
set -eu
t3_version=0.1.17
codex_version=0.177.3

case "$(uname -m)" in
    aarch64)
        t3_arch=arm64
        codex_arch=aarch64
        t3_sha=16e3f22dcad0a3263d8c8908961ab085a7ccdfcbc69abd9400f262a7def0f931
        codex_sha=88db59695c8cf9637ae9ac9978e037d969d11c1d862f7e26847af44803746080
        ;;
    x86_64)
        t3_arch=x64
        codex_arch=x86_64
        t3_sha=bf4f5fb427ccc44d980f67884252febc8f34f5902ac07734c1cac2b2b33f332e
        codex_sha=bd983f2a0525cef736287e86eccc741b51867252eea891ecc2967ad6c83e191a
        ;;
    *) echo "Unsupported worker architecture" >&2; exit 1 ;;
esac

unpack() {
    curl -q --proto '=https' --proto-redir '=https' --fail --silent --show-error --location \
        --retry 3 --connect-timeout 15 --max-time 300 --output release.tgz "$1"
    printf '%s  release.tgz\n' "$2" | sha256sum --check -
    tar -xzf release.tgz --no-same-owner --strip-components="$3"
    rm release.tgz
}

# The init container's working directory is the root of its emptyDir.
unpack "https://github.com/pingdotgg/t3code/releases/download/v$t3_version/t3-$t3_version-linux-$t3_arch.tar.gz" "$t3_sha" 1
name="codex-$codex_arch-unknown-linux-musl"
unpack "https://github.com/openai/codex/releases/download/rust-v$codex_version/$name.tar.gz" "$codex_sha" 0
mv "$name" codex
# Keep T3 next to its bundled client, libraries and resource monitor.
printf '%s\n' '#!/bin/sh' 'exec /opt/worker/t3 "$@"' > launcher
chmod 755 launcher codex t3
