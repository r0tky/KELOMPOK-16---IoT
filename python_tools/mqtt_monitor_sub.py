"""Subscriber & monitor lalu lintas MQTT (Wildcard, Retained, QoS 0/1/2, Persistent Session)."""

from __future__ import annotations

import argparse
import json
import signal
import sys
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mqtt_common import build_topics, create_mqtt_client, load_config, now_timestamp


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    config = load_config()
    topics = build_topics(config)
    parser = argparse.ArgumentParser(
        description="Monitor subscriber MQTT untuk praktikum Lab-4 (Wildcard, Retained, Persistent Session)."
    )
    parser.add_argument("--host", default=config["broker"]["local_host"], help="Host broker MQTT")
    parser.add_argument("--port", type=int, default=config["broker"]["local_port"], help="Port broker MQTT")
    parser.add_argument(
        "--topic",
        default=topics.wildcard_all,
        help=f"Topik subscribe (mendukung + dan #, default: {topics.wildcard_all})",
    )
    parser.add_argument("--qos", type=int, choices=[0, 1, 2], default=2, help="QoS subscribe (0, 1, atau 2)")
    parser.add_argument(
        "--persistent",
        action="store_true",
        help="Aktifkan Persistent Session (clean_session=False) untuk menampung antrean saat offline",
    )
    parser.add_argument(
        "--client-id",
        default=None,
        help="Client ID tetap (wajib konsisten untuk uji Persistent Session)",
    )
    parser.add_argument("--keepalive", type=int, default=60, help="Interval Keep-Alive (detik)")
    parser.add_argument("--group-id", default=None, help="Override GROUP_ID")
    parser.add_argument("--project-id", default=None, help="Override PROJECT_ID")
    parser.add_argument(
        "--max-messages",
        type=int,
        default=0,
        help="Berhenti otomatis setelah menerima N pesan (0 = terus berjalan)",
    )
    return parser.parse_args(argv)


def format_message_log(topic: str, qos: int, retain: bool, payload_text: str, count: int) -> str:
    """Memformat baris log pesan masuk dengan penanda RETAINED/LIVE dan deteksi LWT."""
    ts = now_timestamp()
    retain_tag = "[RETAINED]" if retain else "[LIVE]    "
    line = f"[{ts}] #{count:03d} {retain_tag} Topic={topic} | QoS={qos} | Payload={payload_text}"
    try:
        data = json.loads(payload_text)
        if isinstance(data, dict) and data.get("status") == "offline" and "lwt" in str(data.get("reason", "")):
            line += f"\n    >>> [LWT TERDETEKSI @ {ts}] Node '{data.get('node_id', '?')}' offline mendadak!"
    except json.JSONDecodeError:
        pass
    return line


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config = load_config()

    if args.group_id or args.project_id:
        topics = build_topics(config, group_id=args.group_id, project_id=args.project_id)
        if args.topic == build_topics(config).wildcard_all:
            args.topic = topics.wildcard_all

    clean_session = not args.persistent
    if args.client_id:
        client_id = args.client_id
    elif args.persistent:
        client_id = f"unib-{args.group_id or config['group_id']}-monitor-sub"
    else:
        client_id = f"unib-monitor-{now_timestamp().replace(':', '').replace(' ', '-').replace('.', '')}"

    state: dict[str, Any] = {"count": 0, "stop": False}

    def on_connect(
        client: mqtt.Client,
        userdata: Any,
        flags: mqtt.ConnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None = None,
    ) -> None:
        ts = now_timestamp()
        if reason_code.is_failure:
            print(f"[{ts}] [ERROR] Gagal terhubung ke broker: {reason_code}", flush=True)
            return
        print(
            f"[{ts}] [CONNECT] Terhubung ke {args.host}:{args.port} | "
            f"ClientID={client_id} | clean_session={clean_session} | "
            f"SessionPresent={flags.session_present}",
            flush=True,
        )
        res, mid = client.subscribe(args.topic, qos=args.qos)
        print(
            f"[{ts}] [SUB-REQ] Mengirim SUBSCRIBE topic='{args.topic}' qos={args.qos} (mid={mid}, rc={res})",
            flush=True,
        )

    def on_subscribe(
        client: mqtt.Client,
        userdata: Any,
        mid: int,
        reason_code_list: list[mqtt.ReasonCode],
        properties: mqtt.Properties | None = None,
    ) -> None:
        granted = [str(rc) for rc in reason_code_list]
        print(f"[{now_timestamp()}] [SUBACK] mid={mid} | Granted QoS={granted}", flush=True)

    def on_message(client: mqtt.Client, userdata: Any, msg: mqtt.MQTTMessage) -> None:
        state["count"] += 1
        payload_text = msg.payload.decode("utf-8", errors="replace")
        print(
            format_message_log(msg.topic, msg.qos, bool(msg.retain), payload_text, state["count"]),
            flush=True,
        )
        if args.max_messages > 0 and state["count"] >= args.max_messages:
            state["stop"] = True
            client.disconnect()

    def on_disconnect(
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: mqtt.DisconnectFlags,
        reason_code: mqtt.ReasonCode,
        properties: mqtt.Properties | None = None,
    ) -> None:
        print(
            f"[{now_timestamp()}] [DISCONNECT] ClientID={client_id} | rc={reason_code} | "
            f"Total diterima={state['count']}",
            flush=True,
        )

    client = create_mqtt_client(client_id=client_id, clean_session=clean_session)
    client.on_connect = on_connect
    client.on_subscribe = on_subscribe
    client.on_message = on_message
    client.on_disconnect = on_disconnect

    def handle_sigint(signum: int, frame: Any) -> None:
        print(f"\n[{now_timestamp()}] [SIGINT] Menutup koneksi subscriber secara sopan...", flush=True)
        state["stop"] = True
        client.disconnect()

    signal.signal(signal.SIGINT, handle_sigint)

    print(
        f"[{now_timestamp()}] [INIT] Memulai mqtt_monitor_sub -> {args.host}:{args.port} | "
        f"Topic='{args.topic}' | QoS={args.qos} | Persistent={args.persistent} | ClientID={client_id}",
        flush=True,
    )
    client.connect(args.host, args.port, keepalive=args.keepalive)
    client.loop_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
