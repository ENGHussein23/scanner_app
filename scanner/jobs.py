"""Runs a scan in a background thread and exposes its progress to the web page."""
from __future__ import annotations

import logging
import threading
import time
import traceback
import uuid

from .base import ScanCancelled, ScanOptions, ScannerError, arabic_pages
from .manager import ScannerManager
from .store import PageStore

log = logging.getLogger(__name__)

NO_SCANNER_MESSAGE = (
    "لم يتم العثور على أي ماسح ضوئي. تأكد من تشغيل الجهاز وتوصيله بكبل USB أو بالشبكة نفسها، "
    "وفي حال استخدام الشبكة أدخل عنوان IP الخاص به في الإعدادات."
)


def _error_info(exc: BaseException, job: "Job", backend: str | None = None, detail: str | None = None) -> dict:
    """Everything the IT support needs to understand a failed scan."""
    return {
        "code": getattr(exc, "code", None) or "UNEXPECTED_ERROR",
        "detail": detail if detail is not None else (getattr(exc, "detail", None) or str(exc)),
        "http_status": getattr(exc, "http_status", None),
        "backend": backend or getattr(exc, "backend", None),
        "device": job.device,
        "job_id": job.id,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


class BusyError(Exception):
    def __init__(self, job_id: str):
        super().__init__("a scan is already running")
        self.job_id = job_id


class Job:
    def __init__(self):
        self.id = uuid.uuid4().hex[:10]
        self.stage = "searching"
        self.message = "جارٍ التحضير…"
        self.error: str | None = None
        # Technical data for IT support (shown only inside the collapsible "details" box).
        self.error_info: dict | None = None
        self.warning: str | None = None
        self.finished = False
        self.device: str | None = None
        self.page_ids: list[str] = []
        self.log: list[str] = []
        self.cancel = threading.Event()

    def set(self, stage: str, message: str) -> None:
        self.stage, self.message = stage, message
        if not self.log or self.log[-1] != message:
            self.log.append(message)

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "stage": self.stage,
            "message": self.message,
            "error": self.error,
            "error_info": self.error_info,
            "warning": self.warning,
            "finished": self.finished,
            "device": self.device,
            "page_count": len(self.page_ids),
            "log": self.log[-10:],
        }


class JobManager:
    def __init__(self, manager: ScannerManager, store: PageStore):
        self.manager = manager
        self.store = store
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def active(self) -> Job | None:
        with self._lock:
            return next((j for j in self._jobs.values() if not j.finished), None)

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def start(self, opts: ScanOptions, mode: str, host: str | None, device: str | None = None) -> Job:
        with self._lock:
            running = next((j for j in self._jobs.values() if not j.finished), None)
            if running:
                raise BusyError(running.id)
            job = Job()
            self._jobs[job.id] = job
            for old in list(self._jobs)[:-20]:  # keep the dict small
                self._jobs.pop(old, None)
        threading.Thread(target=self._run, args=(job, opts, mode, host, device), daemon=True).start()
        return job

    def _run(self, job: Job, opts: ScanOptions, mode: str, host: str | None, device_uid: str | None = None) -> None:
        failures: list[tuple[str, str, ScannerError]] = []  # (device name, backend, error)
        try:
            job.set("searching", "جارٍ البحث عن الماسح الضوئي…")
            if device_uid:  # the user picked one scanner from the list: use only that one
                chosen = self.manager.known(device_uid)
                if chosen is None:
                    raise ScannerError(
                        "الماسح الضوئي المحدد لم يعد في القائمة. اضغط «تحديث القائمة» ثم اخترْه من جديد.",
                        code="DEVICE_NOT_IN_LIST",
                        detail=f"uid={device_uid}",
                    )
                candidates = iter([chosen])
            else:
                candidates = self.manager.candidates(mode, host, job.cancel, job.set)
            for device in candidates:
                if job.cancel.is_set():
                    raise ScanCancelled()
                job.device = device.name
                job.set("connecting", f"تم العثور على «{device.name}» — جارٍ الاتصال به…")
                backend = self.manager.backend(device.backend)
                got = 0
                try:
                    for result in backend.scan(device, opts, job.cancel, job.set):
                        page = self.store.add(result.image, result.dpi)
                        job.page_ids.append(page.id)
                        got += 1
                        job.set("scanning", f"تمت قراءة {arabic_pages(got)}")
                    if got == 0:
                        raise ScannerError(
                            "لم يُرجع الماسح الضوئي أي صفحة.",
                            code="NO_PAGES_RETURNED",
                            backend=device.backend,
                        )
                    break
                except ScannerError as exc:
                    if got:  # keep what we already have
                        job.warning = f"توقف الماسح الضوئي بعد {arabic_pages(got)}: {exc}"
                        break
                    log.warning("%s failed: %s | %s", device.name, exc, getattr(exc, "detail", None))
                    if not exc.backend:
                        exc.backend = device.backend
                    failures.append((device.name, device.backend, exc))
                    if exc.fatal:
                        break
            if job.page_ids:
                job.set("done", f"تمت قراءة {arabic_pages(len(job.page_ids))} ✓")
            elif len(failures) == 1:
                raise failures[0][2]
            elif failures:
                lines = [
                    f"{name} [{be}]: {exc} | {exc.code}" + (f" | {exc.detail}" if exc.detail else "")
                    for name, be, exc in failures
                ]
                raise ScannerError(
                    "تعذّر الاتصال بأي ماسح ضوئي. تأكد من تشغيل الجهاز وتوصيله ثم أعد المحاولة.",
                    code="ALL_SCANNERS_FAILED",
                    detail="\n".join(lines),
                    http_status=next((e.http_status for _, _, e in failures if e.http_status), None),
                )
            else:
                raise ScannerError(NO_SCANNER_MESSAGE, code="NO_SCANNER_FOUND", detail=f"mode={mode}, host={host or '-'}")
        except ScanCancelled:
            job.set("cancelled", "تم الإلغاء.")
        except ScannerError as exc:
            job.error = str(exc)
            job.error_info = _error_info(exc, job)
            job.set("error", str(exc))
        except Exception as exc:  # a bug or driver crash: don't leave the page hanging
            log.exception("scan job crashed")
            job.error = "حدث خطأ غير متوقع أثناء المسح الضوئي."
            tb = traceback.format_exc()
            job.error_info = _error_info(
                exc, job, detail=f"{type(exc).__name__}: {exc}\n{tb[-1500:]}"
            )
            job.error_info["code"] = "UNEXPECTED_ERROR"
            job.set("error", job.error)
        finally:
            job.finished = True
