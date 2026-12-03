"""Live end-to-end verification & wire-level packet capture for Lab-3.

Starts Uvicorn locally, routes traffic through a loopback TCP capture proxy,
captures HTTP 101, HTTP POST, WebSocket Text Frames, WS-PUSH + ACK, and C6
features, writes a Wireshark-compatible PCAP file, and prints real metrics.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import socket
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx
import uvicorn
import websockets

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
CAPTURE_DIR = ROOT_DIR / "captures"
CAPTURE_DIR.mkdir(parents=True, exist_ok=True)
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import main as backend_main  # noqa: E402


@dataclass
class CapturedSegment:
    ts: float
    direction: str  # "C->S" or "S->C"
    src_port: int
    dst_port: int
    data: bytes


class TcpCaptureProxy:
    def __init__(self, target_host: str, target_port: int, listen_port: int) -> None:
        self.target_host = target_host
        self.target_port = target_port
        self.listen_port = listen_port
        self.segments: list[CapturedSegment] = []
        self._server: asyncio.AbstractServer | None = None
        self._writers: list[asyncio.StreamWriter] = []

    async def _pipe(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        direction: str,
        src_port: int,
        dst_port: int,
    ) -> None:
        try:
            while True:
                chunk = await reader.read(65536)
                if not chunk:
                    break
                self.segments.append(
                    CapturedSegment(
                        ts=time.time(),
                        direction=direction,
                        src_port=src_port,
                        dst_port=dst_port,
                        data=chunk,
                    )
                )
                writer.write(chunk)
                await writer.drain()
        except Exception:
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def _handle_client(
        self,
        client_reader: asyncio.StreamReader,
        client_writer: asyncio.StreamWriter,
    ) -> None:
        peer = client_writer.get_extra_info("peername")
        client_port = int(peer[1]) if peer else 50000
        srv_reader, srv_writer = await asyncio.open_connection(self.target_host, self.target_port)
        self._writers.extend([client_writer, srv_writer])
        await asyncio.gather(
            self._pipe(client_reader, srv_writer, "C->S", client_port, 8000),
            self._pipe(srv_reader, client_writer, "S->C", 8000, client_port),
        )

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle_client, "127.0.0.1", self.listen_port)

    async def stop(self) -> None:
        for w in self._writers:
            try:
                w.close()
            except Exception:
                pass
        self._writers.clear()
        if self._server is not None:
            self._server.close()
            self._server = None


def ipv4_checksum(header: bytes) -> int:
    if len(header) % 2 == 1:
        header += b"\x00"
    total = sum(struct.unpack("!%dH" % (len(header) // 2), header))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (~total) & 0xFFFF


def write_pcap(segments: list[CapturedSegment], out_path: Path) -> None:
    """Write captured segments as Ethernet+IPv4+TCP packets in standard PCAP format."""
    global_header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    seq_tracker: dict[tuple[int, int], int] = {}
    packets: list[bytes] = [global_header]

    for seg in segments:
        key = (seg.src_port, seg.dst_port)
        rev_key = (seg.dst_port, seg.src_port)
        seq_num = seq_tracker.get(key, 1000)
        ack_num = seq_tracker.get(rev_key, 1000)
        seq_tracker[key] = seq_num + len(seg.data)

        eth = b"\x00\x00\x00\x00\x00\x01\x00\x00\x00\x00\x00\x02\x08\x00"
        tcp_header = struct.pack(
            "!HHIIHHHH",
            seg.src_port,
            seg.dst_port,
            seq_num,
            ack_num,
            (5 << 12) | 0x018,  # PSH + ACK
            65535,
            0,
            0,
        )
        total_len = 20 + len(tcp_header) + len(seg.data)
        ip_no_csum = struct.pack(
            "!BBHHHBBH4s4s",
            0x45,
            0,
            total_len,
            1,
            0x4000,
            64,
            6,
            0,
            socket.inet_aton("127.0.0.1"),
            socket.inet_aton("127.0.0.1"),
        )
        csum = ipv4_checksum(ip_no_csum)
        ip_header = ip_no_csum[:10] + struct.pack("!H", csum) + ip_no_csum[12:]
        frame = eth + ip_header + tcp_header + seg.data

        ts_sec = int(seg.ts)
        ts_usec = int((seg.ts - ts_sec) * 1_000_000)
        rec_header = struct.pack("<IIII", ts_sec, ts_usec, len(frame), len(frame))
        packets.append(rec_header + frame)

    out_path.write_bytes(b"".join(packets))


def parse_ws_frame(raw: bytes) -> dict[str, Any]:
    """Parse a single RFC 6455 WebSocket frame header and payload."""
    b0, b1 = raw[0], raw[1]
    fin = bool(b0 & 0x80)
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    length_code = b1 & 0x7F
    idx = 2
    if length_code == 126:
        payload_len = struct.unpack("!H", raw[idx : idx + 2])[0]
        idx += 2
    elif length_code == 127:
        payload_len = struct.unpack("!Q", raw[idx : idx + 8])[0]
        idx += 8
    else:
        payload_len = length_code

    mask_key = raw[idx : idx + 4] if masked else b""
    if masked:
        idx += 4

    header_len = idx
    payload_bytes = raw[idx : idx + payload_len]
    if masked:
        unmasked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload_bytes))
    else:
        unmasked = payload_bytes

    return {
        "fin": fin,
        "opcode": opcode,
        "masked": masked,
        "ws_header_bytes": header_len,
        "payload_bytes": payload_len,
        "ws_frame_bytes": header_len + payload_len,
        "eth_ip_tcp_frame_bytes": 14 + 20 + 20 + header_len + payload_len,
        "payload_text": unmasked.decode("utf-8", errors="replace"),
    }


def wait_for_port(host: str, port: int, timeout: float = 10.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError(f"Server did not open {host}:{port} within {timeout}s")


async def run_verification() -> None:
    uvicorn_port = 18000
    proxy_port = 18080

    config = uvicorn.Config(
        backend_main.app,
        host="127.0.0.1",
        port=uvicorn_port,
        log_level="warning",
        timeout_graceful_shutdown=1,
    )
    server = uvicorn.Server(config)
    server_task = asyncio.create_task(server.serve())
    proxy = TcpCaptureProxy("127.0.0.1", uvicorn_port, proxy_port)

    try:
        while not server.started:
            await asyncio.sleep(0.05)
        print("[1/5] Uvicorn server started.", flush=True)
        await proxy.start()
        print("[2/5] TCP capture proxy started.", flush=True)

        base_http = f"http://127.0.0.1:{proxy_port}"
        ws_device_url = f"ws://127.0.0.1:{proxy_port}/ws/device/esp32-bengkulu-01"
        ws_dash_url = f"ws://127.0.0.1:{proxy_port}/ws/dashboard"

        results: dict[str, Any] = {}

        async with httpx.AsyncClient() as http:
            # 1) Swagger & Validation tests (201 vs 422)
            valid_payload = {
                "node_id": "esp32-bengkulu-01",
                "seq": 1,
                "temp_c": 29.85,
                "hum_pct": 74.2,
                "water_level_cm": 88.5,
                "pump_state": "OFF",
            }
            r_201 = await http.post(f"{base_http}/api/v1/telemetry", json=valid_payload)
            invalid_payload = dict(valid_payload)
            invalid_payload["temp_c"] = -99.0
            r_422 = await http.post(f"{base_http}/api/v1/telemetry", json=invalid_payload)

            results["http_201"] = {"status": r_201.status_code, "body": r_201.json()}
            results["http_422"] = {"status": r_422.status_code, "body": r_422.json()}

            # 2) Connect device WS + dashboard WS and run odd HTTP / even WS + WS-PUSH
            async with websockets.connect(ws_dash_url, compression=None) as dash_ws:
                _init = await dash_ws.recv()
                async with websockets.connect(ws_device_url, compression=None) as dev_ws:
                    _status = await dash_ws.recv()

                    # Send seq=3 via HTTP POST (with identical schema to seq=4)
                    seq3_dict = {
                        "node_id": "esp32-bengkulu-01",
                        "seq": 3,
                        "temp_c": 30.15,
                        "hum_pct": 71.4,
                        "water_level_cm": 92.3,
                        "pump_state": "OFF",
                    }
                    seq3_json = json.dumps(seq3_dict, separators=(",", ":"))
                    r_seq3 = await http.post(
                        f"{base_http}/api/v1/telemetry",
                        content=seq3_json,
                        headers={"Content-Type": "application/json"},
                    )
                    _dash_seq3 = await dash_ws.recv()

                    # Send seq=4 via WebSocket Text Frame
                    seq4_dict = {
                        "node_id": "esp32-bengkulu-01",
                        "seq": 4,
                        "temp_c": 30.25,
                        "hum_pct": 71.8,
                        "water_level_cm": 93.1,
                        "pump_state": "OFF",
                    }
                    seq4_json = json.dumps(seq4_dict, separators=(",", ":"))
                    await dev_ws.send(seq4_json)
                    _dash_seq4 = await dash_ws.recv()

                    # 3) WS-PUSH Pump Control ("Nyalakan Pompa") & measure latency
                    t0 = time.perf_counter()
                    client_ts = time.time() * 1000.0
                    await dash_ws.send(
                        json.dumps(
                            {
                                "type": "PUMP_CMD",
                                "node_id": "esp32-bengkulu-01",
                                "pump_state": "ON",
                                "client_ts_ms": client_ts,
                            }
                        )
                    )
                    cmd_raw = await dev_ws.recv()
                    cmd_msg = json.loads(cmd_raw)
                    await dev_ws.send(
                        json.dumps(
                            {
                                "type": "ACK",
                                "node_id": "esp32-bengkulu-01",
                                "pump_state": cmd_msg["pump_state"],
                                "source": cmd_msg["source"],
                                "server_ts_ms": cmd_msg["server_ts_ms"],
                                "client_ts_ms": cmd_msg["client_ts_ms"],
                            },
                            separators=(",", ":"),
                        )
                    )
                    ev1 = json.loads(await dash_ws.recv())
                    ev2 = json.loads(await dash_ws.recv())
                    ws_push_rtt_ms = (time.perf_counter() - t0) * 1000.0
                    ack_data = ev2["data"] if ev2["type"] == "ACK" else ev1["data"]

                    results["ws_push"] = {
                        "cmd": cmd_msg,
                        "ack": ack_data,
                        "measured_rtt_ms": round(ws_push_rtt_ms, 2),
                    }

                    # 4) C6: Auto-Flood Guard + GET /api/v1/stats
                    r_flood = await http.post(
                        f"{base_http}/api/v1/telemetry",
                        json={
                            "node_id": "esp32-bengkulu-01",
                            "seq": 5,
                            "temp_c": 28.9,
                            "hum_pct": 81.0,
                            "water_level_cm": 165.4,
                            "pump_state": "OFF",
                        },
                    )
                    flood_cmd = json.loads(await dev_ws.recv())
                    r_stats = await http.get(f"{base_http}/api/v1/stats")
                    results["c6_flood"] = {
                        "http_resp": r_flood.json(),
                        "auto_cmd": flood_cmd,
                    }
                    results["c6_stats"] = r_stats.json()

        await proxy.stop()
        pcap_path = CAPTURE_DIR / "lab03_http_ws.pcap"
        write_pcap(proxy.segments, pcap_path)

        # Analyze captured wire segments
        http_post_seg = next(
            s
            for s in proxy.segments
            if s.direction == "C->S" and s.data.startswith(b"POST /api/v1/telemetry") and b'"seq":3' in s.data
        )
        ws_upgrade_req = next(
            s
            for s in proxy.segments
            if s.direction == "C->S" and s.data.startswith(b"GET /ws/device/esp32-bengkulu-01")
        )

        # Reassemble streams per TCP direction (src_port, dst_port)
        streams: dict[tuple[int, int, str], bytearray] = {}
        for s in proxy.segments:
            key = (s.src_port, s.dst_port, s.direction)
            streams.setdefault(key, bytearray()).extend(s.data)

        # Find C->S WS frames and S->C WS frames on the device WS connection
        dev_c2s_key = next(
            k
            for k, buf in streams.items()
            if k[2] == "C->S" and buf.startswith(b"GET /ws/device/esp32-bengkulu-01")
        )
        dev_port = dev_c2s_key[0]
        dev_s2c_key = (8000, dev_port, "S->C")
        dev_s2c_bytes = bytes(streams[dev_s2c_key])
        ws_upgrade_resp_bytes = dev_s2c_bytes[: dev_s2c_bytes.find(b"\r\n\r\n") + 4]

        def extract_ws_frames(stream_bytes: bytes) -> list[dict[str, Any]]:
            hdr_end = stream_bytes.find(b"\r\n\r\n")
            if hdr_end == -1:
                return []
            pos = hdr_end + 4
            frames: list[dict[str, Any]] = []
            while pos + 2 <= len(stream_bytes):
                parsed = parse_ws_frame(stream_bytes[pos:])
                frames.append(parsed)
                pos += parsed["ws_frame_bytes"]
            return frames

        ws_c2s_frames = [f for f in extract_ws_frames(bytes(streams[dev_c2s_key])) if '"seq":4' in f["payload_text"]]
        ws_s2c_frames = [f for f in extract_ws_frames(bytes(streams[dev_s2c_key])) if "ACTUATOR_CMD" in f["payload_text"]]

        http_header_end = http_post_seg.data.find(b"\r\n\r\n") + 4
        http_app_bytes = len(http_post_seg.data)
        http_payload_bytes = len(http_post_seg.data) - http_header_end
        http_wire_frame_bytes = 14 + 20 + 20 + http_app_bytes  # Eth(14)+IP(20)+TCP(20)+HTTP

        ws_c2s = ws_c2s_frames[0]
        ws_s2c = ws_s2c_frames[0]

        # Verify RFC 6455 Sec-WebSocket-Accept derivation
        req_text = ws_upgrade_req.data.decode("utf-8", errors="replace")
        resp_text = ws_upgrade_resp_bytes.decode("utf-8", errors="replace")
        ws_key = ""
        for line in req_text.splitlines():
            if line.lower().startswith("sec-websocket-key:"):
                ws_key = line.split(":", 1)[1].strip()
        expected_accept = base64.b64encode(
            hashlib.sha1((ws_key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()
        ).decode()

        summary = {
            "pcap_file": str(pcap_path),
            "total_captured_segments": len(proxy.segments),
            "http_post_seq3": {
                "payload_json_bytes": http_payload_bytes,
                "http_header_bytes": http_header_end,
                "http_total_app_bytes": http_app_bytes,
                "wireshark_frame_bytes_eth_ip_tcp": http_wire_frame_bytes,
                "wireshark_loopback_frame_bytes": 4 + 20 + 20 + http_app_bytes,
                "overhead_app_bytes": http_header_end,
            },
            "ws_frame_seq4_client_to_server": ws_c2s,
            "ws_frame_cmd_server_to_client": ws_s2c,
            "ws_handshake": {
                "request": req_text,
                "response": resp_text,
                "sec_websocket_key": ws_key,
                "computed_sec_websocket_accept": expected_accept,
            },
            "functional_results": results,
        }

        out_json = CAPTURE_DIR / "lab03_metrics.json"
        out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print("[5/5] Verification & PCAP capture complete.", flush=True)
        print(json.dumps(summary, indent=2), flush=True)
    finally:
        await proxy.stop()
        server.should_exit = True
        await server_task


if __name__ == "__main__":
    asyncio.run(run_verification())

