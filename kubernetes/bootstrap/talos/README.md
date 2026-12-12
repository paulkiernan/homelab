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
