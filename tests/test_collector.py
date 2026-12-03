"""Unit tests for metric collection, health scoring, alerting, and Prometheus export."""

from __future__ import annotations

import unittest

from prometheus_client import CollectorRegistry

from monitor.collector import (
    DiskPartitionMetric,
    SystemHealthCollector,
    SystemMetricsSnapshot,
    compute_health_score,
    evaluate_threshold,
)
from monitor.config import MonitorConfig, ThresholdRule
from monitor.metrics import PrometheusMetricsExporter


def _make_snapshot(
    cpu: float = 20.0,
    memory: float = 30.0,
    disk: float = 40.0,
    swap: float = 5.0,
    load_1m: float = 0.5,
    cpu_count: int = 4,
) -> SystemMetricsSnapshot:
    return SystemMetricsSnapshot(
        timestamp="2026-12-03T00:00:00+00:00",
        hostname="test-node-01",
        platform="Linux 6.8",
        cpu_percent=cpu,
        cpu_per_core=[cpu] * cpu_count,
        cpu_count=cpu_count,
        load_avg_1m=load_1m,
        load_avg_5m=load_1m,
        load_avg_15m=load_1m,
        memory_total_bytes=16 * 1024**3,
        memory_used_bytes=int(16 * 1024**3 * (memory / 100.0)),
        memory_available_bytes=int(16 * 1024**3 * ((100.0 - memory) / 100.0)),
        memory_percent=memory,
        swap_total_bytes=4 * 1024**3,
        swap_used_bytes=int(4 * 1024**3 * (swap / 100.0)),
        swap_percent=swap,
        primary_disk_percent=disk,
        disks=[
            DiskPartitionMetric(
                device="/dev/sda1",
                mountpoint="/",
                fstype="ext4",
                total_bytes=100 * 1024**3,
                used_bytes=int(100 * 1024**3 * (disk / 100.0)),
                free_bytes=int(100 * 1024**3 * ((100.0 - disk) / 100.0)),
                percent=disk,
            )
        ],
        disk_read_bytes=1024,
        disk_write_bytes=2048,
        net_bytes_sent=4096,
        net_bytes_recv=8192,
        uptime_seconds=86400.0,
    )


class TestHealthCollector(unittest.TestCase):
    def test_evaluate_threshold_levels(self) -> None:
        rule = ThresholdRule(warning=75.0, critical=90.0)
        self.assertIsNone(evaluate_threshold("CPUUsage", "cpu_percent", 50.0, rule, "%", "now"))

        warn = evaluate_threshold("CPUUsage", "cpu_percent", 80.0, rule, "%", "now")
        self.assertIsNotNone(warn)
        self.assertEqual(warn.severity, "warning")
        self.assertEqual(warn.name, "HighCPUUsage")

        crit = evaluate_threshold("CPUUsage", "cpu_percent", 95.0, rule, "%", "now")
        self.assertIsNotNone(crit)
        self.assertEqual(crit.severity, "critical")
        self.assertEqual(crit.name, "CriticalCPUUsage")

    def test_compute_health_score(self) -> None:
        weights = {"cpu": 0.35, "memory": 0.35, "disk": 0.20, "load": 0.10}
        high = compute_health_score(10.0, 20.0, 30.0, 0.2, weights)
        low = compute_health_score(95.0, 95.0, 95.0, 3.0, weights)
        self.assertGreater(high, 75.0)
        self.assertLess(low, 15.0)

    def test_evaluate_snapshot_status_transitions(self) -> None:
        collector = SystemHealthCollector(MonitorConfig())

        healthy = collector.evaluate_snapshot(_make_snapshot(cpu=15.0, memory=30.0, disk=40.0))
        self.assertEqual(healthy.health_status, "healthy")
        self.assertEqual(len(healthy.active_alerts), 0)

        degraded = collector.evaluate_snapshot(_make_snapshot(cpu=82.0, memory=40.0, disk=40.0))
        self.assertEqual(degraded.health_status, "degraded")
        self.assertEqual(len(degraded.active_alerts), 1)
        self.assertEqual(degraded.active_alerts[0].severity, "warning")

        critical = collector.evaluate_snapshot(_make_snapshot(cpu=95.0, memory=94.0, disk=92.0))
        self.assertEqual(critical.health_status, "critical")
        self.assertGreaterEqual(len(critical.active_alerts), 3)
        self.assertTrue(any(a.severity == "critical" for a in critical.active_alerts))

    def test_live_collect_and_prometheus_export(self) -> None:
        collector = SystemHealthCollector(MonitorConfig())
        snapshot = collector.collect()
        self.assertGreaterEqual(snapshot.cpu_percent, 0.0)
        self.assertGreater(snapshot.memory_total_bytes, 0)
        self.assertIn(snapshot.health_status, {"healthy", "degraded", "critical"})

        exporter = PrometheusMetricsExporter(registry=CollectorRegistry())
        exporter.update(snapshot)
        rendered = exporter.render().decode("utf-8")
        self.assertIn("infra_cpu_usage_percent", rendered)
        self.assertIn("infra_memory_usage_percent", rendered)
        self.assertIn("infra_primary_disk_usage_percent", rendered)
        self.assertIn("infra_system_health_score", rendered)
        self.assertIn("infra_active_alerts", rendered)


if __name__ == "__main__":
    unittest.main()
