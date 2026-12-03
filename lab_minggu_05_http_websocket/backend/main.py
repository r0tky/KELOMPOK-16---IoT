from __future__ import annotations

import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, ValidationError

FLOOD_THRESHOLD_CM = 150.0
STATS_WINDOW = 50
MAX_HISTORY = 500

app = FastAPI(
    title="Lab-3 IoT Gateway: HTTP/REST & WebSocket Full-Duplex",
    description="Backend asinkron FastAPI + Pydantic + WebSocket untuk Praktikum Minggu 5 Teknologi IoT FT UNIB.",
    version="1.0.0",
)

STATIC_DIR = Path(__file__).parent / "static"


class TelemetryPayload(BaseModel):
    node_id: str = Field(..., min_length=3, max_length=40)
    seq: int = Field(..., ge=0)
    temp_c: float = Field(..., ge=-40.0, le=85.0)
    hum_pct: float = Field(..., ge=0.0, le=100.0)
    water_level_cm: float = Field(..., ge=0.0, le=500.0)
    pump_state: Literal["ON", "OFF"] = "OFF"


class PumpCommandRequest(BaseModel):
    pump_state: Literal["ON", "OFF"]
    source: str = Field(default="REST_API", min_length=1, max_length=40)


telemetry_history: deque[dict[str, Any]] = deque(maxlen=MAX_HISTORY)
device_state: dict[str, str] = {}
device_sockets: dict[str, WebSocket] = {}
dashboard_sockets: set[WebSocket] = set()
command_logs: deque[dict[str, Any]] = deque(maxlen=100)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


async def broadcast_dashboards(message: dict[str, Any]) -> None:
    """Broadcast JSON messages to all connected browser dashboards."""
    stale: list[WebSocket] = []
    for ws in list(dashboard_sockets):
        try:
            await ws.send_json(message)
        except Exception:
            stale.append(ws)
    for ws in stale:
        dashboard_sockets.discard(ws)


async def push_command_to_device(
    node_id: str,
    pump_state: Literal["ON", "OFF"],
    source: str = "DASHBOARD",
    client_ts_ms: float | None = None,
) -> dict[str, Any]:
    """Push an actuator command immediately to a connected device over WebSocket."""
    server_ts_ms = time.time() * 1000.0
    device_state[node_id] = pump_state

    cmd_payload: dict[str, Any] = {
        "type": "ACTUATOR_CMD",
        "node_id": node_id,
        "pump_state": pump_state,
        "source": source,
        "server_ts_ms": round(server_ts_ms, 3),
    }
    if client_ts_ms is not None:
        cmd_payload["client_ts_ms"] = client_ts_ms

    delivered = False
    ws = device_sockets.get(node_id)
    if ws is not None:
        try:
            await ws.send_json(cmd_payload)
            delivered = True
        except Exception:
            device_sockets.pop(node_id, None)
            delivered = False

    log_entry = {
        "timestamp": utc_now_iso(),
        "node_id": node_id,
        "pump_state": pump_state,
        "source": source,
        "delivered": delivered,
        "server_ts_ms": round(server_ts_ms, 3),
    }
    command_logs.append(log_entry)
    print(
        f"[WS-PUSH] node={node_id} pump={pump_state} source={source} delivered={delivered}",
        flush=True,
    )

    await broadcast_dashboards({"type": "CMD_DISPATCHED", "data": log_entry})
    return log_entry


async def process_telemetry_record(
    payload: TelemetryPayload,
    transport: Literal["HTTP_POST", "WS_FRAME"],
) -> dict[str, Any]:
    """Store validated telemetry, broadcast to dashboards, and run C6 flood guard."""
    record = payload.model_dump()
    record["transport"] = transport
    record["alert"] = payload.water_level_cm >= FLOOD_THRESHOLD_CM
    record["received_at"] = utc_now_iso()

    telemetry_history.append(record)
    await broadcast_dashboards({"type": "TELEMETRY", "data": record})

    if record["alert"]:
        await push_command_to_device(
            payload.node_id,
            "ON",
            source="AUTO_FLOOD_GUARD",
        )

    return record


@app.get("/", response_class=HTMLResponse)
async def serve_dashboard() -> HTMLResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Dashboard HTML not found")
    return HTMLResponse(content=index_file.read_text(encoding="utf-8"))


@app.post("/api/v1/telemetry", status_code=201)
async def ingest_telemetry_http(payload: TelemetryPayload) -> dict[str, Any]:
    record = await process_telemetry_record(payload, transport="HTTP_POST")
    return {
        "status": "accepted",
        "desired_pump_state": device_state.get(payload.node_id, "OFF"),
        "alert": record["alert"],
        "seq": payload.seq,
    }


@app.get("/latest")
async def get_latest_telemetry() -> dict[str, Any]:
    if not telemetry_history:
        return {
            "count": 0,
            "latest": None,
            "device_state": device_state,
            "connected_devices": sorted(device_sockets.keys()),
        }
    return {
        "count": len(telemetry_history),
        "latest": telemetry_history[-1],
        "device_state": device_state,
        "connected_devices": sorted(device_sockets.keys()),
    }


@app.get("/api/v1/stats")
async def get_water_level_stats() -> dict[str, Any]:
    """Return average, minimum, and maximum water_level_cm from the last 50 records."""
    recent = list(telemetry_history)[-STATS_WINDOW:]
    if not recent:
        return {
            "window_size": STATS_WINDOW,
            "sample_count": 0,
            "avg_water_level_cm": None,
            "min_water_level_cm": None,
            "max_water_level_cm": None,
        }

    levels = [float(item["water_level_cm"]) for item in recent]
    return {
        "window_size": STATS_WINDOW,
        "sample_count": len(levels),
        "avg_water_level_cm": round(sum(levels) / len(levels), 2),
        "min_water_level_cm": round(min(levels), 2),
        "max_water_level_cm": round(max(levels), 2),
    }


@app.post("/api/v1/control/{node_id}")
async def control_device_http(node_id: str, cmd: PumpCommandRequest) -> dict[str, Any]:
    return await push_command_to_device(node_id, cmd.pump_state, source=cmd.source)


@app.websocket("/ws/device/{node_id}")
async def websocket_device(websocket: WebSocket, node_id: str) -> None:
    await websocket.accept()
    device_sockets[node_id] = websocket
    await broadcast_dashboards(
        {
            "type": "DEVICE_STATUS",
            "data": {
                "node_id": node_id,
                "online": True,
                "connected_devices": sorted(device_sockets.keys()),
            },
        }
    )

    try:
        while True:
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                await websocket.send_json({"type": "ERROR", "detail": "Payload must be a JSON object"})
                continue

            if msg.get("type") == "ACK":
                ack_state = msg.get("pump_state", device_state.get(node_id, "OFF"))
                if ack_state in ("ON", "OFF"):
                    device_state[node_id] = ack_state
                now_ms = time.time() * 1000.0
                server_ts_ms = msg.get("server_ts_ms")
                client_ts_ms = msg.get("client_ts_ms")
                rtt_ms = (
                    round(now_ms - float(server_ts_ms), 2)
                    if isinstance(server_ts_ms, (int, float))
                    else None
                )
                e2e_ms = (
                    round(now_ms - float(client_ts_ms), 2)
                    if isinstance(client_ts_ms, (int, float))
                    else None
                )
                ack_event = {
                    "node_id": node_id,
                    "pump_state": ack_state,
                    "source": msg.get("source", "DEVICE"),
                    "server_rtt_ms": rtt_ms,
                    "e2e_latency_ms": e2e_ms,
                    "timestamp": utc_now_iso(),
                }
                await broadcast_dashboards({"type": "ACK", "data": ack_event})
                continue

            try:
                payload = TelemetryPayload(**msg)
            except ValidationError as exc:
                await websocket.send_json(
                    {
                        "type": "VALIDATION_ERROR",
                        "errors": exc.errors(),
                    }
                )
                continue

            await process_telemetry_record(payload, transport="WS_FRAME")
    except WebSocketDisconnect:
        device_sockets.pop(node_id, None)
        await broadcast_dashboards(
            {
                "type": "DEVICE_STATUS",
                "data": {
                    "node_id": node_id,
                    "online": False,
                    "connected_devices": sorted(device_sockets.keys()),
                },
            }
        )


@app.websocket("/ws/dashboard")
async def websocket_dashboard(websocket: WebSocket) -> None:
    await websocket.accept()
    dashboard_sockets.add(websocket)

    await websocket.send_json(
        {
            "type": "INIT",
            "data": {
                "history": list(telemetry_history)[-20:],
                "device_state": device_state,
                "connected_devices": sorted(device_sockets.keys()),
                "command_logs": list(command_logs)[-10:],
            },
        }
    )

    try:
        while True:
            cmd = await websocket.receive_json()
            if not isinstance(cmd, dict):
                continue
            if cmd.get("type") == "PUMP_CMD":
                node_id = str(cmd.get("node_id", "esp32-bengkulu-01"))
                pump_state = cmd.get("pump_state", "OFF")
                if pump_state not in ("ON", "OFF"):
                    continue
                client_ts_ms = cmd.get("client_ts_ms")
                await push_command_to_device(
                    node_id=node_id,
                    pump_state=pump_state,
                    source="DASHBOARD",
                    client_ts_ms=float(client_ts_ms)
                    if isinstance(client_ts_ms, (int, float))
                    else None,
                )
    except WebSocketDisconnect:
        dashboard_sockets.discard(websocket)

