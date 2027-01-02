"""Read-only MCP tools for approved workloads. One bounded JSON-RPC request per mTLS connection."""

import collections
import json
import math
import re
import socketserver
import ssl
import time
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path
from urllib.parse import urlencode

TLS = Path("/run/tls")
SA = Path("/var/run/secrets/kubernetes.io/serviceaccount")
CORE = "/api/v1/namespaces/disconnect"
# Site name is both the ArgoCD Application and the namespace.
SITES = {"disconnect": ("disconnect-2022", "disconnect-2023"),
         "gibson": ("gibson-webgl",), "paulynomial-index": ("paulynomial-index",)}
NAMESPACE = {workload: site for site, workloads in SITES.items() for workload in workloads}
# Metrics-only workloads must never expand the Kubernetes API tool allowlists.
METRIC_WORKLOADS = (*NAMESPACE, "couchdb")
POD_ACCESS = SITES["disconnect"]
WINDOWS = ("15m", "1h", "6h")
VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_BODY = 512 * 1024


def read(conn, path, headers=None, limit=MAX_BODY):
    try:
        conn.request("GET", path, headers=headers or {})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError(f"upstream HTTP {response.status}")
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ValueError("oversized response")
        return data
    finally:
        conn.close()


def kube(path, *, logs=False, **params):
    # Read on every request so projected ServiceAccount token rotation works.
    context = ssl.create_default_context(cafile=SA / "ca.crt")
    conn = HTTPSConnection("kubernetes.default.svc", context=context, timeout=3)
    headers = {"Authorization": "Bearer " + (SA / "token").read_text().strip()}
    data = read(conn, path + "?" + urlencode(params), headers, 16384 if logs else MAX_BODY)
    return data if logs else json.loads(data)


def scalar(query):
    conn = HTTPConnection("prometheus-server.monitoring.svc", timeout=3)
    data = json.loads(read(conn, "/api/v1/query?" + urlencode({"query": query, "timeout": "2s"})))
    result = data["data"]["result"]
    if not result:
        return None
    value = float(result[0]["value"][1])
    return round(value, 4) if math.isfinite(value) else None


def cluster_health():
    # Only aggregate counts leave this service.
    return {"nodes": scalar('count(kube_node_status_condition{condition="Ready",status="true"})'),
            "ready": scalar('sum(kube_node_status_condition{condition="Ready",status="true"})')}


def resource_usage(workload, window):
    if workload == "couchdb":
        labels = 'namespace="couchdb",container="couchdb",pod=~"couchdb-couchdb-[0-9]+"'
    else:
        labels = f'namespace="{NAMESPACE[workload]}",container="{workload}",pod=~"{workload}-.+"'
    return {
        "window": window,
        "peak_working_set_bytes_per_container": scalar(
            f"max(max_over_time(container_memory_working_set_bytes{{{labels}}}[{window}]))"),
        "mean_cpu_cores": scalar(f"sum(rate(container_cpu_usage_seconds_total{{{labels}}}[{window}]))"),
        "restarts": scalar(f"sum(increase(kube_pod_container_status_restarts_total{{{labels}}}[{window}]))"),
    }


def couchdb_health():
    # Chart 4.6.3 appends the chart name to fullnameOverride. Exclude backup pods.
    pods = 'namespace="couchdb",pod=~"couchdb-couchdb-[0-9]+",condition="true"'
    claims = 'namespace="couchdb",persistentvolumeclaim=~"database-storage-couchdb-couchdb-[0-9]+"'
    return {
        "ready_pods": scalar(f"sum(kube_pod_status_ready{{{pods}}})"),
        "min_volume_available_percent": scalar(
            f"min(100 * kubelet_volume_stats_available_bytes{{{claims}}} / "
            f"kubelet_volume_stats_capacity_bytes{{{claims}}})"),
        "backup_age_seconds": scalar(
            'time() - max(kube_cronjob_status_last_successful_time{namespace="couchdb",cronjob="db-backup"})'),
    }


def known(value, allowed):
    return value if value in allowed else "Unknown"


def application_status(app="disconnect"):
    if app not in SITES:
        raise ValueError("unapproved site")
    status = kube(f"/apis/argoproj.io/v1alpha1/namespaces/argocd/applications/{app}")["status"]
    sync = status.get("sync", {})
    revision = sync.get("revision", "")
    return {"app": app,
            "revision": revision if re.fullmatch("[0-9a-f]{40}", revision) else None,
            "sync": known(sync.get("status"), ("Synced", "OutOfSync")),
            "health": known(status.get("health", {}).get("status"),
                            ("Healthy", "Degraded", "Progressing", "Suspended", "Missing"))}


def rollout_status(workload):
    obj = kube(f"/apis/apps/v1/namespaces/{NAMESPACE[workload]}/deployments/{workload}")
    status = obj.get("status", {})
    desired = obj["spec"].get("replicas", 1)
    counts = {k: status.get(k, 0) for k in ("replicas", "availableReplicas", "updatedReplicas", "readyReplicas")}
    observed = status.get("observedGeneration") == obj["metadata"]["generation"]
    return {"desired": desired, **counts, "observed": observed,
            "complete": observed and desired > 0 and all(n == desired for n in counts.values())}


def pods(workload):
    items = kube(f"{CORE}/pods", labelSelector=f"app={workload}", limit=20)["items"]
    return [p for p in items if re.fullmatch(workload + r"-[a-z0-9]{1,10}-[a-z0-9]{5}", p["metadata"]["name"])]


REASONS = ("CrashLoopBackOff", "ImagePullBackOff", "ErrImagePull", "ContainerCreating", "OOMKilled",
           "Completed", "Error", "CreateContainerConfigError", "CreateContainerError", "Pending",
           "FailedMount", "FailedScheduling", "BackOff", "Failed", "Unhealthy", "Killing", "FailedAttachVolume",
           "FailedToRetrieveImagePullSecret", "FailedCreatePodSandBox", "FailedKillPod",
           "Evicted", "FailedSync", "NodeNotReady", "FailedPostStartHook", "FailedPreStopHook")


def pod_status(workload):
    output = []
    for pod in pods(workload):
        status = pod.get("status", {})
        container = next((c for c in status.get("containerStatuses", []) if c["name"] == workload), {})
        state = container.get("state", {})
        last = container.get("lastState", {}).get("terminated", {})
        output.append({"pod": pod["metadata"]["name"],
                       "phase": known(status.get("phase"), ("Pending", "Running", "Succeeded", "Failed")),
                       "ready": container.get("ready", False), "restarts": container.get("restartCount", 0),
                       "waiting": known(state["waiting"].get("reason"), REASONS) if "waiting" in state else None,
                       "last_exit": known(last.get("reason"), REASONS) if last else None})
    return output


def pod_events(workload):
    events = kube(f"{CORE}/events", fieldSelector="involvedObject.kind=Pod,type=Warning", limit=100)
    items = events["items"]
    counts = collections.Counter()
    for event in items:
        name = event["involvedObject"].get("name", "")
        if name.startswith(workload + "-"):
            counts[known(event.get("reason"), REASONS)] += event.get("count") or 1
    return {"occurrences": dict(counts), "truncated": bool(events.get("metadata", {}).get("continue"))}


def log_summary(workload, pod, previous=False):
    if type(previous) is not bool or pod not in [p["metadata"]["name"] for p in pods(workload)]:
        raise ValueError("invalid pod")
    data = kube(f"{CORE}/pods/{pod}/log", logs=True, container=workload, previous=str(previous).lower(),
                limitBytes=16384, tailLines=100, sinceSeconds=3600)
    # Classify locally. No free text, credentials, URLs or log-derived keys cross the boundary.
    counts = collections.Counter()
    for line in data.splitlines():
        match = re.search(rb'" ([1-5])[0-9]{2} ', line)
        if match:
            counts[match[1].decode() + "xx"] += 1
        elif re.search(rb"\b(error|fatal|panic|critical|emerg)\b", line, re.I):
            counts["errors"] += 1
        else:
            counts["other"] += 1
    return dict(counts)


TOOLS = {
    "cluster_health": (cluster_health, "Ready and total node counts from Prometheus.", ()),
    "couchdb_health": (couchdb_health, "Ready pods, free volume percent and age of last successful backup job. "
                       "Null means unknown. Does not test database requests.", ()),
    "application_status": (application_status, "ArgoCD sync, health and revision. Defaults to disconnect.", ("app",)),
    "rollout_status": (rollout_status, "Check observed generation and replica counts.", ("workload",)),
    "pod_status": (pod_status, "List pilot pods, readiness, restarts and termination reasons.", ("workload",)),
    "pod_events": (pod_events, "Cumulative counts from up to 100 retained warning events, including previous pods.", ("workload",)),
    "resource_usage": (resource_usage, "Memory peak, CPU and restarts. Null means missing data.", ("workload", "window")),
    "log_summary": (log_summary, "HTTP classes and errors in up to 100 lines / 16 KiB from the last hour.",
                    ("workload", "pod", "previous")),
}
FIELDS = {"app": {"type": "string", "enum": tuple(SITES), "default": "disconnect"},
          "window": {"type": "string", "enum": WINDOWS},
          "pod": {"type": "string", "maxLength": 63},
          "previous": {"type": "boolean", "default": False}}
OPTIONAL = {"previous", "app"}


def workloads_for(name):
    if name == "resource_usage":
        return METRIC_WORKLOADS
    return tuple(NAMESPACE) if name == "rollout_status" else POD_ACCESS


def schema(name, field):
    if field == "workload":
        return {"type": "string", "enum": workloads_for(name)}
    return FIELDS[field]


def listing():
    return [{"name": name, "description": description, "annotations": {"readOnlyHint": True},
             "inputSchema": {"type": "object", "properties": {k: schema(name, k) for k in fields},
                             "required": [k for k in fields if k not in OPTIONAL], "additionalProperties": False}}
            for name, (_, description, fields) in TOOLS.items()]


def call(name, args):
    func, _, fields = TOOLS[name]
    if not isinstance(args, dict) or set(args) - set(fields) or set(fields) - OPTIONAL - args.keys():
        raise ValueError
    if "workload" in fields and args["workload"] not in workloads_for(name):
        raise ValueError
    if "window" in fields and args["window"] not in WINDOWS:
        raise ValueError
    return func(**args)


def rpc(request):
    response = {"jsonrpc": "2.0", "id": request.get("id")}
    method = request.get("method")
    params = request.get("params", {})
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {"protocolVersion": version if version in VERSIONS else VERSIONS[0],
                  "capabilities": {"tools": {}}, "serverInfo": {"name": "homelab", "version": "1.0.0"}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": listing()}
    elif method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in TOOLS:
            return {**response, "error": {"code": -32602, "message": "Unknown tool"}}
        try:
            output = call(name, params.get("arguments", {}))
            result = {"content": [{"type": "text", "text": json.dumps(output)}]}
            print("tool", name, "ok")
        except Exception as exc:
            print("tool", name, "failed", type(exc).__name__)
            result = {"isError": True, "content": [{"type": "text", "text": "Invalid arguments or data unavailable"}]}
    else:
        return {**response, "error": {"code": -32601, "message": "Unknown method"}}
    return {**response, "result": result}


class Handler(socketserver.BaseRequestHandler):
    # TCPServer is intentionally serial. Cap authenticated traffic across all T3 sessions.
    recent = collections.deque()

    def handle(self):
        self.request.settimeout(3)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(TLS / "ca.crt")
        context.load_cert_chain(TLS / "tls.crt", TLS / "tls.key")
        with context.wrap_socket(self.request, server_side=True) as peer:
            now = time.monotonic()
            while self.recent and now - self.recent[0] >= 60:
                self.recent.popleft()
            if len(self.recent) >= 60:
                print("rate limit")
                return
            self.recent.append(now)
            with peer.makefile("rb") as stream:
                line = stream.readline(16385)
                if len(line) > 16384 or not line.endswith(b"\n"):
                    return
                peer.sendall(json.dumps(rpc(json.loads(line))).encode() + b"\n")


class Server(socketserver.TCPServer):
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        # Never log payloads or tracebacks. TCP readiness probes disconnect before TLS.
        pass


if __name__ == "__main__":
    with Server(("0.0.0.0", 8443), Handler) as server:
        server.serve_forever()
