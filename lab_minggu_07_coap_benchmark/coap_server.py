import argparse
import asyncio
import json
import random
import sys

import aiocoap
import aiocoap.resource as resource


class WaterLevelResource(resource.ObservableResource):
    """Resource sensor ketinggian air yang mendukung Observe (RFC 7641)."""

    def __init__(self) -> None:
        super().__init__()
        self.seq = 0
        self.water_cm = 120.0

    def get_link_description(self) -> dict[str, str]:
        return {
            "title": "Water Sensor",
            "rt": "unib.sensor.water",
            "obs": "",
            "ct": "50",
        }

    def _build_payload(self) -> bytes:
        data = {
            "sensor": "water_level",
            "seq": self.seq,
            "water_cm": self.water_cm,
            "unit": "cm",
        }
        return json.dumps(data).encode("utf-8")

    async def periodic_notify(self) -> None:
        while True:
            await asyncio.sleep(3.0)
            self.seq += 1
            self.water_cm = round(115.0 + random.uniform(0.0, 55.0), 1)
            self.updated_state()

    async def render_get(self, request: aiocoap.Message) -> aiocoap.Message:
        return aiocoap.Message(
            code=aiocoap.CONTENT,
            payload=self._build_payload(),
            content_format=50,
        )

    async def render_post(self, request: aiocoap.Message) -> aiocoap.Message:
        return aiocoap.Message(
            code=aiocoap.CREATED,
            payload=b'{"ok":true}',
            content_format=50,
        )


class SirenActuatorResource(resource.Resource):
    """Resource aktuator sirene untuk kendali ON/OFF melalui CoAP PUT."""

    def __init__(self) -> None:
        super().__init__()
        self.state = "OFF"

    def get_link_description(self) -> dict[str, str]:
        return {
            "title": "Siren Actuator",
            "rt": "unib.actuator.siren",
            "ct": "50",
        }

    async def render_get(self, request: aiocoap.Message) -> aiocoap.Message:
        payload = json.dumps({"actuator": "siren", "state": self.state}).encode("utf-8")
        return aiocoap.Message(code=aiocoap.CONTENT, payload=payload, content_format=50)

    async def render_put(self, request: aiocoap.Message) -> aiocoap.Message:
        raw = request.payload.decode("utf-8", errors="replace").strip()
        new_state = raw
        if raw.startswith("{"):
            try:
                parsed = json.loads(raw)
                new_state = str(parsed.get("state", "")).strip()
            except json.JSONDecodeError:
                return aiocoap.Message(
                    code=aiocoap.BAD_REQUEST,
                    payload=b'{"error":"invalid json"}',
                    content_format=50,
                )

        normalized = new_state.upper()
        if normalized not in {"ON", "OFF"}:
            return aiocoap.Message(
                code=aiocoap.BAD_REQUEST,
                payload=b'{"error":"state must be ON or OFF"}',
                content_format=50,
            )

        self.state = normalized
        print(f"[SIREN] State diubah menjadi: {self.state}")
        payload = json.dumps({"ok": True, "actuator": "siren", "state": self.state}).encode("utf-8")
        return aiocoap.Message(code=aiocoap.CHANGED, payload=payload, content_format=50)


class BatteryResource(resource.Resource):
    """Resource C6 /sensor/battery untuk GET status baterai & PUT ambang low_batt_v."""

    def __init__(self) -> None:
        super().__init__()
        self.min_v = 3.0
        self.max_v = 4.2
        self.low_batt_v = 3.3
        self.voltage_v = 3.85

    def get_link_description(self) -> dict[str, str]:
        return {
            "title": "Battery Sensor",
            "rt": "unib.sensor.battery",
            "ct": "50",
        }

    def _compute_pct(self, voltage: float) -> float:
        pct = (voltage - self.min_v) / (self.max_v - self.min_v) * 100.0
        return round(max(0.0, min(100.0, pct)), 1)

    def _build_payload(self) -> bytes:
        self.voltage_v = round(3.25 + random.uniform(0.0, 0.9), 2)
        battery_pct = self._compute_pct(self.voltage_v)
        data = {
            "sensor": "battery",
            "voltage_v": self.voltage_v,
            "battery_pct": battery_pct,
            "low_batt_v": self.low_batt_v,
            "low_battery_alert": self.voltage_v < self.low_batt_v,
        }
        return json.dumps(data).encode("utf-8")

    async def render_get(self, request: aiocoap.Message) -> aiocoap.Message:
        return aiocoap.Message(
            code=aiocoap.CONTENT,
            payload=self._build_payload(),
            content_format=50,
        )

    async def render_put(self, request: aiocoap.Message) -> aiocoap.Message:
        raw = request.payload.decode("utf-8", errors="replace").strip()
        try:
            if raw.startswith("{"):
                parsed = json.loads(raw)
                if "low_batt_v" not in parsed:
                    raise ValueError("missing low_batt_v")
                new_threshold = float(parsed["low_batt_v"])
            else:
                new_threshold = float(raw)
        except (ValueError, TypeError, json.JSONDecodeError):
            return aiocoap.Message(
                code=aiocoap.BAD_REQUEST,
                payload=b'{"error":"kirim JSON {\\"low_batt_v\\": 3.4} atau angka float"}',
                content_format=50,
            )

        if not (2.5 <= new_threshold <= 5.0):
            return aiocoap.Message(
                code=aiocoap.BAD_REQUEST,
                payload=b'{"error":"low_batt_v harus berada pada rentang 2.5 - 5.0 V"}',
                content_format=50,
            )

        self.low_batt_v = round(new_threshold, 2)
        print(f"[BATTERY] Ambang batas low_batt_v diubah menjadi: {self.low_batt_v} V")
        payload = json.dumps(
            {
                "ok": True,
                "low_batt_v": self.low_batt_v,
                "voltage_v": self.voltage_v,
                "battery_pct": self._compute_pct(self.voltage_v),
                "low_battery_alert": self.voltage_v < self.low_batt_v,
            }
        ).encode("utf-8")
        return aiocoap.Message(code=aiocoap.CHANGED, payload=payload, content_format=50)


async def main(bind_host: str, bind_port: int) -> None:
    root = resource.Site()
    root.add_resource(
        [".well-known", "core"],
        resource.WKCResource(root.get_resources_as_linkheader),
    )

    water_resource = WaterLevelResource()
    siren_resource = SirenActuatorResource()
    battery_resource = BatteryResource()

    root.add_resource(["sensor", "water"], water_resource)
    root.add_resource(["actuator", "siren"], siren_resource)
    root.add_resource(["sensor", "battery"], battery_resource)

    await aiocoap.Context.create_server_context(root, bind=(bind_host, bind_port))
    print(f"[COAP-SERVER] Berjalan pada UDP {bind_host}:{bind_port}")

    notify_task = asyncio.create_task(water_resource.periodic_notify())
    try:
        await asyncio.get_running_loop().create_future()
    finally:
        notify_task.cancel()


if __name__ == "__main__":
    default_host = "0.0.0.0" if sys.platform == "linux" else "127.0.0.1"
    parser = argparse.ArgumentParser(description="CoAP Server (RFC 7252 & RFC 7641)")
    parser.add_argument("--host", default=default_host, help="Alamat bind UDP server")
    parser.add_argument("--port", type=int, default=5683, help="Port UDP server")
    args = parser.parse_args()
    try:
        asyncio.run(main(args.host, args.port))
    except KeyboardInterrupt:
        print("\n[COAP-SERVER] Dihentikan.")
