from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

import paho.mqtt.client as mqtt
import serial
import serial.tools.list_ports
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

MQTT_HOST = os.getenv("FISHSLIDE_MQTT_HOST", "broker.hivemq.com")
MQTT_PORT = int(os.getenv("FISHSLIDE_MQTT_PORT", "1883"))
TOPIC_PREFIX = os.getenv("FISHSLIDE_TOPIC_PREFIX", "unib/fishslide/kelompok16/node01")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class SensorData(BaseModel):
    rain_raw: int
    rain_pct: int = Field(..., ge=0, le=100)
    ldr_raw: int
    light_pct: int = Field(..., ge=0, le=100)
    raining: bool
    rain_mv: Optional[int] = None
    temp_c: Optional[float] = None
    humidity: Optional[float] = None


class CoverData(BaseModel):
    status: str
    servo_angle: int
    servo_target: int
    limit_open: bool = False
    limit_closed: bool = False


class TelemetryPayload(BaseModel):
    device_id: str = Field(..., min_length=2, max_length=64)
    type: str = "telemetry"
    seq: int = Field(..., ge=0)
    uptime_ms: int = Field(..., ge=0)
    mode: Literal["AUTO", "MANUAL"]
    sensor: SensorData
    cover: CoverData


class CommandRequest(BaseModel):
    command: Literal["open", "close", "auto", "blocking", "nonblocking"]


class SerialConnectRequest(BaseModel):
    port: str = Field(..., min_length=1, max_length=64)
    baudrate: int = Field(default=115200, ge=9600, le=921600)


class DemoWeatherRequest(BaseModel):
    scenario: Literal["rain", "bright", "cloudy"]


class DashboardState:
    """In-memory state shared across MQTT, USB Serial, HTTP REST, Demo, and WebSockets."""

    def __init__(self) -> None:
        self.latest_telemetry: Optional[dict[str, Any]] = None
        self.telemetry_history: deque[dict[str, Any]] = deque(maxlen=60)
        self.event_log: deque[dict[str, Any]] = deque(maxlen=40)
        self.device_status: str = "unknown"
        self.last_seen_iso: Optional[str] = None
        self.ws_clients: set[WebSocket] = set()

        self.mqtt_connected: bool = False
        self.mqtt_error: Optional[str] = None
        self.serial_port: Optional[str] = None
        self.serial_connected: bool = False
        self.serial_error: Optional[str] = None
        self.demo_active: bool = False

    def connections_summary(self) -> dict[str, Any]:
        return {
            "mqtt": {
                "connected": self.mqtt_connected,
                "host": MQTT_HOST,
                "port": MQTT_PORT,
                "topic_prefix": TOPIC_PREFIX,
                "error": self.mqtt_error,
            },
            "serial": {
                "connected": self.serial_connected,
                "port": self.serial_port,
                "error": self.serial_error,
            },
            "demo_active": self.demo_active,
            "ws_clients": len(self.ws_clients),
            "last_seen": self.last_seen_iso,
        }

    def snapshot(self) -> dict[str, Any]:
        return {
            "latest": self.latest_telemetry,
            "history": list(self.telemetry_history),
            "events": list(self.event_log),
            "device_status": self.device_status,
            "connections": self.connections_summary(),
            "demo_active": self.demo_active,
        }


state = DashboardState()
event_loop: Optional[asyncio.AbstractEventLoop] = None


async def broadcast_ws(message: dict[str, Any]) -> None:
    if not state.ws_clients:
        return
    dead: list[WebSocket] = []
    for ws in list(state.ws_clients):
        try:
            await ws.send_json(message)
        except Exception:
            dead.append(ws)
    for ws in dead:
        state.ws_clients.discard(ws)


async def handle_telemetry(data: dict[str, Any], source: str) -> dict[str, Any]:
    record = dict(data)
    record["_source"] = source
    record["_received_at"] = utc_now_iso()

    state.latest_telemetry = record
    state.telemetry_history.append(record)
    state.last_seen_iso = record["_received_at"]
    if state.device_status != "online":
        state.device_status = "online"
        await broadcast_ws({"type": "DEVICE_STATUS", "data": state.device_status})

    await broadcast_ws({"type": "TELEMETRY", "data": record})
    return record


async def handle_event(data: dict[str, Any], source: str) -> dict[str, Any]:
    record = dict(data)
    record.setdefault("event", "info")
    record["_source"] = source
    record["_received_at"] = utc_now_iso()
    state.event_log.appendleft(record)
    await broadcast_ws({"type": "EVENT", "data": record})
    return record


async def handle_device_status(status_str: str, source: str) -> None:
    cleaned = status_str.strip().lower()
    if cleaned not in {"online", "offline"}:
        return
    state.device_status = cleaned
    await broadcast_ws({"type": "DEVICE_STATUS", "data": cleaned})
    await handle_event(
        {"device_id": "fishslide-node01", "event": "device_status", "detail": cleaned},
        source=source,
    )


async def notify_connections() -> None:
    await broadcast_ws({"type": "CONNECTIONS", "data": state.connections_summary()})


def schedule_coro(coro: Any) -> None:
    if event_loop and event_loop.is_running():
        asyncio.run_coroutine_threadsafe(coro, event_loop)


class MqttBridge:
    """Non-blocking paho-mqtt bridge subscribing to FishSlide topics."""

    def __init__(self) -> None:
        client_id = f"fishslide-dash-{int(time.time()) % 100000}"
        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
        )
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self._started = False

    def start(self) -> None:
        try:
            self.client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=60)
            self.client.loop_start()
            self._started = True
        except Exception as exc:
            state.mqtt_connected = False
            state.mqtt_error = str(exc)

    def stop(self) -> None:
        if self._started:
            try:
                self.client.disconnect()
                self.client.loop_stop()
            except Exception:
                pass

    def publish_cmd(self, cmd: str) -> bool:
        if not state.mqtt_connected:
            return False
        info = self.client.publish(f"{TOPIC_PREFIX}/cmd", cmd, qos=1)
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        ok = reason_code == 0 or getattr(reason_code, "is_failure", True) is False
        state.mqtt_connected = ok
        state.mqtt_error = None if ok else str(reason_code)
        if ok:
            client.subscribe(f"{TOPIC_PREFIX}/#", qos=1)
        schedule_coro(notify_connections())

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any,
    ) -> None:
        state.mqtt_connected = False
        state.mqtt_error = None if reason_code == 0 else str(reason_code)
        schedule_coro(notify_connections())

    def _on_message(
        self,
        client: mqtt.Client,
        userdata: Any,
        msg: mqtt.MQTTMessage,
    ) -> None:
        payload_text = msg.payload.decode("utf-8", errors="replace").strip()
        topic = msg.topic
        if topic.endswith("/status"):
            schedule_coro(handle_device_status(payload_text, source="MQTT"))
            return
        try:
            data = json.loads(payload_text)
        except json.JSONDecodeError:
            return
        if not isinstance(data, dict):
            return
        if topic.endswith("/telemetry") or data.get("type") == "telemetry":
            schedule_coro(handle_telemetry(data, source="MQTT"))
        elif topic.endswith("/event") or data.get("type") == "event":
            schedule_coro(handle_event(data, source="MQTT"))


class SerialBridge:
    """Thread-safe USB Serial reader/writer for direct local ESP32 connection."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ser: Optional[serial.Serial] = None
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def list_ports() -> list[dict[str, str]]:
        ports = []
        for p in serial.tools.list_ports.comports():
            ports.append({"device": p.device, "description": p.description or p.device})
        return ports

    def connect(self, port: str, baudrate: int = 115200) -> None:
        self.disconnect()
        ser = serial.Serial(port=port, baudrate=baudrate, timeout=0.5)
        with self._lock:
            self._ser = ser
            self._stop_event.clear()
            state.serial_connected = True
            state.serial_port = port
            state.serial_error = None
            self._thread = threading.Thread(
                target=self._read_loop, name="fishslide-serial", daemon=True
            )
            self._thread.start()
        schedule_coro(notify_connections())
        schedule_coro(
            handle_event(
                {"device_id": "fishslide-node01", "event": "serial_connected", "detail": port},
                source="SERIAL",
            )
        )

    def disconnect(self) -> None:
        self._stop_event.set()
        with self._lock:
            ser = self._ser
            self._ser = None
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass
            state.serial_connected = False
            state.serial_port = None
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.0)
        self._thread = None
        schedule_coro(notify_connections())

    def send_command(self, cmd: str) -> bool:
        char_map = {
            "open": b"o\n",
            "close": b"c\n",
            "auto": b"a\n",
            "blocking": b"b\n",
            "nonblocking": b"n\n",
        }
        payload = char_map.get(cmd)
        if not payload:
            return False
        with self._lock:
            if not self._ser or not self._ser.is_open:
                return False
            try:
                self._ser.write(payload)
                self._ser.flush()
                return True
            except Exception as exc:
                state.serial_error = str(exc)
                return False

    def _read_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                ser = self._ser
            if ser is None or not ser.is_open:
                break
            try:
                raw_line = ser.readline()
            except Exception as exc:
                state.serial_error = str(exc)
                break
            if not raw_line:
                continue
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line.startswith("{"):
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(data, dict):
                continue
            if data.get("type") == "telemetry" or "sensor" in data:
                schedule_coro(handle_telemetry(data, source="SERIAL"))
            elif data.get("type") == "event" or "event" in data:
                schedule_coro(handle_event(data, source="SERIAL"))

        with self._lock:
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None
            state.serial_connected = False
            state.serial_port = None
        schedule_coro(notify_connections())


class DemoSimulator:
    """Built-in interactive simulator when physical ESP32/MQTT is not attached."""

    ANGLE_OPEN = 10
    ANGLE_CLOSED = 100

    def __init__(self) -> None:
        self._task: Optional[asyncio.Task[None]] = None
        self.seq = 0
        self.start_ts = time.monotonic()
        self.mode: str = "AUTO"
        self.exec_mode: str = "NON_BLOCKING"
        self.rain_pct = 0
        self.light_pct = 100
        self.raining = False
        self.rain_clear_started: Optional[float] = None
        self.servo_angle = self.ANGLE_OPEN
        self.servo_target = self.ANGLE_OPEN

    def start(self) -> None:
        if self._task and not self._task.done():
            return
        state.demo_active = True
        self.start_ts = time.monotonic()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        state.demo_active = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        await notify_connections()

    async def apply_command(self, cmd: str) -> None:
        if cmd == "auto":
            self.mode = "AUTO"
            await handle_event(
                {"device_id": "fishslide-node01", "event": "mode_change", "detail": "AUTO"},
                source="DEMO",
            )
        elif cmd == "open":
            self.mode = "MANUAL"
            self.servo_target = self.ANGLE_OPEN
            await handle_event(
                {"device_id": "fishslide-node01", "event": "cover_open", "detail": "dashboard_cmd"},
                source="DEMO",
            )
        elif cmd == "close":
            self.mode = "MANUAL"
            self.servo_target = self.ANGLE_CLOSED
            await handle_event(
                {"device_id": "fishslide-node01", "event": "cover_close", "detail": "dashboard_cmd"},
                source="DEMO",
            )
        elif cmd == "blocking":
            self.exec_mode = "BLOCKING"
            await handle_event(
                {"device_id": "fishslide-node01", "event": "exec_mode", "detail": "BLOCKING"},
                source="DEMO",
            )
        elif cmd == "nonblocking":
            self.exec_mode = "NON_BLOCKING"
            await handle_event(
                {"device_id": "fishslide-node01", "event": "exec_mode", "detail": "NON_BLOCKING"},
                source="DEMO",
            )

    async def set_weather(self, scenario: str) -> None:
        if scenario == "rain":
            self.rain_pct = 78
            self.light_pct = 0
        elif scenario == "bright":
            self.rain_pct = 0
            self.light_pct = 100
        elif scenario == "cloudy":
            self.rain_pct = 0
            self.light_pct = 0
        await handle_event(
            {"device_id": "fishslide-node01", "event": "demo_weather", "detail": scenario},
            source="DEMO",
        )

    async def _step(self) -> None:
        now = time.monotonic()
        if self.mode == "AUTO":
            if self.rain_pct >= 30:
                if not self.raining:
                    self.raining = True
                    await handle_event(
                        {"device_id": "fishslide-node01", "event": "cover_close", "detail": "rain_detected"},
                        source="DEMO",
                    )
                self.rain_clear_started = None
                self.servo_target = self.ANGLE_CLOSED
            else:
                if self.raining:
                    if self.rain_pct <= 20:
                        if self.rain_clear_started is None:
                            self.rain_clear_started = now
                            await handle_event(
                                {
                                    "device_id": "fishslide-node01",
                                    "event": "rain_easing",
                                    "detail": "waiting_confirmation",
                                },
                                source="DEMO",
                            )
                        elif now - self.rain_clear_started >= 5.0:
                            self.raining = False
                            self.rain_clear_started = None
                            await handle_event(
                                {"device_id": "fishslide-node01", "event": "rain_stopped"},
                                source="DEMO",
                            )
                    else:
                        self.rain_clear_started = None
                if not self.raining and self.light_pct >= 40 and self.servo_target != self.ANGLE_OPEN:
                    self.servo_target = self.ANGLE_OPEN
                    await handle_event(
                        {
                            "device_id": "fishslide-node01",
                            "event": "cover_open",
                            "detail": "rain_stopped_and_bright",
                        },
                        source="DEMO",
                    )

        if self.servo_angle < self.servo_target:
            self.servo_angle = min(self.servo_target, self.servo_angle + 30)
        elif self.servo_angle > self.servo_target:
            self.servo_angle = max(self.servo_target, self.servo_angle - 30)

        if self.servo_angle != self.servo_target:
            cover_status = "MOVING"
        elif self.servo_target == self.ANGLE_CLOSED:
            cover_status = "CLOSED"
        else:
            cover_status = "OPEN"

        self.seq += 1
        rain_mv = int(3000 - (self.rain_pct / 100.0) * (3000 - 900))
        rain_raw = int((rain_mv / 3300.0) * 4095)
        payload = {
            "device_id": "fishslide-node01",
            "type": "telemetry",
            "seq": self.seq,
            "uptime_ms": int((now - self.start_ts) * 1000),
            "mode": self.mode,
            "exec_mode": self.exec_mode,
            "sensor": {
                "rain_raw": rain_raw,
                "rain_mv": rain_mv,
                "rain_pct": self.rain_pct,
                "ldr_raw": 0 if self.light_pct >= 40 else 1,
                "light_pct": self.light_pct,
                "raining": self.raining,
            },
            "cover": {
                "status": cover_status,
                "servo_angle": self.servo_angle,
                "servo_target": self.servo_target,
                "limit_open": False,
                "limit_closed": False,
            },
        }
        await handle_telemetry(payload, source="DEMO")

    async def _run(self) -> None:
        await notify_connections()
        await handle_event(
            {"device_id": "fishslide-node01", "event": "demo_started", "detail": "simulator_aktif"},
            source="DEMO",
        )
        while state.demo_active:
            await self._step()
            await asyncio.sleep(2.0 if self.exec_mode == "BLOCKING" else 1.0)


mqtt_bridge = MqttBridge()
serial_bridge = SerialBridge()
demo_sim = DemoSimulator()


@asynccontextmanager
async def lifespan(_: FastAPI):
    global event_loop
    event_loop = asyncio.get_running_loop()
    mqtt_bridge.start()
    yield
    await demo_sim.stop()
    serial_bridge.disconnect()
    mqtt_bridge.stop()


app = FastAPI(
    title="FishSlide IoT Dashboard API — Kelompok 16",
    version="1.0.0",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/v1/health")
async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "device_status": state.device_status,
        "connections": state.connections_summary(),
    }


@app.get("/api/v1/latest")
async def latest() -> dict[str, Any]:
    return state.snapshot()


@app.get("/api/v1/stats")
async def stats() -> dict[str, Any]:
    samples = list(state.telemetry_history)[-50:]
    if not samples:
        return {
            "count": 0,
            "rain_pct": {"avg": 0.0, "min": 0, "max": 0},
            "light_pct": {"avg": 0.0, "min": 0, "max": 0},
            "raining_ratio_pct": 0.0,
        }
    rains = [int(item["sensor"]["rain_pct"]) for item in samples if "sensor" in item]
    lights = [int(item["sensor"]["light_pct"]) for item in samples if "sensor" in item]
    raining_count = sum(1 for item in samples if item.get("sensor", {}).get("raining"))
    return {
        "count": len(samples),
        "rain_pct": {
            "avg": round(sum(rains) / len(rains), 1),
            "min": min(rains),
            "max": max(rains),
        },
        "light_pct": {
            "avg": round(sum(lights) / len(lights), 1),
            "min": min(lights),
            "max": max(lights),
        },
        "raining_ratio_pct": round((raining_count / len(samples)) * 100.0, 1),
    }


@app.post("/api/v1/telemetry", status_code=201)
async def ingest_telemetry(payload: TelemetryPayload) -> dict[str, Any]:
    record = await handle_telemetry(payload.model_dump(exclude_none=True), source="HTTP")
    return {"status": "accepted", "seq": record["seq"]}


@app.post("/api/v1/cmd")
async def send_command(req: CommandRequest) -> dict[str, Any]:
    sent_via: list[str] = []
    if mqtt_bridge.publish_cmd(req.command):
        sent_via.append("MQTT")
    if serial_bridge.send_command(req.command):
        sent_via.append("SERIAL")
    if state.demo_active:
        await demo_sim.apply_command(req.command)
        sent_via.append("DEMO")

    await handle_event(
        {
            "device_id": "fishslide-node01",
            "event": "dashboard_cmd",
            "detail": f"{req.command} -> {','.join(sent_via) if sent_via else 'no_channel'}",
        },
        source="DASHBOARD",
    )
    return {"ok": bool(sent_via), "command": req.command, "channels": sent_via}


@app.get("/api/v1/serial/ports")
async def get_serial_ports() -> dict[str, Any]:
    return {"ports": serial_bridge.list_ports(), "connected_port": state.serial_port}


@app.post("/api/v1/serial/connect")
async def connect_serial(req: SerialConnectRequest) -> dict[str, Any]:
    try:
        serial_bridge.connect(req.port, req.baudrate)
    except Exception as exc:
        state.serial_error = str(exc)
        await notify_connections()
        raise HTTPException(status_code=400, detail=f"Gagal membuka {req.port}: {exc}") from exc
    return {"ok": True, "port": req.port, "baudrate": req.baudrate}


@app.post("/api/v1/serial/disconnect")
async def disconnect_serial() -> dict[str, Any]:
    serial_bridge.disconnect()
    return {"ok": True}


@app.post("/api/v1/demo/toggle")
async def toggle_demo() -> dict[str, Any]:
    if state.demo_active:
        await demo_sim.stop()
    else:
        demo_sim.start()
    return {"demo_active": state.demo_active}


@app.post("/api/v1/demo/weather")
async def demo_weather(req: DemoWeatherRequest) -> dict[str, Any]:
    if not state.demo_active:
        demo_sim.start()
    await demo_sim.set_weather(req.scenario)
    return {"ok": True, "scenario": req.scenario}


@app.websocket("/ws/dashboard")
async def websocket_dashboard(ws: WebSocket) -> None:
    await ws.accept()
    state.ws_clients.add(ws)
    try:
        await ws.send_json({"type": "INIT", "data": state.snapshot()})
        await notify_connections()
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        state.ws_clients.discard(ws)
        await notify_connections()
