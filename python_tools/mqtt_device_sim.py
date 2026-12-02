"""Simulator perangkat IoT MQTT untuk uji QoS 0/1/2, Retained Message, Persistent Session, dan LWT crash-test."""

from __future__ import annotations

import argparse
import json
import os
import random
import signal
import sys
import time
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mqtt_common import build_topics, create_mqtt_client, load_config, now_timestamp


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    config = load_config()
    parser = argparse.ArgumentParser(
        description="Simulator node IoT MQTT untuk praktikum Lab-4 (QoS, Retained, LWT crash-test)."
    )
    parser.add_argument("--host", default=config["broker"]["local_host"], help="Host broker MQTT")
    parser.add_argument("--port", type=int, default=config["broker"]["local_port"], help="Port broker MQTT")
    parser.add_argument("--group-id", default=config["group_id"], help="GROUP_ID topik")
    parser.add_argument("--project-id", default=config["project_id"], help="PROJECT_ID topik")
    parser.add_argument("--node-id", default=config.get("sim_node_id", "sim-node-01"), help="NODE_ID perangkat")
    parser.add_argument("--qos", type=int, choices=[0, 1, 2], default=1, help="QoS publikasi telemetri (0, 1, atau 2)")
    parser.add_argument("--keepalive", type=int, default=config.get("keepalive_sec", 10), help="Keep-Alive (detik)")
    parser.add_argument(
        "--crash-after",
        type=float,
        default=0.0,
        help="Jika > 0, hentikan proses paksa via os._exit(1) tanpa paket DISCONNECT setelah N detik",
    )
    parser.add_argument("--interval", type=float, default=2.0, help="Interval kirim telemetri (detik)")
    parser.add_argument(
        "--count",
        type=int,
        default=0,
        help="Jumlah pesan telemetri yang dikirim sebelum berhenti normal (0 = tanpa batas)",
    )
    parser.add_argument(
        "--soil",
        type=float,
        default=None,
        help="Nilai tetap soil_moisture_pct (opsional, untuk skenario uji tertentu)",
    )
    parser.add_argument(
        "--clear-retained",
        action="store_true",
        help="Hapus retained message pada topik status (mengirim payload kosong retain=True) lalu keluar",
    )
    return parser.parse_args(argv)


def build_telemetry_payload(node_id: str, seq: int, fixed_soil: float | None = None) -> dict[str, Any]:
    """Membentuk payload telemetri JSON konsisten dengan format node ESP32."""
    soil = round(fixed_soil, 2) if fixed_soil is not None else round(random.uniform(22.0, 75.0), 2)
    return {
        "node_id": node_id,
        "seq": seq,
        "temperature_c": round(random.uniform(24.0, 32.0), 2),
        "humidity_pct": round(random.uniform(55.0, 85.0), 2),
        "soil_moisture_pct": soil,
        "timestamp": now_timestamp(),
    }


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_config()
    topics = build_topics(config, group_id=args.group_id, project_id=args.project_id, node_id=args.node_id)
    client_id = f"unib-{args.group_id}-{args.node_id}"

    state: dict[str, Any] = {"connected": False, "stop": False, "acked_mids": set()}

    def on_connect(
        client: mqtt.Client,
        userdata: Any,
        flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None = None,
    ) -> None:
        ts = now_timestamp()
        if reason_code.is_failure:
            print(f"[{ts}] [ERROR] Koneksi gagal: {reason_code}", flush=True)
            return
        state["connected"] = True
        print(
            f"[{ts}] [CONNECT] Simulator terhubung ke {args.host}:{args.port} | "
            f"ClientID={client_id} | KeepAlive={args.keepalive}s",
            flush=True,
        )
        if not args.clear_retained:
            online_payload = json.dumps({"node_id": args.node_id, "status": "online"})
            info = client.publish(topics.status, payload=online_payload, qos=1, retain=True)
            print(
                f"[{ts}] [PUB-STATUS] Topic={topics.status} | QoS=1 | Retain=True | "
                f"mid={info.mid} | Payload={online_payload}",
                flush=True,
            )

    def on_publish(
        client: mqtt.Client,
        userdata: Any,
        mid: int,
        reason_code: mqtt.ReasonCode | None = None,
        properties: mqtt.Properties | None = None,
    ) -> None:
        state["acked_mids"].add(mid)
        print(f"[{now_timestamp()}] [ACK-PUB] mid={mid} selesai (QoS handshake tuntas)", flush=True)

    def on_disconnect(
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None = None,
    ) -> None:
        state["connected"] = False
        print(f"[{now_timestamp()}] [DISCONNECT] Keluar normal | rc={reason_code}", flush=True)

    client = create_mqtt_client(client_id=client_id, clean_session=True)
    client.on_connect = on_connect
    client.on_publish = on_publish
    client.on_disconnect = on_disconnect

    # Daftarkan Last Will and Testament sebelum connect()
    if not args.clear_retained:
        lwt_payload = json.dumps(
            {
                "node_id": args.node_id,
                "status": "offline",
                "reason": "lwt_unexpected_disconnect",
            }
        )
        client.will_set(topics.status, payload=lwt_payload, qos=1, retain=True)
        print(
            f"[{now_timestamp()}] [LWT-REG] Topic={topics.status} | QoS=1 | Retain=True | Payload={lwt_payload}",
            flush=True,
        )

    def handle_sigint(signum: int, frame: Any) -> None:
        print(f"\n[{now_timestamp()}] [SIGINT] Penghentian sopan (mengirim paket DISCONNECT, LWT dibatalkan)...", flush=True)
        state["stop"] = True

    signal.signal(signal.SIGINT, handle_sigint)

    client.connect(args.host, args.port, keepalive=args.keepalive)
    client.loop_start()

    # Tunggu koneksi selesai terbentuk
    wait_start = time.monotonic()
    while not state["connected"] and not state["stop"] and (time.monotonic() - wait_start) < 10.0:
        time.sleep(0.05)

    if not state["connected"]:
        print(f"[{now_timestamp()}] [ERROR] Timeout menunggu CONNACK dari broker.", flush=True)
        client.loop_stop()
        return 1

    if args.clear_retained:
        info = client.publish(topics.status, payload=b"", qos=1, retain=True)
        info.wait_for_publish(timeout=5.0)
        print(
            f"[{now_timestamp()}] [CLEAR-RETAINED] Payload kosong (retain=True) dikirim ke {topics.status}",
            flush=True,
        )
        client.disconnect()
        client.loop_stop()
        return 0

    t_start = time.monotonic()
    seq = 0
    try:
        while not state["stop"]:
            # Mode crash-test: keluar paksa via os._exit(1) TANPA mengirim paket DISCONNECT!
            if args.crash_after > 0 and (time.monotonic() - t_start) >= args.crash_after:
                crash_ts = now_timestamp()
                elapsed = time.monotonic() - t_start
                print(
                    f"[{crash_ts}] [CRASH-TEST] t_crash={crash_ts} (elapsed={elapsed:.3f}s) -> "
                    f"Memanggil os._exit(1) TANPA paket DISCONNECT!",
                    flush=True,
                )
                sys.stdout.flush()
                sys.stderr.flush()
                os._exit(1)

            seq += 1
            payload_dict = build_telemetry_payload(args.node_id, seq, fixed_soil=args.soil)
            payload_str = json.dumps(payload_dict)
            info = client.publish(topics.telemetry, payload=payload_str, qos=args.qos, retain=False)
            print(
                f"[{now_timestamp()}] [PUBLISH] seq={seq} | Topic={topics.telemetry} | "
                f"QoS={args.qos} | mid={info.mid} | Payload={payload_str}",
                flush=True,
            )
            if args.qos > 0:
                info.wait_for_publish(timeout=5.0)

            if args.count > 0 and seq >= args.count:
                print(f"[{now_timestamp()}] [DONE] Selesai mengirim {args.count} pesan.", flush=True)
                break

            # Tidur bertahap agar --crash-after dan Ctrl+C tetap responsif
            sleep_until = time.monotonic() + args.interval
            while time.monotonic() < sleep_until and not state["stop"]:
                if args.crash_after > 0 and (time.monotonic() - t_start) >= args.crash_after:
                    break
                time.sleep(0.05)
    finally:
        if not state["stop"]:
            # Hanya jika loop selesai normal (bukan crash)
            pass
        client.disconnect()
        client.loop_stop()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
