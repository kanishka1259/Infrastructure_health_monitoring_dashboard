"""FastAPI application for Infrastructure Health Monitoring & Prometheus Exporter."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST

from monitor.collector import SystemHealthCollector
from monitor.config import MonitorConfig
from monitor.metrics import PrometheusMetricsExporter

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("infra_monitor.app")

TEMPLATE_PATH = Path(__file__).resolve().parent / "templates" / "index.html"


def create_app(config: MonitorConfig | None = None) -> FastAPI:
    cfg = config or MonitorConfig.load()
    collector = SystemHealthCollector(cfg)
    exporter = PrometheusMetricsExporter()

    async def _poll_loop() -> None:
        while True:
            try:
                snapshot = collector.collect()
                exporter.update(snapshot)
            except Exception:
                logger.exception("Error during background metric collection")
            await asyncio.sleep(cfg.scrape_interval_seconds)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Perform an initial collection immediately at startup
        snapshot = collector.collect()
        exporter.update(snapshot)
        task = asyncio.create_task(_poll_loop())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        title="Infrastructure Health Monitoring Service",
        description="Real-time system health collector, threshold alert evaluator, and Prometheus exporter.",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.config = cfg
    app.state.collector = collector
    app.state.exporter = exporter

    @app.get("/", response_class=HTMLResponse)
    async def dashboard() -> HTMLResponse:
        if TEMPLATE_PATH.is_file():
            return HTMLResponse(TEMPLATE_PATH.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>Infrastructure Health Monitor</h1><p>Use /health, /metrics, or /api/metrics.</p>")

    @app.get("/health")
    async def health() -> JSONResponse:
        snapshot = collector.get_latest()
        fail_on_critical = os.getenv("FAIL_ON_CRITICAL", "false").lower() == "true"
        status_code = 503 if (fail_on_critical and snapshot.health_status == "critical") else 200
        return JSONResponse(
            status_code=status_code,
            content={
                "status": snapshot.health_status,
                "health_score": snapshot.health_score,
                "hostname": snapshot.hostname,
                "timestamp": snapshot.timestamp,
                "cpu_percent": snapshot.cpu_percent,
                "memory_percent": snapshot.memory_percent,
                "disk_percent": snapshot.primary_disk_percent,
                "active_alerts_count": len(snapshot.active_alerts),
                "active_alerts": [asdict(a) for a in snapshot.active_alerts],
            },
        )

    @app.get("/metrics")
    async def prometheus_metrics() -> Response:
        snapshot = collector.collect()
        exporter.update(snapshot)
        return Response(content=exporter.render(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/metrics")
    async def api_metrics() -> Dict[str, Any]:
        snapshot = collector.collect()
        exporter.update(snapshot)
        return {
            "current": snapshot.to_dict(),
            "history": collector.get_history(),
            "thresholds": {
                "cpu_percent": asdict(cfg.cpu_percent),
                "memory_percent": asdict(cfg.memory_percent),
                "disk_percent": asdict(cfg.disk_percent),
                "swap_percent": asdict(cfg.swap_percent),
                "load_per_cpu": asdict(cfg.load_per_cpu),
            },
        }

    @app.get("/api/alerts")
    async def api_alerts() -> Dict[str, Any]:
        snapshot = collector.get_latest()
        return {
            "status": snapshot.health_status,
            "active_alerts": [asdict(a) for a in snapshot.active_alerts],
            "alert_history": collector.get_alert_history(),
            "external_alerts": collector.get_external_alerts(),
            "thresholds": {
                "cpu_percent": asdict(cfg.cpu_percent),
                "memory_percent": asdict(cfg.memory_percent),
                "disk_percent": asdict(cfg.disk_percent),
                "swap_percent": asdict(cfg.swap_percent),
                "load_per_cpu": asdict(cfg.load_per_cpu),
            },
        }

    @app.post("/api/alerts/webhook")
    async def alertmanager_webhook(request: Request) -> Dict[str, Any]:
        payload = await request.json()
        count = collector.record_alertmanager_webhook(payload)
        logger.info("Received Alertmanager webhook with %d alert(s)", count)
        return {"status": "received", "recorded": count}

    return app


app = create_app()
