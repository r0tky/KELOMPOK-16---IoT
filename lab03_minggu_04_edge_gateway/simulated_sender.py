"""Simulator pengirim data serial ESP32 (UART 115200 baud, JSON + newline).

Mendukung mode TCP loopback (Windows, macOS, Docker) dan mode pseudo-terminal
pty (Linux/macOS) dengan format payload JSON identik firmware ESP32.
"""

import argparse
import json
import math
import os
import signal
import socket
import sys
import threading
import time
from typing import Optional

_RUNNING = True


def _handle_signal(signum, frame) -> None:  # noqa: ARG001
    global _RUNNING
    _RUNNING = False


def build_esp32_payload(tick: int, node_id: str = "ESP32_UNIB_01") -> dict:
    """Bangkitkan payload JSON identik dengan firmware esp32_sender_wokwi."""
    # Simulasi pembacaan ADC 12-bit (0..4095) seperti potensiometer GPIO 34
    raw_adc = int(2048 + 1400 * math.sin(tick * 0.35))
    raw_adc = max(0, min(4095, raw_adc))
    voltage = (raw_adc / 4095.0) * 3.3

    temp = round(25.0 + voltage * 4.0, 2)
    hum = round(60.0 + ((4095 - raw_adc) / 4095.0) * 30.0, 1)
    battery = round(3.6 + (voltage / 3.3) * 0.6, 2)

    return {
        "node_id": node_id,
        "timestamp": int(time.time()),
        "temp": temp,
        "hum": hum,
        "battery": battery,
    }


def run_tcp_sender(
    host: str,
    port: int,
    interval: float,
    node_id: str,
    max_packets: Optional[int],
    partial_first: bool,
    stop_event: Optional[threading.Event] = None,
) -> None:
    """Jalankan server TCP loopback yang kompatibel dengan pyserial socket://."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((host, port))
    server.listen(5)
    server.settimeout(0.5)

    def _active() -> bool:
        return _RUNNING and (stop_event is None or not stop_event.is_set())

    display_host = "127.0.0.1" if host == "0.0.0.0" else host
    print(
        f"[SIM] TCP Serial Simulator aktif di socket://{display_host}:{port} "
        f"(bind {host}:{port}, interval={interval}s)",
        flush=True,
    )

    tick = 0
    sent_total = 0
    try:
        while _active():
            if max_packets is not None and sent_total >= max_packets:
                break
            try:
                conn, addr = server.accept()
            except socket.timeout:
                continue

            print(f"[SIM] Gateway terhubung dari {addr[0]}:{addr[1]}", flush=True)
            with conn:
                conn.settimeout(0.5)
                if partial_first and tick == 0:
                    # Simulasi potongan frame awal sebelum baris penuh (uji JSONDecodeError)
                    conn.sendall(b'28.5,"hum":74.2}\r\n')

                while _active():
                    if max_packets is not None and sent_total >= max_packets:
                        break
                    payload = build_esp32_payload(tick, node_id=node_id)
                    frame = (json.dumps(payload) + "\r\n").encode("utf-8")
                    try:
                        conn.sendall(frame)
                        tick += 1
                        sent_total += 1
                        print(f"[SIM] TX #{sent_total}: {frame.decode().strip()}", flush=True)
                    except OSError as exc:
                        print(f"[SIM] Koneksi gateway terputus: {exc}", flush=True)
                        break

                    # Tidur bertahap agar responsif terhadap SIGTERM/SIGINT
                    slept = 0.0
                    while _active() and slept < interval:
                        step = min(0.1, interval - slept)
                        time.sleep(step)
                        slept += step
    finally:
        server.close()
        print("[SIM] TCP Serial Simulator berhenti.", flush=True)


def run_pty_sender(
    interval: float,
    node_id: str,
    max_packets: Optional[int],
    partial_first: bool,
) -> None:
    """Jalankan virtual serial pseudo-terminal (pty) pada Linux/macOS."""
    if os.name != "posix":
        raise RuntimeError("Mode pty hanya didukung pada sistem POSIX (Linux/macOS).")

    import pty  # pylint: disable=import-outside-toplevel

    master_fd, slave_fd = pty.openpty()
    slave_name = os.ttyname(slave_fd)
    print(
        f"[SIM] PTY Serial Simulator aktif di {slave_name} (interval={interval}s)",
        flush=True,
    )

    tick = 0
    sent_total = 0
    try:
        if partial_first:
            os.write(master_fd, b'28.5,"hum":74.2}\r\n')

        while _RUNNING:
            if max_packets is not None and sent_total >= max_packets:
                break
            payload = build_esp32_payload(tick, node_id=node_id)
            frame = (json.dumps(payload) + "\r\n").encode("utf-8")
            os.write(master_fd, frame)
            tick += 1
            sent_total += 1
            print(f"[SIM] TX #{sent_total}: {frame.decode().strip()}", flush=True)
            time.sleep(interval)
    finally:
        os.close(master_fd)
        os.close(slave_fd)
        print("[SIM] PTY Serial Simulator berhenti.", flush=True)


def parse_args(argv=None) -> argparse.Namespace:
    """Parse argumen CLI simulator."""
    parser = argparse.ArgumentParser(
        description="Simulator pengirim serial ESP32 (UART 115200 baud JSON)"
    )
    parser.add_argument(
        "--mode",
        choices=["auto", "tcp", "pty"],
        default=os.getenv("SIM_MODE", "auto"),
        help="Mode port virtual: auto (pty di POSIX jika interaktif, selainnya tcp), tcp, atau pty.",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("SIM_HOST", "0.0.0.0"),
        help="Alamat bind TCP simulator (default: 0.0.0.0).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("SIM_PORT", "5000")),
        help="Port TCP simulator (default: 5000).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=float(os.getenv("SIM_INTERVAL", "2.0")),
        help="Interval pengiriman data dalam detik (default: 2.0 sesuai ESP32).",
    )
    parser.add_argument(
        "--node-id",
        default=os.getenv("SIM_NODE_ID", "ESP32_UNIB_01"),
        help="Identitas node_id pada payload JSON.",
    )
    parser.add_argument(
        "--max-packets",
        type=int,
        default=None,
        help="Batas jumlah paket untuk pengujian (opsional).",
    )
    parser.add_argument(
        "--partial-first",
        action="store_true",
        help="Kirim potongan frame korup di awal untuk menguji penanganan JSONDecodeError.",
    )
    return parser.parse_args(argv)


def main() -> None:
    """Entry point simulator pengirim serial."""
    signal.signal(signal.SIGINT, _handle_signal)
    signal.signal(signal.SIGTERM, _handle_signal)

    args = parse_args()
    mode = args.mode
    if mode == "auto":
        mode = "tcp" if (os.name != "posix" or os.getenv("CONTAINER_MODE") == "1") else "pty"

    if mode == "pty":
        run_pty_sender(
            interval=args.interval,
            node_id=args.node_id,
            max_packets=args.max_packets,
            partial_first=args.partial_first,
        )
    else:
        run_tcp_sender(
            host=args.host,
            port=args.port,
            interval=args.interval,
            node_id=args.node_id,
            max_packets=args.max_packets,
            partial_first=args.partial_first,
        )


if __name__ == "__main__":
    main()
