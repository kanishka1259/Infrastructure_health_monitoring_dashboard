"""Prometheus metric registry and exporter for infrastructure health."""

from __future__ import annotations

from typing import Optional

from prometheus_client import CollectorRegistry, Counter, Gauge, Info, generate_latest

from monitor.collector import SystemMetricsSnapshot

STATUS_TO_CODE = {
    "critical": 0,
    "degraded": 1,
    "healthy": 2,
}


class PrometheusMetricsExporter:
    """Maintains Prometheus metrics synchronized with SystemMetricsSnapshot."""

    def __init__(self, registry: Optional[CollectorRegistry] = None) -> None:
        self.registry = registry or CollectorRegistry()

        self.host_info = Info(
            "infra_host",
            "Host operating system and hostname metadata",
            registry=self.registry,
        )
        self.cpu_usage_percent = Gauge(
            "infra_cpu_usage_percent",
            "Overall system CPU utilization percentage",
            registry=self.registry,
        )
        self.cpu_core_usage_percent = Gauge(
            "infra_cpu_core_usage_percent",
            "Per-core CPU utilization percentage",
            ["core"],
            registry=self.registry,
        )
        self.memory_usage_percent = Gauge(
            "infra_memory_usage_percent",
            "System memory utilization percentage",
            registry=self.registry,
        )
        self.memory_used_bytes = Gauge(
            "infra_memory_used_bytes",
            "System memory currently used in bytes",
            registry=self.registry,
        )
        self.memory_total_bytes = Gauge(
            "infra_memory_total_bytes",
            "Total system memory in bytes",
            registry=self.registry,
        )
        self.swap_usage_percent = Gauge(
            "infra_swap_usage_percent",
            "Swap memory utilization percentage",
            registry=self.registry,
        )
        self.disk_usage_percent = Gauge(
            "infra_disk_usage_percent",
            "Disk utilization percentage by mountpoint",
            ["mountpoint", "device"],
            registry=self.registry,
        )
        self.disk_used_bytes = Gauge(
            "infra_disk_used_bytes",
            "Disk space used in bytes by mountpoint",
            ["mountpoint", "device"],
            registry=self.registry,
        )
        self.disk_total_bytes = Gauge(
            "infra_disk_total_bytes",
            "Total disk space in bytes by mountpoint",
            ["mountpoint", "device"],
            registry=self.registry,
        )
        self.primary_disk_usage_percent = Gauge(
            "infra_primary_disk_usage_percent",
            "Primary filesystem disk utilization percentage",
            registry=self.registry,
        )
        self.load_average = Gauge(
            "infra_load_average",
            "System load average over 1m, 5m, and 15m intervals",
            ["interval"],
            registry=self.registry,
        )
        self.network_bytes_sent = Gauge(
            "infra_network_bytes_sent",
            "Cumulative network bytes transmitted",
            registry=self.registry,
        )
        self.network_bytes_recv = Gauge(
            "infra_network_bytes_recv",
            "Cumulative network bytes received",
            registry=self.registry,
        )
        self.uptime_seconds = Gauge(
            "infra_uptime_seconds",
            "System uptime in seconds",
            registry=self.registry,
        )
        self.health_score = Gauge(
            "infra_system_health_score",
            "Composite infrastructure health score from 0 (critical) to 100 (optimal)",
            registry=self.registry,
        )
        self.health_status = Gauge(
            "infra_system_health_status",
            "System health status code (2=healthy, 1=degraded, 0=critical)",
            registry=self.registry,
        )
        self.active_alerts = Gauge(
            "infra_active_alerts",
            "Number of currently firing threshold alerts by severity",
            ["severity"],
            registry=self.registry,
        )
        self.alert_evaluations_total = Counter(
            "infra_alert_evaluations_total",
            "Total number of health monitor scrape evaluations performed",
            registry=self.registry,
        )

    def update(self, snapshot: SystemMetricsSnapshot) -> None:
        """Update all Prometheus gauges from the latest snapshot."""
        self.host_info.info({"hostname": snapshot.hostname, "platform": snapshot.platform})
        self.cpu_usage_percent.set(snapshot.cpu_percent)
        for idx, core_val in enumerate(snapshot.cpu_per_core):
            self.cpu_core_usage_percent.labels(core=str(idx)).set(core_val)

        self.memory_usage_percent.set(snapshot.memory_percent)
        self.memory_used_bytes.set(snapshot.memory_used_bytes)
        self.memory_total_bytes.set(snapshot.memory_total_bytes)
        self.swap_usage_percent.set(snapshot.swap_percent)

        self.primary_disk_usage_percent.set(snapshot.primary_disk_percent)
        for disk in snapshot.disks:
            self.disk_usage_percent.labels(mountpoint=disk.mountpoint, device=disk.device).set(disk.percent)
            self.disk_used_bytes.labels(mountpoint=disk.mountpoint, device=disk.device).set(disk.used_bytes)
            self.disk_total_bytes.labels(mountpoint=disk.mountpoint, device=disk.device).set(disk.total_bytes)

        self.load_average.labels(interval="1m").set(snapshot.load_avg_1m)
        self.load_average.labels(interval="5m").set(snapshot.load_avg_5m)
        self.load_average.labels(interval="15m").set(snapshot.load_avg_15m)

        self.network_bytes_sent.set(snapshot.net_bytes_sent)
        self.network_bytes_recv.set(snapshot.net_bytes_recv)
        self.uptime_seconds.set(snapshot.uptime_seconds)

        self.health_score.set(snapshot.health_score)
        self.health_status.set(STATUS_TO_CODE.get(snapshot.health_status, 0))

        warn_count = sum(1 for a in snapshot.active_alerts if a.severity == "warning")
        crit_count = sum(1 for a in snapshot.active_alerts if a.severity == "critical")
        self.active_alerts.labels(severity="warning").set(warn_count)
        self.active_alerts.labels(severity="critical").set(crit_count)
        self.alert_evaluations_total.inc()

    def render(self) -> bytes:
        """Serialize metrics in Prometheus text exposition format."""
        return generate_latest(self.registry)
