# T3 diagnostics pilot

The pilot covers the two public websites in `disconnect` and aggregate node
readiness. A T3 process can request these diagnostics even when its thread
doesn't have the MCP tool enabled. Treat the whole pod as one client.

## Before merging

1. From a trusted device, remove `homelab` and deployment-related writes from
   the shared GitHub login. Check cached Git credentials, SSH keys, alternate
   logins and write access to deployed image sources and tags. The two sites
   use mutable `latest` tags. Retain the shared login for unrelated repositories.
   This PR does not change the token or GitHub settings.
2. Keep the ability to merge outside T3. Check branch protection, admin
   bypass, required CI and any auto-merge exceptions. A token acting as
   the owner cannot provide an independent review boundary. Use a separate
   non-privileged fork identity for future agent PRs or export a patch.
3. Review RBAC, selectors and the resolved image digest. Keep `disconnect`
   dedicated to the pilot. The service can list every pod and event and read
   every container log in that namespace. It can also read the full
   `disconnect` Application and the two named Deployments. Kubernetes RBAC
   cannot filter those objects down to individual fields.
4. Have an independent workstation with GitHub and cluster access ready.
   Run `task t3code:diagnostics-test` with Python 3.11+ and OpenSSL 3.
   Merge during a maintenance window. The T3 Deployment uses Recreate
   and will interrupt sessions while it remounts its home volume.

## First sync

Wait for ArgoCD to reconcile automatically. From the admin workstation run

```sh
kubectl -n argocd get applications homelab-mcp t3code disconnect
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
both sites. No secret belongs in the tool configuration.

## What crosses the boundary

T3 starts a ConfigMap-mounted stdio client. Each request opens a fresh mutual
TLS connection to `diagnostics.homelab-mcp.svc:8443`. The server accepts up to
60 authenticated requests per minute per process, 16 KiB per request. It
records tool names and outcomes on stdout. There is no thread-level identity.
The server reads its rotating ServiceAccount token for each Kubernetes call.

| Tool | Scope |
| --- | --- |
| `cluster_health` | Total and ready node counts |
| `application_status` | Sync, health and revision of the child ArgoCD Application |
| `rollout_status` | Observed generation and replica counts |
| `pod_status` | Pod names, readiness, restarts, waiting and exit reasons |
| `pod_events` | Warning reason counts from up to 100 retained pod events |
| `resource_usage` | Peak working set, CPU and restarts over 15m, 1h or 6h |
| `log_summary` | HTTP classes and error counts for one current or previous container, bounded to one hour, 100 lines and 16 KiB |

Workload arguments are limited to `disconnect-2022` and `disconnect-2023`.
Log classification is approximate. Messages, URLs, headers and arbitrary
PromQL never enter the tool response. Treat results as untrusted data that
may be recorded in T3 history, backups and provider requests.

The server is trusted. Its egress includes CoreDNS, the API server on TCP
6443 and Prometheus on TCP 9090. A compromised server could access other
Prometheus endpoints, including the remote write receiver. L3/L4 policy
does not enforce HTTP verbs or queries. Keep the service isolated, review
runtime updates and avoid expanding access to sensitive namespaces.

## Proposing a deployment

Commit manifests on a topic branch. Run `task kubernetes:kustomize-build`,
`task kubernetes:kubeconform` and `task sops:check`. Provide the rendered
changes, impact, dependencies and a rollback plan with the PR. If no
authorized fork is available, use `git format-patch --stdout origin/main..HEAD`
and hand the patch to the owner privately. Keep incident data out of public PRs.

After human review, CI and merge, wait for ArgoCD. Check the child
Application reports the merged revision (or a verified descendant),
Synced and Healthy. Confirm updated and available replica counts and pod
readiness. If verification fails, report the evidence and propose a revert
for review. Do not force a sync or edit live resources. The pilot cannot
verify other applications or prove which image a mutable tag resolved to.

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
  the two cross-namespace RoleBindings. Verify removal from a workstation.
  The client Secret is optional so T3 can start during diagnostics outages.
