---
# Each node has one NIC with a static address on the LAN. The NIC is matched by
# MAC address (data.mac in topf.yaml) and aliased to lan0.
apiVersion: v1alpha1
kind: LinkAliasConfig
name: lan0
selector:
  match: mac(link.hardware_addr) == "{{ .Node.Data.mac }}"
---
apiVersion: v1alpha1
kind: LinkConfig
name: lan0
mtu: 1500
addresses:
  - address: {{ .Node.IP }}/24
routes:
  - gateway: 192.168.1.1
