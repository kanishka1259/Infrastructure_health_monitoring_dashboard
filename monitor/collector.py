"""System metric collection, health scoring, and threshold-based alerting."""

from __future__ import annotations

import logging
import os
import platform
import socket
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional

import psutil

from monitor.config import MonitorConfig, ThresholdRule

logger = logging.getLogger("infra_monitor.collector")


@dataclass
class DiskPartitionMetric:
    device: str
    mountpoint: str
    fstype: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    percent: float


@dataclass
class AlertEvent:
    name: str
    metric: str
    severity: str  # "warning" | "critical"
    status: str  # "firing" | "resolved"
    value: float
    threshold: float
    message: str
    timestamp: str
    source: str = "local"


@dataclass
class SystemMetricsSnapshot:
    timestamp: str
    hostname: str
    platform: str
    cpu_percent: float
    cpu_per_core: List[float]
    cpu_count: int
    load_avg_1m: float
    load_avg_5m: float
    load_avg_15m: float
    memory_total_bytes: int
    memory_used_bytes: int
    memory_available_bytes: int
    memory_percent: float
    swap_total_bytes: int
    swap_used_bytes: int
    swap_percent: float
    primary_disk_percent: float
    disks: List[DiskPartitionMetric]
    disk_read_bytes: int
    disk_write_bytes: int
    net_bytes_sent: int
    net_bytes_recv: int
    uptime_seconds: float
    health_score: float = 100.0
    health_status: str = "healthy"
    active_alerts: List[AlertEvent] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _safe_load_avg() -> tuple[float, float, float]:
    try:
        return psutil.getloadavg()
    except (AttributeError, OSError, RuntimeError):
        return (0.0, 0.0, 0.0)


def _collect_disks(primary_mount: str) -> tuple[List[DiskPartitionMetric], float]:
    disks: List[DiskPartitionMetric] = []
    seen_mounts: set[str] = set()
    primary_percent: Optional[float] = None

    for part in psutil.disk_partitions(all=False):
        if part.mountpoint in seen_mounts:
            continue
        if part.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay", "proc", "sysfs"):
            continue
        try:
            usage = psutil.disk_usage(part.mountpoint)
        except (PermissionError, OSError):
            continue
        seen_mounts.add(part.mountpoint)
        metric = DiskPartitionMetric(
            device=part.device,
            mountpoint=part.mountpoint,
            fstype=part.fstype,
            total_bytes=usage.total,
            used_bytes=usage.used,
            free_bytes=usage.free,
            percent=round(usage.percent, 2),
        )
        disks.append(metric)
        if part.mountpoint == primary_mount:
            primary_percent = metric.percent

    if primary_percent is None:
        try:
            usage = psutil.disk_usage(primary_mount)
            primary_percent = round(usage.percent, 2)
            if primary_mount not in seen_mounts:
                disks.insert(
                    0,
                    DiskPartitionMetric(
                        device=primary_mount,
                        mountpoint=primary_mount,
                        fstype="unknown",
                        total_bytes=usage.total,
                        used_bytes=usage.used,
                        free_bytes=usage.free,
                        percent=primary_percent,
                    ),
                )
        except OSError:
            primary_percent = disks[0].percent if disks else 0.0

    return disks, primary_percent


def evaluate_threshold(
    name: str,
    metric_key: str,
    value: float,
    rule: ThresholdRule,
    unit: str,
    timestamp: str,
) -> Optional[AlertEvent]:
    """Return a firing AlertEvent if value breaches critical or warning threshold."""
    if value >= rule.critical:
        return AlertEvent(
            name=f"Critical{name}",
            metric=metric_key,
            severity="critical",
            status="firing",
            value=round(value, 2),
            threshold=rule.critical,
            message=f"{name} is critically high at {value:.1f}{unit} (threshold: {rule.critical:.1f}{unit})",
            timestamp=timestamp,
        )
    if value >= rule.warning:
        return AlertEvent(
            name=f"High{name}",
            metric=metric_key,
            severity="warning",
            status="firing",
            value=round(value, 2),
            threshold=rule.warning,
            message=f"{name} exceeded warning threshold at {value:.1f}{unit} (threshold: {rule.warning:.1f}{unit})",
            timestamp=timestamp,
        )
    return None


def compute_health_score(
    cpu_percent: float,
    memory_percent: float,
    disk_percent: float,
    load_per_cpu: float,
    weights: Dict[str, float],
) -> float:
    """Compute a 0-100 composite infrastructure health score (higher is healthier)."""
    cpu_health = max(0.0, 100.0 - cpu_percent)
    mem_health = max(0.0, 100.0 - memory_percent)
    disk_health = max(0.0, 100.0 - disk_percent)
    # Normalize load_per_cpu: 0.0 -> 100 health, >= 2.5 -> 0 health
    load_health = max(0.0, 100.0 - min(load_per_cpu / 2.5, 1.0) * 100.0)

    total_weight = sum(weights.values()) or 1.0
    score = (
        cpu_health * weights.get("cpu", 0.35)
        + mem_health * weights.get("memory", 0.35)
        + disk_health * weights.get("disk", 0.20)
        + load_health * weights.get("load", 0.10)
    ) / total_weight
    return round(max(0.0, min(100.0, score)), 2)


class SystemHealthCollector:
    """Collects system metrics, evaluates health & alerts, and retains rolling history."""

    def __init__(self, config: Optional[MonitorConfig] = None) -> None:
        self.config = config or MonitorConfig.load()
        self._lock = threading.Lock()
        self._history: Deque[Dict[str, Any]] = deque(maxlen=self.config.history_size)
        self._alert_history: Deque[AlertEvent] = deque(maxlen=200)
        self._external_alerts: Deque[AlertEvent] = deque(maxlen=100)
        self._previous_active_keys: Dict[str, AlertEvent] = {}
        self._latest: Optional[SystemMetricsSnapshot] = None
        # Prime psutil cpu_percent so first real sample is non-blocking and accurate
        psutil.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None, percpu=True)

    def collect_raw_snapshot(self) -> SystemMetricsSnapshot:
        """Read current host/container metrics from psutil."""
        now = _utc_now_iso()
        cpu_percent = round(psutil.cpu_percent(interval=None), 2)
        cpu_per_core = [round(c, 2) for c in psutil.cpu_percent(interval=None, percpu=True)]
        cpu_count = psutil.cpu_count(logical=True) or 1
        load_1, load_5, load_15 = _safe_load_avg()

        vmem = psutil.virtual_memory()
        try:
            swap = psutil.swap_memory()
            swap_total, swap_used, swap_percent = swap.total, swap.used, round(swap.percent, 2)
        except (OSError, RuntimeError):
            swap_total, swap_used, swap_percent = 0, 0, 0.0
        disks, primary_disk_percent = _collect_disks(self.config.disk_mount_path)

        try:
            disk_io = psutil.disk_io_counters()
        except (OSError, RuntimeError):
            disk_io = None
        try:
            net_io = psutil.net_io_counters()
        except (OSError, RuntimeError):
            net_io = None
        uptime_seconds = round(max(0.0, time.time() - psutil.boot_time()), 1)

        return SystemMetricsSnapshot(
            timestamp=now,
            hostname=socket.gethostname(),
            platform=f"{platform.system()} {platform.release()}",
            cpu_percent=cpu_percent,
            cpu_per_core=cpu_per_core,
            cpu_count=cpu_count,
            load_avg_1m=round(load_1, 2),
            load_avg_5m=round(load_5, 2),
            load_avg_15m=round(load_15, 2),
            memory_total_bytes=vmem.total,
            memory_used_bytes=vmem.used,
            memory_available_bytes=vmem.available,
            memory_percent=round(vmem.percent, 2),
            swap_total_bytes=swap_total,
            swap_used_bytes=swap_used,
            swap_percent=swap_percent,
            primary_disk_percent=primary_disk_percent,
            disks=disks,
            disk_read_bytes=disk_io.read_bytes if disk_io else 0,
            disk_write_bytes=disk_io.write_bytes if disk_io else 0,
            net_bytes_sent=net_io.bytes_sent if net_io else 0,
            net_bytes_recv=net_io.bytes_recv if net_io else 0,
            uptime_seconds=uptime_seconds,
        )

    def evaluate_snapshot(self, snapshot: SystemMetricsSnapshot) -> SystemMetricsSnapshot:
        """Compute health score, status, and threshold-based alerts for a snapshot."""
        load_per_cpu = snapshot.load_avg_1m / max(snapshot.cpu_count, 1)

        alerts: List[AlertEvent] = []
        checks = [
            ("CPUUsage", "cpu_percent", snapshot.cpu_percent, self.config.cpu_percent, "%"),
            ("MemoryUsage", "memory_percent", snapshot.memory_percent, self.config.memory_percent, "%"),
            ("DiskUsage", "disk_percent", snapshot.primary_disk_percent, self.config.disk_percent, "%"),
            ("SwapUsage", "swap_percent", snapshot.swap_percent, self.config.swap_percent, "%"),
            ("SystemLoad", "load_per_cpu", load_per_cpu, self.config.load_per_cpu, " load/core"),
        ]
        for name, metric_key, value, rule, unit in checks:
            event = evaluate_threshold(name, metric_key, value, rule, unit, snapshot.timestamp)
            if event is not None:
                alerts.append(event)

        score = compute_health_score(
            cpu_percent=snapshot.cpu_percent,
            memory_percent=snapshot.memory_percent,
            disk_percent=snapshot.primary_disk_percent,
            load_per_cpu=load_per_cpu,
            weights=self.config.health_weights,
        )

        if any(a.severity == "critical" for a in alerts) or score < 40.0:
            status = "critical"
        elif any(a.severity == "warning" for a in alerts) or score < 70.0:
            status = "degraded"
        else:
            status = "healthy"

        snapshot.health_score = score
        snapshot.health_status = status
        snapshot.active_alerts = alerts
        return snapshot

    def collect(self) -> SystemMetricsSnapshot:
        """Collect, evaluate, and store a new system health snapshot."""
        snapshot = self.evaluate_snapshot(self.collect_raw_snapshot())

        with self._lock:
            self._latest = snapshot
            self._history.append(
                {
                    "timestamp": snapshot.timestamp,
                    "cpu_percent": snapshot.cpu_percent,
                    "memory_percent": snapshot.memory_percent,
                    "disk_percent": snapshot.primary_disk_percent,
                    "load_avg_1m": snapshot.load_avg_1m,
                    "health_score": snapshot.health_score,
                    "health_status": snapshot.health_status,
                }
            )
            self._update_alert_transitions(snapshot)

        return snapshot

    def _update_alert_transitions(self, snapshot: SystemMetricsSnapshot) -> None:
        current_map = {a.metric: a for a in snapshot.active_alerts}

        # Newly firing or severity-escalated alerts
        for metric_key, alert in current_map.items():
            prev = self._previous_active_keys.get(metric_key)
            if prev is None or prev.severity != alert.severity:
                logger.warning("ALERT FIRING [%s] %s", alert.severity.upper(), alert.message)
                self._alert_history.appendleft(alert)

        # Resolved alerts
        for metric_key, prev in list(self._previous_active_keys.items()):
            if metric_key not in current_map:
                resolved = AlertEvent(
                    name=prev.name,
                    metric=prev.metric,
                    severity=prev.severity,
                    status="resolved",
                    value=0.0,
                    threshold=prev.threshold,
                    message=f"{prev.name} resolved",
                    timestamp=snapshot.timestamp,
                    source="local",
                )
                logger.info("ALERT RESOLVED %s", resolved.name)
                self._alert_history.appendleft(resolved)

        self._previous_active_keys = current_map

    def record_alertmanager_webhook(self, payload: Dict[str, Any]) -> int:
        """Parse and store incoming Alertmanager webhook alerts."""
        alerts = payload.get("alerts", [])
        recorded = 0
        now = _utc_now_iso()
        with self._lock:
            for item in alerts:
                labels = item.get("labels", {})
                annotations = item.get("annotations", {})
                event = AlertEvent(
                    name=labels.get("alertname", "PrometheusAlert"),
                    metric=labels.get("metric", labels.get("instance", "prometheus")),
                    severity=labels.get("severity", "warning"),
                    status=item.get("status", payload.get("status", "firing")),
                    value=0.0,
                    threshold=0.0,
                    message=annotations.get("description")
                    or annotations.get("summary")
                    or f"Alert {labels.get('alertname', 'unknown')} ({item.get('status', 'firing')})",
                    timestamp=item.get("startsAt", now),
                    source="alertmanager",
                )
                self._external_alerts.appendleft(event)
                self._alert_history.appendleft(event)
                recorded += 1
        return recorded

    def get_latest(self) -> SystemMetricsSnapshot:
        with self._lock:
            if self._latest is not None:
                return self._latest
        return self.collect()

    def get_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._history)

    def get_alert_history(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(a) for a in self._alert_history]

    def get_external_alerts(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [asdict(a) for a in self._external_alerts]
