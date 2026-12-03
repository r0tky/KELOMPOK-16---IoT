from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main  # noqa: E402


def reset_state() -> None:
    main.telemetry_history.clear()
    main.device_state.clear()
    main.device_sockets.clear()
    main.dashboard_sockets.clear()
    main.command_logs.clear()


def test_dashboard_and_swagger_available() -> None:
    reset_state()
    with TestClient(main.app) as client:
        r_home = client.get("/")
        assert r_home.status_code == 200
        assert "Dashboard Monitoring Banjir" in r_home.text

        r_docs = client.get("/docs")
        assert r_docs.status_code == 200


def test_telemetry_http_201_and_422_validation() -> None:
    reset_state()
    with TestClient(main.app) as client:
        valid_payload = {
            "node_id": "esp32-bengkulu-01",
            "seq": 1,
            "temp_c": 29.8,
            "hum_pct": 72.5,
            "water_level_cm": 84.2,
            "pump_state": "OFF",
        }
        r_ok = client.post("/api/v1/telemetry", json=valid_payload)
        assert r_ok.status_code == 201
        body = r_ok.json()
        assert body["status"] == "accepted"
        assert body["desired_pump_state"] == "OFF"
        assert body["alert"] is False

        r_latest = client.get("/latest")
        assert r_latest.status_code == 200
        assert r_latest.json()["count"] == 1
        assert r_latest.json()["latest"]["transport"] == "HTTP_POST"

        invalid_payload = dict(valid_payload)
        invalid_payload["temp_c"] = -99.0
        r_bad = client.post("/api/v1/telemetry", json=invalid_payload)
        assert r_bad.status_code == 422


def test_c6_stats_last_50_window() -> None:
    reset_state()
    with TestClient(main.app) as client:
        r_empty = client.get("/api/v1/stats")
        assert r_empty.status_code == 200
        assert r_empty.json()["sample_count"] == 0

        # Send 60 records: first 10 have water_level_cm = 10.0, last 50 have 50.0..99.0
        for i in range(60):
            level = 10.0 if i < 10 else float(i + 40)
            resp = client.post(
                "/api/v1/telemetry",
                json={
                    "node_id": "esp32-bengkulu-01",
                    "seq": i,
                    "temp_c": 28.0,
                    "hum_pct": 70.0,
                    "water_level_cm": level,
                    "pump_state": "OFF",
                },
            )
            assert resp.status_code == 201

        stats = client.get("/api/v1/stats").json()
        assert stats["sample_count"] == 50
        assert stats["min_water_level_cm"] == 50.0
        assert stats["max_water_level_cm"] == 99.0
        assert stats["avg_water_level_cm"] == 74.5


def test_ws_push_pump_control_and_auto_flood_guard() -> None:
    reset_state()
    with TestClient(main.app) as client:
        with client.websocket_connect("/ws/dashboard") as dash_ws:
            init_msg = dash_ws.receive_json()
            assert init_msg["type"] == "INIT"

            with client.websocket_connect("/ws/device/esp32-bengkulu-01") as dev_ws:
                status_msg = dash_ws.receive_json()
                assert status_msg["type"] == "DEVICE_STATUS"
                assert status_msg["data"]["online"] is True

                # 1) Dashboard clicks "Nyalakan Pompa"
                dash_ws.send_json(
                    {
                        "type": "PUMP_CMD",
                        "node_id": "esp32-bengkulu-01",
                        "pump_state": "ON",
                        "client_ts_ms": 1000.0,
                    }
                )
                cmd_for_device = dev_ws.receive_json()
                assert cmd_for_device["type"] == "ACTUATOR_CMD"
                assert cmd_for_device["pump_state"] == "ON"
                assert cmd_for_device["source"] == "DASHBOARD"

                # Device replies with ACK
                dev_ws.send_json(
                    {
                        "type": "ACK",
                        "node_id": "esp32-bengkulu-01",
                        "pump_state": "ON",
                        "source": "DASHBOARD",
                        "server_ts_ms": cmd_for_device["server_ts_ms"],
                        "client_ts_ms": cmd_for_device["client_ts_ms"],
                    }
                )

                # Dashboard receives CMD_DISPATCHED and ACK
                seen_types = set()
                for _ in range(2):
                    ev = dash_ws.receive_json()
                    seen_types.add(ev["type"])
                assert seen_types == {"CMD_DISPATCHED", "ACK"}

                # 2) C6 Auto-Flood Guard when water_level_cm >= 150.0
                r_flood = client.post(
                    "/api/v1/telemetry",
                    json={
                        "node_id": "esp32-bengkulu-01",
                        "seq": 99,
                        "temp_c": 30.1,
                        "hum_pct": 80.0,
                        "water_level_cm": 165.4,
                        "pump_state": "OFF",
                    },
                )
                assert r_flood.status_code == 201
                assert r_flood.json()["alert"] is True
                assert r_flood.json()["desired_pump_state"] == "ON"

                flood_cmd = dev_ws.receive_json()
                assert flood_cmd["type"] == "ACTUATOR_CMD"
                assert flood_cmd["pump_state"] == "ON"
                assert flood_cmd["source"] == "AUTO_FLOOD_GUARD"

