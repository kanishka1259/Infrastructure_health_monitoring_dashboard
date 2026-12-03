"""API integration tests for the Infrastructure Health Monitoring FastAPI service."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from monitor.app import create_app
from monitor.config import MonitorConfig


class TestMonitorApp(unittest.TestCase):
    def setUp(self) -> None:
        cfg = MonitorConfig(scrape_interval_seconds=60.0)
        self.app = create_app(cfg)
        self.client = TestClient(self.app)

    def test_dashboard_html(self) -> None:
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Infrastructure Health Monitoring Dashboard", res.text)

    def test_health_endpoint(self) -> None:
        res = self.client.get("/health")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertIn(body["status"], {"healthy", "degraded", "critical"})
        self.assertIn("health_score", body)
        self.assertIn("cpu_percent", body)
        self.assertIn("memory_percent", body)
        self.assertIn("disk_percent", body)

    def test_prometheus_metrics_endpoint(self) -> None:
        res = self.client.get("/metrics")
        self.assertEqual(res.status_code, 200)
        self.assertIn("infra_cpu_usage_percent", res.text)
        self.assertIn("infra_memory_usage_percent", res.text)
        self.assertIn("infra_system_health_score", res.text)

    def test_api_metrics_and_alertmanager_webhook(self) -> None:
        res = self.client.get("/api/metrics")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("current", data)
        self.assertIn("history", data)
        self.assertIn("thresholds", data)

        webhook_payload = {
            "status": "firing",
            "alerts": [
                {
                    "status": "firing",
                    "labels": {
                        "alertname": "HighCPUUsage",
                        "severity": "warning",
                        "instance": "node-exporter:9100",
                        "metric": "cpu_percent",
                    },
                    "annotations": {
                        "summary": "High CPU utilization on node-exporter:9100",
                        "description": "CPU utilization exceeded 75%.",
                    },
                    "startsAt": "2026-12-03T03:00:00Z",
                }
            ],
        }
        post_res = self.client.post("/api/alerts/webhook", json=webhook_payload)
        self.assertEqual(post_res.status_code, 200)
        self.assertEqual(post_res.json()["recorded"], 1)

        alerts_res = self.client.get("/api/alerts")
        self.assertEqual(alerts_res.status_code, 200)
        alerts_data = alerts_res.json()
        self.assertEqual(len(alerts_data["external_alerts"]), 1)
        self.assertEqual(alerts_data["external_alerts"][0]["name"], "HighCPUUsage")


if __name__ == "__main__":
    unittest.main()
