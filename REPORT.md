# NUMA-Aware Thread Migration & Scheduling Framework — Project Report

---

## 1. Synopsis

This project is a **production-quality Linux-based framework** that monitors thread execution, NUMA memory locality, CPU affinity, and memory access patterns, then **intelligently migrates threads to optimal NUMA nodes** to minimize remote memory access and improve performance. It provides a modern React dashboard for real-time visualization, manual control, and performance analytics.

**Key problem it solves:** On multi-socket (NUMA) systems, threads that run on a different socket than where their memory resides incur costly remote memory accesses (higher latency, lower bandwidth). This framework detects such conditions automatically and migrates threads to the correct NUMA node.

---

## 2. Architecture

```
┌─────────────────────────────────────────────┐
│            Application Layer                 │
├─────────────────────────────────────────────┤
│            Monitoring Layer                  │
│  /proc, psutil, numastat, CPU affinity       │
├─────────────────────────────────────────────┤
│            Analysis Engine                   │
│  Remote access ratio, preferred node calc    │
├─────────────────────────────────────────────┤
│            Scheduling Engine                 │
│  IF remote > threshold AND load OK → migrate │
├─────────────────────────────────────────────┤
│            Migration Engine                  │
│  sched_setaffinity(), taskset, tracking      │
├─────────────────────────────────────────────┤
│            Linux Scheduler (CFS)             │
├─────────────────────────────────────────────┤
│            NUMA Hardware                     │
└─────────────────────────────────────────────┘
```

### Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | React 18, TypeScript, Tailwind CSS, Framer Motion, Recharts, Lucide Icons |
| Backend | Python FastAPI, SQLAlchemy, psutil, WebSockets |
| Database | SQLite |
| Linux APIs | `numactl`, `numastat`, `lscpu`, `/proc`, `taskset`, `sched_setaffinity()` |

---

## 3. Methodology

The system operates in a continuous **monitor → analyze → decide → migrate → log** cycle:

### 3.1 NUMA Topology Discovery (`topology_service.py`)
At startup, the system runs `numactl --hardware` and `lscpu` to detect NUMA nodes, their CPU cores, and memory sizes. A fallback mechanism reads `/sys/devices/system/node/` if `numactl` is unavailable.

### 3.2 Thread Monitoring (`monitor_service.py`)
A background daemon thread runs every 2 seconds:
- Enumerates all running processes via `psutil.process_iter()`
- For each thread, reads `/proc/{tid}/stat` (current CPU), `/proc/{tid}/status` (NUMA node from `Mems_allowed_list`), and `os.sched_getaffinity()` (CPU affinity mask)
- Calculates **remote access ratio** by comparing the thread's current NUMA node to its preferred node
- Determines **preferred node** by finding which NUMA node has the most CPUs in the thread's affinity mask
- Stores all metrics in SQLite via SQLAlchemy ORM

### 3.3 Scheduling Algorithm (`scheduler_service.py`)
The core decision logic is a simple rule-based engine:

```python
IF remote_access_ratio > threshold (default 30%)
   AND destination_node_load < source_node_load
THEN migrate thread to preferred_node
```

Steps:
1. Calculate remote access ratio from local/remote memory access counters
2. Determine preferred node based on CPU affinity mask analysis
3. Evaluate source vs destination node load
4. Compute a **confidence score** (0.0–1.0) based on threshold breach severity and load imbalance
5. Make migration decision: `"migrate"` or `"stay"`
6. If `auto_migration_enabled`, execute migration via `sched_setaffinity()`
7. Enforce **cooldown period** (default 30s) per thread to prevent thrashing
8. Log every decision and migration event

### 3.4 Migration Execution (`system_utils.py`)
- **Real mode:** calls `os.sched_setaffinity(tid, {target_cpu})`
- **Simulation mode:** generates synthetic migration events with random timing/gain values (safe for non-NUMA systems)

### 3.5 Performance Analytics (`analytics_service.py`)
Computes:
- **Scheduler efficiency** from `numastat` (numa_hit / (numa_hit + numa_miss)) × 100
- **Performance reports** aggregating migration counts, times, estimated gains, access patterns
- **CPU usage history, migration frequency, NUMA access heatmaps**

### 3.6 Real-time Dashboard (`main.py` WebSocket)
A FastAPI lifespan task broadcasts metrics every 2 seconds over WebSocket to all connected frontend clients. The frontend renders live charts, NUMA node load visualizations, and thread tables.

---

## 4. Important Code & Concepts

### 4.1 Core Data Models (SQLAlchemy ORM)

| Model | Purpose | Key Fields |
|-------|---------|------------|
| `ThreadMetric` | Per-thread snapshot | pid, tid, cpu_usage, current_node, preferred_node, remote_access_ratio |
| `MigrationEvent` | Migration history | source/destination node, migration_time_ms, success, triggered_by |
| `SchedulerDecision` | Decision log | threshold_breached, decision, confidence_score, reason |
| `NumaNodeMetric` | Per-node load snapshot | node_load, total/free/used_memory, active_threads |
| `SystemMetric` | Aggregate system state | cpu_percent, used_memory, scheduler_efficiency |

### 4.2 Scheduling Decision Engine (`scheduler_service.py:48-106`)

The `analyze_thread()` method is the core decision function. It:
1. Checks if `remote_access_ratio > self._remote_access_threshold` (0.3 = 30%)
2. Verifies destination node load is lower than source node load
3. Generates a confidence score via `_calculate_confidence()`:
   - Base: 0.5
   - +0.2 if threshold breached
   - +0.2 if dest load < source load
   - +min(remote_ratio, 0.3)
4. If decision is `"migrate"` and auto-migration is on, calls `_simulate_or_execute_migration()`

### 4.3 Preferred Node Calculation (`monitor_service.py:142-159`)

For each thread, the preferred NUMA node is determined by counting how many CPUs in the thread's affinity mask fall into each NUMA node. The node with the highest count wins. This ensures threads are placed on the node whose CPUs they are allowed to run on.

### 4.4 Simulation Mode

When `simulation_mode = True` (no real NUMA hardware or for development):
- A synthetic second NUMA node is created
- About 35% of threads are randomly assigned a preferred node of 1 (remote)
- Migration events are simulated with random timing/gain
- All operations are non-destructive

### 4.5 Fallback Topology Discovery (`system_utils.py:61-106`)

If `numactl --hardware` fails, the system falls back to:
1. Reading `/sys/devices/system/node/node{N}/cpulist` and `meminfo`
2. If even sysfs fails, creates a single-node topology with all CPUs

### 4.6 Thread Monitoring via `/proc` (`system_utils.py:124-158`)

- **NUMA node:** reads `Mems_allowed_list` from `/proc/{tid}/status`
- **Current CPU:** reads field 38 from `/proc/{tid}/stat` (processor index)
- **CPU affinity:** calls `os.sched_getaffinity(tid)`

### 4.7 WebSocket Real-time Broadcast (`main.py:64-152`)

A background asyncio task runs every 2 seconds during the app lifespan:
1. Fetches latest thread metrics, system metrics, NUMA metrics from DB
2. Serializes to JSON
3. Broadcasts to all connected WebSocket clients via `ConnectionManager.broadcast()`

### 4.8 Confidence Scoring (`scheduler_service.py:123-136`)

```python
score = 0.5                       # base
if threshold_breached: score += 0.2
if dest_load < source_load: score += 0.2
score += min(remote_ratio, 0.3)   # severity bonus
return min(score, 1.0)
```

---

## 5. Quickstart Guide

### Prerequisites

- Linux system (NUMA hardware recommended, but simulation mode works on any system)
- Python 3.10+
- Node.js 18+
- `numactl` package: `sudo apt install numactl` (Debian/Ubuntu) or `sudo dnf install numactl` (Fedora)

### Option A: Local Development (recommended for learning)

```bash
# 1. Backend setup
cd backend
pip install -r requirements.txt

# 2. Start the backend server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

```bash
# 3. Frontend setup (in a separate terminal)
cd frontend
npm install

# 4. Start the frontend dev server
npm run dev
```

Open `http://localhost:3000` in your browser.

### Option B: Docker Deployment

```bash
docker-compose up --build
```

Access the dashboard at `http://localhost:3000`.

### Option C: Backend-only (API testing)

```bash
cd backend
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

API docs at `http://localhost:8000/docs` (Swagger UI).

### Enabling Simulation Mode (no NUMA hardware)

The system auto-detects NUMA topology. On a single-node system, send:

```bash
curl -X PUT http://localhost:8000/api/scheduler/config \
  -H "Content-Type: application/json" \
  -d '{"simulation_mode": true}'
```

Or toggle it in the Settings page of the dashboard.

### Verifying the Setup

```bash
curl http://localhost:8000/api/health
# Expected: {"status":"healthy","service":"NUMA Scheduler","version":"1.0.0","topology_loaded":true}

curl http://localhost:8000/api/overview
# Expected: System overview with cpus, memory, threads counts
```

### Key API Endpoints

| Method | Endpoint | Purpose |
|--------|----------|---------|
| GET | `/api/health` | Health check |
| GET | `/api/overview` | System overview metrics |
| GET | `/api/topology` | NUMA topology |
| GET | `/api/threads` | Thread metrics |
| GET | `/api/scheduler/decisions` | Scheduler decision log |
| POST | `/api/scheduler/evaluate` | Trigger evaluation of all threads |
| POST | `/api/scheduler/migrate` | Manually migrate a thread |
| PUT | `/api/scheduler/config` | Update scheduler config |
| GET | `/api/analytics/report` | Performance report |
| GET | `/api/reports/pdf` | Download PDF report |
| WS | `/ws` | WebSocket real-time metrics stream |

---

## 6. Project Structure

```
numa-scheduler/
├── backend/
│   ├── app/
│   │   ├── main.py                 # FastAPI entry point, WebSocket broadcast
│   │   ├── database.py             # SQLite setup via SQLAlchemy
│   │   ├── models.py               # ORM models (5 tables)
│   │   ├── schemas.py              # Pydantic schemas for API
│   │   ├── routers/                # REST API route handlers
│   │   │   ├── topology.py
│   │   │   ├── threads.py
│   │   │   ├── scheduler.py
│   │   │   ├── analytics.py
│   │   │   ├── logs.py
│   │   │   └── reports.py
│   │   ├── services/               # Business logic
│   │   │   ├── topology_service.py  # NUMA discovery & caching
│   │   │   ├── monitor_service.py   # Thread monitoring daemon
│   │   │   ├── scheduler_service.py # Migration decision engine
│   │   │   ├── analytics_service.py # Performance calculations
│   │   │   └── report_service.py    # PDF/CSV generation
│   │   └── utils/
│   │       └── system_utils.py      # Linux syscall wrappers
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── types/index.ts           # TypeScript interfaces
│   │   ├── services/api.ts          # REST API client
│   │   ├── services/websocket.ts    # WebSocket client
│   │   ├── hooks/useWebSocket.ts    # React hook for WS
│   │   ├── components/ui/           # Reusable UI components
│   │   ├── components/dashboard/    # Dashboard components
│   │   ├── pages/                   # Route pages (8 screens)
│   │   ├── App.tsx                  # Root component
│   │   └── main.tsx                 # Entry point
│   ├── package.json
│   ├── tailwind.config.js
│   └── vite.config.ts
├── docker-compose.yml
└── README.md
```
