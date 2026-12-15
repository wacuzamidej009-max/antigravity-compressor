"""Generates multi-resolution Windows .ico (16..256px), PNG preview, UAC/HiDPI manifest, and PyInstaller version info (Pure-Python stdlib)."""

from __future__ import annotations

import math
import struct
import sys
import zlib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from antigravity_compressor import __version__  # noqa: E402


def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def _encode_rgba_png(width: int, height: int, rgba: bytearray) -> bytes:
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)  # filter type None
        start = y * stride
        raw.extend(rgba[start : start + stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", zlib.compress(bytes(raw), level=9))
        + _png_chunk(b"IEND", b"")
    )


def _point_in_polygon(px: float, py: float, poly: list[tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > py) != (yj > py)) and (px < (xj - xi) * (py - yi) / ((yj - yi) or 1e-9) + xi):
            inside = not inside
        j = i
    return inside


def _render_icon_rgba(size: int) -> bytearray:
    """Renders crisp anti-aliased Antigravity Commander rounded indigo-violet icon with white lightning bolt."""
    buf = bytearray(size * size * 4)
    # 2x2 supersampling for smooth edges at every resolution
    offsets = (0.25, 0.75)

    # Normalized lightning-bolt polygon (0..1 space)
    bolt = [
        (0.56, 0.17),
        (0.27, 0.54),
        (0.49, 0.54),
        (0.42, 0.84),
        (0.74, 0.45),
        (0.52, 0.45),
    ]

    rad = 0.22  # corner radius in normalized 0..1 coordinates
    margin = 0.04

    for y in range(size):
        for x in range(size):
            ar = ag = ab = aa = 0.0
            for oy in offsets:
                for ox in offsets:
                    u = (x + ox) / size
                    v = (y + oy) / size

                    # Rounded rectangle SDF
                    qx = abs(u - 0.5) - (0.5 - margin - rad)
                    qy = abs(v - 0.5) - (0.5 - margin - rad)
                    dist = math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - rad
                    if dist > 0.0:
                        continue

                    # Diagonal gradient indigo (#4f46e5) -> violet (#7c3aed) -> cyan-indigo glow
                    t = min(1.0, max(0.0, (u * 0.55 + v * 0.65)))
                    r = 79 + (124 - 79) * t
                    g = 70 + (58 - 70) * t
                    b = 229 + (237 - 229) * t

                    # Subtle top-left specular sheen
                    glow = max(0.0, 1.0 - math.hypot(u - 0.28, v - 0.22) * 1.9)
                    r = min(255.0, r + glow * 52.0)
                    g = min(255.0, g + glow * 58.0)
                    b = min(255.0, b + glow * 35.0)

                    # Subtle inner border highlight
                    if dist > -0.025:
                        r = min(255.0, r + 35.0)
                        g = min(255.0, g + 35.0)
                        b = min(255.0, b + 35.0)

                    # Soft drop shadow + crisp white lightning bolt
                    if _point_in_polygon(u - 0.015, v - 0.025, bolt):
                        r *= 0.45
                        g *= 0.45
                        b *= 0.55
                    if _point_in_polygon(u, v, bolt):
                        r, g, b = 250.0, 252.0, 255.0

                    ar += r
                    ag += g
                    ab += b
                    aa += 255.0

            idx = (y * size + x) * 4
            if aa > 0:
                samples = aa / 255.0
                buf[idx] = int(min(255, round(ar / samples)))
                buf[idx + 1] = int(min(255, round(ag / samples)))
                buf[idx + 2] = int(min(255, round(ab / samples)))
                buf[idx + 3] = int(min(255, round(aa / 4.0)))
    return buf


def build_ico(sizes: tuple[int, ...] = (16, 32, 48, 64, 128, 256)) -> tuple[bytes, bytes]:
    """Returns (ico_bytes, png_256_bytes) using PNG-compressed ICO directory entries."""
    png_images: list[tuple[int, bytes]] = []
    for sz in sizes:
        rgba = _render_icon_rgba(sz)
        png_images.append((sz, _encode_rgba_png(sz, sz, rgba)))

    header = struct.pack("<HHH", 0, 1, len(png_images))
    dir_size = 6 + 16 * len(png_images)
    offset = dir_size
    entries = bytearray()
    payload = bytearray()

    for sz, png_bytes in png_images:
        dim = 0 if sz >= 256 else sz
        entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(png_bytes),
                offset,
            )
        )
        payload.extend(png_bytes)
        offset += len(png_bytes)

    return header + bytes(entries) + bytes(payload), png_images[-1][1]


def build_windows_manifest(version: str = __version__) -> str:
    parts = (version.split(".") + ["0", "0", "0"])[:4]
    ver4 = ".".join(str(int(p)) if p.isdigit() else "0" for p in parts)
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity
      version="{ver4}"
      processorArchitecture="amd64"
      name="AntigravityCommander.Studio"
      type="win32"/>
  <description>Antigravity Commander Studio — AI Context Compressor and Auto-Router</description>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <!-- Windows 10 and Windows 11 -->
      <supportedOS Id="{{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}}"/>
    </application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
      <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
      <activeCodePage xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings">UTF-8</activeCodePage>
    </windowsSettings>
  </application>
</assembly>
"""


def build_pyinstaller_version_info(version: str = __version__) -> str:
    nums = [int(p) if p.isdigit() else 0 for p in (version.split(".") + ["0", "0", "0"])[:4]]
    ver_tuple = tuple(nums)
    ver_str = ".".join(str(n) for n in nums)
    return f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={ver_tuple},
    prodvers={ver_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [
          StringStruct('CompanyName', 'Antigravity Commander'),
          StringStruct('FileDescription', 'Antigravity Commander Studio — AI Context Compressor & Auto-Router'),
          StringStruct('FileVersion', '{ver_str}'),
          StringStruct('InternalName', 'AntigravityCommander'),
          StringStruct('LegalCopyright', 'Antigravity Commander Open Source'),
          StringStruct('OriginalFilename', 'AntigravityCommander.exe'),
          StringStruct('ProductName', 'Antigravity Commander Studio'),
          StringStruct('ProductVersion', '{ver_str}')
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""


def generate_all(assets_dir: Path | None = None, version: str = __version__) -> dict[str, Path]:
    out = (assets_dir or (REPO_ROOT / "assets")).resolve()
    out.mkdir(parents=True, exist_ok=True)

    ico_bytes, png_bytes = build_ico()
    ico_path = out / "antigravity.ico"
    png_path = out / "antigravity.png"
    manifest_path = out / "AntigravityCommander.manifest"
    ver_path = out / "windows_version_info.txt"

    ico_path.write_bytes(ico_bytes)
    png_path.write_bytes(png_bytes)
    manifest_path.write_text(build_windows_manifest(version=version), encoding="utf-8")
    ver_path.write_text(build_pyinstaller_version_info(version=version), encoding="utf-8")

    return {
        "ico": ico_path,
        "png": png_path,
        "manifest": manifest_path,
        "version_info": ver_path,
    }


if __name__ == "__main__":
    paths = generate_all()
    for k, p in paths.items():
        print(f"{k:14s}: {p} ({p.stat().st_size:,} bytes)")
