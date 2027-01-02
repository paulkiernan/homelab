"""Offline contract checks for the exporter and each selectable Argo CD source."""

import json
import os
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
        self.assertNotIn(("StatefulSet", "t3code-worker"), base)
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
        worker = pilot["StatefulSet", "t3code-worker"]["spec"]
        pod = worker["template"]["spec"]
        self.assertEqual(worker["replicas"], 3)
        self.assertEqual(worker["serviceName"], "t3code-worker")
        self.assertEqual(worker["podManagementPolicy"], "Parallel")
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertFalse(pod["enableServiceLinks"])
        self.assertNotIn("hostname", pod)
        self.assertEqual(pod["nodeSelector"]["homelab.local/iscsi"], "true")
        affinity = pod["affinity"]["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]
        term, = affinity["nodeSelectorTerms"]
        self.assertEqual(term["matchExpressions"], [{
            "key": "kubernetes.io/hostname", "operator": "In",
            "values": ["k8s-worker-01", "k8s-worker-02", "k8s-worker-03"]}])
        anti, = pod["affinity"]["podAntiAffinity"]["preferredDuringSchedulingIgnoredDuringExecution"]
        self.assertEqual(anti["podAffinityTerm"]["labelSelector"], worker["selector"])
        self.assertEqual(anti["podAffinityTerm"]["topologyKey"], "kubernetes.io/hostname")
        volumes = {v["name"]: v for v in pod["volumes"]}
        self.assertFalse(any("persistentVolumeClaim" in v for v in volumes.values()))
        self.assertNotIn("home", volumes)
        claim, = worker["volumeClaimTemplates"]
        self.assertEqual(claim["metadata"]["name"], "home")
        self.assertEqual(claim["spec"]["accessModes"], ["ReadWriteOnce"])
        self.assertEqual(claim["spec"]["storageClassName"], "synology-iscsi")
        self.assertEqual(worker["persistentVolumeClaimRetentionPolicy"],
                         {"whenDeleted": "Retain", "whenScaled": "Retain"})
        agent, proxy = pod["containers"]
        self.assertIn({"name": "home", "mountPath": "/home/node"}, agent["volumeMounts"])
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
        replicas = pilot["StatefulSet", "t3code-worker"]["spec"]["replicas"]
        self.assertEqual(cert["dnsNames"], [
            f"t3code-worker-{i}.t3code-worker.agents.svc.cluster.local" for i in range(replicas)])
        pod = pilot["Deployment", "t3code"]["spec"]["template"]["spec"]
        server = pod["containers"][0]
        server["env"].remove({"name": "NODE_EXTRA_CA_CERTS", "value": "/etc/t3-worker/tls.crt"})
        server["volumeMounts"].remove({"name": "worker-trust", "mountPath": "/etc/t3-worker", "readOnly": True})
        pod["volumes"].remove({"name": "worker-trust", "secret": {
            "secretName": cert["secretName"], "optional": True,
            "items": [{"key": "tls.crt", "path": "tls.crt"}]}})
        for key, value in base.items():
            self.assertEqual(value, pilot[key], key)
        worker = pilot["StatefulSet", "t3code-worker"]["spec"]["template"]["spec"]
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
        self.assertEqual(svc["clusterIP"], "None")
        self.assertEqual(svc["ports"], [{"name": "https", "port": 8443, "targetPort": 8443}])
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

    def test_pi_storage_rollout(self):
        talos = ROOT.parents[3] / "bootstrap/talos"
        schematic = yaml.safe_load((talos / "schematics/rpi.yaml").read_text())
        self.assertIn("siderolabs/iscsi-tools", schematic["customization"]["systemExtensions"]["officialExtensions"])
        self.assertEqual(schematic["overlay"]["name"], "rpi_generic")
        self.assertIn("dtparam=i2c_arm=on", schematic["overlay"]["options"]["configTxtAppend"])
        labels = yaml.safe_load((talos / "worker/45-iscsi.yaml").read_text())["labels"]
        csi = ROOT.parents[1] / "infrastructure/synology-csi"
        values = yaml.safe_load((csi / "application.yaml").read_text())["spec"]["sources"][0]["helm"]["valuesObject"]
        timeout = yaml.safe_load((csi / "manifests/iscsi-recovery-timeout.yaml").read_text())
        affinity = values["node"]["affinity"]
        self.assertEqual(affinity, timeout["spec"]["template"]["spec"]["affinity"])
        existing, pis = affinity["nodeAffinity"]["requiredDuringSchedulingIgnoredDuringExecution"]["nodeSelectorTerms"]
        self.assertEqual(existing["matchExpressions"], [{
            "key": "kubernetes.io/hostname", "operator": "In", "values": ["k8s-leader-01", "k8s-worker-05"]}])
        nodes = yaml.safe_load((talos / "topf.yaml").read_text())["nodes"]
        self.assertEqual(pis["matchExpressions"], [
            {"key": "kubernetes.io/hostname", "operator": "In",
             "values": [n["host"] for n in nodes if n["schematicId"] == "@schematics/rpi.yaml"]},
            {"key": "homelab.local/iscsi", "operator": "In", "values": [labels["homelab.local/iscsi"]]}])
        storage = values["storageClasses"]["synology-iscsi"]
        self.assertEqual(storage["reclaimPolicy"], "Retain")
        self.assertEqual(storage["volumeBindingMode"], "WaitForFirstConsumer")

    def test_cold_recovery_only_changes_placement_and_cpu_limit(self):
        base = render("manifests")
        pod = base["Deployment", "t3code"]["spec"]["template"]["spec"]
        pod["nodeSelector"]["kubernetes.io/hostname"] = "k8s-leader-01"
        pod["containers"][0]["resources"]["limits"]["cpu"] = "2"
        self.assertEqual(render("recovery"), base)


class LinkWorkers(unittest.TestCase):
    def test_pair_only_new_workers_and_reject_wrong_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            kubectl = Path(tmp) / "kubectl"
            kubectl.write_text("""#!/usr/bin/env python3
import json, sys
from pathlib import Path
path = Path(__file__).with_name('links.json')
links = json.loads(path.read_text()) if path.exists() else []
args = sys.argv[1:]
assert all('test-code' not in a for a in args)
if args[3].startswith('pod/'):
    assert args[3].startswith('pod/t3code-worker-')
    assert args[8:11] == ['auth', 'pairing', 'create']
    ordinal = args[3][-1]
    with path.with_suffix('.log').open('a') as log:
        print(ordinal, file=log)
    print(json.dumps({'credential': 'test-code-' + ordinal}))
elif args[-2:] == ['list', '--json']:
    print(json.dumps(links))
else:
    assert args[-5:] == ['link', '--from', '-', '--access', 'approval-required']
    url, code = sys.stdin.read().split()
    i = code[-1]
    assert url == f'https://t3code-worker-{i}.t3code-worker.agents.svc.cluster.local:8443'
    links.append({'urls': [url], 'environmentId': i, 'status': 'reachable', 'access': args[-1]})
    path.write_text(json.dumps(links))
""")
            kubectl.chmod(0o700)

            def run(worker="all", success=True):
                env = dict(os.environ, PATH=tmp + os.pathsep + os.environ["PATH"], T3_WORKER=worker)
                proc = subprocess.run(["bash", ROOT / "worker-link.sh"], env=env, text=True, capture_output=True)
                self.assertNotIn("test-code-", proc.stdout + proc.stderr)
                self.assertEqual(proc.returncode == 0, success, proc.stderr)

            run("0")
            run()
            run()
            run("3", success=False)
            path = Path(tmp) / "links.json"
            for key, bad in [("status", "unreachable"), ("access", "full-access"), ("environmentId", "0")]:
                links = json.loads(path.read_text())
                original = path.read_text()
                links[1][key] = bad
                path.write_text(json.dumps(links))
                run(success=False)
                path.write_text(original)
            self.assertEqual(path.with_suffix(".log").read_text().splitlines(), ["0", "1", "2"])
