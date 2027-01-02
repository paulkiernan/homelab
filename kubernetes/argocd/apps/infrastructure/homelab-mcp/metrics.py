"""Read selected metrics from Grafana's local Prometheus data source via T3 diagnostics."""

import argparse
import json
import subprocess

from manifests.server import METRIC_WORKLOADS, WINDOWS
from status import call


def metrics(target, window):
    if target == "cluster":
        return call("cluster_health")
    result = call("resource_usage", workload=target, window=window or "1h")
    if target == "couchdb":
        result.update(call("couchdb_health"))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, epilog="Null means unknown, including missing series.")
    parser.add_argument("target", choices=("cluster", *METRIC_WORKLOADS))
    parser.add_argument("window", nargs="?", choices=WINDOWS, help="Resource usage window (default 1h)")
    args = parser.parse_args()
    if args.target == "cluster" and args.window:
        parser.error("Cluster readiness is instantaneous. Omit the window.")
    try:
        print(json.dumps({"target": args.target, **metrics(args.target, args.window)}, indent=2))
    except (ValueError, OSError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Metrics unavailable: {error}") from None
