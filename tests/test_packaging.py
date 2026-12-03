import importlib.util
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_arch", ROOT / "packaging" / "check_arch.py")
check_arch = importlib.util.module_from_spec(_spec)
sys.modules["check_arch"] = check_arch
_spec.loader.exec_module(check_arch)


def fake_exe(machine: int) -> bytes:
    """Smallest byte string that looks like a PE header for the given machine type."""
    dos = bytearray(0x80)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x80)
    return bytes(dos) + b"PE\0\0" + struct.pack("<H", machine) + b"\0" * 32


class CheckArchTests(unittest.TestCase):
    def write(self, data: bytes) -> str:
        f = tempfile.NamedTemporaryFile(delete=False, suffix=".exe")
        f.write(data)
        f.close()
        self.addCleanup(lambda: Path(f.name).unlink(missing_ok=True))
        return f.name

    def test_detects_32_and_64_bit(self):
        self.assertEqual(check_arch.pe_arch(self.write(fake_exe(0x014C))), "x86")
        self.assertEqual(check_arch.pe_arch(self.write(fake_exe(0x8664))), "x64")
        self.assertEqual(check_arch.pe_arch(self.write(fake_exe(0xAA64))), "arm64")

    def test_exit_codes(self):
        x86 = self.write(fake_exe(0x014C))
        self.assertEqual(check_arch.main(["c", x86, "x86"]), 0)
        self.assertEqual(check_arch.main(["c", x86, "x64"]), 1)  # wrong bitness is caught
        self.assertEqual(check_arch.main(["c", self.write(b"not an exe")]), 2)

    def test_build_scripts_cover_both_architectures(self):
        bat = (ROOT / "build_windows.bat").read_text(encoding="utf-8")
        for needle in ("x86", "x64", "check_arch.py", "/DArch=%ARCH%", "--distpath"):
            self.assertIn(needle, bat)
        iss = (ROOT / "packaging" / "HomsScanner.iss").read_text(encoding="utf-8")
        for needle in ("#if Arch ==", "x86compatible", "x64compatible", "{#Arch}"):
            self.assertIn(needle, iss)


if __name__ == "__main__":
    unittest.main()
