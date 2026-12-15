"""Tests for Windows .ico icon, HiDPI/UAC/UTF-8 manifest, PE version info, favicon, and signing workflow."""

from __future__ import annotations

import struct
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from antigravity_compressor import __version__
from antigravity_compressor.app.web_studio_ui import STUDIO_HTML

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestWindowsPackagingAssets(unittest.TestCase):
    def test_ico_binary_contains_six_valid_png_resolutions(self) -> None:
        ico_path = REPO_ROOT / "assets" / "antigravity.ico"
        self.assertTrue(ico_path.is_file(), "assets/antigravity.ico missing")
        raw = ico_path.read_bytes()
        reserved, img_type, count = struct.unpack_from("<HHH", raw, 0)
        self.assertEqual(reserved, 0)
        self.assertEqual(img_type, 1)  # ICO
        self.assertEqual(count, 6)

        dims: list[int] = []
        for idx in range(count):
            w, h, _, _, _, bpp, size, offset = struct.unpack_from("<BBBBHHII", raw, 6 + idx * 16)
            self.assertEqual(bpp, 32)
            dims.append(256 if w == 0 else w)
            chunk = raw[offset : offset + size]
            self.assertTrue(chunk.startswith(b"\x89PNG\r\n\x1a\n"), f"Entry {idx} is not a PNG")
        self.assertEqual(dims, [16, 32, 48, 64, 128, 256])

    def test_windows_manifest_and_version_info_and_favicon(self) -> None:
        manifest_path = REPO_ROOT / "assets" / "AntigravityCommander.manifest"
        self.assertTrue(manifest_path.is_file())
        xml_text = manifest_path.read_text(encoding="utf-8")
        # Must parse as strictly valid XML
        ET.fromstring(xml_text)
        self.assertIn('level="asInvoker"', xml_text)
        self.assertIn("PerMonitorV2", xml_text)
        self.assertIn("<longPathAware", xml_text)
        self.assertIn(">UTF-8<", xml_text)

        ver_path = REPO_ROOT / "assets" / "windows_version_info.txt"
        self.assertTrue(ver_path.is_file())
        ver_text = ver_path.read_text(encoding="utf-8")
        self.assertIn("AntigravityCommander.exe", ver_text)
        self.assertIn(__version__, ver_text)

        self.assertIn('rel="icon"', STUDIO_HTML)

        wf_path = REPO_ROOT / ".github" / "workflows" / "ag-compress-optimizer.yml"
        wf_text = wf_path.read_text(encoding="utf-8")
        self.assertIn("WINDOWS_CERT_PFX_BASE64", wf_text)
        self.assertIn("actions/attest-build-provenance@v2", wf_text)


if __name__ == "__main__":
    unittest.main()
