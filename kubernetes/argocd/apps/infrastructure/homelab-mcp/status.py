"""Read the mounted diagnostics client in T3. No kubectl or kubeconfig needed."""

import argparse
import json
import re
import subprocess

from manifests.server import POD_ACCESS, SITES


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def check_revision(app, live, expected, main):
    # Never interpret a server-supplied string as a revision expression.
    if not isinstance(live, str) or not re.fullmatch("[0-9a-f]{40}", live):
        raise ValueError("Missing or invalid ArgoCD revision")
    for commit in (expected, live):
        if subprocess.run(["git", "merge-base", "--is-ancestor", commit, main]).returncode:
            raise ValueError(f"{commit} is not in fetched main. Fetch origin/main and verify the merge SHA.")
    if live == expected:
        return "exact revision"
    path = f"kubernetes/argocd/apps/workloads/{app}"
    if git("rev-parse", f"{live}:{path}") != git("rev-parse", f"{expected}:{path}"):
        raise ValueError("The deployed application tree differs from the expected revision")
    if subprocess.run(["git", "merge-base", "--is-ancestor", expected, live]).returncode:
        raise ValueError("App files match, but ArgoCD has not reported the expected revision yet")
    return "later revision with identical application files"


def call(name, **args):
    request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    result = subprocess.run(["/usr/bin/python3", "-I", "-B", "/opt/homelab-mcp/mcp.py"],
                            input=json.dumps(request) + "\n", text=True, stdout=subprocess.PIPE,
                            timeout=20, check=True)
    reply = json.loads(result.stdout).get("result", {})
    if not reply or reply.get("isError"):
        raise ValueError(f"{name} unavailable. Check that the diagnostics service has synced.")
    return json.loads(reply["content"][0]["text"])


def verify(app, expected, main):
    args = {} if app == "disconnect" else {"app": app}
    status = call("application_status", **args)
    print(json.dumps({"expected": expected, "application": status}))
    if status["app"] != app or status["sync"] != "Synced" or status["health"] != "Healthy":
        raise ValueError("Application is not synced and healthy")
    match = check_revision(app, status["revision"], expected, main)
    for workload in SITES[app]:
        rollout = call("rollout_status", workload=workload)
        print(json.dumps({"deployment": workload, **rollout}))
        desired = rollout["desired"]
        fields = ("readyReplicas", "updatedReplicas", "availableReplicas", "replicas")
        if not rollout["observed"] or desired <= 0 or any(rollout[k] != desired for k in fields):
            raise ValueError(f"{workload} rollout incomplete")
        if workload in POD_ACCESS:
            pods = call("pod_status", workload=workload)
            if len(pods) != desired or not all(p["ready"] and p["phase"] == "Running" for p in pods):
                raise ValueError(f"{workload} pod readiness unverified")
            print(json.dumps({"readyPods": len(pods), "restarts": sum(p["restarts"] for p in pods)}))
    if status != call("application_status", **args):
        raise ValueError("Application changed during verification. Check again after reconciliation.")
    print(f"Verified {app} at {status['revision']} ({match})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", choices=tuple(SITES), nargs="?", default="disconnect")
    parser.add_argument("revision", nargs="?", help="Full merge SHA, default fetched origin/main")
    options = parser.parse_args()
    if options.revision and not re.fullmatch("[0-9a-f]{40}", options.revision):
        parser.error("Use a full 40-character merge SHA")
    try:
        tip = git("rev-parse", "--verify", "refs/remotes/origin/main")
        verify(options.app, options.revision or tip, tip)
    except (ValueError, OSError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Unverified: {error}") from None
