#!/bin/bash
# Starts the T3 Code server in the foreground. Runs as the agent user, with
# $HOME on the PVC. Extra arguments go to `t3 serve`.
set -euo pipefail

# Point T3 at the Chrome baked into the image. T3 looks for its pinned
# chrome-headless-shell at ~/.t3/tools/chrome-headless-shell/<platform>/<version>
# and downloads it there if it's missing; a symlink keeps that 130 MB in the
# image instead. A real directory there means T3 downloaded a different
# version itself (the image's pin fell behind), so leave it alone.
# Links left by an older image point at a version this image doesn't have.
if [ -d "$HOME/.t3/tools/chrome-headless-shell" ]; then
  find "$HOME/.t3/tools/chrome-headless-shell" -xtype l -delete
fi
for src in /opt/t3-browser/tools/chrome-headless-shell/*/*; do
  [ -d "$src" ] || continue
  dest="$HOME/.t3/tools/chrome-headless-shell/${src#/opt/t3-browser/tools/chrome-headless-shell/}"
  mkdir -p "$(dirname "$dest")"
  if [ -L "$dest" ] || [ ! -e "$dest" ]; then
    ln -sfn "$src" "$dest"
  fi
done

# The workspace for cloned repos.
mkdir -p "$HOME/code"

# An explicit port, because without one T3 picks the first free port from 3773
# up. An explicit host, so it listens on the pod IP for the Tailscale proxy.
# The state directory stays T3's default, ~/.t3, so `t3 pair` and other
# commands find it without --base-dir.
exec t3 serve --host 0.0.0.0 --port 3773 "$@"
