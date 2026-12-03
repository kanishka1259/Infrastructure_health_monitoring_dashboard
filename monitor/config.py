"""Configuration loader for thresholds, polling intervals, and alert settings."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

import yaml

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "thresholds.yaml"


@dataclass(frozen=True)
class ThresholdRule:
    warning: float
    critical: float


@dataclass
class MonitorConfig:
    scrape_interval_seconds: float = 5.0
    history_size: int = 120
    alert_cooldown_seconds: float = 60.0
    cpu_percent: ThresholdRule = field(default_factory=lambda: ThresholdRule(75.0, 90.0))
    memory_percent: ThresholdRule = field(default_factory=lambda: ThresholdRule(80.0, 92.0))
    disk_percent: ThresholdRule = field(default_factory=lambda: ThresholdRule(80.0, 90.0))
    swap_percent: ThresholdRule = field(default_factory=lambda: ThresholdRule(60.0, 85.0))
    load_per_cpu: ThresholdRule = field(default_factory=lambda: ThresholdRule(1.5, 2.5))
    health_weights: Dict[str, float] = field(
        default_factory=lambda: {"cpu": 0.35, "memory": 0.35, "disk": 0.20, "load": 0.10}
    )
    webhook_url: str = ""
    disk_mount_path: str = "/"

    @classmethod
    def load(cls, config_path: str | Path | None = None) -> "MonitorConfig":
        """Load configuration from YAML file with environment variable overrides."""
        path = Path(config_path or os.getenv("MONITOR_CONFIG_PATH") or DEFAULT_CONFIG_PATH)
        raw: Dict[str, Any] = {}
        if path.is_file():
            with path.open("r", encoding="utf-8") as fh:
                raw = yaml.safe_load(fh) or {}

        thresholds = raw.get("thresholds", {})

        def _rule(name: str, default_warn: float, default_crit: float, env_prefix: str) -> ThresholdRule:
            section = thresholds.get(name, {})
            warn = float(os.getenv(f"{env_prefix}_WARNING_THRESHOLD", section.get("warning", default_warn)))
            crit = float(os.getenv(f"{env_prefix}_CRITICAL_THRESHOLD", section.get("critical", default_crit)))
            return ThresholdRule(warning=warn, critical=crit)

        default_mount = "C:\\" if os.name == "nt" else "/"
        return cls(
            scrape_interval_seconds=float(
                os.getenv("SCRAPE_INTERVAL_SECONDS", raw.get("scrape_interval_seconds", 5.0))
            ),
            history_size=int(os.getenv("HISTORY_SIZE", raw.get("history_size", 120))),
            alert_cooldown_seconds=float(
                os.getenv("ALERT_COOLDOWN_SECONDS", raw.get("alert_cooldown_seconds", 60.0))
            ),
            cpu_percent=_rule("cpu_percent", 75.0, 90.0, "CPU"),
            memory_percent=_rule("memory_percent", 80.0, 92.0, "MEMORY"),
            disk_percent=_rule("disk_percent", 80.0, 90.0, "DISK"),
            swap_percent=_rule("swap_percent", 60.0, 85.0, "SWAP"),
            load_per_cpu=_rule("load_per_cpu", 1.5, 2.5, "LOAD"),
            health_weights=dict(
                raw.get("health_weights", {"cpu": 0.35, "memory": 0.35, "disk": 0.20, "load": 0.10})
            ),
            webhook_url=os.getenv("ALERT_WEBHOOK_URL", raw.get("webhook_url", "")),
            disk_mount_path=os.getenv("DISK_MOUNT_PATH", default_mount),
        )
