"""Modul Offline Store-and-Forward berbasis SQLite (C6) untuk Edge Gateway.

Menyimpan payload biner Protocol Buffers ke tabel:
    pending_telemetry (id, payload_proto, created_at)
saat broker pusat terputus, lalu mengirimkannya secara FIFO dan menghapusnya
setelah sukses terkirim saat jaringan pulih.
"""

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Callable, Optional


class OfflineStoreAndForward:
    """Antrean persisten SQLite berbasis FIFO untuk payload Protobuf."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pending_telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                payload_proto BLOB NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self._conn.commit()

    def enqueue(
        self, payload_proto: bytes, created_at: Optional[str] = None
    ) -> int:
        """Simpan payload Protobuf ke pending_telemetry dan kembalikan ID baris."""
        ts = created_at or datetime.now(timezone.utc).isoformat()
        cur = self._conn.execute(
            "INSERT INTO pending_telemetry (payload_proto, created_at) VALUES (?, ?)",
            (sqlite3.Binary(payload_proto), ts),
        )
        self._conn.commit()
        return int(cur.lastrowid)

    def pending_count(self) -> int:
        """Hitung jumlah rekaman yang masih tertunda di SQLite."""
        cur = self._conn.execute("SELECT COUNT(*) FROM pending_telemetry")
        row = cur.fetchone()
        return int(row[0]) if row else 0

    def flush_fifo(
        self,
        sender_fn: Callable[[bytes], bool],
        batch_limit: Optional[int] = None,
    ) -> int:
        """Kirim rekaman tertunda secara FIFO dan hapus yang berhasil terkirim."""
        query = "SELECT id, payload_proto FROM pending_telemetry ORDER BY id ASC"
        params: tuple = ()
        if batch_limit is not None:
            query += " LIMIT ?"
            params = (batch_limit,)

        rows = self._conn.execute(query, params).fetchall()
        sent_count = 0

        for row_id, blob in rows:
            payload = bytes(blob)
            try:
                ok = sender_fn(payload)
            except Exception:
                break

            if not ok:
                # Hentikan flush agar urutan FIFO tetap terjaga saat broker putus lagi
                break

            self._conn.execute(
                "DELETE FROM pending_telemetry WHERE id = ?", (row_id,)
            )
            self._conn.commit()
            sent_count += 1

        return sent_count

    def close(self) -> None:
        """Tutup koneksi SQLite."""
        self._conn.close()
