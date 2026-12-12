---
# The node's hostname is its `host` in topf.yaml.
apiVersion: v1alpha1
kind: HostnameConfig
auto: "off"
hostname: {{ .Node.Host }}
