"""Offline contract checks for the exporter and each selectable Argo CD source."""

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

    def test_worker_is_independent(self):
        base = render("manifests")
        pilot = render("pilot")
        for key, value in base.items():
            self.assertEqual(value, pilot[key], key)
        worker = pilot["Deployment", "t3code-worker"]["spec"]
        pod = worker["template"]["spec"]
        self.assertEqual(worker["replicas"], 1)
        self.assertEqual(worker["strategy"]["type"], "Recreate")
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertEqual(pod["nodeSelector"]["kubernetes.io/arch"], "amd64")
        self.assertEqual(pod["hostname"], "t3code-worker")
        self.assertEqual([v["name"] for v in pod["volumes"]], ["home", "tmp"])
        claim = pod["volumes"][0]["persistentVolumeClaim"]["claimName"]
        self.assertEqual(claim, "t3code-worker-home")
        self.assertEqual(pilot["PersistentVolumeClaim", claim]["spec"]["accessModes"], ["ReadWriteOnce"])
        container, = pod["containers"]
        self.assertEqual(container["image"], base["Deployment", "t3code"]["spec"]["template"]["spec"]["containers"][0]["image"])
        self.assertEqual([v["name"] for v in container["env"]], ["T3CODE_TELEMETRY_ENABLED"])
        self.assertEqual(container["resources"]["limits"], {"cpu": "1", "memory": "2Gi"})
        self.assertEqual(pilot["Service", "t3code-worker"]["spec"]["selector"], {"app": "t3code-worker"})
        self.assertEqual(pilot["Ingress", "t3code-worker"]["spec"]["ingressClassName"], "tailscale")
        self.assertEqual(pilot["NetworkPolicy", "t3code-worker"]["spec"]["podSelector"], worker["selector"])

    def test_cold_recovery_only_changes_placement_and_cpu_limit(self):
        base = render("manifests")
        pod = base["Deployment", "t3code"]["spec"]["template"]["spec"]
        pod["nodeSelector"]["kubernetes.io/hostname"] = "k8s-leader-01"
        pod["containers"][0]["resources"]["limits"]["cpu"] = "2"
        self.assertEqual(render("recovery"), base)
