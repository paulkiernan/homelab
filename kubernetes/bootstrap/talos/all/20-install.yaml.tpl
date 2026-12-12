---
# The install disk (data.installDisk in topf.yaml). topf adds the installer
# image from talosVersion and the node's schematic.
apiVersion: v1alpha1
kind: UnattendedInstallConfig
provisioning:
  diskSelector:
    match: '{{ .Node.Data.installDisk }}'
  wipe: false
