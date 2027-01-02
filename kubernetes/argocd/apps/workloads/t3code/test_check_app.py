"""Offline checks for operator targets, T3 policy and the loopback browser bridge."""

import http.client
import os
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import yaml

from check_app import Preview, targets, upstream


class AppPolicies(unittest.TestCase):
    def test_only_approved_proxies(self):
        base = Path(__file__).parent
        rendered = subprocess.check_output(["kustomize", "build", base / "manifests"])
        resources = {(doc["kind"], doc["metadata"]["namespace"], doc["metadata"]["name"]): doc
                     for doc in yaml.safe_load_all(rendered) if "namespace" in doc["metadata"]}
        ingress = resources["NetworkPolicy", "tailscale", "t3-app-checks"]["spec"]
        egress = resources["NetworkPolicy", "agents", "t3-app-checks"]["spec"]
        self.assertEqual(ingress["policyTypes"], ["Ingress"])
        self.assertEqual(egress["policyTypes"], ["Egress"])
        t3 = {"matchLabels": {"app": "t3code"}}
        self.assertEqual(egress["podSelector"], t3)
        self.assertEqual(ingress["ingress"], [{
            "from": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "agents"}},
                      "podSelector": t3}],
            "ports": [{"protocol": "TCP", "port": 443}],
        }])
        apps = targets()
        self.assertIn("home", apps)
        proxy = {
            "matchLabels": {"tailscale.com/managed": "true", "tailscale.com/parent-resource-type": "svc",
                            "tailscale.com/parent-resource-ns": "tailscale"},
            "matchExpressions": [{"key": "tailscale.com/parent-resource", "operator": "In",
                                  "values": ["t3-" + app for app in apps]}],
        }
        self.assertEqual(ingress["podSelector"], proxy)
        self.assertEqual(egress["egress"], [{
            "to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "tailscale"}},
                    "podSelector": proxy}],
            "ports": [{"protocol": "TCP", "port": 443}],
        }])
        argo = yaml.safe_load((base / "application.yaml").read_text())["spec"]
        self.assertIn("RespectIgnoreDifferences=true", argo["syncPolicy"]["syncOptions"])
        for app, (service, host) in apps.items():
            self.assertEqual(service, f"t3-{app}.tailscale.svc.cluster.local")
            self.assertRegex(host, r"^[a-z0-9-]+\.border-enigmatic\.ts\.net$")
            target = resources["Service", "tailscale", f"t3-{app}"]
            self.assertEqual(target["metadata"]["annotations"]["tailscale.com/tailnet-fqdn"], host)
            self.assertEqual(target["spec"]["type"], "ExternalName")
            self.assertIn({"group": "", "kind": "Service", "namespace": "tailscale",
                           "name": f"t3-{app}", "jsonPointers": ["/spec/externalName"]},
                          argo["ignoreDifferences"])


@contextmanager
def running(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()


class AppPreview(unittest.TestCase):
    def test_host_and_tls_and_get_only(self):
        target = ("proxy.test", "app.test")
        calls = []
        names = []

        class Origin(BaseHTTPRequestHandler):
            def do_GET(self):
                calls.append((self.path, self.headers))
                self.send_response(200)
                self.send_header("Set-Cookie", "upstream=private")
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"preview")

            def log_message(self, *args):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            cert, key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
            subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                            "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                            "-subj", "/CN=app.test", "-addext", "subjectAltName=DNS:app.test",
                            "-keyout", key, "-out", cert], check=True, stderr=subprocess.DEVNULL)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            tls.set_servername_callback(lambda sock, name, context: names.append(name))
            origin = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
            origin.socket = tls.wrap_socket(origin.socket, server_side=True)
            bridge = ThreadingHTTPServer(("127.0.0.1", 0), Preview)
            bridge.target = target
            dial = socket.create_connection

            def local(address, *args, **kwargs):
                if address == (target[0], 443):
                    return dial(origin.server_address, *args, **kwargs)
                self.assertEqual(address, bridge.server_address)
                return dial(address, *args, **kwargs)

            def request(method, **headers):
                client = http.client.HTTPConnection(*bridge.server_address, timeout=3)
                client.request(method, "/foo?a=b", headers=headers)
                with client.getresponse() as res:
                    return res.status, res.getheader("Set-Cookie"), res.read()

            with (running(origin), running(bridge), patch.dict(os.environ, SSL_CERT_FILE=str(cert)),
                  patch("socket.create_connection", side_effect=local)):
                self.assertEqual(request("GET", Cookie="local", Authorization="private"), (200, None, b"preview"))
                self.assertEqual(names, [target[1]])
                self.assertEqual(request("POST")[0], 501)
                self.assertEqual(request("GET", Host="other.test")[0], 403)
                self.assertEqual(request("GET", **{"Sec-Fetch-Site": "cross-site"})[0], 403)
                with self.assertRaises(ssl.SSLCertVerificationError):
                    with upstream((target[0], "wrong.test"), "GET", "/"):
                        self.fail("accepted a mismatched certificate")
                self.assertEqual(len(calls), 1)
                path, headers = calls[0]
                self.assertEqual(path, "/foo?a=b")
                self.assertEqual(headers["Host"], target[1])
                self.assertNotIn("Cookie", headers)
                self.assertNotIn("Authorization", headers)
