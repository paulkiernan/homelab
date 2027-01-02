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
kubectl -n monitoring get pods -l app.kubernetes.io/instance=grafana -o wide
kubectl -n monitoring get deployment grafana grafana-image-renderer
```

Check that the renderer is Ready on `k8s-worker-05`. Only that worker is
eligible. If the pod is Pending, check node readiness and available CPU and
memory requests. Text alerts and dashboard links still work without it.

From a signed-in Grafana tab, open the following path on the same host.
The request uses the alert capture deadline and sends nothing to Discord.

```text
/render/d-solo/homelab-capacity/_?orgId=1&panelId=4&width=1000&height=500&from=now-6h&to=now&timeout=50
```

Expect a populated **Node filesystem used** PNG within 50 seconds.
For the full path, inspect a new alert transition in Discord.
The generic test notification has no linked panel. In the template preview,
check a single firing alert, several pods, a mixed group and a recovery.

### Example attachment

This PNG came from Grafana's Discord notifier in a local test using synthetic
filesystem metrics. The receiver captured the multipart request on loopback.
Look for a plotted data series, a legend and the threshold lines.

![Synthetic filesystem usage rising through the 75% warning threshold](docs/discord-attachment.png)

## Missing attachments

A **Chart** link proves the alert has a panel reference. Grafana still
sends text if image capture fails. Check the original firing time, as a
repeat notification can reuse the original result.

In Grafana Explore, select local Loki and include a minute before and after
the original firing time. Check the log rows even if the volume graph is
empty. Alloy keeps `namespace` and `container` indexed and moves `pod` into
structured metadata. For a specific pod use `{namespace="monitoring"} | pod="..."`.

This query prints only selected failure messages or HTTP status and duration.
Share only the formatted lines. Expanded log details can contain credentials.

```logql
{namespace="monitoring",container=~"grafana|grafana-image-renderer"}
  | regexp `(?P<event>Failed to take an image|Skip taking image|Rendering timed out|Failed to render image|Failed to send request|failed to create an attachment|image not found in database|failed to render)|/render[?].* status=(?P<code>[0-9]{3}) .*duration=(?P<took>[0-9.msµhn]+)`
  | event!="" or code!=""
  | line_format `{{.event}}{{.code}} {{.took}}`
```

If no lines match, check for log traffic in the same window with an instant
query. This returns counts without exposing log contents.

```logql
sum by (container) (count_over_time({namespace="monitoring",container=~"grafana|grafana-image-renderer"}[10m]))
```

- **408 near the deadline** means the renderer ran out of time. Check CPU
  throttling, Chromium startup and callback latency. The capture budget
  includes queueing and page navigation before readiness polling starts.
- **401** warrants checking that both deployments consume the same
  `local-monitoring-renderer` Secret.
- **A PNG that shows only "Loading ..."** means the renderer captured the
  solo-panel page before the dashboard loaded. The renderer's readiness
  give-ups fired before the page finished. Check the `BROWSER_READINESS_*`
  values against the readiness timeout and Grafana's `capture_timeout`.
- **200** means the renderer responded. Check Grafana image storage and
  notifier errors for the same transition before tuning timeouts.
- **No matching logs** can mean a missing log stream, a cached result or a
  failure before the renderer. Check Grafana's capture settings, renderer
  endpoints and the Grafana container logs on a trusted workstation.

Grafana allows one capture at a time. The 30-second capture deadline (Grafana's maximum) and
the 30-second notification group wait can add together on a failed render.

To stop capture while keeping alerts and links, set
`unified_alerting.screenshots.capture` to false in `application.yaml` via GitOps.

## T3 Code capacity

The T3 Code dashboard adds agent activity and remaining capacity alongside
the existing cluster overview. These are screenshots from local Grafana
12.2 with synthetic Prometheus data. The host names and usage are examples.

| View | Existing capacity dashboard | New T3 Code dashboard |
| --- | --- | --- |
| Desktop | [Request percentages](docs/t3-desktop-before.png) | [Activity](docs/t3-desktop.png) and [remaining capacity](docs/t3-desktop-nodes.png) |
| Phone | [Request percentages](docs/t3-phone-before.png) | [Activity and input requests](docs/t3-phone.png) |

See the [T3 runbook](../../workloads/t3code/RUNBOOK.md#capacity-and-notifications)
for scrape checks and notification timing. To retire the notices, add
`HomelabT3RunCompleted` and `HomelabT3InputRequested` to `deleteRules`
in `tombstones.yaml` inside the notification ConfigMap with `orgId: 1`.
Remove their source and generator entry, regenerate and verify both rules
are gone. Remove the dedicated route and receiver and tombstone contact
point UID `discord-t3code` under `deleteContactPoints`. Leave the shared
cluster webhook secret and the default receiver intact.
