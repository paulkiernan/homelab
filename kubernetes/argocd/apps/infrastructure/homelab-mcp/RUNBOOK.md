# T3 diagnostics pilot

The pilot covers four public deployments across three namespaces, aggregate
node readiness and selected CouchDB metrics. A T3 process can request these diagnostics even when its thread
doesn't have the MCP tool enabled. Treat the whole pod as one client.

## Before merging

1. Use a feature branch in this repository. Keep required PRs, strict CI and
   no bypass on `main`. T3 may open and update PRs. The owner reviews and
   merges outside T3. The shared owner token can still merge passing PRs.
   Repository instructions alone cannot enforce separation of duties.
2. Review cached credentials, SSH keys and access to image publishers. The two public
   `disconnect` images use reviewed multi-architecture digests. Keep the
   digest when updating either image.
3. Review RBAC, selectors and the resolved image digest. Keep `disconnect`
   dedicated to the pilot. The service can list every pod and event and read
   every container log in that namespace. It can also read the three
   named Applications and four Deployments in full. Kubernetes RBAC
   cannot filter those objects down to individual fields.
4. Have an independent workstation with GitHub and cluster access ready.
   Run `task t3code:diagnostics-test` with Python 3.11+ and OpenSSL 3.
   Changes to the T3 Deployment interrupt sessions while it remounts its
   home volume. Server-only updates roll out separately.

## First sync

Wait for ArgoCD to reconcile automatically. From the admin workstation run

```sh
kubectl -n argocd get applications homelab-mcp t3code disconnect gibson paulynomial-index
kubectl -n homelab-mcp get pods,svc
kubectl -n agents get pods -l app=t3code
task t3code:diagnostics-verify
```

The task impersonates both service accounts for authorization checks.
It then uses the workstation's permission to run the fixed client inside
T3 and exercise the actual network path. No agent gets exec permissions.
Review null metrics, empty pod lists, unhealthy status and revision mismatches
before declaring success. Test previous logs only when a container has restarted.

From a T3 client with settings access, ask it to register `homelab` for the
homelab project only, using `t3_mcp_server_update` with this stdio definition.

```json
{
  "command": "/usr/bin/python3",
  "args": ["-I", "-B", "/opt/homelab-mcp/mcp.py"],
  "enabled": true
}
```

Open a new thread. Ask for the live revision, health and pod readiness for
both disconnect sites. No secret belongs in the tool configuration.
The status and metrics tasks use the mounted client without project registration.

## Reading Grafana metrics from T3

Run these in the homelab checkout. The diagnostics server queries the local
Prometheus data source used by Grafana. It needs no Grafana or Cloud token.

```sh
task t3code:metrics -- cluster
task t3code:metrics -- disconnect-2022 15m
task t3code:metrics -- couchdb 1h
```

Use `-- --help` for the target list. Resource windows are 15m, 1h (default)
and 6h. Restarts use Prometheus increase and can be fractional. Node and
CouchDB readiness, volume space and backup age are current samples.
Treat null as unknown. Check the scrape and chart labels if series are missing.

After the diagnostics rollout, compare the CouchDB result with Grafana.
Expect one ready pod for the current single replica. Check the last successful
`db-backup` job if its age exceeds 36 hours or is unknown. Volume free space
on NFS can reflect the shared filesystem. These metrics cannot establish
whether Obsidian sync works or backups can be restored. No CouchDB credentials,
database contents, logs or arbitrary queries are exposed by these tools.

To roll back the metrics extension, revert its PR and let ArgoCD sync.
The existing diagnostics tools continue to work without restarting T3.

## What crosses the boundary

T3 starts a ConfigMap-mounted stdio client. Each request opens a fresh mutual
TLS connection to `diagnostics.homelab-mcp.svc:8443`. The server accepts up to
60 authenticated requests per minute per process, 16 KiB per request. It
records tool names and outcomes on stdout. There is no thread-level identity.
The server reads its rotating ServiceAccount token for each Kubernetes call.

| Tool | Scope |
| --- | --- |
| `cluster_health` | Total and ready node counts |
| `couchdb_health` | Ready pod count, lowest available volume percentage and last successful backup age in seconds |
| `application_status` | Sync, health and revision of the child ArgoCD Application |
| `rollout_status` | Observed generation and replica counts |
| `pod_status` | Pod names, readiness, restarts, waiting and exit reasons |
| `pod_events` | Warning reason counts from up to 100 retained pod events |
| `resource_usage` | Peak working set, CPU and restarts over 15m, 1h or 6h |
| `log_summary` | HTTP classes and error counts for one current or previous container, bounded to one hour, 100 lines and 16 KiB |

| Application | Workload | Available diagnostics |
| --- | --- | --- |
| `disconnect` (default) | `disconnect-2022`, `disconnect-2023` | Application, rollout, metrics, pods, events and log summaries |
| `gibson` | `gibson-webgl` | Application, rollout and metrics |
| `paulynomial-index` | `paulynomial-index` | Application, rollout and metrics |
| `couchdb` | `couchdb` | Only `resource_usage` and `couchdb_health` |

Use the optional `app` argument for `application_status`. Pod events report
cumulative warning occurrences for retained events, including older pods.
`truncated` indicates another page exists. Unknown reasons stay redacted.
No pod, event or log permissions are granted outside `disconnect`.

Log classification is approximate. Messages, URLs, headers and arbitrary
PromQL never enter the tool response. Treat results as untrusted data that
may be recorded in T3 history, backups and provider requests.

The server is trusted. Its egress includes CoreDNS, the API server on TCP
6443 and Prometheus on TCP 9090. A compromised server could access other
Prometheus endpoints, including the remote write receiver. L3/L4 policy
does not enforce HTTP verbs or queries. Keep the service isolated, review
runtime updates and avoid expanding access to sensitive namespaces.

## Proposing a deployment

Run the checks in [AGENTS.md](../../../../../AGENTS.md) on a committed
topic branch. Fetch `origin/main` first. Run `task t3code:review-sites` from
the repo root with Kustomize and PyYAML installed. It compares committed
trees, so inspect any uncommitted work separately.

The check renders the three sites when their deployment files change.
It allows positive replica counts, tag or digest updates within the current
image repository, probe timing changes and setting CPU or memory requests and
limits (`50m`, `64Mi`). Removing one, or any other resource type, fails.
Other changes inside these site
directories fail the routine check, including deletions and privileged
settings. An intentional broader change needs separate policy review.
Changes elsewhere are flagged for manual review and are outside enforcement.
A passing check does not establish image provenance or enforce a human merge.
The Kubernetes CI job runs the policy from the PR base against the proposed
merge. Review changes to the workflow itself separately because a PR can
change how the check runs.

Push the branch to this repository and open a PR against `main`. Include the
rendered changes, impact, dependencies, verification and rollback plan.
Deliver any blocked workflow edits separately as patches. Keep incident
data out of public PRs.

After owner merge and ArgoCD auto-sync, run from T3 in the repo root

```sh
git fetch origin main
task t3code:diagnostics-status -- disconnect
task t3code:diagnostics-status -- gibson
task t3code:diagnostics-status -- paulynomial-index
```

Append the full merge SHA to check a particular deployment. The default
is fetched `origin/main`. A newer deployed commit must be on main and have
the identical application directory. The task verifies sync and health
before and after checking replicas, and checks individual pods only for
`disconnect`. A mutable tag does not prove which image was pulled.
Report mismatches and propose a revert PR if needed. Never force a sync.

## Rotation, troubleshooting and rollback

- Rotate before the one-year leaf expiry. From a trusted workstation run
  `task t3code:diagnostics-rotate` and `task sops:check`. Review and merge
  both encrypted bundles together. The script discards the signing key
  and encrypts the two leaf keys directly with the repository's public
  SOPS recipients. Connections can fail briefly while Secret mounts update.
  Check expiry with `openssl x509 -in /run/homelab-mcp/tls.crt -noout -enddate`
  in `task t3code:shell`.
- If diagnostics fail, check SOPS reconciliation and
  `kubectl -n homelab-mcp logs deploy/diagnostics`. Check Cilium's
  kube-apiserver identity, service target ports and Prometheus pod labels.
  TCP readiness only indicates that the listener is up.
- To stop access, set diagnostics replicas to zero in Git and remove the
  TCP 8443 exception in the T3 policy. Verify no endpoints remain. Removing
  the tool from a project alone leaves the client certificate accessible.
  Revoke any compromised GitHub credentials separately.
- For full removal, revert the pilot through a reviewed PR. Keep the
  child Application until ArgoCD has pruned its resources, including
  all cross-namespace RoleBindings. Verify removal from a workstation.
  The client Secret is optional so T3 can start during diagnostics outages.
