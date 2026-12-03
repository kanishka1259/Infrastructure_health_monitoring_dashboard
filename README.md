# Infrastructure Health Monitoring Dashboard

An end-to-end **Infrastructure & Site Reliability Engineering (SRE)** monitoring solution built with **Python, Linux, Docker, Prometheus, Node Exporter, Alertmanager, and Grafana**.

## Architecture

```mermaid
flowchart LR
    Host["Linux Host / Container"] --> NE["Node Exporter :9100"]
    Host --> HM["Python Health Monitor :8000"]
    NE -->|"scrape /metrics"| Prom["Prometheus :9090"]
    HM -->|"scrape /metrics"| Prom
    Prom -->|"PromQL queries"| Graf["Grafana :3000"]
    Prom -->|"firing alerts"| AM["Alertmanager :9093"]
    AM -->|"webhook /api/alerts/webhook"| HM
```

## Key Features

- **System-Level Metric Collection**:
  - **Node Exporter** collects Linux kernel & hardware telemetry (CPU, memory, filesystem disk usage, load average, disk I/O, and network traffic).
  - **Python Health Monitor (`monitor/`)** collects real-time metrics via `psutil`, computes a weighted **0–100 System Health Score** (`healthy`, `degraded`, `critical`), exposes `/metrics` in Prometheus format, and serves a live web dashboard and JSON API.
- **Real-Time Grafana Visualization**:
  - Auto-provisioned Prometheus datasource and a pre-built **Infrastructure Health Monitoring Dashboard** (`grafana/dashboards/infrastructure_health.json`) with panels for Health Score, Health Status, Active Alerts, Host Uptime, CPU Utilization, Memory Consumption, Disk Usage by Mountpoint, Load Average, Network I/O, and Disk I/O.
- **Threshold-Based Alerting**:
  - **Prometheus Alert Rules** (`prometheus/alert_rules.yml`) evaluate warning & critical thresholds for CPU, memory, disk, normalized system load, instance availability, and composite health score.
  - **Alertmanager** (`alertmanager/alertmanager.yml`) groups, deduplicates, inhibits warning alerts when critical alerts fire, and routes notifications to the health monitor webhook receiver (`/api/alerts/webhook`).
  - **Configurable Local Thresholds** (`config/thresholds.yaml` + environment variable overrides).

## Quick Start (Docker Compose)

1. Copy the example environment file (optional):
   ```bash
   cp .env.example .env
   ```
2. Launch the full stack:
   ```bash
   docker compose up -d --build
   ```
3. Open the dashboards:
   - **Grafana Dashboard**: http://localhost:3000 (default credentials: `admin` / `admin`)
   - **Python Health Monitor UI**: http://localhost:8000
   - **Prometheus**: http://localhost:9090 (targets: `/targets`, alerts: `/alerts`)
   - **Alertmanager**: http://localhost:9093
   - **Node Exporter**: http://localhost:9100/metrics

## Running the Python Health Monitor Locally

```bash
pip install -r monitor/requirements.txt
uvicorn monitor.app:app --host 0.0.0.0 --port 8000
```

### API Endpoints

| Endpoint | Method | Description |
| --- | --- | --- |
| `/` | `GET` | Real-time Infrastructure Health HTML dashboard |
| `/health` | `GET` | JSON health check (`status`, `health_score`, CPU/memory/disk, active alerts) |
| `/metrics` | `GET` | Prometheus text exposition metrics (`infra_*`) |
| `/api/metrics` | `GET` | Current snapshot, rolling history, and active thresholds |
| `/api/alerts` | `GET` | Active alerts, local alert history, and Alertmanager webhook alerts |
| `/api/alerts/webhook` | `POST` | Alertmanager webhook receiver |

## Default Alerting Thresholds

| Metric | Warning | Critical |
| --- | --- | --- |
| CPU Utilization | `75%` | `90%` |
| Memory Consumption | `80%` | `92%` |
| Disk Usage | `80%` | `90%` |
| Swap Usage | `60%` | `85%` |
| Load per CPU Core | `1.5` | `2.5` |
| Composite Health Score | `< 70` | `< 40` |

## Testing & Stress Simulation

Run the automated unit, API, and configuration validation test suite:

```bash
python -m unittest discover -s tests -v
```

Simulate CPU or memory load to trigger threshold alerts:

```bash
python scripts/load_test.py --cpu-workers 4 --duration 60
python scripts/load_test.py --memory-mb 512 --duration 60
```

## Project Structure

```text
infra_monitor/
├── docker-compose.yml
├── .env.example
├── config/
│   └── thresholds.yaml
├── monitor/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── app.py
│   ├── collector.py
│   ├── config.py
│   ├── metrics.py
│   └── templates/index.html
├── prometheus/
│   ├── prometheus.yml
│   └── alert_rules.yml
├── alertmanager/
│   └── alertmanager.yml
├── grafana/
│   ├── provisioning/datasources/prometheus.yml
│   ├── provisioning/dashboards/dashboards.yml
│   └── dashboards/infrastructure_health.json
├── scripts/
│   └── load_test.py
└── tests/
    ├── test_collector.py
    ├── test_app.py
    └── test_configs.py
```
