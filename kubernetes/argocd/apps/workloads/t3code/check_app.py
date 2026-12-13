"""Check a deployed app through its operator proxy, optionally serving a local preview."""

import argparse
import http.client
import shutil
import socket
import ssl
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import yaml


def targets():
    """Use the same reviewed destinations as ArgoCD. No URL or IP override."""
    config = Path(__file__).parent / "manifests/app-checks.yaml"
    result = {}
    for doc in yaml.safe_load_all(config.read_text()):
        if doc["kind"] == "Service":
            meta = doc["metadata"]
            host = meta["annotations"]["tailscale.com/tailnet-fqdn"]
            service = f"{meta['name']}.{meta['namespace']}.svc.cluster.local"
            result[meta["name"].removeprefix("t3-")] = (service, host)
    return result


@contextmanager
def upstream(target, method, path):
    # Kubernetes resolves the proxy. The certificate, SNI and HTTP Host all
    # belong to the original tailnet name. Never follow upstream redirects.
    service, host = target
    with socket.create_connection((service, 443), timeout=20) as raw:
        with ssl.create_default_context().wrap_socket(raw, server_hostname=host) as tls:
            client = http.client.HTTPSConnection(host)
            client.sock = tls
            client.request(method, path)
            with client.getresponse() as response:
                yield response


class Preview(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass  # Do not log private URLs, queries or response bodies.

    def do_GET(self):
        port = self.server.server_port
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return self.send_error(403)
        if not self.path.startswith("/") or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return self.send_error(403)
        started = False
        try:
            with upstream(self.server.target, self.command, self.path) as response:
                # This preview is for self-contained pages and same-origin
                # resources. Never proxy logins, cookies, or cross-site redirects.
                if 300 <= response.status < 400:
                    return self.send_error(502, "Preview does not follow redirects")
                self.send_response(response.status)
                for name in ("Content-Type", "Content-Encoding", "Content-Security-Policy"):
                    if value := response.getheader(name):
                        self.send_header(name, value)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                started = True
                self.end_headers()
                if self.command == "GET":
                    shutil.copyfileobj(response, self.wfile)
        except (OSError, http.client.HTTPException):
            if not started:
                self.send_error(502, "Internal app unavailable")

    do_HEAD = do_GET


def main():
    apps = targets()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=sorted(apps))
    parser.add_argument("--preview", action="store_true", help="Open a loopback GET/HEAD bridge")
    args = parser.parse_args()
    target = apps[args.app]
    try:
        with upstream(target, "GET", "/") as response:
            print(f"GET https://{target[1]}/ via {target[0]} returned HTTP {response.status}")
            if not 200 <= response.status < 300:
                raise SystemExit(1)
    except (OSError, http.client.HTTPException) as error:
        raise SystemExit(f"Cannot verify {args.app} through {target[0]}: {error}") from None
    if args.preview:
        with ThreadingHTTPServer(("127.0.0.1", 0), Preview) as server:
            server.target = target
            print(f"Preview at http://127.0.0.1:{server.server_port}/ (Ctrl-C to stop)", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass


if __name__ == "__main__":
    main()
