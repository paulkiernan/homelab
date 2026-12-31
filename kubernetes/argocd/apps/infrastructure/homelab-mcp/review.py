"""Compare committed public-site changes using trusted base policy and Kustomize."""

import argparse
import copy
import json
import re
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = "kubernetes/argocd/apps/workloads/"
SITES = ("disconnect", "gibson", "paulynomial-index")
TIMING = ("initialDelaySeconds", "periodSeconds", "timeoutSeconds", "failureThreshold")
RESOURCES = {"cpu": r"[1-9]\d*m?", "memory": r"[1-9]\d*[MG]i"}


def git(*args):
    return subprocess.check_output(["git", *args])


def render(revision, site):
    prefix = f"{ROOT}{site}/manifests/"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        # Reconstruct just this flat manifest directory. Reject symlinks and
        # submodules before rendering. Never run a script from the proposed tree.
        for record in git("ls-tree", "-rz", revision, "--", prefix).split(b"\0"):
            if not record:
                continue
            header, filename = record.split(b"\t", 1)
            filename = filename.decode().removeprefix(prefix)
            if not header.startswith(b"100644 blob ") or not re.fullmatch(r"[\w.-]+\.yaml", filename):
                raise ValueError("Unexpected manifest path or file type")
            (folder / filename).write_bytes(git("show", f"{revision}:{prefix}{filename}"))
        rendered = subprocess.check_output(["kustomize", "build", tmp])
    result = {}
    for obj in yaml.safe_load_all(rendered):
        key = (obj["apiVersion"], obj["kind"], obj["metadata"].get("namespace"), obj["metadata"]["name"])
        if key in result:
            raise ValueError("Duplicate rendered resource")
        result[key] = obj
    return result


def compare(before, after):
    if before.keys() != after.keys():
        raise ValueError("Rendered resources added, removed or renamed. Check for pruning.")
    changes = []
    for key, original in before.items():
        proposed = after[key]
        expected = copy.deepcopy(original)
        if key[0:2] == ("apps/v1", "Deployment"):
            old, new = expected["spec"], proposed["spec"]
            if old.get("replicas") != new.get("replicas"):
                count = new.get("replicas")
                if type(count) is not int or count < 1:
                    raise ValueError("Missing or zero replicas")
                changes.append(f"{key[3]} replicas {old.get('replicas')} -> {count}")
                old["replicas"] = count
            for a, b in zip(old["template"]["spec"]["containers"], new["template"]["spec"]["containers"], strict=True):
                if a["image"] != b["image"]:
                    repo = re.split("[:@]", a["image"], maxsplit=1)[0]
                    if not re.fullmatch(re.escape(repo) + r"(?::[\w.-]+(?:@sha256:[0-9a-f]{64})?|@sha256:[0-9a-f]{64})", b["image"]):
                        raise ValueError("Unexpected container image source")
                    changes.append(f"{key[3]} image {a['image']} -> {b['image']}")
                    a["image"] = b["image"]
                for probe in ("livenessProbe", "readinessProbe"):
                    for field in TIMING:
                        value = b.get(probe, {}).get(field)
                        if value != a.get(probe, {}).get(field) and type(value) is int and probe in a:
                            changes.append(f"{key[3]} {probe}.{field} {a[probe].get(field, 'default')} -> {value}")
                            a[probe][field] = value
                for group in ("requests", "limits"):
                    for name, pattern in RESOURCES.items():
                        value = ((b.get("resources") or {}).get(group) or {}).get(name)
                        old_value = ((a.get("resources") or {}).get(group) or {}).get(name)
                        if value != old_value and type(value) in (int, str) and re.fullmatch(pattern, str(value)):
                            changes.append(f"{key[3]} {group}.{name} {old_value or 'unset'} -> {value}")
                            a["resources"] = a.get("resources") or {}
                            a["resources"][group] = a["resources"].get(group) or {}
                            a["resources"][group][name] = value
        # JSON preserves differences such as true vs 1. Never print raw objects.
        if json.dumps(expected, sort_keys=True) != json.dumps(proposed, sort_keys=True):
            raise ValueError(f"Changes outside the routine update policy for {key[1]} {key[3]}")
    return changes


def review(base):
    base = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").decode().strip()
    head = git("rev-parse", "HEAD").decode().strip()
    paths = git("diff", "--name-only", "--no-renames", "-z", base, head).decode().split("\0")[:-1]
    prefixes = tuple(ROOT + app + "/" for app in SITES)
    other = [p for p in paths if not p.startswith(prefixes)]
    if other:
        print(f"Manual review needed for {len(other)} files outside the public-site policy.")
        if any(p.startswith((".github/", "images/", "scripts/", ".taskfiles/", "kubernetes/bootstrap/",
                             "kubernetes/argocd/apps/infrastructure/", ROOT + "t3code/"))
               or p.endswith((".sops.yaml", "application.yaml", "rbac.yaml", "networkpolicy.yaml")) for p in other):
            print("Sensitive paths changed. Review trust boundaries and rollback separately.")
    for app, prefix in zip(SITES, prefixes):
        changed = [p.removeprefix(prefix) for p in paths if p.startswith(prefix)]
        if not changed:
            continue
        if any(not re.fullmatch(r"manifests/deployment(?:-2023)?\.yaml", path) for path in changed):
            raise ValueError(f"{app} includes changes outside the deployment files")
        for change in compare(render(base, app), render(head, app)):
            print(change)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", nargs="?", default="origin/main")
    try:
        review(parser.parse_args().base)
    except (ValueError, TypeError, KeyError, yaml.YAMLError, subprocess.CalledProcessError) as exc:
        raise SystemExit(f"Site review failed ({type(exc).__name__}): " +
                         (str(exc) if type(exc) is ValueError else "Check rendered manifests")) from None
