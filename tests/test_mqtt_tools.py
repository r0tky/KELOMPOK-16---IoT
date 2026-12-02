"""Automated tests for Python MQTT Lab-4 tools (protocol handshake, wildcards, persistent session, crash LWT)."""

from __future__ import annotations

import json
import socket
import struct
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

import paho.mqtt.client as mqtt

ROOT = Path(__file__).resolve().parent.parent
PYTHON_TOOLS = ROOT / "python_tools"
sys.path.insert(0, str(PYTHON_TOOLS))

import mqtt_common
import mqtt_device_sim
import mqtt_monitor_sub


def _encode_varint(value: int) -> bytes:
    out = bytearray()
    while True:
        encoded = value % 128
        value //= 128
        if value > 0:
            encoded |= 0x80
        out.append(encoded)
        if value == 0:
            break
    return bytes(out)


def _decode_remaining_length(sock: socket.socket) -> int:
    multiplier = 1
    value = 0
    while True:
        b = sock.recv(1)
        if not b:
            raise EOFError("Socket closed while reading remaining length")
        byte = b[0]
        value += (byte & 127) * multiplier
        if (byte & 128) == 0:
            return value
        multiplier *= 128


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("Socket closed")
        buf.extend(chunk)
    return bytes(buf)


def _read_utf8(buf: bytes, offset: int) -> tuple[str, int]:
    (length,) = struct.unpack("!H", buf[offset : offset + 2])
    offset += 2
    return buf[offset : offset + length].decode("utf-8"), offset + length


class MiniMqttTestBroker:
    """Minimal in-process MQTT v3.1.1 broker for verifying wire packets in automated tests."""

    def __init__(self, session_present: bool = False, queued_publish: tuple[str, bytes, int, bool] | None = None):
        self.session_present = session_present
        self.queued_publish = queued_publish
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.port = self.sock.getsockname()[1]
        self.packets: list[str] = []
        self.connect_info: dict[str, object] = {}
        self.published: list[tuple[str, bytes, int, bool]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        self.sock.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

    def _handle_client(self, conn: socket.socket) -> None:
        conn.settimeout(2.0)
        try:
            while not self._stop.is_set():
                first = conn.recv(1)
                if not first:
                    break
                header = first[0]
                pkt_type = (header >> 4) & 0x0F
                flags = header & 0x0F
                rem_len = _decode_remaining_length(conn)
                body = _recv_exact(conn, rem_len) if rem_len > 0 else b""

                if pkt_type == 1:  # CONNECT
                    self.packets.append("CONNECT")
                    proto, off = _read_utf8(body, 0)
                    proto_lvl = body[off]
                    conn_flags = body[off + 1]
                    (keepalive,) = struct.unpack("!H", body[off + 2 : off + 4])
                    off += 4
                    client_id, off = _read_utf8(body, off)
                    will_flag = bool(conn_flags & 0x04)
                    will_qos = (conn_flags >> 3) & 0x03
                    will_retain = bool(conn_flags & 0x20)
                    clean_session = bool(conn_flags & 0x02)
                    will_topic = None
                    will_msg = None
                    if will_flag:
                        will_topic, off = _read_utf8(body, off)
                        will_msg, off = _read_utf8(body, off)
                    self.connect_info = {
                        "proto": proto,
                        "proto_lvl": proto_lvl,
                        "keepalive": keepalive,
                        "client_id": client_id,
                        "clean_session": clean_session,
                        "will_flag": will_flag,
                        "will_qos": will_qos,
                        "will_retain": will_retain,
                        "will_topic": will_topic,
                        "will_msg": will_msg,
                    }
                    sp = 0x01 if (self.session_present and not clean_session) else 0x00
                    conn.sendall(bytes([0x20, 0x02, sp, 0x00]))
                    self.packets.append("CONNACK")

                elif pkt_type == 3:  # PUBLISH
                    self.packets.append("PUBLISH")
                    qos = (flags >> 1) & 0x03
                    retain = bool(flags & 0x01)
                    topic, off = _read_utf8(body, 0)
                    pkt_id = None
                    if qos > 0:
                        (pkt_id,) = struct.unpack("!H", body[off : off + 2])
                        off += 2
                    payload = body[off:]
                    self.published.append((topic, payload, qos, retain))
                    if qos == 1 and pkt_id is not None:
                        conn.sendall(struct.pack("!BBH", 0x40, 2, pkt_id))
                        self.packets.append("PUBACK")
                    elif qos == 2 and pkt_id is not None:
                        conn.sendall(struct.pack("!BBH", 0x50, 2, pkt_id))
                        self.packets.append("PUBREC")

                elif pkt_type == 6:  # PUBREL
                    self.packets.append("PUBREL")
                    (pkt_id,) = struct.unpack("!H", body[:2])
                    conn.sendall(struct.pack("!BBH", 0x70, 2, pkt_id))
                    self.packets.append("PUBCOMP")

                elif pkt_type == 8:  # SUBSCRIBE
                    self.packets.append("SUBSCRIBE")
                    (pkt_id,) = struct.unpack("!H", body[:2])
                    sub_topic, off = _read_utf8(body, 2)
                    req_qos = body[off]
                    conn.sendall(struct.pack("!BBHB", 0x90, 3, pkt_id, req_qos))
                    self.packets.append("SUBACK")
                    if self.queued_publish is not None:
                        q_topic, q_payload, q_qos, q_retain = self.queued_publish
                        self.queued_publish = None
                        t_bytes = q_topic.encode("utf-8")
                        var_hdr = struct.pack("!H", len(t_bytes)) + t_bytes
                        if q_qos > 0:
                            var_hdr += struct.pack("!H", 1)
                        p_flags = (q_qos << 1) | (1 if q_retain else 0)
                        rem = var_hdr + q_payload
                        pkt = bytes([0x30 | p_flags]) + _encode_varint(len(rem)) + rem
                        conn.sendall(pkt)

                elif pkt_type == 4:
                    self.packets.append("PUBACK_CLIENT")

                elif pkt_type == 12:  # PINGREQ
                    self.packets.append("PINGREQ")
                    conn.sendall(bytes([0xD0, 0x00]))

                elif pkt_type == 14:  # DISCONNECT
                    self.packets.append("DISCONNECT")
                    break
        except (EOFError, OSError):
            pass
        finally:
            conn.close()

    def close(self) -> None:
        self._stop.set()
        self.sock.close()


class TestMqttTools(unittest.TestCase):
    def test_config_and_topic_hierarchy(self) -> None:
        cfg = mqtt_common.load_config()
        topics = mqtt_common.build_topics(cfg, group_id="kel01", project_id="smart-farm", node_id="esp32-01")
        self.assertEqual(topics.telemetry, "unib/kel01/smart-farm/esp32-01/telemetry")
        self.assertEqual(topics.status, "unib/kel01/smart-farm/esp32-01/status")
        self.assertEqual(topics.cmd_pump, "unib/kel01/smart-farm/esp32-01/cmd/pump")
        self.assertEqual(topics.alert, "unib/kel01/smart-farm/esp32-01/alert")
        self.assertEqual(topics.wildcard_all, "unib/kel01/smart-farm/#")
        self.assertEqual(topics.wildcard_single_level_telemetry, "unib/kel01/smart-farm/+/telemetry")

    def test_wildcard_matching_rules(self) -> None:
        self.assertTrue(mqtt.topic_matches_sub("unib/kel01/lab04/+/telemetry", "unib/kel01/lab04/esp32-01/telemetry"))
        self.assertFalse(mqtt.topic_matches_sub("unib/kel01/lab04/+/telemetry", "unib/kel01/lab04/esp32-01/cmd/pump"))
        self.assertTrue(mqtt.topic_matches_sub("unib/kel01/lab04/#", "unib/kel01/lab04/esp32-01/cmd/pump"))
        self.assertTrue(mqtt.topic_matches_sub("unib/kel01/lab04/#", "unib/kel01/lab04/esp32-01/alert"))

    def test_format_message_log_flags_retained_and_lwt(self) -> None:
        lwt_json = json.dumps({"node_id": "sim-node-01", "status": "offline", "reason": "lwt_unexpected_disconnect"})
        out = mqtt_monitor_sub.format_message_log("unib/g1/p1/sim-node-01/status", 1, True, lwt_json, 1)
        self.assertIn("[RETAINED]", out)
        self.assertIn("[LWT TERDETEKSI", out)

        live_out = mqtt_monitor_sub.format_message_log("unib/g1/p1/sim-node-01/telemetry", 0, False, "{}", 2)
        self.assertIn("[LIVE]", live_out)
        self.assertNotIn("[LWT TERDETEKSI", live_out)

    def test_qos0_no_puback_and_qos1_puback(self) -> None:
        # QoS 0 telemetry (note: initial ONLINE status always uses QoS 1 per spec)
        broker_q0 = MiniMqttTestBroker()
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(PYTHON_TOOLS / "mqtt_device_sim.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker_q0.port),
                    "--qos",
                    "0",
                    "--count",
                    "1",
                    "--interval",
                    "0.1",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            telemetry_msgs = [p for p in broker_q0.published if p[0].endswith("/telemetry")]
            self.assertEqual(len(telemetry_msgs), 1)
            self.assertEqual(telemetry_msgs[0][2], 0)
            self.assertNotIn("PUBREC", broker_q0.packets)
            # Only 1 PUBACK (from ONLINE status QoS 1), zero PUBACK from telemetry QoS 0
            self.assertEqual(broker_q0.packets.count("PUBACK"), 1)
        finally:
            broker_q0.close()

        # QoS 1 telemetry -> 2 PUBACKs (status + telemetry)
        broker_q1 = MiniMqttTestBroker()
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(PYTHON_TOOLS / "mqtt_device_sim.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker_q1.port),
                    "--qos",
                    "1",
                    "--count",
                    "1",
                    "--interval",
                    "0.1",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertEqual(broker_q1.packets.count("PUBACK"), 2)
        finally:
            broker_q1.close()

    def test_clear_retained_sends_empty_retained_payload(self) -> None:
        broker = MiniMqttTestBroker()
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(PYTHON_TOOLS / "mqtt_device_sim.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker.port),
                    "--clear-retained",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            status_msgs = [p for p in broker.published if p[0].endswith("/status")]
            self.assertEqual(len(status_msgs), 1)
            self.assertEqual(status_msgs[0][1], b"")
            self.assertEqual(status_msgs[0][3], True)
        finally:
            broker.close()

    def test_qos2_handshake_and_clean_disconnect(self) -> None:
        broker = MiniMqttTestBroker()
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(PYTHON_TOOLS / "mqtt_device_sim.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker.port),
                    "--qos",
                    "2",
                    "--keepalive",
                    "10",
                    "--count",
                    "1",
                    "--interval",
                    "0.1",
                    "--soil",
                    "25.5",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertIn("PUBREC", broker.packets)
            self.assertIn("PUBREL", broker.packets)
            self.assertIn("PUBCOMP", broker.packets)
            self.assertIn("DISCONNECT", broker.packets)
            self.assertEqual(broker.connect_info["will_flag"], True)
            self.assertEqual(broker.connect_info["will_qos"], 1)
            self.assertEqual(broker.connect_info["will_retain"], True)
            self.assertEqual(broker.connect_info["keepalive"], 10)
            telemetry_msgs = [p for p in broker.published if p[0].endswith("/telemetry")]
            self.assertEqual(len(telemetry_msgs), 1)
            self.assertEqual(telemetry_msgs[0][2], 2)  # QoS 2
            self.assertEqual(json.loads(telemetry_msgs[0][1].decode())["soil_moisture_pct"], 25.5)
        finally:
            broker.close()

    def test_crash_after_exits_without_disconnect_packet(self) -> None:
        broker = MiniMqttTestBroker()
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(PYTHON_TOOLS / "mqtt_device_sim.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker.port),
                    "--qos",
                    "1",
                    "--keepalive",
                    "10",
                    "--crash-after",
                    "0.6",
                    "--interval",
                    "0.2",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 1)
            self.assertIn("[CRASH-TEST]", proc.stdout)
            self.assertNotIn("DISCONNECT", broker.packets)
            self.assertIn("PUBACK", broker.packets)
        finally:
            broker.close()

    def test_persistent_subscriber_receives_session_present_and_queued_msg(self) -> None:
        queued = (
            "unib/ganti-group-id/lab04-irigasi/sim-node-01/telemetry",
            b'{"seq":1,"queued":true}',
            1,
            False,
        )
        broker = MiniMqttTestBroker(session_present=True, queued_publish=queued)
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(PYTHON_TOOLS / "mqtt_monitor_sub.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(broker.port),
                    "--persistent",
                    "--client-id",
                    "tim01-sub",
                    "--qos",
                    "1",
                    "--max-messages",
                    "1",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            self.assertEqual(broker.connect_info["client_id"], "tim01-sub")
            self.assertEqual(broker.connect_info["clean_session"], False)
            self.assertIn("SessionPresent=True", proc.stdout)
            self.assertIn('{"seq":1,"queued":true}', proc.stdout)
        finally:
            broker.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
