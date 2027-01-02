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
                               for mode in ("manifests", "pilot", "recovery", "ephemeral")})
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


class ScratchWorkers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.resources = render("ephemeral")
        cls.workers = cls.resources["StatefulSet", "t3-scratch"]["spec"]
        cls.pod = cls.workers["template"]["spec"]

    def test_unchanged_primary_and_disposable_workers(self):
        base = render("manifests")
        self.assertEqual({key: self.resources[key] for key in base}, base)
        self.assertEqual({key[0] for key in self.resources.keys() - base.keys()},
                         {"StatefulSet", "PriorityClass", "Service", "Ingress", "NetworkPolicy", "ConfigMap"})
        self.assertNotIn("volumeClaimTemplates", self.workers)
        self.assertEqual(self.workers["updateStrategy"]["type"], "OnDelete")
        self.assertFalse(self.pod["automountServiceAccountToken"])
        self.assertFalse(self.pod["enableServiceLinks"])
        self.assertEqual(self.pod["serviceAccountName"], "t3code")
        volumes = {v["name"]: v for v in self.pod["volumes"]}
        config = volumes.pop("config")["configMap"]["name"]
        self.assertEqual(set(volumes), {"runtime", "home", "tmp"})
        for v in volumes.values():
            self.assertEqual(set(v), {"name", "emptyDir"})
            self.assertIn("sizeLimit", v["emptyDir"])
        data = self.resources["ConfigMap", config]["data"]
        self.assertIn("sha256sum --check", data["install.sh"])
        policy = json.loads(data["policy.json"])
        self.assertFalse(policy["limits"]["connect"])
        self.assertEqual(policy["limits"]["updates"]["mode"], "off")
        installer, = self.pod["initContainers"]
        server, = self.pod["containers"]
        self.assertEqual(installer["image"], server["image"])
        self.assertRegex(server["image"], r"@sha256:[a-f0-9]{64}$")
        self.assertEqual({x["name"] for x in installer["volumeMounts"]}, {"runtime", "config"})
        for c in (installer, server):
            self.assertTrue(c["securityContext"]["readOnlyRootFilesystem"])
            self.assertFalse(c["securityContext"]["allowPrivilegeEscalation"])
            self.assertEqual(c["securityContext"]["capabilities"]["drop"], ["ALL"])
            self.assertNotIn("envFrom", c)
            for item in c.get("env", []):
                self.assertIn(item["name"], ("HOME", "T3CODE_TELEMETRY_ENABLED"))
                self.assertNotIn("valueFrom", item)
        for mount in server["volumeMounts"]:
            if mount["name"] in ("config", "runtime"):
                self.assertTrue(mount["readOnly"])

    def test_spare_worker_capacity_only(self):
        self.assertEqual(self.pod["nodeSelector"], {"kubernetes.io/os": "linux"})
        priority = self.resources["PriorityClass", self.pod["priorityClassName"]]
        self.assertLess(priority["value"], 0)
        self.assertEqual(priority["preemptionPolicy"], "Never")
        required = "requiredDuringSchedulingIgnoredDuringExecution"
        affinity = self.pod["affinity"]
        self.assertNotIn("podAffinity", affinity)
        term, = affinity["nodeAffinity"][required]["nodeSelectorTerms"]
        rules = {x["key"]: x for x in term["matchExpressions"]}
        arch = rules["kubernetes.io/arch"]
        self.assertEqual(arch["operator"], "In")
        self.assertEqual(set(arch["values"]), {"amd64", "arm64"})
        self.assertEqual(rules["node-role.kubernetes.io/control-plane"]["operator"], "DoesNotExist")
        host = rules["kubernetes.io/hostname"]
        self.assertEqual(host["operator"], "NotIn")
        self.assertEqual(host["values"], ["k8s-leader-01"])
        spread, = affinity["podAntiAffinity"][required]
        self.assertEqual(spread["labelSelector"], self.workers["selector"])
        self.assertEqual(spread["topologyKey"], "kubernetes.io/hostname")

    def test_one_private_route_per_ordinal(self):
        endpoints = {f"t3-scratch-{i}" for i in range(self.workers["replicas"])}
        self.assertEqual({name for kind, name in self.resources
                          if kind == "Ingress" and name.startswith("t3-scratch")}, endpoints)
        for name in endpoints:
            selector = {"statefulset.kubernetes.io/pod-name": name}
            self.assertEqual(self.resources["Service", name]["spec"]["selector"], selector)
            ingress = self.resources["Ingress", name]["spec"]
            self.assertEqual(ingress["ingressClassName"], "tailscale")
            self.assertEqual(ingress["tls"], [{"hosts": [name]}])
            self.assertEqual(ingress["defaultBackend"]["service"]["name"], name)
            rule = self.resources["NetworkPolicy", name]["spec"]
            self.assertEqual(rule["podSelector"]["matchLabels"], selector)
            peer, = rule["ingress"][0]["from"]
            self.assertEqual(peer["podSelector"]["matchLabels"]["tailscale.com/parent-resource"], name)
        egress = self.resources["NetworkPolicy", "t3-scratch"]["spec"]["egress"]
        dns, internet = egress
        self.assertEqual(dns["to"][0]["podSelector"]["matchLabels"], {"k8s-app": "kube-dns"})
        self.assertEqual(internet["ports"], [{"protocol": "TCP", "port": 443}])
        self.assertEqual(internet["to"], self.resources["NetworkPolicy", "t3code"]["spec"]["egress"][-1]["to"])

    def test_bootstrap_fails_closed_before_extraction(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for cmd, body in (("curl", "echo corrupt > release.tgz"), ("tar", "touch extracted")):
                f = root / cmd
                f.write_text("#!/bin/sh\n" + body + "\n")
                f.chmod(0o755)
            for arch in ("aarch64", "x86_64", "unsupported"):
                with self.subTest(arch=arch):
                    (root / "release.tgz").unlink(missing_ok=True)
                    (root / "uname").write_text("#!/bin/sh\necho " + arch + "\n")
                    (root / "uname").chmod(0o755)
                    result = subprocess.run(["sh", ROOT / "ephemeral/install.sh"], cwd=root,
                                            env={"PATH": f"{root}:/usr/bin:/bin"}, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual((root / "release.tgz").exists(), arch != "unsupported")
                    self.assertFalse((root / "extracted").exists())
