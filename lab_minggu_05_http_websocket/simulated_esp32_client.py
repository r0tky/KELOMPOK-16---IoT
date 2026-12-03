from __future__ import annotations

import argparse
import asyncio
import json
import random
import time

import httpx
import websockets


async def receive_commands(
    ws: websockets.ClientConnection,
    state: dict[str, str],
) -> None:
    """Listen for ACTUATOR_CMD messages from FastAPI and reply with ACK."""
    async for raw_msg in ws:
        try:
            msg = json.loads(raw_msg)
        except json.JSONDecodeError:
            continue

        if msg.get("type") == "ACTUATOR_CMD":
            new_state = msg.get("pump_state", "OFF")
            source = msg.get("source", "SERVER")
            if new_state in ("ON", "OFF"):
                state["pump_state"] = new_state

            ack_payload = {
                "type": "ACK",
                "node_id": msg.get("node_id", state["node_id"]),
                "pump_state": state["pump_state"],
                "source": source,
                "server_ts_ms": msg.get("server_ts_ms"),
                "client_ts_ms": msg.get("client_ts_ms"),
            }
            await ws.send(json.dumps(ack_payload, separators=(",", ":")))
            print(
                f"[WS-PUSH] Terima ACTUATOR_CMD pump_state={state['pump_state']} "
                f"source={source} -> ACK terkirim",
                flush=True,
            )


async def send_telemetry_loop(
    ws: websockets.ClientConnection,
    http_client: httpx.AsyncClient,
    base_http_url: str,
    state: dict[str, str],
    interval: float,
    duration: float,
    flood_seq: int | None,
) -> None:
    """Send odd seq via HTTP POST and even seq via WebSocket frame."""
    start = time.monotonic()
    seq = 1

    while True:
        if duration > 0 and (time.monotonic() - start) >= duration:
            break

        temp_c = round(random.uniform(27.0, 32.5), 2)
        hum_pct = round(random.uniform(62.0, 82.0), 2)
        if flood_seq is not None and seq == flood_seq:
            water_level_cm = 165.4
        else:
            water_level_cm = round(random.uniform(45.0, 115.0), 2)

        payload = {
            "node_id": state["node_id"],
            "seq": seq,
            "temp_c": temp_c,
            "hum_pct": hum_pct,
            "water_level_cm": water_level_cm,
            "pump_state": state["pump_state"],
        }
        body = json.dumps(payload, separators=(",", ":"))

        if seq % 2 == 1:
            t0 = time.perf_counter()
            resp = await http_client.post(
                f"{base_http_url}/api/v1/telemetry",
                content=body,
                headers={"Content-Type": "application/json"},
                timeout=3.0,
            )
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            print(
                f"[HTTP POST #{seq}] Kode={resp.status_code} "
                f"Payload={len(body.encode('utf-8'))} B "
                f"RTT={elapsed_ms:.2f} ms Resp={resp.text}",
                flush=True,
            )
        else:
            await ws.send(body)
            print(
                f"[WS FRAME #{seq}] Payload={len(body.encode('utf-8'))} B "
                f"Data={body}",
                flush=True,
            )

        seq += 1
        await asyncio.sleep(interval)


async def run_client(
    host: str,
    port: int,
    node_id: str,
    interval: float,
    duration: float,
    flood_seq: int | None,
) -> None:
    base_http_url = f"http://{host}:{port}"
    ws_url = f"ws://{host}:{port}/ws/device/{node_id}"
    state = {"node_id": node_id, "pump_state": "OFF"}

    print(f"Menghubungkan simulator {node_id} ke {ws_url} ...", flush=True)
    async with httpx.AsyncClient() as http_client:
        async with websockets.connect(
            ws_url, ping_interval=15, ping_timeout=5, compression=None
        ) as ws:
            print("WebSocket terhubung (101 Switching Protocols).", flush=True)
            recv_task = asyncio.create_task(receive_commands(ws, state))
            send_task = asyncio.create_task(
                send_telemetry_loop(
                    ws=ws,
                    http_client=http_client,
                    base_http_url=base_http_url,
                    state=state,
                    interval=interval,
                    duration=duration,
                    flood_seq=flood_seq,
                )
            )
            try:
                await send_task
            finally:
                recv_task.cancel()
                await asyncio.gather(recv_task, return_exceptions=True)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Simulator Klien ESP32 Hibrida (HTTP POST ganjil + WebSocket genap)"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--node-id", default="esp32-bengkulu-01")
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument(
        "--duration",
        type=float,
        default=30.0,
        help="Durasi simulasi dalam detik (0 = berjalan terus sampai Ctrl+C)",
    )
    parser.add_argument(
        "--flood-seq",
        type=int,
        default=None,
        help="Nomor seq untuk menyimulasikan tinggi muka air >= 150 cm (AUTO_FLOOD_GUARD)",
    )
    args = parser.parse_args()

    try:
        asyncio.run(
            run_client(
                host=args.host,
                port=args.port,
                node_id=args.node_id,
                interval=args.interval,
                duration=args.duration,
                flood_seq=args.flood_seq,
            )
        )
    except KeyboardInterrupt:
        print("\nSimulator dihentikan oleh pengguna.")


if __name__ == "__main__":
    main()

