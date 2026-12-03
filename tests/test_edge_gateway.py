"""Pengujian otomatis untuk Edge Gateway Praktikum IoT Minggu ke-4."""

from pathlib import Path
import socket
import sys
import threading
import time

# Tambahkan folder lab03_minggu_04_edge_gateway ke sys.path
EDGE_DIR = Path(__file__).resolve().parents[1] / "lab03_minggu_04_edge_gateway"
if str(EDGE_DIR) not in sys.path:
    sys.path.insert(0, str(EDGE_DIR))

import benchmark_serialization  # noqa: E402
from cbor_archiver import append_cbor_record, get_archive_stats, read_cbor_archive  # noqa: E402
from config import GatewayConfig  # noqa: E402
from gateway_service import EdgeGateway, parse_telemetry_line, to_protobuf_packet  # noqa: E402
from simulated_sender import build_esp32_payload, run_tcp_sender  # noqa: E402
from store_and_forward import OfflineStoreAndForward  # noqa: E402
import telemetry_pb2  # noqa: E402


def test_parse_telemetry_line_discards_corrupt_fragment():
    """Potongan frame UART awal atau JSON korup harus dibuang tanpa crash."""
    assert parse_telemetry_line(b"") is None
    assert parse_telemetry_line(b"   \r\n") is None
    assert parse_telemetry_line(b'28.5,"hum":74.2}\r\n') is None
    assert parse_telemetry_line(b"[1, 2, 3]\r\n") is None

    valid = (
        b'{"node_id":"ESP32_UNIB_01","timestamp":12,"temp":29.5,"hum":75.0,"battery":3.95}\r\n'
    )
    parsed = parse_telemetry_line(valid)
    assert parsed is not None
    assert parsed["node_id"] == "ESP32_UNIB_01"
    assert parsed["temp"] == 29.5


def test_protobuf_roundtrip_and_benchmark():
    """Skema TelemetryPacket dan benchmark serialisasi berjalan konsisten."""
    rec = build_esp32_payload(tick=5)
    pkt = to_protobuf_packet(rec, seq=42)
    raw = pkt.SerializeToString()

    decoded = telemetry_pb2.TelemetryPacket()
    decoded.ParseFromString(raw)
    assert decoded.node_id == "ESP32_UNIB_01"
    assert decoded.seq == 42
    assert decoded.status == "ONLINE"

    res = benchmark_serialization.run_benchmark(iterations=500)
    assert res["proto_bytes"] < res["cbor_bytes"] < res["json_bytes"]
    assert res["proto_reduction_pct"] > 50.0


def test_c3_cbor_archive_20_records(tmp_path: Path):
    """C3: Konversi 20 rekaman JSON ke CBOR dan verifikasi isi serta ukuran berkas."""
    archive = tmp_path / "telemetry_archive.cbor"
    for idx in range(20):
        rec = build_esp32_payload(tick=idx)
        append_cbor_record(rec, archive)

    count, size_bytes = get_archive_stats(archive)
    decoded = read_cbor_archive(archive)

    assert count == 20
    assert len(decoded) == 20
    assert size_bytes > 0
    assert decoded[0]["node_id"] == "ESP32_UNIB_01"
    assert decoded[-1]["temp"] == build_esp32_payload(tick=19)["temp"]


def test_c6_sqlite_store_and_forward_fifo(tmp_path: Path):
    """C6: Store-and-Forward SQLite menjaga urutan FIFO dan hapus setelah sukses."""
    db_file = tmp_path / "pending_telemetry.db"
    saf = OfflineStoreAndForward(db_file)

    payloads = []
    for seq in (1, 2, 3):
        pkt = to_protobuf_packet(build_esp32_payload(seq), seq=seq)
        raw = pkt.SerializeToString()
        payloads.append(raw)
        saf.enqueue(raw)

    assert saf.pending_count() == 3

    # Simulasi broker sukses terima paket ke-1, lalu putus pada paket ke-2
    delivered_seqs = []

    def flaky_sender(blob: bytes) -> bool:
        pkt = telemetry_pb2.TelemetryPacket()
        pkt.ParseFromString(blob)
        if pkt.seq == 2 and len(delivered_seqs) == 1:
            return False
        delivered_seqs.append(pkt.seq)
        return True

    flushed_partial = saf.flush_fifo(flaky_sender)
    assert flushed_partial == 1
    assert saf.pending_count() == 2

    # Broker pulih penuh -> sisa paket 2 dan 3 terkirim FIFO lalu dihapus
    flushed_rest = saf.flush_fifo(lambda b: flaky_sender_ok(b, delivered_seqs))
    assert flushed_rest == 2
    assert saf.pending_count() == 0
    assert delivered_seqs == [1, 2, 3]
    saf.close()


def flaky_sender_ok(blob: bytes, out_list: list[int]) -> bool:
    pkt = telemetry_pb2.TelemetryPacket()
    pkt.ParseFromString(blob)
    out_list.append(pkt.seq)
    return True


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_end_to_end_tcp_simulator_to_gateway(tmp_path: Path):
    """Uji integrasi simulated_sender TCP -> EdgeGateway (buang frame awal + arsip CBOR + C6 queue)."""
    port = _free_port()
    stop_event = threading.Event()
    sim_thread = threading.Thread(
        target=run_tcp_sender,
        kwargs={
            "host": "127.0.0.1",
            "port": port,
            "interval": 0.05,
            "node_id": "ESP32_UNIB_01",
            "max_packets": None,
            "partial_first": True,
            "stop_event": stop_event,
        },
        daemon=True,
    )
    sim_thread.start()
    time.sleep(0.15)

    archive = tmp_path / "telemetry_archive.cbor"
    db_file = tmp_path / "pending_telemetry.db"
    cfg = GatewayConfig(
        serial_port=f"socket://127.0.0.1:{port}",
        baud_rate=115200,
        serial_timeout=1.0,
        reconnect_delay=0.2,
        mqtt_host="127.0.0.1",
        mqtt_port=18899,  # Port tidak aktif untuk verifikasi C6 offline queue
        cbor_archive_path=str(archive),
        sqlite_db_path=str(db_file),
    )
    gw = EdgeGateway(cfg)
    try:
        gw.run(max_records=3)
    finally:
        stop_event.set()
        sim_thread.join(timeout=2.0)

    count, _ = get_archive_stats(archive)
    assert count == 3

    saf = OfflineStoreAndForward(db_file)
    assert saf.pending_count() == 3
    saf.close()
