"""Binary payload compression using Python 3.15 compression.zstd with zlib fallback."""

from __future__ import annotations

import importlib
import zlib

_MAGIC_ZSTD = b"ZSTD:"
_MAGIC_ZLIB = b"ZLIB:"


def _get_zstd_module():
    try:
        return importlib.import_module("compression.zstd")
    except Exception:
        return None


def active_codec() -> str:
    return "zstd" if _get_zstd_module() is not None else "zlib"


def compress_blob(text: str) -> bytes:
    """Compress UTF-8 text using compression.zstd (Python 3.15+) or stdlib zlib."""
    raw = text.encode("utf-8", errors="replace")
    zstd = _get_zstd_module()
    if zstd is not None and hasattr(zstd, "compress"):
        return _MAGIC_ZSTD + zstd.compress(raw)
    return _MAGIC_ZLIB + zlib.compress(raw, level=6)


def decompress_blob(payload: bytes) -> str:
    """Decompress payload produced by compress_blob back to UTF-8 text."""
    if payload.startswith(_MAGIC_ZSTD):
        zstd = _get_zstd_module()
        if zstd is None or not hasattr(zstd, "decompress"):
            raise RuntimeError("zstd payload cannot be decompressed without compression.zstd")
        return zstd.decompress(payload[len(_MAGIC_ZSTD) :]).decode("utf-8", errors="replace")
    if payload.startswith(_MAGIC_ZLIB):
        return zlib.decompress(payload[len(_MAGIC_ZLIB) :]).decode("utf-8", errors="replace")
    # Legacy raw zlib fallback
    try:
        return zlib.decompress(payload).decode("utf-8", errors="replace")
    except Exception:
        return payload.decode("utf-8", errors="replace")
