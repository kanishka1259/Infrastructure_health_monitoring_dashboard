"""Validation tests for Docker Compose, Prometheus, Alertmanager, and Grafana configs."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


class TestInfrastructureConfigs(unittest.TestCase):
    def test_docker_compose_services(self) -> None:
        data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
        services = set(data["services"].keys())
        expected = {"node-exporter", "health-monitor", "prometheus", "alertmanager", "grafana"}
        self.assertTrue(expected.issubset(services))

    def test_prometheus_config_scrape_jobs(self) -> None:
        data = yaml.safe_load((ROOT / "prometheus" / "prometheus.yml").read_text(encoding="utf-8"))
        jobs = {cfg["job_name"] for cfg in data["scrape_configs"]}
        self.assertIn("node-exporter", jobs)
        self.assertIn("health-monitor", jobs)
        self.assertIn("prometheus", jobs)

    def test_prometheus_alert_rules(self) -> None:
        data = yaml.safe_load((ROOT / "prometheus" / "alert_rules.yml").read_text(encoding="utf-8"))
        rule_names = {
            rule["alert"]
            for group in data["groups"]
            for rule in group["rules"]
            if "alert" in rule
        }
        for required in (
            "InstanceDown",
            "HighCPUUsage",
            "CriticalCPUUsage",
            "HighMemoryUsage",
            "CriticalMemoryUsage",
            "HighDiskUsage",
            "CriticalDiskUsage",
            "SystemHealthDegraded",
        ):
            self.assertIn(required, rule_names)

    def test_alertmanager_config(self) -> None:
        data = yaml.safe_load((ROOT / "alertmanager" / "alertmanager.yml").read_text(encoding="utf-8"))
        receivers = {r["name"] for r in data["receivers"]}
        self.assertIn("health-monitor-webhook", receivers)

    def test_grafana_provisioning_and_dashboard_json(self) -> None:
        ds = yaml.safe_load(
            (ROOT / "grafana" / "provisioning" / "datasources" / "prometheus.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(ds["datasources"][0]["uid"], "prometheus")

        dash_prov = yaml.safe_load(
            (ROOT / "grafana" / "provisioning" / "dashboards" / "dashboards.yml").read_text(encoding="utf-8")
        )
        self.assertEqual(dash_prov["providers"][0]["options"]["path"], "/var/lib/grafana/dashboards")

        dashboard = json.loads(
            (ROOT / "grafana" / "dashboards" / "infrastructure_health.json").read_text(encoding="utf-8")
        )
        self.assertEqual(dashboard["uid"], "infra-health-dashboard")
        self.assertGreaterEqual(len(dashboard["panels"]), 8)


if __name__ == "__main__":
    unittest.main()
