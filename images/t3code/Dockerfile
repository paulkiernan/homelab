# syntax=docker/dockerfile:1
# T3 Code (https://github.com/pingdotgg/t3code) as an always-on server, with the
# agents it drives: Claude Code, Pi and oh-my-pi. Deployed by
# kubernetes/argocd/apps/workloads/t3code; its RUNBOOK.md covers building,
# upgrading and first-run setup.
#
# Upstream publishes no container image. Its supported server install is the
# install script plus `t3 serve`, which is what this does.
#
# Everything is installed outside /home/agent: the PVC mounts there and would
# hide anything the build left in it. Logins, settings, threads and repos live
# on the PVC; programs live in the image.
#
# amd64 only: the pod runs on k8s-worker-05, and the Chrome checksum below is
# for linux64.
FROM node:24.24.0-trixie-slim AS base

# The image tag is <T3CODE_VERSION>-<IMAGE_REVISION>. Bump IMAGE_REVISION for a
# change that keeps the T3 version; reset it to 1 when T3CODE_VERSION moves.
# Renovate proposes updates to each version below its `# renovate:` comment,
# in one PR a week (.github/renovate.json5).
# renovate: datasource=github-releases depName=pingdotgg/t3code
ARG T3CODE_VERSION=0.1.15
ARG IMAGE_REVISION=3
# renovate: datasource=npm depName=@anthropic-ai/claude-code
ARG CLAUDE_CODE_VERSION=2.1.346
# renovate: datasource=npm depName=@earendil-works/pi-coding-agent
ARG PI_VERSION=1.10.0
# renovate: datasource=github-releases depName=can1357/oh-my-pi
ARG OMP_VERSION=19.5.1
# renovate: datasource=github-releases depName=cli/cli
ARG GH_VERSION=2.107.0
# Each T3 release pins one chrome-headless-shell: VERSION and the linux64
# sha256 in apps/server/src/preview/PreviewBrowser.ts at the release tag. Bump
# these with T3CODE_VERSION. If they fall behind nothing breaks: T3 downloads
# its own pinned copy into ~/.t3/tools on the PVC the first time a tab opens.
ARG CHROME_VERSION=158.0.8127.88
ARG CHROME_SHA256=63401333cc587645bfaeea7f0c90958b327d249251e23954a47f30112ca23d5b

LABEL org.opencontainers.image.source="https://github.com/paulkiernan/homelab" \
      org.opencontainers.image.description="T3 Code server with Claude Code, Pi and oh-my-pi" \
      org.opencontainers.image.version="${T3CODE_VERSION}-${IMAGE_REVISION}"

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

# Base tools for the agents, plus what this image needs itself: tini to reap
# the processes agents leave behind, openssl for omp's signature check, and
# rsync and sqlite3 for the nightly backup job, which runs this image too.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates curl git jq less openssh-client openssl procps python3 \
        ripgrep rsync sqlite3 tini tmux unzip xz-utils \
    && rm -rf /var/lib/apt/lists/*

# Keep pip and its build dependencies out of the server and backup job.
FROM base AS validation
# renovate: datasource=github-releases depName=go-task/task
ARG TASK_VERSION=v3.38.0
# renovate: datasource=docker depName=registry.k8s.io/kustomize/kustomize
ARG KUSTOMIZE_VERSION=v5.8.3
# renovate: datasource=github-releases depName=yannh/kubeconform
ARG KUBECONFORM_VERSION=v0.8.0
# renovate: datasource=github-releases depName=mikefarah/yq
ARG YQ_VERSION=v4.54.3
# renovate: datasource=github-releases depName=getsops/sops
ARG SOPS_VERSION=v3.13.3
# renovate: datasource=github-releases depName=rhysd/actionlint
ARG ACTIONLINT_VERSION=v1.7.12
# renovate: datasource=github-releases depName=koalaman/shellcheck
ARG SHELLCHECK_VERSION=v0.12.0
COPY install-validation.sh requirements.txt /tmp/checks/
RUN apt-get update && apt-get install -y --no-install-recommends python3-pip \
    && bash /tmp/checks/install-validation.sh /out

FROM base AS server

# GitHub CLI from its release, checked against the release's checksums.
RUN deb="gh_${GH_VERSION}_linux_$(dpkg --print-architecture).deb" \
    && curl -fsSLo "/tmp/${deb}" "https://github.com/cli/cli/releases/download/v${GH_VERSION}/${deb}" \
    && curl -fsSL "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_checksums.txt" \
        | grep " ${deb}\$" | (cd /tmp && sha256sum -c -) \
    && dpkg -i "/tmp/${deb}" \
    && rm "/tmp/${deb}" \
    && gh --version

# T3 Code through the official installer, which verifies the release archive
# against its SHA256SUMS. T3CODE_HOME here only says where the program goes;
# at runtime T3 keeps its state in its default home, ~/.t3, on the PVC.
# The installer unpacks into a mktemp directory (mode 0700) and keeps the
# archive's file owner (UID 1001), so hand the tree to root and make it
# readable, but not writable, by the agent user.
RUN curl -fsSLo /tmp/t3-install.sh https://t3.codes/install.sh \
    && T3CODE_VERSION="${T3CODE_VERSION}" T3CODE_HOME=/opt/t3 T3CODE_INSTALL_BIN_DIR=/usr/local/bin \
        sh /tmp/t3-install.sh \
    && rm /tmp/t3-install.sh \
    && chown -R root:root /opt/t3 \
    && chmod -R a+rX,go-w /opt/t3 \
    && t3 --version

# Claude Code: its postinstall script picks the native binary for this
# platform, so it runs with scripts. Pi: --ignore-scripts, as providers-pi.md
# says. Both land in /usr/local, which the agent user can't write, so neither
# can update itself; upgrades come from rebuilding this image.
RUN npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@${CLAUDE_CODE_VERSION}" \
    && npm install -g --no-fund --no-audit --ignore-scripts "@earendil-works/pi-coding-agent@${PI_VERSION}" \
    && npm cache clean --force \
    && claude --version \
    && pi --version

# oh-my-pi through its installer, which checks the binary against the
# release's signed manifest. T3 runs it as a Local ACP command (`omp acp`).
RUN curl -fsSLo /tmp/omp-install.sh https://omp.sh/install \
    && PI_INSTALL_DIR=/usr/local/bin sh /tmp/omp-install.sh --binary --ref "v${OMP_VERSION}" \
    && rm /tmp/omp-install.sh \
    && omp --version

# Headless Chrome for T3's browser panel, visual replies and agent screenshots,
# laid out the way T3's own installer would (<base-dir>/tools/...). The
# entrypoint links it into ~/.t3/tools. `t3 browser setup` then installs the
# libraries and fonts it finds missing. Its AppArmor step only runs when the
# build host's kernel restricts user namespaces, and has no effect on Talos,
# which has no AppArmor.
RUN [ "$(dpkg --print-architecture)" = amd64 ] \
    && dir="/opt/t3-browser/tools/chrome-headless-shell/linux64/${CHROME_VERSION}" \
    && curl -fsSLo /tmp/chrome.zip \
        "https://storage.googleapis.com/chrome-for-testing-public/${CHROME_VERSION}/linux64/chrome-headless-shell-linux64.zip" \
    && echo "${CHROME_SHA256}  /tmp/chrome.zip" | sha256sum -c - \
    && mkdir -p "${dir}" /tmp/chrome \
    && unzip -q /tmp/chrome.zip -d /tmp/chrome \
    && mv /tmp/chrome/chrome-headless-shell-linux64/* "${dir}/" \
    && chmod -R a+rX,go-w /opt/t3-browser \
    && rm -rf /tmp/chrome /tmp/chrome.zip \
    && t3 browser setup --base-dir /opt/t3-browser \
    && rm -rf /var/lib/apt/lists/* \
    && "${dir}/chrome-headless-shell" --version

# Install read-only validation tools outside the home PVC. Never copy
# workstation secrets, kubeconfig or any AGE private key into the image.
COPY --from=validation /out/ /usr/local/

# The agent user, UID/GID 1000. Chrome's sandbox refuses root, and nothing
# here needs it. The base image's `node` user already has 1000; rename it.
RUN usermod --login agent --home /home/agent --move-home node \
    && groupmod --new-name agent node

# Managed policy, read by the server at startup. Root-owned, so nothing running
# as the agent user can change it:
#   - T3 Connect (T3's hosted relay) off: access is over the tailnet only.
#   - Telemetry off, including in the browsers the server opens.
#   - Self-updates off: T3 is upgraded by rebuilding this image, and an update
#     the server applied to itself would be lost on the next restart anyway.
#   - New threads start in Auto, not T3's default of Full access. Only a
#     default: Settings or the composer can still change it per thread.
# The directory first: COPY --chmod would give the parent it creates 0644 too,
# which nobody but root can enter.
RUN install -d -m 0755 /etc/t3code
COPY --chmod=0644 policy.json /etc/t3code/policy.json

# Login shells, which T3 uses to find and start providers, get their PATH from
# /etc/profile, which drops the ENV PATH below; put ~/.local/bin (npm -g, see
# NPM_CONFIG_PREFIX) back, after the image's own tools.
RUN printf '%s\n' \
        '# ~/.local/bin after the image tools (images/t3code/Dockerfile).' \
        'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) PATH="$PATH:$HOME/.local/bin" ;; esac' \
        > /etc/profile.d/t3code-path.sh

COPY --chmod=0755 entrypoint.sh /usr/local/bin/t3code-entrypoint

# DISABLE_AUTOUPDATER: Claude Code can't update itself here anyway (see
# above); this stops it trying on every start.
# NPM_CONFIG_PREFIX: `npm install -g` by an agent lands in ~/.local on the PVC
# (the image's /usr/local isn't writable). ~/.local/bin goes last on PATH, so a
# copy of claude, pi or omp installed there never shadows the pinned ones.
ENV HOME=/home/agent \
    DISABLE_AUTOUPDATER=1 \
    NPM_CONFIG_PREFIX=/home/agent/.local \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/home/agent/.local/bin

USER 1000:1000

# Everything above was installed and checked as root; check it again as the
# user that runs it, with a throwaway HOME so nothing lands in the image.
RUN export HOME=/tmp/verify \
    && t3 --version && t3 policy check /etc/t3code/policy.json \
    && bash -lc 'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) exit 1 ;; esac' \
    && task --version && kustomize version && kubeconform -v && yq --version \
    && sops --version --disable-version-check && actionlint -version && shellcheck --version \
    && yamllint --version && zizmor --version && python3 -I -c 'import yaml' \
    && claude --version && pi --version && omp --version && gh --version \
    && /opt/t3-browser/tools/chrome-headless-shell/linux64/*/chrome-headless-shell --version \
    && rm -rf /tmp/verify

WORKDIR /home/agent
EXPOSE 3773
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/t3code-entrypoint"]
