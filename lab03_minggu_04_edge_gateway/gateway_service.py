"""Layanan utama Edge Gateway Minggu ke-4 (Serial Ingestion -> CBOR/Protobuf -> MQTT).

Fitur utama:
1. Pembacaan serial UART / pty / TCP loopback per baris (readline) dengan
   penanganan JSONDecodeError untuk membuang potongan frame awal.
2. Auto-reconnect loop saat sumber serial / kabel USB terputus dan tersambung lagi.
3. Konversi JSON ke CBOR (RFC 8949) & pengarsipan lokal telemetry_archive.cbor (C3).
4. Konversi JSON ke Protocol Buffers v3 (telemetry.proto) & publikasi ke Mosquitto.
5. Offline Store-and-Forward berbasis SQLite saat broker MQTT tidak tersedia (C6).
"""

import argparse
import json
import os
import signal
import sys
import threading
import time
from typing import Any, Optional

import cbor2
import paho.mqtt.client as mqtt
import serial

from cbor_archiver import append_cbor_record, get_archive_stats
from config import GatewayConfig
from store_and_forward import OfflineStoreAndForward
import telemetry_pb2

_RUNNING = True


def _handle_signal(signum, frame) -> None:  # noqa: ARG001
    global _RUNNING
    _RUNNING = False


def parse_telemetry_line(raw_line: bytes) -> Optional[dict[str, Any]]:
    """Decode satu baris UART menjadi dict JSON; kembalikan None jika korup/kosong."""
    if not raw_line:
        return None
    text = raw_line.decode("utf-8", errors="replace").strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        print(f"[GW][WARN] Buang frame serial tidak valid ({exc}): {text!r}", flush=True)
        return None
    if not isinstance(parsed, dict):
        print(f"[GW][WARN] Abaikan payload non-objek JSON: {text!r}", flush=True)
        return None
    return parsed


def to_protobuf_packet(
    record: dict[str, Any], seq: int
) -> telemetry_pb2.TelemetryPacket:
    """Petakan dict JSON telemetri ke pesan TelemetryPacket Protobuf v3."""
    return telemetry_pb2.TelemetryPacket(
        node_id=str(record.get("node_id", "ESP32_UNIB_01")),
        timestamp=int(record.get("timestamp", int(time.time()))),
        seq=int(record.get("seq", seq)),
        temp=float(record.get("temp", 0.0)),
        hum=float(record.get("hum", 0.0)),
        lux=int(record.get("lux", 0)),
        battery=float(record.get("battery", 0.0)),
        status=str(record.get("status", "ONLINE")),
    )


class EdgeGateway:
    """Orkestrator pembacaan serial, serialisasi, pengarsipan, dan MQTT bridge."""

    def __init__(self, cfg: GatewayConfig) -> None:
        self.cfg = cfg
        self.seq = 0
        self.archiver_path = cfg.cbor_archive_path
        self.store = OfflineStoreAndForward(cfg.sqlite_db_path)
        self._mqtt_connected = threading.Event()
        self._mqtt_client = self._create_mqtt_client()

    def _create_mqtt_client(self) -> mqtt.Client:
        client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=self.cfg.mqtt_client_id,
        )

        def on_connect(cli, userdata, flags, reason_code, properties):  # noqa: ARG001
            if reason_code == 0:
                self._mqtt_connected.set()
                print(
                    f"[GW][MQTT] Terhubung ke broker {self.cfg.mqtt_host}:{self.cfg.mqtt_port}",
                    flush=True,
                )
            else:
                self._mqtt_connected.clear()
                print(
                    f"[GW][MQTT] Gagal terhubung (reason_code={reason_code})",
                    flush=True,
                )

        def on_disconnect(cli, userdata, disconnect_flags, reason_code, properties):  # noqa: ARG001
            self._mqtt_connected.clear()
            print(
                f"[GW][MQTT] Koneksi broker terputus (reason_code={reason_code})",
                flush=True,
            )

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.reconnect_delay_set(min_delay=1, max_delay=10)
        return client

    def start_mqtt(self) -> None:
        """Mulai koneksi asinkron ke broker MQTT lokal."""
        try:
            self._mqtt_client.connect_async(self.cfg.mqtt_host, self.cfg.mqtt_port, keepalive=30)
            self._mqtt_client.loop_start()
        except Exception as exc:
            print(f"[GW][MQTT] Inisialisasi koneksi tertunda: {exc}", flush=True)

    def stop(self) -> None:
        """Hentikan client MQTT dan tutup koneksi SQLite."""
        try:
            self._mqtt_client.loop_stop()
            self._mqtt_client.disconnect()
        except Exception:
            pass
        self.store.close()

    def _publish_proto_bytes(self, payload_proto: bytes) -> bool:
        if not self._mqtt_connected.is_set():
            return False
        info = self._mqtt_client.publish(
            self.cfg.mqtt_topic_proto, payload=payload_proto, qos=1
        )
        return info.rc == mqtt.MQTT_ERR_SUCCESS

    def flush_pending_if_connected(self) -> int:
        """Kirim ulang antrean SQLite Store-and-Forward secara FIFO jika broker siap."""
        if not self._mqtt_connected.is_set():
            return 0
        pending = self.store.pending_count()
        if pending == 0:
            return 0
        flushed = self.store.flush_fifo(self._publish_proto_bytes)
        if flushed > 0:
            print(
                f"[GW][C6] Store-and-Forward FIFO mengirim {flushed} paket tertunda "
                f"(sisa={self.store.pending_count()}).",
                flush=True,
            )
        return flushed

    def process_record(self, record: dict[str, Any]) -> dict[str, Any]:
        """Proses satu rekaman valid: arsip CBOR, serialize Protobuf, publish/queue."""
        self.seq += 1
        cbor_bytes_written = append_cbor_record(record, self.archiver_path)
        cbor_payload = cbor2.dumps(record)
        pkt = to_protobuf_packet(record, self.seq)
        proto_payload = pkt.SerializeToString()

        self.flush_pending_if_connected()

        published = self._publish_proto_bytes(proto_payload)
        if published:
            self._mqtt_client.publish(
                self.cfg.mqtt_topic_cbor, payload=cbor_payload, qos=0
            )
            self._mqtt_client.publish(
                self.cfg.mqtt_topic_json,
                payload=json.dumps(record).encode("utf-8"),
                qos=0,
            )
            delivery_status = "MQTT_SENT"
        else:
            row_id = self.store.enqueue(proto_payload)
            delivery_status = f"SQLITE_QUEUED(id={row_id})"

        count, total_size = get_archive_stats(self.archiver_path)
        print(
            f"[GW] seq={self.seq} node={pkt.node_id} temp={pkt.temp:.2f}C "
            f"hum={pkt.hum:.1f}% bat={pkt.battery:.2f}V | "
            f"CBOR={cbor_bytes_written}B Proto={len(proto_payload)}B | "
            f"Archive={count} rec ({total_size}B) | {delivery_status}",
            flush=True,
        )
        return {
            "seq": self.seq,
            "cbor_bytes": cbor_bytes_written,
            "proto_bytes": len(proto_payload),
            "archive_count": count,
            "archive_size": total_size,
            "delivery_status": delivery_status,
        }

    def run(self, max_records: Optional[int] = None) -> None:
        """Loop utama serial ingestion dengan auto-reconnect."""
        self.start_mqtt()
        # Beri kesempatan singkat koneksi awal MQTT sebelum paket pertama tiba
        self._mqtt_connected.wait(timeout=2.0)

        print(
            f"[GW] Memulai Edge Gateway -> port={self.cfg.serial_port} "
            f"baud={self.cfg.baud_rate} mqtt={self.cfg.mqtt_host}:{self.cfg.mqtt_port}",
            flush=True,
        )

        processed = 0
        try:
            while _RUNNING:
                if max_records is not None and processed >= max_records:
                    break

                ser = None
                try:
                    ser = serial.serial_for_url(
                        self.cfg.serial_port,
                        baudrate=self.cfg.baud_rate,
                        timeout=self.cfg.serial_timeout,
                    )
                    print(
                        f"[GW][SERIAL] Terhubung ke sumber serial: {self.cfg.serial_port}",
                        flush=True,
                    )

                    while _RUNNING:
                        if max_records is not None and processed >= max_records:
                            break
                        raw_line = ser.readline()
                        if not raw_line:
                            # Pada socket://, EOF atau timeout dapat terjadi; cek ulang jika masih aktif
                            self.flush_pending_if_connected()
                            # Untuk socket://, jika peer menutup koneksi, pyserial bisa kembalikan b''
                            # segera tanpa menunggu timeout penuh -> uji status socket bila tersedia
                            sock = getattr(ser, "_socket", None)
                            if sock is not None:
                                try:
                                    # Peek 1 byte non-blocking untuk deteksi peer closed
                                    prev_timeout = sock.gettimeout()
                                    sock.settimeout(0.05)
                                    peeked = sock.recv(1, 0x02)  # MSG_PEEK
                                    sock.settimeout(prev_timeout)
                                    if peeked == b"":
                                        raise serial.SerialException(
                                            "Peer TCP serial menutup koneksi (EOF)."
                                        )
                                except BlockingIOError:
                                    sock.settimeout(prev_timeout)
                                except TimeoutError:
                                    sock.settimeout(prev_timeout)
                                except OSError as sock_err:
                                    if "timed out" in str(sock_err).lower():
                                        sock.settimeout(prev_timeout)
                                    else:
                                        raise serial.SerialException(
                                            f"Koneksi TCP serial terputus: {sock_err}"
                                        ) from sock_err
                            continue

                        record = parse_telemetry_line(raw_line)
                        if record is None:
                            continue
                        self.process_record(record)
                        processed += 1

                except (serial.SerialException, OSError) as exc:
                    print(
                        f"[GW][SERIAL][RETRY] Koneksi serial terputus/gagal ({exc}). "
                        f"Mencoba ulang dalam {self.cfg.reconnect_delay:.1f} detik...",
                        flush=True,
                    )
                    slept = 0.0
                    while _RUNNING and slept < self.cfg.reconnect_delay:
                        time.sleep(min(0.25, self.cfg.reconnect_delay - slept))
                        slept += 0.25
                finally:
                    if ser is not None:
                        try:
                            ser.close()
                        except Exception:
                            pass
        finally:
            self.stop()
            print("[GW] Layanan Edge Gateway dihentikan dengan rapi.", flush=True)


def parse_args(argv=None) -> argparse.Namespace:
    """Parse argumen CLI gateway_service."""
    parser = argparse.ArgumentParser(
        description="Edge Gateway Serial Ingestion -> CBOR/Protobuf -> MQTT"
    )
    parser.add_argument("--port", default=None, help="Port serial /dev/ttyUSB0, COMx, /dev/pts/X, atau socket://host:port")
    parser.add_argument("--baud", type=int, default=None, help="Baud rate UART (default: 115200)")
    parser.add_argument("--mqtt-host", default=None, help="Host broker MQTT (default: 127.0.0.1)")
    parser.add_argument("--mqtt-port", type=int, default=None, help="Port broker MQTT (default: 1883)")
    parser.add_argument("--archive-path", default=None, help="Path berkas arsip CBOR (default: runtime_data/telemetry_archive.cbor)")
    parser.add_argument("--sqlite-path", default=None, help="Path database SQLite C6 (default: runtime_data/pending_telemetry.db)")
    parser.add_argument("--max-records", type=int, default=None, help="Hentikan otomatis setelah N rekaman valid (opsional)")
    return parser.parse_args(argv)


def main() -> None:
    """Entry point layanan Edge Gateway."""
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    args = parse_args()
    base = GatewayConfig()
    cfg = GatewayConfig(
        serial_port=args.port or base.serial_port,
        baud_rate=args.baud or base.baud_rate,
        serial_timeout=base.serial_timeout,
        reconnect_delay=base.reconnect_delay,
        mqtt_host=args.mqtt_host or base.mqtt_host,
        mqtt_port=args.mqtt_port or base.mqtt_port,
        mqtt_client_id=base.mqtt_client_id,
        mqtt_topic_proto=base.mqtt_topic_proto,
        mqtt_topic_cbor=base.mqtt_topic_cbor,
        mqtt_topic_json=base.mqtt_topic_json,
        cbor_archive_path=args.archive_path or base.cbor_archive_path,
        sqlite_db_path=args.sqlite_path or base.sqlite_db_path,
    )
    gw = EdgeGateway(cfg)
    gw.run(max_records=args.max_records)


if __name__ == "__main__":
    main()
