"""Offline contract checks for the exporter and each selectable Argo CD source."""

import json
import sqlite3
import subprocess
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

import yaml

from manifests.activity import metrics

ROOT = Path(__file__).parent


def render(path):
    raw = subprocess.check_output(["kustomize", "build", ROOT / path])
    return {(x["kind"], x["metadata"]["name"]): x for x in yaml.safe_load_all(raw)}


class Activity(unittest.TestCase):
    def test_wal_and_privacy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            uri = path.as_uri() + "?mode=ro"
            with self.assertRaises(sqlite3.OperationalError):
                metrics(uri)
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)) as writer:
                writer.executescript("""
                    PRAGMA journal_mode=WAL;
                    CREATE TABLE orchestration_v2_projection_runs(status, completed_at, payload_json);
                    CREATE TABLE orchestration_v2_projection_runtime_requests(status, kind, payload_json);
                """)
                self.assertIn(b"t3code_last_completion_seconds 0\n", metrics(uri))
                writer.executescript("""
                    INSERT INTO orchestration_v2_projection_runs VALUES
                      ('completed','2026-01-01T00:00:00.000Z','private'),
                      ('failed','2026-01-02T00:00:00.000Z','private'),
                      ('starting',NULL,'private'), ('running',NULL,'private'),
                      ('queued',NULL,'private'), ('waiting',NULL,'private');
                    INSERT INTO orchestration_v2_projection_runtime_requests VALUES
                      ('pending','permission','private'), ('resolved','command','private'),
                      ('pending','dynamic_tool_call','private'), ('pending','user_input','private');
                """)
                writer.execute("INSERT INTO orchestration_v2_projection_runs VALUES ('running',NULL,NULL)")
                body = metrics(uri).decode()
                self.assertNotIn("private", body)
                self.assertEqual([line for line in body.splitlines() if not line.startswith("#")], [
                    "t3code_active_runs 2", "t3code_queued_runs 1", "t3code_waiting_runs 1",
                    "t3code_last_completion_seconds 1767225600", "t3code_pending_requests 2"])
                writer.execute("DROP TABLE orchestration_v2_projection_runs")
                writer.commit()
                with self.assertRaises(sqlite3.OperationalError):
                    metrics(uri)


class Capacity(unittest.TestCase):
    def test_default_and_scrape(self):
        base = render("manifests")
        source = yaml.safe_load((ROOT / "application.yaml").read_text())["spec"]["source"]["path"]
        self.assertIn(source, {f"kubernetes/argocd/apps/workloads/t3code/{mode}"
                               for mode in ("manifests", "pilot", "recovery")})
        self.assertNotIn(("Deployment", "t3code-worker"), base)
        main = base["Deployment", "t3code"]["spec"]
        self.assertEqual(main["replicas"], 1)
        self.assertEqual(main["strategy"]["type"], "Recreate")
        server, activity = main["template"]["spec"]["containers"]
        self.assertEqual(server["image"], activity["image"])
        self.assertNotIn("env", activity)
        self.assertEqual({m["name"] for m in activity["volumeMounts"]}, {"home", "activity"})
        self.assertTrue(all(m["readOnly"] for m in activity["volumeMounts"]))
        service = base["Service", "t3code-activity"]
        monitor = base["ServiceMonitor", "t3code-activity"]["spec"]
        self.assertEqual(monitor["selector"]["matchLabels"], service["metadata"]["labels"])
        self.assertEqual(monitor["endpoints"][0]["port"], service["spec"]["ports"][0]["name"])
        self.assertEqual(service["spec"]["selector"], main["selector"]["matchLabels"])
        ingress, = base["NetworkPolicy", "t3code-activity"]["spec"]["ingress"]
        self.assertEqual(ingress["ports"], [{"protocol": "TCP", "port": 9187}])
        self.assertEqual(ingress["from"], [{
            "namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "monitoring"}},
            "podSelector": {"matchLabels": {"app.kubernetes.io/name": "alloy-metrics"}}}])

    def test_worker_has_separate_identity_and_eligible_host(self):
        pilot = render("pilot")
        worker = pilot["Deployment", "t3code-worker"]["spec"]
        pod = worker["template"]["spec"]
        self.assertEqual(worker["replicas"], 1)
        self.assertEqual(worker["strategy"]["type"], "Recreate")
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertFalse(pod["enableServiceLinks"])
        self.assertEqual(pod["hostname"], "t3code-worker")
        affinity = pod["affinity"]["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]
        term, = affinity["nodeSelectorTerms"]
        rules = {r["key"]: r for r in term["matchExpressions"]}
        self.assertEqual(rules["node-role.kubernetes.io/control-plane"]["operator"], "DoesNotExist")
        self.assertEqual(rules["kubernetes.io/hostname"]["operator"], "NotIn")
        self.assertEqual(set(rules["kubernetes.io/hostname"]["values"]),
                         {"k8s-leader-01", "k8s-worker-04", "k8s-worker-05"})
        self.assertIn("arm64", rules["kubernetes.io/arch"]["values"])
        volumes = {v["name"]: v for v in pod["volumes"]}
        claim = volumes["home"]["persistentVolumeClaim"]["claimName"]
        self.assertEqual(claim, "t3code-worker-local")
        pvc = pilot["PersistentVolumeClaim", claim]
        self.assertEqual(pvc["spec"]["accessModes"], ["ReadWriteOnce"])
        self.assertEqual(pvc["spec"]["storageClassName"], "openebs-hostpath")
        self.assertIn("Prune=false", pvc["metadata"]["annotations"]["argocd.argoproj.io/sync-options"])
        agent, proxy = pod["containers"]
        installer, = pod["initContainers"]
        self.assertEqual(installer["image"], agent["image"])
        for c in [installer, agent, proxy]:
            self.assertIn("@sha256:", c["image"])
            self.assertTrue(c["securityContext"]["readOnlyRootFilesystem"])
            self.assertNotIn("envFrom", c)
        self.assertEqual({v["name"] for v in agent["env"]}, {"HOME", "T3CODE_TELEMETRY_ENABLED"})
        self.assertEqual({v["name"] for v in agent["volumeMounts"]}, {"home", "tmp", "runtime", "config"})
        self.assertEqual({v["name"] for v in installer["volumeMounts"]}, {"runtime", "config"})
        self.assertEqual({v["name"] for v in proxy["volumeMounts"]}, {"tls", "proxy", "proxy-tmp"})
        runtime = pilot["ConfigMap", volumes["config"]["configMap"]["name"]]["data"]
        self.assertFalse(json.loads(runtime["policy.json"])["limits"]["connect"])
        primary = pilot["Deployment", "t3code"]["spec"]["template"]["spec"]["containers"][0]
        version = primary["image"].split(":")[1].split("-")[0]
        self.assertIn(f"t3_version={version}\n", runtime["install.sh"])

    def test_native_link_only_adds_leaf_trust_to_primary(self):
        base = render("manifests")
        pilot = render("pilot")
        cert = pilot["Certificate", "t3-worker"]["spec"]
        self.assertFalse(cert["isCA"])
        self.assertEqual(cert["dnsNames"], ["t3code-worker.agents.svc.cluster.local"])
        pod = pilot["Deployment", "t3code"]["spec"]["template"]["spec"]
        server = pod["containers"][0]
        server["env"].remove({"name": "NODE_EXTRA_CA_CERTS", "value": "/etc/t3-worker/tls.crt"})
        server["volumeMounts"].remove({"name": "worker-trust", "mountPath": "/etc/t3-worker", "readOnly": True})
        pod["volumes"].remove({"name": "worker-trust", "secret": {
            "secretName": cert["secretName"], "optional": True,
            "items": [{"key": "tls.crt", "path": "tls.crt"}]}})
        for key, value in base.items():
            self.assertEqual(value, pilot[key], key)
        worker = pilot["Deployment", "t3code-worker"]["spec"]["template"]["spec"]
        volumes = {v["name"]: v for v in worker["volumes"]}
        self.assertEqual(volumes["tls"]["secret"]["secretName"], cert["secretName"])
        self.assertEqual(worker["containers"][1]["ports"], [{"name": "https", "containerPort": 8443}])
        proxy = pilot["ConfigMap", volumes["proxy"]["configMap"]["name"]]["data"]["nginx.conf"]
        self.assertIn("listen 8443 ssl;", proxy)
        self.assertIn("proxy_pass http://127.0.0.1:3773;", proxy)

    def test_link_has_no_return_route_or_external_ingress(self):
        pilot = render("pilot")
        self.assertNotIn(("Ingress", "t3code-worker"), pilot)
        main = {"matchLabels": {"app": "t3code"}}
        worker = {"matchLabels": {"app": "t3code-worker"}}
        svc = pilot["Service", "t3code-worker"]["spec"]
        self.assertEqual(svc["selector"], worker["matchLabels"])
        self.assertEqual(svc["ports"], [{"name": "https", "port": 443, "targetPort": "https"}])
        port = [{"protocol": "TCP", "port": 8443}]
        outgoing = pilot["NetworkPolicy", "t3code-to-worker"]["spec"]
        self.assertEqual(outgoing["podSelector"], main)
        self.assertEqual(outgoing["egress"], [{"to": [{"podSelector": worker}], "ports": port}])
        policy = pilot["NetworkPolicy", "t3code-worker"]["spec"]
        self.assertEqual(policy["podSelector"], worker)
        self.assertEqual(policy["ingress"], [{"from": [{"podSelector": main}], "ports": port}])
        dns, public = policy["egress"]
        self.assertEqual(dns, pilot["NetworkPolicy", "t3code"]["spec"]["egress"][0])
        self.assertEqual(public["to"], pilot["NetworkPolicy", "t3code"]["spec"]["egress"][-1]["to"])
        self.assertEqual(public["ports"], [{"protocol": "TCP", "port": 443}])

    def test_cold_recovery_only_changes_placement_and_cpu_limit(self):
        base = render("manifests")
        pod = base["Deployment", "t3code"]["spec"]["template"]["spec"]
        pod["nodeSelector"]["kubernetes.io/hostname"] = "k8s-leader-01"
        pod["containers"][0]["resources"]["limits"]["cpu"] = "2"
        self.assertEqual(render("recovery"), base)
