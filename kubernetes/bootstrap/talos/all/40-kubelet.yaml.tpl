---
# The kubelet keeps the older machine.kubelet form, because Talos 1.14's
# KubeletConfig document has no extraMounts. The OpenEBS hostpath volumes
# (Grafana, Prometheus, Loki, Jellyfin's config) live in /var/openebs/local,
# which the kubelet must see. The two forms can't be mixed, so the generated
# KubeletConfig is removed and the image is set here from kubernetesVersion.
apiVersion: v1alpha1
kind: KubeletConfig
$patch: delete
---
machine:
  kubelet:
    image: ghcr.io/siderolabs/kubelet:v{{ trimPrefix "v" .KubernetesVersion }}
    extraArgs:
      # Serving certificates are approved by kubelet-csr-approver.
      rotate-server-certificates: "true"
    extraMounts:
      - destination: /var/openebs/local
        type: bind
        source: /var/openebs/local
        options:
          - bind
          - rshared
          - rw
    defaultRuntimeSeccompProfileEnabled: true
    disableManifestsDirectory: true
---
apiVersion: v1alpha1
kind: KubeNodeConfig
nodeIP:
  validSubnets:
    - 192.168.1.0/24
