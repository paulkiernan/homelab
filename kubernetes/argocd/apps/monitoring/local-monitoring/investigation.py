"""Locally owned alert panels. IDs are stable Discord deep links.

Keep the diagnostic query (including healthy history) next to the rule names
it explains. These expressions never replace a rule's firing condition.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Signal:
    id: int
    title: str
    expr: str
    legend: str
    check: str
    alerts: str = ""
    unit: str = "short"
    thresholds: tuple = ()
    bars: bool = False
    low_bad: bool = False
    limit: str = ""


NS = 'namespace=~"$namespace"'
POD = NS + ',pod=~"$pod"'
HOST = 'job="integrations/node_exporter",instance=~"$instance"'
NODE = 'node=~"$node"'
VOL = NS + ',persistentvolumeclaim=~"$persistentvolumeclaim"'
FS = HOST + ',mountpoint=~"$mountpoint",fstype!="",mountpoint!=""'
NIC = HOST + ',device=~"$device"'
KLET = 'job="integrations/kubernetes/kubelet"'
P = "{{namespace}} / {{pod}}"
H = "{{instance}}"
D = H + " · {{device}}"
V = "{{namespace}} / {{persistentvolumeclaim}}"
F = H + " · {{mountpoint}}"
CTR = P + " · {{container}}"
C = POD + ',container!="",container!="POD"'
JOB = "{{namespace}} / {{job_name}}"
KSM = 'job="integrations/kubernetes/kube-state-metrics"'


def ratio(numerator, denominator):
    return f"100 * ({numerator}) / ({denominator})"


PODS = [
    Signal(1, "Container restarts · 5 min", f'increase(kube_pod_container_status_restarts_total{{{POD}}}[5m])',
           CTR, "Check the previous container logs and termination reason. Uploads or requests may be interrupted.",
           "KubePodCrashLooping", bars=True),
    Signal(2, "Pods not ready", f'1 - kube_pod_status_ready{{{POD},condition="true"}}',
           P, "Check readiness events and available replicas before restarting anything.", "KubePodNotReady"),
    Signal(3, "Containers waiting", f'kube_pod_container_status_waiting_reason{{{POD}}}',
           CTR + " · {{reason}}", "Check pod events for image pulls, missing secrets or volume mounts.", "KubeContainerWaiting"),
    Signal(4, "Working set", f'container_memory_working_set_bytes{{{C}}}', CTR,
           "Compare the working set before the restart with the memory limit.", unit="bytes",
           limit=f'kube_pod_container_resource_limits{{{POD},resource="memory"}}'),
    Signal(5, "CPU time throttled by period", ratio(
           f'sum by(namespace,pod,container) (rate(container_cpu_cfs_throttled_periods_total{{{C}}}[5m]))',
           f'sum by(namespace,pod,container) (rate(container_cpu_cfs_periods_total{{{C}}}[5m]))'),
           CTR, "Check latency and probes against the container CPU limit.", "CPUThrottlingHigh", "percent", (25,)),
    Signal(6, "CPU used", f'rate(container_cpu_usage_seconds_total{{{C}}}[5m])', CTR,
           "Compare demand with CPU limits and throttling.", unit="cores"),
    Signal(7, "OOM kills · last termination", f'kube_pod_container_status_last_terminated_reason{{{POD},reason="OOMKilled"}}',
           CTR, "This flag persists until another termination. Check the restart timestamp."),
    Signal(8, "Unschedulable pods", f'kube_pod_status_unschedulable{{{POD}}}', P,
           "Check scheduler events for taints, placement rules, storage and resource requests."),
]

DEP = "{{namespace}} / {{deployment}}"
STS = "{{namespace}} / {{statefulset}}"
DS = "{{namespace}} / {{daemonset}}"
HPA = "{{namespace}} / {{horizontalpodautoscaler}}"
ROLLOUT = "Check the rollout, pod readiness and controller events. Is the previous revision still serving?"
CONTROLLERS = [
    Signal(1, "Deployment replica deficit", f'kube_deployment_spec_replicas{{{NS}}} - kube_deployment_status_replicas_available{{{NS}}}',
           DEP, ROLLOUT, "KubeDeploymentReplicasMismatch"),
    Signal(2, "Deployments stalled", f'kube_deployment_status_condition{{{NS},condition="Progressing",status="false"}}',
           DEP, ROLLOUT, "KubeDeploymentRolloutStuck"),
    Signal(3, "Unobserved deployment generations", f'kube_deployment_metadata_generation{{{NS}}} - kube_deployment_status_observed_generation{{{NS}}}',
           DEP, ROLLOUT, "KubeDeploymentGenerationMismatch"),
    Signal(4, "Unobserved StatefulSet generations", f'kube_statefulset_metadata_generation{{{NS}}} - kube_statefulset_status_observed_generation{{{NS}}}',
           STS, ROLLOUT, "KubeStatefulSetGenerationMismatch"),
    Signal(5, "StatefulSet replica deficit", f'kube_statefulset_replicas{{{NS}}} - kube_statefulset_status_replicas_ready{{{NS}}}',
           STS, ROLLOUT, "KubeStatefulSetReplicasMismatch"),
    Signal(6, "StatefulSet replicas awaiting update", f'kube_statefulset_replicas{{{NS}}} - kube_statefulset_status_replicas_updated{{{NS}}}',
           STS, ROLLOUT, "KubeStatefulSetUpdateNotRolledOut"),
    Signal(7, "DaemonSet unavailable", f'kube_daemonset_status_number_unavailable{{{NS}}}', DS,
           ROLLOUT, "KubeDaemonSetRolloutStuck"),
    Signal(8, "DaemonSet scheduling gaps", f'kube_daemonset_status_desired_number_scheduled{{{NS}}} - kube_daemonset_status_current_number_scheduled{{{NS}}}',
           DS, "Check tolerations and placement on the missing nodes.", "KubeDaemonSetNotScheduled"),
    Signal(9, "DaemonSet misscheduled", f'kube_daemonset_status_number_misscheduled{{{NS}}}', DS,
           "Compare the assigned node labels to the DaemonSet selector.", "KubeDaemonSetMisScheduled"),
    Signal(10, "Healthy pods below disruption budget", f'clamp_min(kube_poddisruptionbudget_status_desired_healthy{{{NS}}} - kube_poddisruptionbudget_status_current_healthy{{{NS}}}, 0)',
           "{{namespace}} / {{poddisruptionbudget}}", "Restore unhealthy pods before draining nodes.", "KubePdbNotEnoughHealthyPods"),
    Signal(11, "Autoscaler replica deficit", f'kube_horizontalpodautoscaler_status_desired_replicas{{{NS}}} - kube_horizontalpodautoscaler_status_current_replicas{{{NS}}}',
           HPA, "Check scheduler events and available CPU and memory.", "KubeHpaReplicasMismatch"),
    Signal(12, "Autoscaler capacity used", ratio(f'kube_horizontalpodautoscaler_status_current_replicas{{{NS}}}', f'kube_horizontalpodautoscaler_spec_max_replicas{{{NS}}}'),
           HPA, "Compare traffic and latency with the configured maximum.", "KubeHpaMaxedOut", "percent", (100,)),
]

BACKUPS = [
    Signal(1, "Time since last successful backup", f'(time() - kube_cronjob_status_last_successful_time{{{NS},cronjob="db-backup"}}) / 3600',
           "{{namespace}}", "Check the latest db-backup job and NAS mount. A missing age can mean no successful run.",
           unit="h", thresholds=(36, 42)),
    Signal(2, "Backup has no recorded success", f'kube_cronjob_info{{{NS},cronjob="db-backup"}} unless on(namespace,cronjob) kube_cronjob_status_last_successful_time{{{NS},cronjob="db-backup"}}',
           "{{namespace}}", "Inspect the first scheduled job and its logs."),
    Signal(3, "Failed jobs", f'kube_job_failed{{{NS}}}', JOB,
           "Open the failed pod logs and check the exit reason and retry limit.", "KubeJobFailed"),
    Signal(4, "Running job age", f'(time() - kube_job_status_start_time{{{NS}}}) unless on(namespace,job_name) kube_job_status_completion_time{{{NS}}}',
           JOB, "Check active Job pods, scheduling events and dependencies.", "KubeJobNotCompleted", "s"),
]

STORAGE = [
    Signal(1, "Volume space free", ratio(f'kubelet_volume_stats_available_bytes{{{VOL}}}', f'kubelet_volume_stats_capacity_bytes{{{VOL}}}'),
           V, "Compare free bytes and growth. For OpenEBS hostpath also check the host filesystem.", "KubePersistentVolumeFillingUp", "percent", (3, 15), low_bad=True),
    Signal(2, "Volume inodes free", ratio(f'kubelet_volume_stats_inodes_free{{{VOL}}}', f'kubelet_volume_stats_inodes{{{VOL}}}'),
           V, "Look for rapid creation of small files.", "KubePersistentVolumeInodesFillingUp", "percent", (3, 15), low_bad=True),
    Signal(3, "Volume space remaining", f'kubelet_volume_stats_available_bytes{{{VOL}}}', V, "Compare with free space on the backing store.", unit="bytes"),
    Signal(4, "Volumes pending or failed", 'kube_persistentvolume_status_phase{phase=~"Failed|Pending"}',
           "{{persistentvolume}} · {{phase}}", "Check claim events and provisioner health.", "KubePersistentVolumeErrors"),
    Signal(5, "Filesystem space free", ratio(f'node_filesystem_avail_bytes{{{FS}}}', f'node_filesystem_size_bytes{{{FS}}}'),
           F, "Identify which local volume is growing and compare free bytes with the last day.",
           "NodeFilesystemSpaceFillingUp NodeFilesystemAlmostOutOfSpace", "percent", (3, 5, 15), low_bad=True),
    Signal(6, "Filesystem inodes free", ratio(f'node_filesystem_files_free{{{FS}}}', f'node_filesystem_files{{{FS}}}'),
           F, "Check directories with many small files. Free bytes alone can be misleading.",
           "NodeFilesystemFilesFillingUp NodeFilesystemAlmostOutOfFiles", "percent", (3, 5, 15), low_bad=True),
    Signal(7, "Filesystem space remaining", f'node_filesystem_avail_bytes{{{FS}}}', F,
           "Check the host backing each local volume.", unit="bytes"),
    Signal(8, "Disk queue depth", f'rate(node_disk_io_time_weighted_seconds_total{{{HOST}}}[5m])', D,
           "Compare disk queue depth with recent write traffic and backup jobs.", "NodeDiskIOSaturation", thresholds=(10,)),
    Signal(9, "RAID members missing", f'node_md_disks_required{{{HOST}}} - ignoring(state) node_md_disks{{{HOST},state="active"}}',
           D, "Check the array and member health before maintenance.", "NodeRAIDDegraded"),
    Signal(10, "Failed RAID members", f'node_md_disks{{{HOST},state="failed"}}', D,
           "Confirm which array member failed and verify backup status.", "NodeRAIDDiskFailure"),
    Signal(11, "Read-only filesystems", f'max by(instance,device) (node_filesystem_readonly{{{HOST},fstype=~"xfs|ext4"}})', D,
           "1 means writes are failing. Check the NAS and the node's kernel log.", thresholds=(1,)),
]

NETWORK = [
    Signal(1, "Receive errors", ratio(
           f'rate(node_network_receive_errs_total{{{NIC}}}[2m])',
           f'rate(node_network_receive_packets_total{{{NIC}}}[2m])'), D,
           "Check interface errors alongside traffic and link state.", "NodeNetworkReceiveErrs", "percent", (1,)),
    Signal(2, "Transmit errors", ratio(
           f'rate(node_network_transmit_errs_total{{{NIC}}}[2m])',
           f'rate(node_network_transmit_packets_total{{{NIC}}}[2m])'), D,
           "Check the interface and switch port error counters.", "NodeNetworkTransmitErrs", "percent", (1,)),
    Signal(3, "Receive throughput", f'rate(node_network_receive_bytes_total{{{NIC}}}[5m])', D, "Compare with the link speed.", unit="Bps"),
    Signal(4, "Transmit throughput", f'rate(node_network_transmit_bytes_total{{{NIC}}}[5m])', D, "Compare with the link speed.", unit="Bps"),
    Signal(5, "Interface transitions · 2 min", f'changes(node_network_up{{{NIC}}}[2m])', D,
           "Check link events and distinguish physical from transient virtual devices.", "NodeNetworkInterfaceFlapping", bars=True),
    Signal(6, "Connection tracking table used", ratio(f'node_nf_conntrack_entries{{{HOST}}}', f'node_nf_conntrack_entries_limit{{{HOST}}}'),
           H, "New connections may drop. Compare connection churn and the table limit.", "NodeHighNumberConntrackEntriesUsed", "percent", (75,)),
    Signal(7, "Inactive bond members", f'node_bonding_slaves{{{HOST}}} - node_bonding_active{{{HOST}}}', H + " · {{master}}",
           "Check link status on each bond member.", "NodeBondingDegraded"),
    Signal(8, "Receive drops", f'rate(node_network_receive_drop_total{{{NIC}}}[5m])', D, "Check packet loss during bursts.", unit="ops"),
]

NODES = [
    Signal(1, "CPU busy", f'100 * sum without(mode) (avg without(cpu) (rate(node_cpu_seconds_total{{{HOST},mode!~"idle|iowait"}}[2m])))',
           H, "Compare container CPU, throttling and node load.", "NodeCPUHighUsage", "percent", (90,)),
    Signal(2, "Memory used", f'100 - 100 * node_memory_MemAvailable_bytes{{{HOST}}} / node_memory_MemTotal_bytes{{{HOST}}}',
           H, "Check the largest pod working sets and recent OOM kills.", "NodeMemoryHighUtilization", "percent", (90,)),
    Signal(3, "Load per logical CPU", f'node_load1{{{HOST}}} / count without(cpu,mode) (node_cpu_seconds_total{{{HOST},mode="idle"}})',
           H, "Compare busy CPU and disk queue depth.", "NodeSystemSaturation", thresholds=(2,)),
    Signal(4, "Major page faults", f'rate(node_vmstat_pgmajfault{{{HOST}}}[5m])', H,
           "Compare memory pressure with storage latency.", "NodeMemoryMajorPagesFaults", "ops", (500,)),
    Signal(5, "File descriptors used", ratio(f'node_filefd_allocated{{{HOST}}}', f'node_filefd_maximum{{{HOST}}}'),
           H, "Check for growing connection and open file counts.", "NodeFileDescriptorLimit", "percent", (70, 90)),
    Signal(6, "Clock offset", f'node_timex_offset_seconds{{{HOST}}}', H,
           "Compare clocks and the configured time sources.", "NodeClockSkewDetected", "s"),
    Signal(7, "Clock synchronised", f'node_timex_sync_status{{{HOST}}}', H,
           "Check NTP reachability. Clock drift can break TLS.", "NodeClockNotSynchronising"),
    Signal(8, "Textfile collector errors", f'node_textfile_scrape_error{{{HOST}}}', H,
           "Check the newest collector file and exporter logs.", "NodeTextFileCollectorScrapeError"),
    Signal(9, "Failed units", f'node_systemd_unit_state{{{HOST},state="failed"}} == 1', H + " · {{name}}",
           "Check the failing unit and its dependencies.", "NodeSystemdServiceFailed"),
    Signal(10, "Service restarts · 5 min", f'increase(node_systemd_service_restart_total{{{HOST}}}[5m])',
           H + " · {{name}}", "Check the exit status before restarting the unit.", "NodeSystemdServiceCrashlooping", bars=True),
]

KL = KLET + ',instance=~"$instance"'
CERT = "Check certificate rotation and pending CSRs before this node loses connectivity."
KUBELET = [
    Signal(1, "Node ready", f'kube_node_status_condition{{{NODE},condition="Ready",status="true"}}',
           "{{node}}", "Check node conditions, the kubelet and network reachability.", "KubeNodeNotReady KubeNodeReadinessFlapping"),
    Signal(2, "Node pressure", f'kube_node_status_condition{{{NODE},condition=~"MemoryPressure|DiskPressure|PIDPressure",status="true"}}',
           "{{node}} · {{condition}}", "Check the affected resource and recent pod evictions.", "KubeNodePressure"),
    Signal(3, "Unreachable nodes", f'kube_node_spec_taint{{{NODE},key="node.kubernetes.io/unreachable",effect="NoSchedule"}}',
           "{{node}}", "Check node connectivity and whether pods have moved.", "KubeNodeUnreachable"),
    Signal(4, "Pods vs capacity", ratio(f'max by (node) (kubelet_running_pods{{{KL}}} * on(instance) group_left(node) max by(instance,node) (kubelet_node_name{{{KL}}}))',
           f'max by(node) (kube_node_status_capacity{{{NODE},resource="pods"}})'),
           "{{node}}", "Check placement constraints on the busiest node.", "KubeletTooManyPods", "percent", (95,)),
    Signal(5, "Pod evictions · 15 min", f'increase(kubelet_evictions{{{KL}}}[15m])', H + " · {{eviction_signal}}",
           "Compare the eviction signal with node pressure and filesystem space.", "KubeNodeEviction", bars=True),
    Signal(6, "PLEG relist · p99", 'node_quantile:kubelet_pleg_relist_duration_seconds:histogram_quantile{quantile="0.99",node=~"$node"}',
           "{{node}}", "Check container runtime latency and disk contention.", "KubeletPlegDurationHigh", "s", (10,)),
    Signal(7, "Pod worker duration · p99", f'histogram_quantile(0.99, sum by(instance,le) (rate(kubelet_pod_worker_duration_seconds_bucket{{{KL}}}[5m])))',
           H, "Compare runtime latency and image pull events.", "KubeletPodStartUpLatencyHigh", "s", (60,)),
    Signal(8, "Kubelet scrape up", f'up{{{KL}}}', H, "Check Alloy target discovery against the node inventory.",
           "KubeletDown KubeletInstanceUnreachable"),
    Signal(9, "Client certificate lifetime", 'kubelet_certificate_manager_client_ttl_seconds{instance=~"$instance"}',
           H, CERT, "KubeletClientCertificateExpiration", "s", (86400, 604800), low_bad=True),
    Signal(10, "Server certificate lifetime", 'kubelet_certificate_manager_server_ttl_seconds{instance=~"$instance"}',
           H, CERT, "KubeletServerCertificateExpiration", "s", (86400, 604800), low_bad=True),
    Signal(11, "Client renewal errors · 5 min", 'increase(kubelet_certificate_manager_client_expiration_renew_errors{instance=~"$instance"}[5m])',
           H, CERT, "KubeletClientCertificateRenewalErrors", bars=True),
    Signal(12, "Server renewal errors · 5 min", 'increase(kubelet_server_expiration_renew_errors{instance=~"$instance"}[5m])',
           H, CERT, "KubeletServerCertificateRenewalErrors", bars=True),
    Signal(13, "Kubernetes builds", "count by (git_version) (kubernetes_build_info)", "{{git_version}}",
           "Compare component versions with the planned upgrade.", "KubeVersionMismatch"),
    Signal(14, "Registered nodes", "count(kube_node_info)", "nodes", "Compare with discovered kubelet targets."),
]

QUOTA = "Check namespace quota and current requests. New pods may be rejected."
RESOURCES = [
    Signal(1, "CPU requested vs allocatable", ratio('sum(namespace_cpu:kube_pod_container_resource_requests:sum)', 'sum(kube_node_status_allocatable{resource="cpu"})'),
           "cluster", "Check the largest requests and capacity left after losing one node.", "KubeCPUOvercommit", "percent", (100,)),
    Signal(2, "Memory requested vs allocatable", ratio('sum(namespace_memory:kube_pod_container_resource_requests:sum)', 'sum(kube_node_status_allocatable{resource="memory"})'),
           "cluster", "Compare requests with capacity and actual memory use.", "KubeMemoryOvercommit", "percent", (100,)),
    Signal(3, "CPU quotas vs allocatable", ratio('sum(min without(resource) (kube_resourcequota{type="hard",resource=~"cpu|requests.cpu"}))','sum(kube_node_status_allocatable{resource="cpu"})'),
           "cluster", QUOTA, "KubeCPUQuotaOvercommit", "percent", (150,)),
    Signal(4, "Memory quotas vs allocatable", ratio('sum(min without(resource) (kube_resourcequota{type="hard",resource=~"memory|requests.memory"}))','sum(kube_node_status_allocatable{resource="memory"})'),
           "cluster", QUOTA, "KubeMemoryQuotaOvercommit", "percent", (150,)),
    Signal(5, "Quota used", f'100 * kube_resourcequota{{{NS},type="used"}} / ignoring(type) kube_resourcequota{{{NS},type="hard"}}',
           "{{namespace}} / {{resourcequota}} · {{resource}}", QUOTA,
           "KubeQuotaAlmostFull KubeQuotaFullyUsed KubeQuotaExceeded", "percent", (90,100)),
    Signal(6, "Pods awaiting scheduling", f'sum by(namespace) (kube_pod_status_unschedulable{{{NS}}})', "{{namespace}}",
           "Check pod scheduling events against quota and available resources."),
]

SCRAPE = "Check Alloy targets and the Service endpoints. Missing metrics can hide other failures."
MONITORING = [
    Signal(1, "Prometheus self-scrape", 'max(up{job="prometheus"}) or vector(0)', "Prometheus",
           "Check prometheus-server endpoints and logs. Metrics can be missing during this outage."),
    Signal(2, "Targets down by job", '100 * (1 - avg by(job) (up))',
           "{{job}}", SCRAPE, "TargetDown", "percent", (10,)),
    Signal(3, "List operations failing", ratio(f'sum(rate(kube_state_metrics_list_total{{{KSM},result="error"}}[5m]))',
           f'sum(rate(kube_state_metrics_list_total{{{KSM}}}[5m]))'), "list", SCRAPE, "KubeStateMetricsListErrors", "percent"),
    Signal(4, "Watch operations failing", ratio(f'sum(rate(kube_state_metrics_watch_total{{{KSM},result="error"}}[5m]))',
           f'sum(rate(kube_state_metrics_watch_total{{{KSM}}}[5m]))'), "watch", SCRAPE, "KubeStateMetricsWatchErrors", "percent"),
    Signal(5, "Configured shards", f'kube_state_metrics_total_shards{{{KSM}}}', H,
           "Compare shard configuration across the KSM pods.", "KubeStateMetricsShardingMismatch"),
    Signal(6, "Reporting shards", f'count(count by(shard_ordinal) (kube_state_metrics_shard_ordinal{{{KSM}}}))', "shards",
           "Compare reporting ordinals with the desired shard count.", "KubeStateMetricsShardsMissing"),
    Signal(7, "Prometheus blocks", 'prometheus_tsdb_storage_blocks_bytes{job="prometheus"}', "blocks",
           "Compare retained blocks with the retention size.", unit="bytes"),
    Signal(8, "Write-ahead log", 'prometheus_tsdb_wal_storage_size_bytes{job="prometheus"}', "WAL",
           "Check ingestion and compaction alongside WAL growth.", unit="bytes"),
]

def unrequested(resource):
    # Keep completed pods out. Join by pod, since request series can lack a node.
    return (
        f'max by(node) (kube_node_status_allocatable{{{NODE},resource="{resource}"}}) - '
        f'sum by(node) (kube_pod_container_resource_requests{{resource="{resource}"}} '
        '* on(namespace,pod) group_left(node) '
        f'(max by(namespace,pod,node) (kube_pod_info{{{NODE},node!=""}}) '
        'and on(namespace,pod) (kube_pod_status_phase{phase=~"Pending|Running"} == 1)))'
    )


T3 = 'namespace="agents",container="t3code"'
ACTIVITY = 'job="t3code-activity",namespace="agents"'
FIT = "Allocatable minus regular container requests. Check init containers, overhead, taints, architecture and storage separately."
T3CODE = [
    Signal(1, "Primary · active runs", f'max(t3code_active_runs{{{ACTIVITY}}})', "active",
           "Includes preparing and starting runs. Compare with CPU use and queued work."),
    Signal(2, "Primary · requests for input", f'max(t3code_pending_requests{{{ACTIVITY}}})', "requests",
           "Open T3 to review pending approvals, questions or sign-in requests.", thresholds=(1,)),
    Signal(3, "Primary · time since completion",
           f'time() - (max(t3code_last_completion_seconds{{{ACTIVITY}}}) > 0)', "elapsed",
           "Successful runs only. Empty until the first completion.", unit="s"),
    Signal(4, "Primary · queued and waiting runs",
           f'{{__name__=~"t3code_(queued|waiting)_runs",{ACTIVITY}}}', "{{__name__}}",
           "A wait can be for a tool or a provider. Check requests for input before adding capacity."),
    Signal(5, "Agent CPU use", f'sum by(pod) (rate(container_cpu_usage_seconds_total{{{T3}}}[5m]))', "{{pod}}",
           "Includes agent subprocesses, builds and the browser.", unit="cores"),
    Signal(6, "Agent memory working set", f'container_memory_working_set_bytes{{{T3}}}', CTR,
           "A build or browser can use the remaining memory quickly.", unit="bytes",
           limit=f'kube_pod_container_resource_limits{{{T3},resource="memory"}}'),
    Signal(7, "Idle CPU by host", f'sum by(instance) (rate(node_cpu_seconds_total{{{HOST},mode="idle"}}[5m]))',
           H, "Idle core equivalents over five minutes. Check peak hours before moving work.", unit="cores", low_bad=True),
    Signal(8, "Available memory by host", f'node_memory_MemAvailable_bytes{{{HOST}}}',
           H, "Compare low points with the proposed environment memory limit.", unit="bytes", low_bad=True),
    Signal(9, "CPU left after requests", unrequested("cpu"), "{{node}}", FIT, unit="cores", low_bad=True),
    Signal(10, "Memory left after requests", unrequested("memory"), "{{node}}", FIT, unit="bytes", low_bad=True),
    Signal(11, "Agent readiness", f'kube_pod_status_ready{{namespace="agents",condition="true"}} and on(namespace,pod) kube_pod_container_info{{{T3}}}', "{{pod}}",
           "Zero means the pod is unready. Check deployment and storage events."),
    Signal(12, "Agent restarts · 1 hour", f'increase(kube_pod_container_status_restarts_total{{{T3}}}[1h])',
           "{{pod}}", "Check previous logs and the last termination reason.", bars=True),
]

# Dashboard slug, title, ordered panels. Panel numbers never depend on list order.
BOARDS = {
    "t3code": ("T3 Code capacity", T3CODE),
    "pods": ("Pod failures", PODS),
    "rollouts": ("Workload rollouts", CONTROLLERS),
    "backups": ("Backups and jobs", BACKUPS),
    "storage": ("Storage", STORAGE),
    "network": ("Network interfaces", NETWORK),
    "nodes": ("Node resources", NODES),
    "kubelet": ("Node health", KUBELET),
    "quotas": ("Scheduling and quotas", RESOURCES),
    "monitoring": ("Monitoring health", MONITORING),
}

# Available filters come from inventory metrics, including healthy resources.
FILTERS = {
    "namespace": "kube_namespace_status_phase",
    "pod": 'kube_pod_info{namespace=~"$namespace"}',
    "node": "kube_node_info",
    "instance": 'up{job="integrations/node_exporter"}',
    "device": "node_network_up",
    "mountpoint": "node_filesystem_size_bytes",
    "persistentvolumeclaim": "kube_persistentvolumeclaim_info",
}


def panel(signal, index, ds):
    low_bad = signal.low_bad
    levels = ["yellow", "orange", "red"][-len(signal.thresholds):]
    colors = ["green", *levels] if signal.thresholds else ["green"]
    if low_bad:
        colors.reverse()
    steps = [{"value": t, "color": c}
             for t, c in zip((None, *signal.thresholds), colors, strict=True)]
    defaults = {
        "unit": signal.unit, "color": {"mode": "palette-classic"},
        "thresholds": {"mode": "absolute", "steps": steps},
        "custom": {
            "drawStyle": "bars" if signal.bars else "line", "lineWidth": 2,
            "fillOpacity": 65 if signal.bars else 12, "showPoints": "auto",
            "thresholdsStyle": {"mode": "dashed" if signal.thresholds else "off"},
        },
    }
    if signal.unit == "percent":
        defaults["custom"].update(axisSoftMin=0, axisSoftMax=100)
    if signal.unit == "short":
        defaults["custom"].update(axisSoftMin=0, axisSoftMax=1)
    targets = [{"refId": "A", "expr": signal.expr, "legendFormat": signal.legend,
                "datasource": ds, "range": True, "instant": False, "editorMode": "code"}]
    if signal.limit:
        targets.append(dict(targets[0], refId="B", legendFormat=CTR + " limit",
                            expr=signal.limit))
    return {
        "id": signal.id, "type": "timeseries", "title": signal.title,
        "description": signal.check, "datasource": ds,
        "gridPos": {"x": index % 2 * 12, "y": index // 2 * 9, "w": 12, "h": 9},
        "fieldConfig": {"defaults": defaults, "overrides": []},
        "options": {
            "legend": {"displayMode": "table", "placement": "bottom", "showLegend": True,
                       "calcs": ["lastNotNull", "min" if low_bad else "max"],
                       "sortBy": "Min" if low_bad else "Max", "sortDesc": not low_bad},
            "tooltip": {"mode": "multi", "sort": "asc" if low_bad else "desc", "maxHeight": 280},
        },
        "targets": targets,
    }


def dashboards(datasource):
    ds = {"type": "prometheus", "uid": datasource}
    for slug, (title, signals) in BOARDS.items():
        variables = []
        for name, metric in FILTERS.items():
            if not any("$" + name in signal.expr for signal in signals):
                continue
            if slug == "kubelet" and name == "instance":
                metric = f'up{{{KLET}}}'
            variables.append({
                "type": "query", "name": name, "label": name.capitalize(), "datasource": ds,
                "query": f"label_values({metric}, {name})", "refresh": 1, "sort": 1,
                "includeAll": True, "allValue": ".*", "multi": True,
                "current": {"text": "All", "value": "$__all"}, "options": [],
            })
        yield {
            "uid": "homelab-" + slug, "title": "Homelab / " + title,
            "schemaVersion": 39, "timezone": "browser", "graphTooltip": 1,
            "tags": ["homelab", "investigation"], "refresh": "1m",
            "time": {"from": "now-48h" if slug == "backups" else "now-6h", "to": "now"},
            "templating": {"list": variables},
            "links": [{"type": "dashboards", "asDropdown": True, "title": "Investigate",
                       "tags": ["homelab"], "keepTime": True, "includeVars": True}],
            "panels": [panel(signal, index, ds) for index, signal in enumerate(signals)],
        }


def rule_panels():
    links = {}
    for slug, (_, signals) in BOARDS.items():
        for signal in signals:
            for name in signal.alerts.split():
                if name in links:
                    raise ValueError(f"Duplicate alert panel mapping for {name}")
                links[name] = ("homelab-" + slug, signal)
    return links
