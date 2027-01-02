"""Issue a dedicated mTLS pair. Only encrypted leaf keys leave the temporary directory."""

import json
from pathlib import Path
import subprocess
import tempfile

APP = Path(__file__).resolve().parent
T3 = APP.parents[1] / "workloads/t3code/manifests"
HOST = "diagnostics.homelab-mcp.svc"


def issue(directory):
    def openssl(*args):
        subprocess.run(["openssl", *args], cwd=directory, check=True, stdout=subprocess.DEVNULL)

    def key(name):
        openssl("genpkey", "-algorithm", "ED25519", "-out", name + ".key")

    key("ca")
    openssl("req", "-x509", "-new", "-key", "ca.key", "-subj", "/CN=homelab-mcp",
            "-days", "400", "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign", "-out", "ca.crt")
    for role in ("client", "server"):
        key(role)
        name = HOST if role == "server" else "t3code"
        openssl("req", "-new", "-key", role + ".key", "-subj", "/CN=" + name, "-out", role + ".csr")
        (directory / "extensions").write_text(
            f"basicConstraints=critical,CA:FALSE\nsubjectAltName=DNS:{name}\n"
            f"keyUsage=critical,digitalSignature\nextendedKeyUsage={role}Auth\n")
        openssl("x509", "-req", "-in", role + ".csr", "-CA", "ca.crt", "-CAkey", "ca.key",
                "-days", "365", "-extfile", "extensions", "-out", role + ".crt")


def encrypt(directory, role, namespace, path):
    name = "homelab-mcp-" + role
    files = {"ca.crt": "ca.crt", "tls.crt": role + ".crt", "tls.key": role + ".key"}
    data = {k: (directory / src).read_text() for k, src in files.items()}
    manifest = {"apiVersion": "isindir.github.com/v1alpha3", "kind": "SopsSecret",
                "metadata": {"name": name, "namespace": namespace},
                "spec": {"secretTemplates": [{"name": name, "stringData": data}]}}
    return subprocess.run(["sops", "encrypt", "--filename-override", str(path), "--input-type", "json",
                           "--output-type", "yaml", "/dev/stdin"], input=json.dumps(manifest).encode(),
                          check=True, stdout=subprocess.PIPE).stdout


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        issue(folder)
        server = APP / "manifests/tls.sops.yaml"
        client = T3 / "mcp-tls.sops.yaml"
        outputs = {server: encrypt(folder, "server", "homelab-mcp", server),
                   client: encrypt(folder, "client", "agents", client)}
        for target, content in outputs.items():
            target.write_bytes(content)
