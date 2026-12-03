"""Tell which CPU architecture a Windows .exe was built for (reads the PE header).

    python packaging/check_arch.py dist\\x86\\HomsScanner\\HomsScanner.exe x86

Exit code: 0 = OK, 1 = the .exe is NOT the architecture that was expected, 2 = unreadable file.
Used by build_windows.bat so a 64-bit exe is never shipped as the "32-bit" installer by mistake.
"""
from __future__ import annotations

import struct
import sys

MACHINES = {0x014C: "x86", 0x8664: "x64", 0xAA64: "arm64"}


def pe_arch(path: str) -> str:
    """Return 'x86', 'x64', 'arm64' (or 'unknown (0x....)') for a Windows executable."""
    with open(path, "rb") as f:
        head = f.read(64)
        if len(head) < 64 or head[:2] != b"MZ":
            raise ValueError("not a Windows executable (missing MZ header)")
        (pe_offset,) = struct.unpack_from("<I", head, 0x3C)
        f.seek(pe_offset)
        sig = f.read(6)
    if len(sig) < 6 or sig[:4] != b"PE\0\0":
        raise ValueError("PE signature not found")
    (machine,) = struct.unpack("<H", sig[4:6])
    return MACHINES.get(machine, f"unknown (0x{machine:04X})")


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: check_arch.py <file.exe> [x86|x64]")
        return 2
    try:
        arch = pe_arch(argv[1])
    except (OSError, ValueError) as exc:
        print(f"[ERROR] cannot read {argv[1]}: {exc}")
        return 2
    print(f"{argv[1]} -> {arch}")
    if len(argv) >= 3 and argv[2].lower() != arch:
        print(f"[ERROR] expected {argv[2].lower()} but the executable is {arch}.")
        print("        The .exe has the same bitness as the Python that built it - use the matching Python.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
