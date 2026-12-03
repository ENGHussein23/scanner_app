"""Shared types for all scanner backends."""
from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

from PIL import Image


class ScannerError(Exception):
    """A scanner problem we can explain to the user.

    message      -> short, simple Arabic (Modern Standard) explanation shown to the user.
    fatal=True   -> "don't try other scanners/backends, the user has to fix
                    something first" (no paper in the feeder, paper jam, scanner busy...).
    code         -> stable machine-readable code (e.g. ESCL_BUSY) for IT support.
    detail       -> the raw technical error (driver / HTTP / exception text) for IT support only.
    http_status  -> HTTP status returned by a network scanner (503, 409...) when relevant.
    backend      -> wia | twain | escl | demo (filled automatically by the job runner).
    """

    def __init__(
        self,
        message: str,
        fatal: bool = False,
        *,
        code: Optional[str] = None,
        detail: Optional[str] = None,
        http_status: Optional[int] = None,
        backend: Optional[str] = None,
    ):
        super().__init__(message)
        self.fatal = fatal
        self.code = code or "SCANNER_ERROR"
        self.detail = detail
        self.http_status = http_status
        self.backend = backend


class ScanCancelled(Exception):
    """Raised when the user pressed Cancel."""


@dataclass
class ScanOptions:
    dpi: int = 300
    color: str = "color"  # color | gray | bw
    source: str = "flatbed"  # flatbed | feeder
    duplex: bool = False  # scan both sides of every sheet (feeder only)


@dataclass
class Device:
    backend: str  # wia | twain | escl | demo
    id: str
    name: str
    kind: str  # usb | network
    extra: dict = field(default_factory=dict)

    @property
    def uid(self) -> str:
        """Short stable id the web page sends back to pick this scanner."""
        return f"{self.backend}-{hashlib.sha1(self.id.encode('utf-8')).hexdigest()[:12]}"

    def to_json(self) -> dict:
        return {"id": self.uid, "backend": self.backend, "name": self.name, "kind": self.kind}


@dataclass
class ScanResult:
    image: Image.Image
    dpi: int


# status callback: (stage, message). stage: searching | connecting | scanning
StatusFn = Callable[[str, str], None]


class Backend:
    name = ""
    kind = "usb"  # usb | network

    def available(self) -> tuple[bool, str]:
        """(usable?, reason if not). Used for diagnostics."""
        return True, ""

    def discover(self, cancel: threading.Event, host: Optional[str] = None) -> list[Device]:
        raise NotImplementedError

    def scan(
        self,
        device: Device,
        opts: ScanOptions,
        cancel: threading.Event,
        status: StatusFn,
    ) -> Iterator[ScanResult]:
        """Yield one ScanResult per page as soon as it has been read."""
        raise NotImplementedError


def arabic_pages(n: int) -> str:
    """'صفحة واحدة' / 'صفحتين' / '3 صفحات' / '12 صفحة'."""
    if n == 1:
        return "صفحة واحدة"
    if n == 2:
        return "صفحتين"
    if 3 <= n <= 10:
        return f"{n} صفحات"
    return f"{n} صفحة"
