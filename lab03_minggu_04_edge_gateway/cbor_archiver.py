"""Modul pengarsipan biner CBOR (C3) untuk Edge Gateway.

Setiap rekaman JSON yang masuk dari serial dikonversi menjadi CBOR (RFC 8949)
dan ditambahkan ke berkas biner telemetry_archive.cbor sebagai CBOR Sequence
(RFC 8742) agar dapat dibaca kembali per rekaman tanpa delimiter kustom.
"""

from pathlib import Path
from typing import Any

import cbor2


def append_cbor_record(record: dict[str, Any], archive_path: str | Path) -> int:
    """Konversi rekaman dict/JSON menjadi CBOR dan tambahkan ke berkas biner."""
    path = Path(archive_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = cbor2.dumps(record)
    with path.open("ab") as fp:
        fp.write(encoded)
    return len(encoded)


def read_cbor_archive(archive_path: str | Path) -> list[dict[str, Any]]:
    """Baca seluruh rekaman dari berkas arsip CBOR Sequence."""
    path = Path(archive_path)
    if not path.exists():
        return []

    records: list[dict[str, Any]] = []
    file_size = path.stat().st_size
    with path.open("rb") as fp:
        decoder = cbor2.CBORDecoder(fp)
        while fp.tell() < file_size:
            records.append(decoder.decode())
    return records


def get_archive_stats(archive_path: str | Path) -> tuple[int, int]:
    """Kembalikan tuple (jumlah_rekaman, ukuran_berkas_byte)."""
    path = Path(archive_path)
    if not path.exists():
        return 0, 0
    size_bytes = path.stat().st_size
    count = len(read_cbor_archive(path))
    return count, size_bytes
