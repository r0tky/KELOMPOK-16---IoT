"""Utilitas bersama untuk konfigurasi terpusat dan hierarki topik MQTT Lab-4."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "mqtt_config.json"


@dataclass(frozen=True)
class MqttTopics:
    """Kumpulan topik MQTT terstruktur untuk satu node dan wildcard proyek."""

    group_id: str
    project_id: str
    node_id: str

    @property
    def base_project(self) -> str:
        return f"unib/{self.group_id}/{self.project_id}"

    @property
    def base_node(self) -> str:
        return f"{self.base_project}/{self.node_id}"

    @property
    def telemetry(self) -> str:
        return f"{self.base_node}/telemetry"

    @property
    def status(self) -> str:
        return f"{self.base_node}/status"

    @property
    def cmd_pump(self) -> str:
        return f"{self.base_node}/cmd/pump"

    @property
    def alert(self) -> str:
        return f"{self.base_node}/alert"

    @property
    def wildcard_all(self) -> str:
        return f"{self.base_project}/#"

    @property
    def wildcard_single_level_telemetry(self) -> str:
        return f"{self.base_project}/+/telemetry"


def load_config(config_path: Path | None = None) -> dict[str, Any]:
    """Membaca konfigurasi terpusat dari config/mqtt_config.json."""
    path = config_path or DEFAULT_CONFIG_PATH
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def build_topics(
    config: dict[str, Any],
    group_id: str | None = None,
    project_id: str | None = None,
    node_id: str | None = None,
) -> MqttTopics:
    """Membentuk objek topik berdasarkan konfigurasi dan override CLI."""
    return MqttTopics(
        group_id=group_id or config["group_id"],
        project_id=project_id or config["project_id"],
        node_id=node_id or config.get("sim_node_id", config["node_id"]),
    )


def now_timestamp() -> str:
    """Mengembalikan stempel waktu lokal presisi milidetik."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def create_mqtt_client(
    client_id: str,
    clean_session: bool = True,
    userdata: Any = None,
    protocol: str = "v311",
) -> mqtt.Client:
    """Membuat instance Paho MQTT v2.1+ dengan CallbackAPIVersion.VERSION2."""
    if protocol == "v5":
        return mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=client_id,
            userdata=userdata,
            protocol=mqtt.MQTTv5,
        )
    return mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        clean_session=clean_session,
        userdata=userdata,
        protocol=mqtt.MQTTv311,
    )
