import argparse
import asyncio
import csv
import math
import os
import queue
import statistics
import time
import uuid

import aiocoap
import httpx
import paho.mqtt.client as mqtt

PAYLOAD_BYTES = 60
SAMPLE_PAYLOAD = b'{"s":"w01","v":123.4,"u":"cm","pad":"0123456789abcdefghijk"}'
assert len(SAMPLE_PAYLOAD) == PAYLOAD_BYTES, f"Payload must be 60 bytes, got {len(SAMPLE_PAYLOAD)}"

APP_HEADER_BYTES = {
    "HTTP POST (Close)": 185,
    "HTTP POST (Keep-Alive)": 185,
    "MQTT QoS 0": 32,
    "MQTT QoS 1": 34,
    "CoAP CON": 18,
    "CoAP NON": 18,
}


def build_seq_payload(seq: int) -> bytes:
    """Bangun payload JSON tepat 60 byte dengan nomor urut untuk korelasi MQTT."""
    prefix = f'{{"s":"w01","seq":"{seq:04d}","v":123.4,"pad":"'.encode("utf-8")
    suffix = b'"}'
    pad_len = PAYLOAD_BYTES - len(prefix) - len(suffix)
    if pad_len < 0:
        raise ValueError("Payload melebihi 60 byte")
    return prefix + (b"x" * pad_len) + suffix


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    sorted_vals = sorted(values)
    k = (len(sorted_vals) - 1) * (pct / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return round(sorted_vals[int(k)], 2)
    return round(sorted_vals[f] + (sorted_vals[c] - sorted_vals[f]) * (k - f), 2)


def summarize(protocol: str, n: int, ok: int, latencies: list[float]) -> dict[str, object]:
    mean_ms = round(statistics.mean(latencies), 2) if latencies else None
    return {
        "protocol": protocol,
        "samples": n,
        "ok": ok,
        "delivery_pct": round(ok / n * 100.0, 1),
        "mean_ms": mean_ms,
        "p50_ms": percentile(latencies, 50),
        "p95_ms": percentile(latencies, 95),
        "app_hdr_bytes": APP_HEADER_BYTES[protocol],
    }


async def bench_http(host: str, port: int, n: int, keep_alive: bool) -> dict[str, object]:
    label = "HTTP POST (Keep-Alive)" if keep_alive else "HTTP POST (Close)"
    latencies: list[float] = []
    ok = 0

    if keep_alive:
        url = f"http://{host}:{port}/sensor/water"
        async with httpx.AsyncClient(timeout=4.5) as client:
            for _ in range(n):
                t0 = time.perf_counter()
                try:
                    resp = await client.post(
                        url,
                        content=SAMPLE_PAYLOAD,
                        headers={"Content-Type": "application/json"},
                    )
                    if 200 <= resp.status_code < 300:
                        latencies.append((time.perf_counter() - t0) * 1000.0)
                        ok += 1
                except Exception:
                    pass
    else:
        url = f"http://{host}:{port}/sensor/water/close"
        for _ in range(n):
            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=4.5) as client:
                    resp = await client.post(
                        url,
                        content=SAMPLE_PAYLOAD,
                        headers={
                            "Content-Type": "application/json",
                            "Connection": "close",
                        },
                    )
                if 200 <= resp.status_code < 300:
                    latencies.append((time.perf_counter() - t0) * 1000.0)
                    ok += 1
            except Exception:
                pass

    return summarize(label, n, ok, latencies)


def bench_mqtt(host: str, port: int, n: int, qos: int) -> dict[str, object]:
    label = f"MQTT QoS {qos}"
    topic = f"unib/bench/water/{uuid.uuid4().hex[:8]}"
    inbox: queue.Queue[bytes] = queue.Queue()
    subscribed = queue.Queue()

    sub_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    pub_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

    def on_sub_connect(client, userdata, flags, reason_code, properties):
        client.subscribe(topic, qos=qos)

    def on_subscribe(client, userdata, mid, reason_code_list, properties):
        subscribed.put(True)

    def on_message(client, userdata, msg):
        inbox.put(msg.payload)

    sub_client.on_connect = on_sub_connect
    sub_client.on_subscribe = on_subscribe
    sub_client.on_message = on_message

    sub_client.connect(host, port, keepalive=60)
    pub_client.connect(host, port, keepalive=60)
    sub_client.loop_start()
    pub_client.loop_start()

    latencies: list[float] = []
    ok = 0

    try:
        subscribed.get(timeout=5.0)
        for seq in range(n):
            payload = build_seq_payload(seq)
            while not inbox.empty():
                try:
                    inbox.get_nowait()
                except queue.Empty:
                    break

            t0 = time.perf_counter()
            try:
                info = pub_client.publish(topic, payload=payload, qos=qos)
                if qos == 1:
                    info.wait_for_publish(timeout=4.5)

                deadline = t0 + 4.5
                matched = False
                while True:
                    remaining = deadline - time.perf_counter()
                    if remaining <= 0:
                        break
                    msg_payload = inbox.get(timeout=remaining)
                    if msg_payload == payload:
                        matched = True
                        break
                if matched:
                    latencies.append((time.perf_counter() - t0) * 1000.0)
                    ok += 1
            except Exception:
                pass
    finally:
        pub_client.loop_stop()
        sub_client.loop_stop()
        pub_client.disconnect()
        sub_client.disconnect()

    return summarize(label, n, ok, latencies)


async def bench_coap(host: str, port: int, n: int, confirmable: bool) -> dict[str, object]:
    label = "CoAP CON" if confirmable else "CoAP NON"
    ctx = await aiocoap.Context.create_client_context()
    mtype = aiocoap.CON if confirmable else aiocoap.NON
    latencies: list[float] = []
    ok = 0

    try:
        for _ in range(n):
            req = aiocoap.Message(
                code=aiocoap.POST,
                uri=f"coap://{host}:{port}/sensor/water",
                mtype=mtype,
                payload=SAMPLE_PAYLOAD,
                content_format=50,
            )
            t0 = time.perf_counter()
            try:
                resp = await asyncio.wait_for(ctx.request(req).response, timeout=4.5)
                if resp.code.is_successful():
                    latencies.append((time.perf_counter() - t0) * 1000.0)
                    ok += 1
            except Exception:
                pass
    finally:
        await ctx.shutdown()

    return summarize(label, n, ok, latencies)


def save_results(csv_path: str, label: str, rows: list[dict[str, object]]) -> None:
    fieldnames = [
        "label",
        "protocol",
        "samples",
        "ok",
        "delivery_pct",
        "mean_ms",
        "p50_ms",
        "p95_ms",
        "app_hdr_bytes",
    ]
    existing_rows: list[dict[str, str]] = []
    if os.path.exists(csv_path):
        with open(csv_path, "r", newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            existing_rows = [r for r in reader if r.get("label") != label]

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in existing_rows:
            writer.writerow(r)
        for r in rows:
            writer.writerow({"label": label, **r})


async def async_main(args: argparse.Namespace) -> None:
    print(f"\n=== Menjalankan Benchmark Skenario: {args.label} (N={args.samples}, Payload={PAYLOAD_BYTES} B) ===")
    results = [
        await bench_http(args.http_host, args.http_port, args.samples, keep_alive=False),
        await bench_http(args.http_host, args.http_port, args.samples, keep_alive=True),
        await asyncio.to_thread(bench_mqtt, args.mqtt_host, args.mqtt_port, args.samples, 0),
        await asyncio.to_thread(bench_mqtt, args.mqtt_host, args.mqtt_port, args.samples, 1),
        await bench_coap(args.coap_host, args.coap_port, args.samples, confirmable=True),
        await bench_coap(args.coap_host, args.coap_port, args.samples, confirmable=False),
    ]

    save_results(args.output, args.label, results)

    print(f"{'Protokol':<24} {'Sukses(%)':>10} {'Mean(ms)':>10} {'P50(ms)':>10} {'P95(ms)':>10} {'AppHdr(B)':>10}")
    print("-" * 78)
    for r in results:
        print(
            f"{str(r['protocol']):<24} "
            f"{str(r['delivery_pct']):>10} "
            f"{str(r['mean_ms']):>10} "
            f"{str(r['p50_ms']):>10} "
            f"{str(r['p95_ms']):>10} "
            f"{str(r['app_hdr_bytes']):>10}"
        )
    print(f"\nHasil tersimpan ke: {args.output}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmarking HTTP/1.1, MQTT QoS 0/1, dan CoAP CON/NON")
    parser.add_argument("--http-host", default="http-server")
    parser.add_argument("--http-port", type=int, default=8000)
    parser.add_argument("--mqtt-host", default="mosquitto")
    parser.add_argument("--mqtt-port", type=int, default=1883)
    parser.add_argument("--coap-host", default="coap-server")
    parser.add_argument("--coap-port", type=int, default=5683)
    parser.add_argument("--samples", type=int, default=30)
    parser.add_argument("--label", required=True)
    parser.add_argument("--output", default="benchmark_results.csv")
    args = parser.parse_args()

    asyncio.run(async_main(args))


if __name__ == "__main__":
    main()
