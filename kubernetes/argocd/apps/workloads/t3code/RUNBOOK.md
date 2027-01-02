# T3 Code runbook

[T3 Code](https://github.com/pingdotgg/t3code) runs here as an always-on server.
Claude Code and Pi run inside it. You drive them from the T3
phone app, the T3 desktop app, or a browser at
**<https://t3.border-enigmatic.ts.net>**. That address works on the tailnet only.

| What | Where |
| --- | --- |
| Image | Private repository `paulkiernan/t3code-image` (Dockerfile, entrypoint, managed policy), built by hand into private `ghcr.io/paulkiernan/t3code-image` and deployed by digest |
| Manifests | `manifests/` here, synced by ArgoCD into namespace `agents` |
| Pod | Deployment `t3code`, 1 replica, Recreate, normally on `k8s-worker-05` |
| Home directory | PVC `t3code-home`, 100 Gi thin iSCSI LUN on the NAS (`infrastructure/synology-csi`), mounted at `/home/agent` |
| Backups | CronJob `db-backup`, 05:25 UTC, to `/volume1/kubernetes-pvs/db-backups/t3code` on the NAS, 30 days |
| Access | Tailscale Ingress `t3`; no Traefik, MetalLB or public hostname; T3 Connect locked off |
| Tasks | `task t3code:shell`, `t3code:pair`, `t3code:sessions`, `t3code:logs`, `t3code:backup` |

## How it is locked down

Agents and the browser share an identity, storage and network access.
Every process in the main container can use the GitHub login and the
[read-only diagnostics pilot](../../infrastructure/homelab-mcp/RUNBOOK.md).
Keep deployment authority and administrative credentials outside this pod.

- **No direct Kubernetes API access.** The pod has its own ServiceAccount with no token
  mounted and no RBAC. The image and the PVC have no kubeconfig.
- **No privileges.** The primary pod runs as UID/GID 1000 (`agent`) with
  `runAsNonRoot`. It drops ALL capabilities and sets
  `allowPrivilegeEscalation: false` and RuntimeDefault seccomp. The root
  filesystem is read-only; only the home directory, `/tmp`, `/var/tmp` and
  `/dev/shm` are writable.
- **Network.** In the `agents` namespace everything is denied unless a policy
  allows it:
  - Inbound: the Tailscale proxy on port 3773 and the monitoring namespace’s Alloy metrics collector on 9187.
  - Outbound: CoreDNS, the public internet, the diagnostics service over mutual
    TLS on TCP 8443 and [approved app proxies](#checking-deployed-apps) on TCP 443.
  - Denied outbound: 10/8, 172.16/12, 192.168/16 (LAN, NAS, nodes, router),
    100.64/10 (the tailnet) and 169.254/16. Other pods and Services remain blocked.
  - `manifests/app-checks.yaml` limits app traffic on both the T3 pod and
    the operator's egress proxy pods.
- **Remote access.** The operator's Ingress is used, not a Tailscale sidecar.
  The operator also runs a separate proxy for each approved outbound app.
  The T3 pod needs no auth key, `NET_ADMIN` or `/dev/net/tun`.
- **T3's managed policy** (`policy.json` in `t3code-image`, root-owned
  `/etc/t3code/policy.json`):
  - Locks T3 Connect off and turns telemetry off.
  - Turns self-updates off, because upgrades come from the image.
  - Makes **Auto** the default permission mode for new threads.
- **Claude uses your claude.ai subscription.** The pod never gets
  `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN`, because either one would
  override the subscription login. The one supported way to add a Console key
  is described in [A Console API key](#a-console-api-key).
- **Secrets are SopsSecrets.** These are `manifests/github-token.sops.yaml`,
  `manifests/mcp-tls.sops.yaml` and `manifests/ghcr-pull-secret.sops.yaml`.

**Exceptions**, each one deliberate:

1. **Chrome's sandbox is off** (`T3CODE_SERVER_BROWSER_SANDBOX=0`). See
   [Chrome's sandbox](#chromes-sandbox).
2. **The backup job's init container runs as root**, with only `CAP_CHOWN`,
   for one `chown` of its NFS directory. This is why the namespace is labelled
   `baseline` instead of `restricted`. The T3 pod itself meets `restricted`.
3. **The Synology CSI node plugin is privileged**, with host networking and
   host mounts, like every block-storage CSI driver. It runs in its own
   namespace, `synology-csi`, not next to the agents.

Agents can read everything in `/home/agent`, including your Claude, Pi
and gh logins. The diagnostics certificate is mounted separately at
`/run/homelab-mcp`. Scope the GitHub token to the repos you want agents touching, and never
include `t3code-image`: whoever can change that image controls everything here.

## Sizing

The main container requests 1 CPU and 3 Gi of memory, with a 6 Gi memory limit and no CPU
limit. That covers T3 (~300 MB) plus 2–3 agent sessions (300–600 MB each with
their tool processes) plus Chrome with a few tabs (300–800 MB), with room for
builds and tests.

- Above the 3 Gi request, this pod is the first to be evicted when
  worker-05's memory runs short, which protects music-assistant.
- No CPU limit, because throttling an agent mid-build only makes it slower.
- `/dev/shm` (1 Gi, in memory) counts against the memory limit.
- `/tmp` and `/var/tmp` share an 8 Gi `emptyDir` on the node's disk.

## Capacity and notifications

Open **Kubernetes → Homelab / T3 Code capacity** in local Grafana
(UID `homelab-t3code`). Select a busy day. Compare the **minimum** idle
cores and available memory with CPU and memory left after requests.
Instance filters host activity, Node filters scheduling estimates.
These estimates omit init containers and pod overhead. Confirm actual
requests and taints with `kubectl describe node` before placing more work.
See the [desktop and phone examples](../../monitoring/local-monitoring/ALERTS.md#t3-code-capacity).
An empty graph means unknown. The primary also needs 10m CPU and 32 MiB
for the activity exporter, capped at 100m and 64 MiB.

The first four panels and both notifications cover only the primary.
Agent CPU, memory, readiness and restarts include the optional workers.
The sidecar reads the [v0.1.17 projections](https://github.com/pingdotgg/t3code/blob/v0.1.17/packages/contracts/src/orchestrationV2.ts)
through SQLite in read-only mode on the same node. The home mount is
read-only, but the exporter can read its contents. It returns five numbers
on `/metrics`. Never add message text, repository names, thread IDs or tokens.
Grafana uses its existing cluster Discord secret. Anyone in that channel can
infer activity times. No webhook is passed to T3.

- After a minute of pending requests, review approvals, questions or sign-in prompts in T3.
- A successful run in the last three minutes triggers a completion notice.
  Completions in a continuous burst share a notice. A run can be one turn of a
  longer task. No recovery message is sent. Offline periods can miss events.
- After sync, check `up{job="t3code-activity",namespace="agents"}` is 1 and the
  four run panels populate after a completed run. Verify the Alloy pod label
  `app.kubernetes.io/name=alloy-metrics` and ServiceMonitor target if missing.
  A 503 means the database, WAL or schema could not be read. Check compatibility
  after T3 upgrades. The age graph stays empty until the first completion.

Before merging, run `task t3code:capacity-test` and regenerate monitoring assets
as described in [the alert guide](../../monitoring/local-monitoring/ALERTS.md).
Merging the default configuration restarts the primary once. Wait for idle
threads and take `task t3code:backup` first. Check the server and activity
containers are both Ready after Argo CD sync. For a failed rollout, revert
the exporter changes through a reviewed PR and verify the original one-container
pod is Ready. Follow the [alert rollback steps](../../monitoring/local-monitoring/ALERTS.md#t3-code-capacity)
before removing the Grafana rules.

## Disposable workers on ARM64 and amd64

Pick **one** source path for the existing Argo CD Application. Leave
`/manifests` selected for the primary alone. Select `/ephemeral` for the
primary plus two disposable Codex environments. The existing `/pilot` is a
different option for a persistent second home. Never deploy these as
independent Argo CD apps because they include the same primary resources.

### What survives

| Environment | Home | After pod replacement |
| --- | --- | --- |
| Primary | 100 GiB Synology iSCSI claim | Same identity and work after reattachment |
| Persistent pilot | Its own 20 GiB Synology iSCSI claim | Same identity and work, outside the nightly backup |
| Each disposable worker | Its own 4 GiB local `emptyDir` | Same address, fresh identity, no files or logins |

[ReadWriteOnce](https://kubernetes.io/docs/concepts/storage/persistent-volumes/#access-modes)
permits one writable **node per volume**. The primary and backup pods can
mount the same claim on the same node. The backup uses SQLite's online backup
API. Another claim can use another node at the same time. T3 requires a single
server per state directory even on one node. Never share the primary's home
with a worker. Our iSCSI class retains LUNs after claim deletion, so provisioning
one for every short-lived pod would leave storage to clean up on the NAS.

The StatefulSet gives each worker a distinct address and port 3773 backend.
It creates **no PVCs**. [Local emptyDir volumes](https://kubernetes.io/docs/concepts/storage/volumes/#emptydir)
survive an individual container restart. Eviction, deletion or loss of a pod
discards threads, authentication and unpushed work. Save results to Git or
export them before ending a session. Don't use these for unattended jobs
that must survive interruptions.

### Placement and startup

- Kubernetes places each worker on a different Linux worker, including Pi 4
  nodes, preferring to leave the primary's host free. The control plane is
  excluded. No Talos changes or iSCSI extensions are needed.
- Each requests 500m CPU, 1 GiB memory and 2 GiB ephemeral storage, capped
  at 1 CPU, 2 GiB memory and 7 GiB ephemeral storage. Check free disk space
  and memory at peak load. Local writes consume node disk and can wear flash.
- Workers have lower priority than normal services and cannot preempt them.
  If only one node fits, one worker starts and the other stays Pending until
  capacity is available. A Pending worker may trigger a scheduling alert.
  This is a fixed pool. It does not scale with queue depth or move active work.
- The init container downloads about 300 MB per new pod, in addition to the
  base image on a cold node. It verifies [T3](https://github.com/pingdotgg/t3code/releases/tag/v0.1.17)
  and [Codex](https://github.com/openai/codex/releases/tag/rust-v0.177.3)
  against the SHA-256 pins in `ephemeral/install.sh` before unpacking.
  The runtime is mounted read-only. Update both architecture pins together
  and check the Node image index contains both platforms. GitHub release
  outages or checksum failures block new workers. Inspect the install logs
  and check upstream release digests before changing a pin.
- Workers get Git, Node, T3 and Codex. Use the primary for its other providers,
  validation tools and browser. No primary credentials, diagnostics certificate,
  GitHub token, private image pull secret or Kubernetes API token are mounted.
  Workers have DNS and public HTTPS egress. Use HTTPS Git remotes. T3 Connect,
  telemetry and self-updates are disabled. Only the matching Tailscale proxy
  can connect to each server. No cross-environment agent links are configured.

### Enable, verify and retire

1. Run `task t3code:capacity-test`. Check capacity in Grafana and confirm
   tailnet access rules for the new devices. In a reviewed PR switch only
   the source suffix from `/manifests` to `/ephemeral` in `application.yaml`.
   Wait for auto-sync. On a trusted workstation check the following.

   ```sh
   kubectl -n argocd get application t3code
   kubectl -n agents get pods,pvc,ingress -o wide
   kubectl -n agents logs t3-scratch-0 -c install
   kubectl -n agents get endpointslices -l kubernetes.io/service-name=t3-scratch-0
   ```

2. Expect the original primary, no new claims, and one Ready endpoint per
   scheduled worker. Check the other ordinal too. If Pending, inspect
   `kubectl -n agents describe pod t3-scratch-1`. Pair each Ready worker
   privately. Replace both occurrences of `-0` in the pairing command with
   `-1` for the second device. Use its corresponding pod in the shell command.

   ```sh
   task t3code:pair T3_DEPLOYMENT=pod/t3-scratch-0 T3_URL=https://t3-scratch-0.border-enigmatic.ts.net label=scratch
   task t3code:shell T3_DEPLOYMENT=pod/t3-scratch-0
   # Inside the worker
   hostname
   uname -m
   t3 --version
   codex --version
   codex login --device-auth
   ```

3. Use a public test repository first. Clone it independently on each
   worker, add it to T3, and check `hostname` in each thread. On web or
   desktop enable **Settings → Environments → Load balancing** with the
   same Git remote and provider available on each host. Select environments
   directly on mobile. Pair and sign in again after replacement.
4. To retire, set the workers to **Manual only**, finish or export work,
   sign out of Codex and revoke pairings. Return the source to `/manifests`
   in a reviewed PR. Check worker pods and ingress disappear and the primary
   stays Ready. The StatefulSet uses `OnDelete` to avoid replacing active
   sessions during template updates. Retire and re-enable to refresh both
   workers after an upgrade.

## Second environment pilot

The default Argo CD source ends in `/manifests`. Only the selected source
is deployed. The pilot keeps every primary resource intact and adds a
separate T3 server, 20 GiB RWO claim and Tailscale address. The worker gets
no primary GitHub token, diagnostics certificate, app proxies or home.
Treat this as disposable. The nightly backup covers only the primary.
Use a public test repo and a separate provider sign-in. Leave browser
testing on the primary because this pilot keeps the browser sandbox enabled.

1. Check the dashboard and `kubectl -n synology-csi get pods -o wide`.
   The worker requires amd64 and a colocated iSCSI recovery DaemonSet pod.
   It excludes the primary host and prefers non-control-plane nodes. Only
   the control plane qualifies today. Leave the pilot off unless a full core
   and 2 GiB are spare through peak usage with room for system services.
   These are both requests and limits. No new hardware is provisioned.
2. In a reviewed PR change only the source suffix in this app's
   `application.yaml` from `/manifests` to `/pilot`. Check tailnet grants for
   the new device before use. After auto-sync, verify
   `kubectl -n agents get pods,pvc,ingress -o wide`. Expect distinct nodes,
   two bound claims and two private addresses. If Pending, check scheduling
   events instead of weakening affinity or increasing privileges.
3. From a trusted workstation pair the second environment directly.
   Keep the one-use link on the device. Do not copy the primary's credentials.

   ```sh
   task t3code:pair T3_DEPLOYMENT=deploy/t3code-worker T3_URL=https://t3-worker.border-enigmatic.ts.net label=pilot
   task t3code:shell T3_DEPLOYMENT=deploy/t3code-worker
   ```

4. Add the same Git remote and provider to both environments. On web or
   desktop enable [Settings → Environments → Load balancing](https://github.com/pingdotgg/t3code/blob/v0.1.17/docs/user/remote-access.md#balance-new-threads-across-machines).
   Start with the worker set to **Less often**. Run `hostname` and
   `git status --short` in a separate worktree on each machine, then start an
   automatic thread and check placement. A phone can select the paired
   environment directly. No server-to-server access is opened. Running threads
   stay on their host. Carry changes between hosts with Git.
5. To stop taking work, select **Manual only**. Finish or export work, log out
   and revoke worker pairings. Revert the path to `/manifests` via PR. Check
   the worker pod and ingress disappear. Pruning the worker claim is disabled
   to protect data. Expect it to remain OutOfSync until deliberately retained
   in Git or retired by an administrator. Its NAS LUN has Retain policy.

## Recover the primary on another host

Use this only for loss of the primary node with a healthy NAS. Keep one
writer. Never force-detach a potentially live iSCSI session.

1. Retire any optional workers first. Confirm control-plane capacity for the primary
   including its 6 GiB memory limit. Verify Synology CSI is healthy there.
2. Via PR set the primary Deployment replicas to zero. Wait for auto-sync.
   Verify no T3 or backup pods remain with `kubectl -n agents get pods -o wide`.
   If the node is unreachable, power it off or otherwise fence it before
   proceeding. Confirm the old attachment is gone with
   `kubectl get volumeattachment` and verify the session in SAN Manager.
3. In the next PR restore one replica and switch the source suffix to
   `/recovery`. It moves the same primary claim and caps server CPU at two
   cores. The backup follows the primary by affinity. Confirm one Ready
   pod on the alternate node, the original claim, existing threads and a
   successful backup. Stop if the mount is read-only or attachment is ambiguous.
4. To return, repeat the stop and detach checks before restoring
   `/manifests` with one replica. Never run both sources as separate apps.

## Before the first deploy

Do these on this branch before merging. Without the DSM login the PVC stays
Pending; without the pull secret the pod can't pull the image.

### 1. Put worker-05 on the iSCSI-capable Talos image

The Synology driver calls `iscsiadm` on the host. The `siderolabs/iscsi-tools`
extension provides it, and it is now in
`kubernetes/bootstrap/talos/schematics/nuc.yaml`, the schematic of
k8s-worker-05 and k8s-leader-01 in `topf.yaml`. Both run it since
2026-12-12. To move a node onto a schematic, set its `schematicId` in
`topf.yaml` and, from the LAN (the Talos API isn't on the tailnet):

```sh
task talos:upgrade node=k8s-worker-05
talosctl -n 192.168.1.205 get extensions   # iscsi-tools listed
```

The task reboots through the firmware (`powercycle`). A kexec reboot, the
Talos default, restarts straight into the new kernel. On 2026-12-11 that left
worker-05 answering ping but never starting the Talos API, and it needed a
hand power-cycle.

worker-05 reboots, so Music Assistant, Paperless and BookLore blink. A node on
this schematic also needs to be in the node list in
`infrastructure/synology-csi/application.yaml`.

### 2. Prepare the NAS (Synology prerequisites)

The NAS side is set up as follows. Keep it that way, or repeat it on a rebuilt NAS:

1. **SAN Manager** is installed (built into DSM 7).
2. **DSM user `k8s-csi`** (Control Panel → User & Group). The driver needs
   admin rights to create LUNs and iSCSI targets, so it is an administrator,
   with everything else taken away:
   - groups `administrators` and `users`
   - **No access** to every shared folder (a user's No access beats the
     group's Read/Write)
   - every application **denied** except **DSM**, whose Web API the driver
     uses
   - not allowed to change its own password, no notification mail
   - 2-step verification **off**: the driver can't answer it.
     "Enforce 2-factor authentication" (Security → Account) is off for the
     administrators group.
3. **Adaptive MFA** for administrators (Security → Account) is **on**. If DSM
   ever rates the driver's password-only login as risky, it asks for a second
   factor that the driver can't give, and provisioning fails with a login
   error in the controller's logs. If that happens, turn Adaptive MFA off;
   that applies to every administrator account.
4. **Firewall**: enabled, but the LAN interface (Bond 1) has no rules and
   allows unmatched traffic, so the nodes reach 5001 (DSM) and 3260 (iSCSI).
   If you add rules there, allow both from 192.168.1.200–205.
5. **Certificate**: DSM serves its built-in self-signed certificate (CN/SAN
   `synology`, issued by the NAS's own "Synology Inc. CA", renewed yearly).
   `client-info.sops.yaml` checks it with `tlsServerName: synology` and that
   CA in `tlsCACert`: export it from Control Panel → Security → Certificate
   → Export certificate and use `syno-ca-cert.pem` from the zip.
6. Put the password in the driver's secret, replacing
   `REPLACE_WITH_K8S_CSI_PASSWORD`; keep the quotes:

   ```sh
   sops kubernetes/argocd/apps/infrastructure/synology-csi/manifests/client-info.sops.yaml
   ```

7. Volume 1 is **Btrfs**, so SAN Manager can snapshot the LUN on a schedule
   (SAN Manager → LUN → Snapshot), which gives point-in-time copies on top of
   the nightly backup.

LUNs are thin, so the 100 Gi only uses what is written. The StorageClass is
`Retain`: deleting the PVC, or the whole app, leaves the LUN on the NAS until
you delete it in SAN Manager.

### 3. The image pull secret

The image is private on ghcr.io. Copy the pull secret the other apps use, for
example tidewood-booking's, with its namespace changed:

```sh
sops -d kubernetes/argocd/apps/workloads/tidewood-booking/manifests/ghcr-pull-secret.sops.yaml \
  | sed 's/namespace: tidewood-booking/namespace: agents/' \
  > kubernetes/argocd/apps/workloads/t3code/manifests/ghcr-pull-secret.sops.yaml
task sops:encrypt
```

Check that the copied file's `metadata.namespace` is `agents` before
encrypting.

### 4. A GitHub token for gh and git

Create a **fine-grained** personal access token at GitHub → Settings →
Developer settings:

- **Repository access**: include `homelab` for same-repository feature branches and PRs.
  Keep admin bypass disabled and require a PR with up-to-date CI on `main`. Review
  and merge outside T3. The shared owner identity can still merge a passing PR.
  Enforcing independent review requires a separate identity and merge restrictions.
  Audit other credentials and access to repositories and registries that publish deployed images.
- Give the token read/write access to Contents and Pull requests. For PRs
  that edit `.github/workflows/`, grant **Workflows read/write** as well.
  Keep Actions and Commit statuses read-only for CI results. Grant Issues
  write only for issue management. Metadata read is automatic.
- Workflows write applies to every selected repository. Prefer a token
  scoped to this repository for workflow changes. Review triggers, job
  permissions and secret access before pushing. A same-repository branch
  can run Actions before merge and may have access to repository secrets
  or package publishing. Protect sensitive credentials with GitHub
  environments restricted to the `main` branch and remove any duplicate
  repository secrets after migration.
- **Expiration**: 90 days, with a reminder to rotate it.

Then store it:

```sh
sops kubernetes/argocd/apps/workloads/t3code/manifests/github-token.sops.yaml   # replace GH_TOKEN's value
```

The pod gets it as `GH_TOKEN`, which `gh` uses before any stored login. The
reference to it is `optional`, so the pod also starts without it.

### 5. Merge

Build the image first ([Upgrading](#upgrading)). Merging to `main` then does two
things:

1. ArgoCD syncs `synology-csi` (wave 1), then `t3code` (wave 2).
2. The PVC binds once the pod is scheduled.

Check it:

```sh
kubectl get applications -n argocd synology-csi t3code
kubectl -n synology-csi get pods            # controller + one node pod on worker-05
kubectl -n agents get pvc,pods
curl -sf https://t3.border-enigmatic.ts.net/.well-known/t3/environment && echo up
```

## First-run setup

Everything here lives on the PVC, so you do it once. Open a shell in the pod:

```sh
task t3code:shell
```

### git

```sh
git config --global user.name "Your Name"
git config --global user.email "<id>+<user>@users.noreply.github.com"
gh auth status          # shows the GH_TOKEN token
gh auth setup-git       # git uses gh for https://github.com credentials
```

### Claude Code (claude.ai subscription)

```sh
claude auth login       # choose the Claude subscription, not Anthropic Console
claude auth status
```

The command prints a claude.ai URL. Open it on any device, sign in, and paste
the code it shows back into the terminal. The login lands in
`~/.claude/.credentials.json`. You can also start this sign-in from T3 itself,
under **Settings → Providers → Claude Code → Set up**.

### Pi

```sh
pi              # then /login, choose a provider (Anthropic for your Claude plan), then /quit
```

The login lands in `~/.pi/agent/auth.json`. Then enable **Pi** in T3's
**Settings → Providers**.

### Pair your phone and laptop

Your phone and laptop must be on the tailnet, with the Tailscale app
connected. Then:

```sh
task t3code:pair label=iphone      # one-time link, valid 10 minutes
```

The task runs `t3 auth pairing create --base-url https://t3.border-enigmatic.ts.net`
in the pod and prints a pairing URL, a `t3code://` app link and the token. If
`qrencode` is installed, the task also prints a QR code to scan.

- **Phone**: open the app link on the phone (AirDrop or paste it), or paste
  the pairing URL into the T3 app's add-environment screen.
- **Laptop browser**: open the pairing URL. The server serves the full web
  app; `app.t3.codes` is not used, because it only connects through T3 Connect.
- **T3 desktop app**: add an environment with the pairing URL.

Paired devices stay signed in while active. A device unused for 30 days has to
pair again.

There are no push notifications: T3 sends those through T3 Connect, which is
off. Check the app for threads waiting on you.

## Permission modes

| Mode | What it does | Use it for |
| --- | --- | --- |
| Supervised | Asks before commands and file changes | Something sensitive you want to watch step by step |
| Auto-accept edits | Edits go through; commands still ask | **Pi threads** (recommended) |
| **Auto** | Claude's own review approves routine actions and asks about risky ones | **Claude threads: the default** (set by the managed policy) |
| Full access | No prompts | Throwaway repos only |

- **Claude: Auto.** Without push notifications, a Supervised thread stops at
  every command until you happen to open the app. Auto keeps work moving and
  still stops for anything Claude's review flags.
- **Pi: Auto-accept edits.** Pi has no Auto; picking it behaves as Supervised.
- To make Full access impossible, add `"maxRuntimeMode": "auto"` under
  `limits` in `policy.json` in `t3code-image` and rebuild. Note that this still
  lets ACP agents run unprompted in Auto.

Change the default in **Settings → Threads → New threads → Permissions**, or
per thread from the composer (`mod+shift+a`).

## Seeing what the agents see

- **Browser panel**: agents open pages in the server's Chrome. You can watch a
  tab or **Take control** of it from any device, phone included. Dev servers in
  the pod open the same way, through T3's preview tunnel inside the
  authenticated connection.
- **Screenshots and files**: an image or video file linked in a reply previews
  on mobile. Tap to preview, long-press to save. HTML visual replies can embed
  local images, but only in Full access threads.
- A virtual desktop with screen recording is phase 2 (not built yet).

## Checking deployed apps

After ArgoCD syncs, run these from the homelab checkout in T3.

```sh
task t3code:check-app -- home            # GET / over HTTPS, expect 2xx
task t3code:check-app -- home --preview  # also print a temporary loopback URL
```

Open the printed URL in T3's server browser. Stop the command with Ctrl-C
when done. The bridge accepts GET and HEAD and strips cookies and credentials.
It works for Home's same-origin assets and APIs. Logins, redirects, WebSockets
and the POST refresh button need a normal tailnet browser. The check verifies
the deployed page responds. It cannot confirm an ArgoCD revision or replica count.

[Tailscale's standalone egress proxy](https://tailscale.com/docs/kubernetes-operator/egress)
resolves Home on the tailnet. Cluster DNS resolves the proxy's Service. Both
the command and preview preserve Home's HTTP Host and TLS server name and
verify the certificate. Direct MagicDNS lookup inside T3 remains unavailable.
For a specific endpoint, use the same routing with curl.

```sh
curl -fsS --max-time 20 \
  --connect-to home.border-enigmatic.ts.net:443:t3-home.tailscale.svc.cluster.local:443 \
  https://home.border-enigmatic.ts.net/healthz
```

**Scope.** All processes in T3 can reach the approved destination on TCP 443.
NetworkPolicy cannot filter encrypted HTTP methods. Only add apps whose
entire HTTPS endpoint is appropriate for this pod. Keep admin services out
of the list. The operator uses its configured proxy identity. Its tailnet
policy must permit the egress device to reach the target on TCP 443. Those
grants are managed outside this repo.

**Register another test deployment** in a reviewed PR.

1. In `manifests/app-checks.yaml`, copy the ExternalName Service with a
   unique `t3-<app>` name and the test deployment's full MagicDNS hostname.
   Add the Service name to both policies' `values` lists in the same order.
2. Add its exact name to a copy of the Service rule in `application.yaml`.
   ArgoCD must leave the operator-managed `/spec/externalName` field alone.
3. Run `task t3code:check-app-test` and the repository's manifest checks.
   After sync run `task t3code:check-app -- <app>`. Changes require no T3 restart.

If resolution fails, check the Service and generated proxy from an admin
workstation. The placeholder should become a headless Service name. For timeouts,
check that the operator pod labels still match both policies and that tailnet
grants permit the connection. For TLS errors, check the target Ingress and
certificate. Preserve verification. Revert the registration to withdraw access.

## Validation tools

From a checkout in T3, run `task --list`. Task, Kustomize, kubeconform,
yq, SOPS, ShellCheck, actionlint, zizmor, yamllint and PyYAML live in
`/usr/local` outside the home volume. Run `task t3code:review-sites` for
public-site PRs. Use `actionlint` and `zizmor --offline .github/workflows`
to check workflow changes before handing off a patch.

New SOPS files use the public recipients in `.sops.yaml`. Decryption and
key rotation stay on a trusted workstation. Never put a private key or
admin kubeconfig in the T3 pod. Use disposable data for encryption tests.

## Upgrading

The image is built in the private `paulkiernan/t3code-image` repository, which
pins every version and download hash. Self-updates are off, and the image
directories aren't writable. **Don't use T3's in-app Update button for this
server.** Any provider update it installs lands in `~/.local/bin`, which comes
last on PATH, so it is ignored.

Nothing here is automated: Renovate ignores this image, and this repository
can't build or publish it.

1. On a workstation, update and build in `t3code-image`. Its README has the
   steps. The build's summary shows the reference to deploy,
   `ghcr.io/paulkiernan/t3code-image:<tag>@sha256:<digest>`.
2. Run `task t3code:backup`. A new T3 version can migrate the database, and then
   going back means restoring that backup.
3. Open a PR that changes the reference in `manifests/deployment.yaml`,
   `manifests/db-backup.yaml` and this runbook. Merging makes ArgoCD replace the
   pod (Recreate). T3 resumes active threads when it comes back (**Settings →
   Maintenance → Continue threads after restarts**, on by default).

Kubernetes pulls by digest, so replacing a tag can't change what runs.

Check after an upgrade: `task t3code:logs`, then in `task t3code:shell` run
`t3 --version; claude --version; pi --version; gh --version`.

## Backup and restore

Every night at 05:25 UTC, the `db-backup` CronJob writes
`/volume1/kubernetes-pvs/db-backups/t3code/<UTC timestamp>/` on the NAS:

- `statev2.sqlite`: T3's database (threads, projects, settings, paired
  devices). It's copied with SQLite's online backup API while T3 runs, checked
  with `integrity_check`, and stored in rollback-journal mode.
- `home/`: the rest of `/home/agent`. Files unchanged since the night before
  are hard links, so a snapshot only costs its changes.
- **Not included**: login tokens (`~/.claude/.credentials.json`, gh's
  `hosts.yml`, `~/.pi/agent/auth.json`, legacy agent login databases,
  CodeBurn pairing state,
  `~/.ssh`, `~/.git-credentials`, T3's `userdata/secrets/`). Also excluded is
  everything rebuildable: `node_modules`, virtualenvs, caches, Go modules,
  `.next`, `.turbo`, T3's `tools/` (ACP agents, Chrome) and logs.

Snapshots are pruned after 30 days. The `HomelabDatabaseBackupStale` alert
fires if 36 hours pass without a success. The NAS also holds the live LUN, so
these backups protect against corruption, bad upgrades and agents deleting
things, but not against losing the NAS.

**A single file**: browse
`kubernetes-pvs/db-backups/t3code/<timestamp>/home/` in DSM's File Station and
copy it out. You can also give an agent the contents.

**Everything**, for example after a bad upgrade or an agent wrecking `~`:

1. Stop T3 the GitOps way: set `replicas: 0` in `manifests/deployment.yaml`,
   push, and wait until `kubectl -n agents get pods -l app=t3code` is empty.
   Running SQLite over a live server's database would corrupt it.
2. Run a one-off restore Job. This is a deliberate manual step outside ArgoCD.
   Set `SNAPSHOT`:

   ```sh
   kubectl apply -f - <<'EOF'
   apiVersion: batch/v1
   kind: Job
   metadata:
     name: t3code-restore
     namespace: agents
   spec:
     backoffLimit: 0
     ttlSecondsAfterFinished: 86400
     template:
       spec:
         restartPolicy: Never
         automountServiceAccountToken: false
         nodeSelector:
           kubernetes.io/hostname: k8s-worker-05
         imagePullSecrets:
           - name: dockerconfigjson-github-com
         securityContext:
           runAsNonRoot: true
           runAsUser: 1000
           runAsGroup: 1000
           # A brand-new volume's root belongs to root; this hands it to group 1000.
           fsGroup: 1000
           fsGroupChangePolicy: OnRootMismatch
           seccompProfile:
             type: RuntimeDefault
         containers:
           - name: restore
             image: ghcr.io/paulkiernan/t3code-image:0.1.17-2@sha256:bd8c97a23d57ff37d7e8b9449ad2d9da364206741c76ccd3d0f863b4b40045d0
             env:
               - name: SNAPSHOT
                 value: "20261212T052500Z"   # a directory name under db-backups/t3code
             command: [/bin/bash, -c]
             args:
               - |
                 set -euo pipefail
                 src="/backups/$SNAPSHOT"
                 test -f "$src/statev2.sqlite"
                 # No --delete: logins and caches (not in the backup) stay,
                 # and so do files created since the snapshot.
                 # The contents, not home/ itself: the volume's root belongs to
                 # root, and rsync fails if it can't set permissions on it.
                 shopt -s dotglob
                 rsync -a "$src"/home/* /data/
                 mkdir -p /data/.t3/userdata
                 # A leftover WAL would be replayed into the restored database.
                 rm -f /data/.t3/userdata/statev2.sqlite-wal /data/.t3/userdata/statev2.sqlite-shm
                 cp "$src/statev2.sqlite" /data/.t3/userdata/statev2.sqlite
                 echo "restored $SNAPSHOT"
             securityContext:
               allowPrivilegeEscalation: false
               capabilities:
                 drop: ["ALL"]
             volumeMounts:
               - name: data
                 mountPath: /data
               - name: backups
                 mountPath: /backups
                 subPath: db-backups/t3code
                 readOnly: true
         volumes:
           - name: data
             persistentVolumeClaim:
               claimName: t3code-home
           - name: backups
             nfs:
               server: 192.168.1.2
               path: /volume1/kubernetes-pvs
               readOnly: true
   EOF
   kubectl -n agents logs -f job/t3code-restore
   ```

3. Set `replicas: 1` again and push.
4. If the PVC itself is gone, ArgoCD creates a new empty one; restore into it
   the same way. Log in again, and pair devices again unless T3's `secrets/`
   survived.

Practised on 2026-12-31 into a scratch volume with networking blocked: 14 GB in
about 8 minutes, database and repositories intact, and T3 started. Restoring
over the live PVC, logging in again and pairing devices weren't part of it.

## Revoking access

| What | How |
| --- | --- |
| A paired phone or browser | **Settings → Sharing & access** on any paired device, or `task t3code:sessions` and then `kubectl -n agents exec deploy/t3code -- t3 auth session revoke <id>` |
| An unused pairing link | `kubectl -n agents exec deploy/t3code -- t3 auth pairing list`, then `... t3 auth pairing revoke <id>` |
| All tailnet access at once | Delete `manifests/tailscale-ingress.yaml` and push. For an immediate cut-off, also remove the `t3` machine in the Tailscale admin console |
| The GitHub token | Revoke it at GitHub → Settings → Developer settings → Fine-grained tokens. Then put a new one in `github-token.sops.yaml` and push. The pod reads `GH_TOKEN` at start, so restart it with `kubectl -n agents delete pod -l app=t3code` (the Deployment replaces it) |
| Claude | `task t3code:shell`, then `claude auth logout`. Also end the session from your claude.ai account settings if the pod might be compromised |
| Pi | `pi`, then `/logout`, or delete `~/.pi/agent/auth.json` |
| A Console API key | Revoke it in the Anthropic Console, then remove it from `anthropic-console.sops.yaml` |

If you suspect the pod itself was abused, revoke the upstream credentials
first (GitHub token, claude.ai session, Pi providers). Logging out inside
the pod doesn't help if a copy of a token already left it.

## A Console API key

Use this for unattended jobs billed to your Console org instead of your
subscription. The default Claude instance must never see an API key, so the
key goes to a **second** Claude instance with its own config directory:

1. Create `manifests/anthropic-console.sops.yaml`, a SopsSecret named
   `t3code-anthropic-console` with key `api-key`. Run `task sops:encrypt`, and
   add the file to `manifests/kustomization.yaml`.
2. In `manifests/deployment.yaml`, uncomment the `anthropic-console` volume and
   volumeMount. The key appears as a file,
   `/run/secrets/anthropic-console/api-key`, never as an environment variable.
3. In the pod:

   ```sh
   mkdir -p ~/.claude-console
   echo '{"apiKeyHelper": "cat /run/secrets/anthropic-console/api-key"}' > ~/.claude-console/settings.json
   ```

4. In T3, go to **Settings → Providers** and add a second Claude instance. Set
   **CLAUDE_CONFIG_DIR path** to `~/.claude-console`, and name it something
   like "Claude (Console)". Threads pick an instance; only this one bills the
   Console.

## Chrome's sandbox

T3 drives a headless Chrome for its browser panel. It is baked into the image
at `/opt/t3-browser` and linked into `~/.t3/tools`. Chrome normally sandboxes
its renderers in a fresh user namespace, but here:

- The pod runs with RuntimeDefault seccomp, the same profile as Docker's
  default. It lets `clone`/`unshare` create namespaces only for processes
  holding `CAP_SYS_ADMIN`.
- Chrome's fallback, a setuid helper, is blocked by
  `allowPrivilegeEscalation: false`, and chrome-headless-shell doesn't ship
  that helper anyway.

So the sandbox can't start under the required security settings, and
`T3CODE_SERVER_BROWSER_SANDBOX=0` turns it off.

What that costs: a page that exploits a Chrome bug runs as UID 1000 in this
pod, with no capabilities, the same network rules and the same files the
agents already have. Getting the sandbox back would mean a custom seccomp
profile, which would apply to the agents too:

- either `Unconfined`, which is worse than what it buys,
- or a `Localhost` profile that allows user namespaces, pushed to the node
  through a Talos machine config patch.

Checked locally under Docker's default seccomp profile, which RuntimeDefault
follows, with the pod's other restrictions: with the sandbox on, Chrome exits
with "No usable sandbox!" and `unshare -U` is refused; with it off, pages
render.

## Read-only volume

`HomelabFilesystemReadOnly`, or T3 reporting `SQLITE_IOERR`, means ext4 stopped
writing after losing its connection to the NAS. The volume stays read-only until it is fully
unmounted. Deleting the pod alone may not do that, because the replacement
starts on the same node, so hold it back until the volume detaches:

```sh
kubectl cordon k8s-worker-05
kubectl -n agents delete pod -l app=t3code
kubectl get volumeattachment   # repeat until t3code-home's PV is gone
kubectl uncordon k8s-worker-05
kubectl -n agents exec deploy/t3code -- grep /home/agent /proc/mounts
```

The last command should show `rw` without `emergency_ro`. Work done while the
volume was read-only is lost, and backups from that time hold older data.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Pod `Pending`, PVC `Pending` | `kubectl -n agents describe pvc t3code-home`, then `kubectl -n synology-csi logs statefulset/synology-csi-controller -c csi-plugin`. Usually it's the DSM login, its TLS settings, or SAN Manager missing |
| Pod stuck `ContainerCreating` | `kubectl -n synology-csi logs daemonset/synology-csi-node -c csi-plugin`. iSCSI login failures there mean worker-05 lacks `iscsi-tools` (step 1) or can't reach 192.168.1.2:3260 |
| `ImagePullBackOff` | Has the image workflow pushed the tag? Is `ghcr-pull-secret.sops.yaml` the real secret with `namespace: agents`? |
| A provider shows unavailable after a restart | Its readiness check timed out. Uncomment `T3CODE_CLAUDE_PROBE_TIMEOUT_MS` / `T3CODE_PI_PROBE_TIMEOUT_MS` in the Deployment |
| Browser tabs don't open | In `task t3code:shell`, `t3 browser setup` reports anything missing; it can't install as non-root, so fix it in the Dockerfile |
| An agent can't reach a home service | See [Checking deployed apps](#checking-deployed-apps) for reviewed HTTPS targets |
| `KubeJobFailed` for `db-backup` | `kubectl -n agents logs job/<name>`. A failed Job stays until a later one succeeds and history trims it |
