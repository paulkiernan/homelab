# Talos

The machine configuration of the cluster's [Talos Linux](https://www.talos.dev) nodes, managed
with [topf](https://github.com/postfinance/topf). Nothing applies this directory automatically:
the `talos:` tasks render the configuration and push it to the nodes.

## Layout

| Path                | Purpose                                                                         |
| ------------------- | ------------------------------------------------------------------------------- |
| `topf.yaml`         | The cluster: name, endpoint, Talos and Kubernetes versions, and the nodes       |
| `secrets.sops.yaml` | The Talos secrets bundle (`talosctl gen secrets`), SOPS-encrypted               |
| `all/`              | Patches for every node                                                          |
| `worker/`           | iSCSI scheduling label for workers, applied after the image upgrade             |
| `control-plane/`    | Patches for the control plane (k8s-leader-01)                                   |
| `node/<host>/`      | Patches for one node (none yet)                                                 |
| `schematics/`       | Image Factory schematics: `nuc.yaml` (amd64) and `rpi.yaml` (Raspberry Pi)      |
| `clusterconfig/`    | `talosconfig` for `talosctl` (git-ignored, written by `task talos:talosconfig`) |

topf builds each node's configuration from Talos's defaults, then applies the patches from
`all/`, the node's role directory and `node/<host>/`, each in file-name order. The patches are
Talos 1.14 configuration documents (`kind: KubeletConfig`, `kind: ResolverConfig`, ...),
merged by kind and name. `$patch: delete` removes a document or a key.

The templates (`*.yaml.tpl`) read each node's entry in `topf.yaml`: the hostname, the static
address on the NIC matched by `data.mac`, and the install disk in `data.installDisk`. topf
computes the schematic ID from the node's `schematicId` file and builds the installer image
`factory.talos.dev/metal-installer/<schematic>:<talosVersion>` from it.

## Tasks

Run them from the LAN: the Talos API isn't on the tailnet. `node=<host>` limits a task to one
node, and arguments after `--` go to topf. `task talos:apply mode=try` reverts after a minute
unless confirmed; use it for network changes.

| Task                              | What it does                                                       |
| --------------------------------- | ------------------------------------------------------------------ |
| `task talos:nodes`                | Each node's Talos version, schematic and readiness                 |
| `task talos:diff`                 | What `apply` would change on each node, secrets redacted           |
| `task talos:apply`                | Applies the configuration node by node, confirming each diff       |
| `task talos:upgrade`              | Upgrades Talos to `talosVersion`, node by node, with a full reboot |
| `task talos:upgrade-k8s to=<ver>` | Upgrades Kubernetes with `talosctl upgrade-k8s`                    |
| `task talos:talosconfig`          | Writes `clusterconfig/talosconfig`                                 |
| `task talos:kubeconfig`           | Fetches an admin kubeconfig into the repo root                     |
| `task talos:bootstrap`            | Builds a new cluster from nodes in maintenance mode                |
| `task talos:nuke`                 | Resets the nodes to maintenance mode                               |

## Upgrades

Renovate proposes new versions of `talosVersion` and `kubernetesVersion` in `topf.yaml`.
Merging changes nothing on the cluster. From the PR's branch:

- **Talos:** `task talos:upgrade`, one minor version at a time, through the latest patch of each.
  topf drains each node before rebooting it. The `postgres-homelab` PodDisruptionBudget allows
  no disruption, so the drain of the node running the primary fails; add
  `-- --delete-if-eviction-fails` to delete those pods instead.
- **Kubernetes:** `task talos:upgrade-k8s to=<version>`, after checking that the running Talos
  version supports it.

Then merge, so `topf.yaml` matches the cluster. Until then, `task talos:apply` would push the
new versions to the nodes without the upgrade checks.

## Enabling iSCSI on Pi workers

The Pi schematic keeps the Raspberry Pi overlay and OLED settings and adds
`siderolabs/iscsi-tools`. The worker patch declares `homelab.local/iscsi=true`.
**Apply the patch only after verifying the extension on the running node.**
The label is an operator assertion. It does not detect a loaded extension.
The CSI node and recovery timeout DaemonSets require it on workers 01–04.
The existing amd64 nodes remain eligible without the label.

Before merging the worker rollout, use the committed PR checkout on a trusted
LAN workstation. Check NAS capacity and cluster headroom. Prepare one Pi at a
time, starting with worker-01. Substitute its host and IP from `topf.yaml` for
each subsequent Pi. Avoid an unfiltered `task talos:apply` during this rollout.

```sh
task talos:nodes
task talos:upgrade node=k8s-worker-01 -- --submit-to-factory --dry-run
task talos:upgrade node=k8s-worker-01 -- --submit-to-factory
talosctl --talosconfig kubernetes/bootstrap/talos/clusterconfig/talosconfig -n 192.168.1.201 get extensions
talosctl --talosconfig kubernetes/bootstrap/talos/clusterconfig/talosconfig -n 192.168.1.201 services
```

The factory flag registers the public schematic so its installer can be
pulled. Even at the same Talos version a changed schematic needs a reboot.
Confirm the Pi is Ready, `iscsi-tools` is installed, and the iscsid extension
service is healthy. Stop if a drain is blocked, the service fails or the
diff below includes unexpected changes. Then apply the node label.

```sh
task talos:diff node=k8s-worker-01
task talos:apply node=k8s-worker-01
kubectl get nodes -L homelab.local/iscsi
```

Repeat on 02–04. Worker-04 can use iSCSI but stays out of the T3 pool due
to its memory budget. After merge, wait for both DaemonSets to become Ready
on all prepared nodes. Check `kubectl -n synology-csi get pods -o wide` and
`kubectl get csinodes` before [linking workers](../../argocd/apps/workloads/t3code/RUNBOOK.md#linked-worker-pilot).
If merged before host preparation, unlabeled Pis remain excluded and T3
workers may be Pending. Complete host preparation before admitting work.

To remove support, first retire or relocate every iSCSI consumer on the Pi
and confirm detachment. Revert its CSI eligibility in Git, verify the node
plugin and timeout pod are gone, then remove the label via the machine config
and restore the previous schematic with a node-scoped upgrade. Do not remove
iSCSI tools from an attached node.

## Kept as they were

Talos 1.14 deprecates the `machine:` fields of the old single-document config but still accepts
them. Two settings keep using them:

- The kubelet (`all/40-kubelet.yaml.tpl`). The new `KubeletConfig` document has no
  `extraMounts`, and the OpenEBS hostpath volumes (Grafana, Prometheus, Loki, Jellyfin's
  config) need `/var/openebs/local` mounted into the kubelet. The two forms can't be mixed, so
  the template removes the generated `KubeletConfig`.
- The containerd settings (`all/50-containerd.yaml`). Moving them to a `CRICustomizationConfig`
  restarts containerd on every node. `talosctl validate` warns that `machine.files` is
  deprecated.

## Left out for now

`all/90-not-yet.yaml` removes two documents that Talos 1.14 adds for new clusters: workload
isolation and a weekly fstrim. The nodes were installed without them. Turn each one on by itself.

Don't remove `KubeAuthenticationConfig`, which limits anonymous API server access to `/livez`,
`/readyz` and `/healthz`. Without it, Talos 1.14 gives kube-apiserver an empty authentication
config file and kube-apiserver doesn't start. `talosctl validate` doesn't catch this.
