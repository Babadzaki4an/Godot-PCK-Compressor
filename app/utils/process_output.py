"""Centralized decoding for subprocess output across Windows and Unix.

Subprocesses may emit UTF-8, UTF-16 (with or without a BOM), or the active
Windows OEM/ANSI code page. Keep subprocess pipes in bytes and decode them here.
"""
from __future__ import annotations

import locale
import os
import unicodedata
from functools import lru_cache


@lru_cache(maxsize=1)
def _system_encodings() -> tuple[str, ...]:
    encodings: list[str] = []
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            encodings.extend((f"cp{kernel32.GetOEMCP()}", f"cp{kernel32.GetACP()}"))
        except (AttributeError, OSError, ValueError):
            pass
    preferred = locale.getpreferredencoding(False)
    if preferred:
        encodings.append(preferred)
    # Common legacy Windows code pages, especially on Russian-language systems.
    if os.name == "nt":
        encodings.extend(("cp1251", "cp866"))
    unique: list[str] = []
    for encoding in encodings:
        normalized = encoding.lower().replace("_", "-")
        if normalized not in {item.lower().replace("_", "-") for item in unique}:
            unique.append(encoding)
    return tuple(unique)


def decode_process_output(data: bytes | bytearray | memoryview | str | None,
                          *, errors: str = "replace") -> str:
    """Decode bytes captured from a child process using detected system encodings.

    UTF BOMs are authoritative. UTF-8 is tried before legacy code pages so modern
    tools keep their output intact. Windows OEM/ANSI pages are then tried before
    Russian legacy fallbacks. The function never raises for unknown code pages.
    """
    if data is None:
        return ""
    if isinstance(data, str):
        return data
    raw = bytes(data)
    if not raw:
        return ""

    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors=errors)
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw.decode("utf-8-sig", errors=errors)

    # cmd.exe and some Windows tools emit UTF-16LE without a BOM.
    if len(raw) >= 4 and raw.count(b"\x00") > len(raw) // 5:
        for encoding in ("utf-16-le", "utf-16-be"):
            try:
                return raw.decode(encoding, errors="strict").rstrip("\x00")
            except UnicodeDecodeError:
                continue

    try:
        return raw.decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        pass

    candidates = _system_encodings() + ("cp866", "cp1251")
    seen: set[str] = set()
    decoded: list[tuple[int, str]] = []
    for encoding in candidates:
        key = encoding.lower().replace("_", "-")
        if key in seen:
            continue
        seen.add(key)
        try:
            text = raw.decode(encoding, errors="strict")
        except (UnicodeDecodeError, LookupError):
            continue
        # Several legacy Windows code pages can decode the same byte sequence.
        # Prefer natural text over a technically valid but visibly garbled decode.
        cyrillic = sum("\\u0400" <= char <= "\\u052f" for char in text)
        letters = sum(char.isalpha() for char in text)
        box_drawing = sum("\\u2500" <= char <= "\\u259f" for char in text)
        controls = sum(unicodedata.category(char) == "Cc" and char not in "\\r\\n\\t" for char in text)
        decoded.append((cyrillic * 3 + letters - box_drawing * 5 - controls * 10, text))
    if decoded:
        return max(decoded, key=lambda item: item[0])[1]

    # Last resort: retain readable text and replace only undecodable bytes.
    for encoding in candidates:
        try:
            return raw.decode(encoding, errors=errors)
        except LookupError:
            continue
    return raw.decode("utf-8", errors="replace")


def decode_process_stream_line(data: bytes | bytearray | memoryview | str | None) -> str:
    """Decode one complete line read from a subprocess pipe."""
    return decode_process_output(data).rstrip("\r\n")
