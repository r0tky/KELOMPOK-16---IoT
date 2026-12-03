"""Konfigurasi terpusat untuk layanan Edge Gateway Minggu ke-4."""

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class GatewayConfig:
    """Konfigurasi koneksi serial, broker MQTT, dan penyimpanan lokal."""

    serial_port: str = os.getenv("SERIAL_PORT", "socket://127.0.0.1:5000")
    baud_rate: int = int(os.getenv("BAUD_RATE", "115200"))
    serial_timeout: float = float(os.getenv("SERIAL_TIMEOUT", "3.0"))
    reconnect_delay: float = float(os.getenv("RECONNECT_DELAY", "2.0"))

    mqtt_host: str = os.getenv("MQTT_HOST", "127.0.0.1")
    mqtt_port: int = int(os.getenv("MQTT_PORT", "1883"))
    mqtt_client_id: str = os.getenv("MQTT_CLIENT_ID", "edge-gateway-minggu4")
    mqtt_topic_proto: str = os.getenv(
        "MQTT_TOPIC_PROTO", "iot/unib/minggu4/telemetry/proto"
    )
    mqtt_topic_cbor: str = os.getenv(
        "MQTT_TOPIC_CBOR", "iot/unib/minggu4/telemetry/cbor"
    )
    mqtt_topic_json: str = os.getenv(
        "MQTT_TOPIC_JSON", "iot/unib/minggu4/telemetry/json"
    )

    cbor_archive_path: str = os.getenv(
        "CBOR_ARCHIVE_PATH", "runtime_data/telemetry_archive.cbor"
    )
    sqlite_db_path: str = os.getenv(
        "SQLITE_DB_PATH", "runtime_data/pending_telemetry.db"
    )
