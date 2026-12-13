# Discord alerts

The Kubernetes folder in local Grafana holds the alert rules and dashboards.
Open **Chart** for the incident window or **Live dashboard** to follow it.
**Logs** opens Loki in Explore when there is a shared namespace. A group
uses only labels common to all members, so it never filters a group to the
first pod. The time window comes from one representative alert. Very long
messages fall back to a shorter description and unfiltered links.

Treat a PNG as a snapshot. Grafana captures the panel with its default
variables and can reuse the firing image at recovery. The clickable links
add resource filters. A resolved notification means the rule cleared.
NoData or MissingSeries can also clear a rule. The capacity rules report
the recovery percentage only when a below-threshold sample is available.
Log and dashboard links require access to the tailnet. Discord receives the
PNG directly, so keep secrets and raw logs out of screenshot panels.

## Change a panel

- Edit `investigation.py` for the investigation dashboards and upstream
  rule mappings. Keep existing panel IDs stable. Use a query that shows
  normal history as well as the breach.
- Edit `dashboards/*.json` and `alerts/*.yaml` for the other local panels
  and rules. Each rule needs both panel annotations, a short chart name
  and a first check. The generator validates the panel references.
- Edit `manifests/grafana-notifications-configmap.yaml` for Discord text.
  Keep the links inside the notifier's 2,000-character message budget.

Regenerate here with Python 3.10+ and PyYAML.

```sh
python3 generate-assets.py
python3 generate-assets.py --check
```

## Verify after Argo CD sync

```sh
kubectl -n argocd get application local-monitoring
kubectl -n monitoring get pods -l app.kubernetes.io/instance=grafana
kubectl -n monitoring logs deployment/grafana -c grafana --since=15m | grep -Ei 'render|screenshot|provision|notifier'
kubectl -n monitoring logs deployment/grafana-image-renderer --since=15m
```

From Grafana, share a rendered image of the filesystem panel in
**Homelab / Capacity**. For the full path, inspect a real alert transition.
The generic test notification has no linked panel. In the template preview,
check a single firing alert, several pods, a mixed group and a recovery.

For 401 responses check that both deployments consume the same
`local-monitoring-renderer` Secret. For timeouts check the render duration,
Chromium startup and the in-cluster callback. The renderer polls for query
completion. Grafana allows 12 seconds per capture and one concurrent capture.
To stop capture while keeping alerts and links, set
`unified_alerting.screenshots.capture` to false in `application.yaml` via GitOps.
