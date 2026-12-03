"""Benchmark kuantitatif serialisasi JSON vs CBOR vs Protocol Buffers v3 (N=10.000)."""

import json
import time

import cbor2

import telemetry_pb2


def run_benchmark(iterations: int = 10000) -> dict:
    """Jalankan benchmark ukuran byte, waktu encode (us), dan reduksi vs JSON."""
    data = {
        "node_id": "ESP32_UNIB_01",
        "timestamp": 1794212500,
        "seq": 1024,
        "temp": 29.85,
        "hum": 78.4,
        "lux": 650,
        "battery": 3.95,
        "status": "ONLINE",
    }

    t0 = time.perf_counter()
    for _ in range(iterations):
        jb = json.dumps(data).encode("utf-8")
    t_json = (time.perf_counter() - t0) / iterations * 1e6

    t0 = time.perf_counter()
    for _ in range(iterations):
        cb = cbor2.dumps(data)
    t_cbor = (time.perf_counter() - t0) / iterations * 1e6

    pkt = telemetry_pb2.TelemetryPacket(**data)
    t0 = time.perf_counter()
    for _ in range(iterations):
        pb = pkt.SerializeToString()
    t_proto = (time.perf_counter() - t0) / iterations * 1e6

    red_cbor = (1.0 - len(cb) / len(jb)) * 100.0
    red_proto = (1.0 - len(pb) / len(jb)) * 100.0

    return {
        "iterations": iterations,
        "json_bytes": len(jb),
        "json_us": t_json,
        "cbor_bytes": len(cb),
        "cbor_us": t_cbor,
        "cbor_reduction_pct": red_cbor,
        "proto_bytes": len(pb),
        "proto_us": t_proto,
        "proto_reduction_pct": red_proto,
    }


def main() -> None:
    """Cetak hasil ringkas sesuai Listing 3 dan Tabel 3.1 modul."""
    res = run_benchmark(10000)
    print(
        f"JSON={res['json_bytes']}B ({res['json_us']:.2f}us) | "
        f"CBOR={res['cbor_bytes']}B ({res['cbor_us']:.2f}us) | "
        f"Proto={res['proto_bytes']}B ({res['proto_us']:.2f}us)"
    )
    print("\nRingkasan Tabel 3.1 (N = 10.000 Iterasi):")
    print(
        f"- JSON (RFC 8259)    : {res['json_bytes']} B | "
        f"{res['json_us']:.2f} us | Reduksi: 0.0%"
    )
    print(
        f"- CBOR (RFC 8949)    : {res['cbor_bytes']} B | "
        f"{res['cbor_us']:.2f} us | Reduksi: {res['cbor_reduction_pct']:.2f}%"
    )
    print(
        f"- Protocol Buffers v3: {res['proto_bytes']} B | "
        f"{res['proto_us']:.2f} us | Reduksi: {res['proto_reduction_pct']:.2f}%"
    )


if __name__ == "__main__":
    main()
