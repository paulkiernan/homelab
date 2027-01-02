"""Post-sync checks from an administrator's workstation. No resource mutations."""

import json
import subprocess

from manifests.server import SITES


def check_access(namespace, verb, resource, expected, identity="homelab-mcp:diagnostics"):
    ns, account = identity.split(":")
    subresource = resource in ("pods/log", "pods/exec", "pods/portforward")
    args = ["kubectl", "-n", namespace, "auth", "can-i", verb, "pods" if subresource else resource,
            f"--as=system:serviceaccount:{ns}:{account}", "--as-group=system:authenticated",
            "--as-group=system:serviceaccounts", f"--as-group=system:serviceaccounts:{ns}"]
    if subresource:
        args.append("--subresource=" + resource.split("/")[1])
    result = subprocess.run(args, stdout=subprocess.PIPE, text=True)
    answer = result.stdout.strip()
    if (answer, result.returncode) != (("yes", 0) if expected else ("no", 1)):
        raise SystemExit(f"Unexpected authorization for {identity} {verb} {resource} in {namespace}: {answer}")


def smoke():
    calls = [
        ("application_status", {}),
        ("cluster_health", {}),
        ("couchdb_health", {}),
        ("resource_usage", {"workload": "couchdb", "window": "1h"}),
        ("rollout_status", {"workload": "disconnect-2022"}),
        ("pod_status", {"workload": "disconnect-2023"}),
        ("pod_events", {"workload": "disconnect-2022"}),
        ("resource_usage", {"workload": "disconnect-2022", "window": "1h"}),
    ]
    for app, workloads in SITES.items():
        if app != "disconnect":
            calls.append(("application_status", {"app": app}))
            calls.append(("rollout_status", {"workload": workloads[0]}))
            calls.append(("resource_usage", {"workload": workloads[0], "window": "1h"}))
    requests = [json.dumps({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                            "params": {"name": name, "arguments": args}}) for i, (name, args) in enumerate(calls)]
    result = subprocess.run(["kubectl", "-n", "agents", "exec", "-i", "deploy/t3code", "--",
                             "/usr/bin/python3", "-I", "-B", "/opt/homelab-mcp/mcp.py"],
                            input="\n".join(requests) + "\n", text=True, stdout=subprocess.PIPE,
                            timeout=100, check=True)
    for (name, _), line in zip(calls, result.stdout.splitlines(), strict=True):
        response = json.loads(line).get("result", {})
        if not response or response.get("isError"):
            raise SystemExit(f"{name} failed. Check the diagnostics service logs and network policy.")
        print(name, response["content"][0]["text"])


if __name__ == "__main__":
    for verb, resource in [("list", "pods"), ("list", "events"), ("get", "pods/log")]:
        check_access("disconnect", verb, resource, True)
    for app, workloads in SITES.items():
        check_access("argocd", "get", f"applications.argoproj.io/{app}", True)
        for workload in workloads:
            check_access(app, "get", f"deployments.apps/{workload}", True)
        check_access(app, "list", "deployments.apps", False)
        check_access(app, "get", "deployments.apps/another-deployment", False)
        check_access(app, "get", "secrets", False)
        check_access(app, "patch", "deployments.apps", False)
        if app != "disconnect":
            check_access(app, "list", "pods", False)
            check_access(app, "list", "events", False)
            check_access(app, "get", "pods/log", False)
    check_access("argocd", "get", "applications.argoproj.io/t3code", False)
    check_access("argocd", "list", "applications.argoproj.io", False)
    for identity in ("agents:t3code", "homelab-mcp:diagnostics"):
        check_access("couchdb", "list", "pods", False, identity)
        check_access("couchdb", "get", "pods/log", False, identity)
        check_access("couchdb", "get", "secrets", False, identity)
    check_access("agents", "list", "pods", False)
    check_access("disconnect", "list", "pods", False, "agents:t3code")
    for verb, resource in [("get", "secrets"), ("list", "secrets"), ("create", "pods"),
                           ("create", "pods/exec"), ("create", "pods/portforward"),
                           ("patch", "deployments.apps"), ("delete", "pods")]:
        check_access("disconnect", verb, resource, False)
    smoke()
