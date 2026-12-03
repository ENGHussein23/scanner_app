"""Web scanner: scan from a USB or network scanner, pick pages, export a PDF.

    python app.py            # normal use
    python app.py --demo     # fake scanner, no hardware needed
"""
from __future__ import annotations

import argparse
import logging
import socket
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException

from scanner.base import ScanOptions
from scanner.config import VERSION, Config
from scanner.jobs import BusyError, JobManager
from scanner.manager import ScannerManager, load_backends
from scanner.store import PageStore, sanitize_filename

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
DPI_CHOICES = {100, 150, 200, 300, 400, 600}
COLORS = {"color", "gray", "bw"}
SOURCES = {"flatbed", "feeder"}
MODES = {"auto", "usb", "network"}


def _hostname(host_header: str) -> str:
    if host_header.startswith("["):
        return host_header[1 : host_header.find("]")]
    return host_header.rsplit(":", 1)[0] if host_header.count(":") == 1 else host_header


def create_app(demo: bool = False, data_dir=None, config: Config | None = None, backends=None) -> Flask:
    app = Flask(__name__, static_folder=str(BASE_DIR / "static"), static_url_path="/static")
    config = config or Config()
    started = time.time()
    store = PageStore(data_dir or BASE_DIR / "data")
    manager = ScannerManager(backends if backends is not None else load_backends(demo))
    jobs = JobManager(manager, store)
    app.config.update(store=store, manager=manager, jobs=jobs, demo=demo, scanner_config=config)

    def error(message: str, status: int = 400, code: str | None = None, detail: str | None = None, **extra):
        """JSON error. `error` is the short Arabic message for the user; the other fields
        (status / code / detail / time / method / path) are for the IT support details box."""
        return jsonify(
            error=message,
            status=status,
            code=code or f"HTTP_{status}",
            detail=detail,
            time=time.strftime("%Y-%m-%d %H:%M:%S"),
            method=request.method,
            path=request.path,
            **extra,
        ), status

    @app.errorhandler(HTTPException)
    def http_error(exc: HTTPException):
        if not request.path.startswith("/api/"):
            return exc
        messages = {
            404: "المسار المطلوب غير موجود.",
            405: "طريقة الطلب غير مسموح بها.",
            413: "حجم الطلب كبير جداً.",
        }
        status = exc.code or 500
        return error(messages.get(status, "تعذّر تنفيذ الطلب."), status, detail=f"{exc.name}: {exc.description}")

    @app.errorhandler(Exception)
    def unexpected_error(exc: Exception):
        log.exception("unhandled error on %s %s", request.method, request.path)
        return error(
            "حدث خطأ داخلي في خدمة المسح الضوئي.",
            500,
            code="INTERNAL_ERROR",
            detail=f"{type(exc).__name__}: {exc}\n{traceback.format_exc()[-1500:]}",
        )

    # ---- protection: this app serves private scans on localhost ---------
    @app.before_request
    def only_local():
        if _hostname(request.host) not in LOCAL_HOSTS:
            return error(
                "تم رفض الطلب: عنوان الخدمة غير مسموح به.",
                403,
                code="FORBIDDEN_HOST",
                detail=f"Host header = {request.host}",
            )
        origin = request.headers.get("Origin")
        if origin and urlparse(origin).hostname not in LOCAL_HOSTS:
            return error(
                "تم رفض الطلب: مصدر الطلب غير مسموح به.",
                403,
                code="FORBIDDEN_ORIGIN",
                detail=f"Origin header = {origin}",
            )

    @app.after_request
    def add_headers(resp):
        if resp.mimetype == "application/json":
            resp.headers["Cache-Control"] = "no-store"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        if request.path == "/":
            # Only the sites listed in the settings may show the scanner page in an iframe.
            ancestors = " ".join(["'self'", *config.allowed_origins])
            resp.headers["Content-Security-Policy"] = f"frame-ancestors {ancestors}"
        elif request.path == "/settings":
            resp.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        return resp

    def _is_framed() -> bool:
        return request.headers.get("Sec-Fetch-Dest", "").lower() in ("iframe", "frame", "embed", "object")

    # ---- pages of the UI --------------------------------------------------
    @app.get("/")
    def index():
        return send_from_directory(app.static_folder, "index.html")

    @app.get("/settings")
    def settings_page():
        if _is_framed():
            return error(
                "لا يمكن عرض صفحة الإعدادات داخل إطار.",
                403,
                code="FORBIDDEN_FRAMED",
                detail="Sec-Fetch-Dest = " + request.headers.get("Sec-Fetch-Dest", ""),
            )
        return send_from_directory(app.static_folder, "settings.html")

    # ---- service status / embedding ----------------------------------------
    @app.get("/api/health")
    def api_health():
        return jsonify(
            ok=True, app="HomsScanner", version=VERSION, demo=demo,
            port=config.port, uptime=int(time.time() - started),
        )

    @app.get("/api/config")
    def api_config():
        """What the scan page needs: the default scan options."""
        return jsonify(defaults=config.to_json()["defaults"])

    @app.get("/api/embed/check")
    def api_embed_check():
        return jsonify(allowed=config.origin_allowed(request.args.get("origin")))

    @app.get("/api/settings")
    def api_settings_get():
        if _is_framed():
            return error(
                "لا يمكن عرض صفحة الإعدادات داخل إطار.",
                403,
                code="FORBIDDEN_FRAMED",
                detail="Sec-Fetch-Dest = " + request.headers.get("Sec-Fetch-Dest", ""),
            )
        return jsonify(config.to_json())

    @app.post("/api/settings")
    def api_settings_set():
        if _is_framed():
            return error(
                "لا يمكن عرض صفحة الإعدادات داخل إطار.",
                403,
                code="FORBIDDEN_FRAMED",
                detail="Sec-Fetch-Dest = " + request.headers.get("Sec-Fetch-Dest", ""),
            )
        body = request.get_json(silent=True)
        old_port = config.port
        try:
            config.update(body)
        except ValueError as exc:
            return error(str(exc), 400, code="INVALID_SETTINGS", detail=str(exc))
        hook = app.config.get("on_settings_changed")
        if hook:
            hook(config)
        return jsonify(settings=config.to_json(), restart_needed=config.port != old_port)

    # ---- scanning -----------------------------------------------------------
    @app.get("/api/devices")
    def api_devices():
        if jobs.active():
            return error("توجد عملية مسح قيد التنفيذ حالياً.", 409, code="SCAN_IN_PROGRESS", job_id=jobs.active().id)
        host = (request.args.get("host") or "").strip()[:100] or None
        return jsonify(manager.diagnose(host))

    @app.get("/api/scanners")
    def api_scanners():
        """All scanners found (USB + network) so the user can pick one before scanning."""
        if jobs.active():
            return error("توجد عملية مسح قيد التنفيذ حالياً.", 409, code="SCAN_IN_PROGRESS", job_id=jobs.active().id)
        host = (request.args.get("host") or "").strip()[:100] or None
        devices, errors = manager.list_devices(host, threading.Event())
        return jsonify(devices=[d.to_json() for d in devices], errors=errors)

    @app.post("/api/scan")
    def api_scan():
        body = request.get_json(silent=True) or {}
        try:
            dpi = int(body.get("dpi", 300))
        except (TypeError, ValueError):
            dpi = 0
        color = body.get("color", "color")
        source = body.get("source", "flatbed")
        mode = body.get("mode", "auto")
        host = str(body.get("host") or "").strip()[:100] or None
        duplex = body.get("duplex", False)
        device = body.get("device") or None
        if dpi not in DPI_CHOICES or color not in COLORS or source not in SOURCES or mode not in MODES:
            return error(
                "إعدادات المسح غير صحيحة.",
                400,
                code="INVALID_SCAN_SETTINGS",
                detail=f"dpi={body.get('dpi')!r}, color={color!r}, source={source!r}, mode={mode!r}",
            )
        if not isinstance(duplex, bool) or (device is not None and (not isinstance(device, str) or len(device) > 80)):
            return error("إعدادات المسح غير صحيحة.", 400, code="INVALID_SCAN_SETTINGS", detail="duplex/device has an invalid type or length")
        if duplex and source != "feeder":
            return error("المسح على الوجهين يتطلب استخدام وحدة التغذية التلقائية.", 400, code="DUPLEX_NEEDS_FEEDER")
        try:
            job = jobs.start(ScanOptions(dpi=dpi, color=color, source=source, duplex=duplex), mode, host, device)
        except BusyError as exc:
            return error("توجد عملية مسح قيد التنفيذ حالياً.", 409, code="SCAN_IN_PROGRESS", job_id=exc.job_id)
        return jsonify(job_id=job.id), 202

    @app.get("/api/jobs/<job_id>")
    def api_job(job_id):
        job = jobs.get(job_id)
        if job is None:
            return error("مهمة المسح غير موجودة.", 404, code="JOB_NOT_FOUND", detail=f"job_id={job_id}")
        return jsonify(job.to_json())

    @app.post("/api/jobs/<job_id>/cancel")
    def api_cancel(job_id):
        job = jobs.get(job_id)
        if job is None:
            return error("مهمة المسح غير موجودة.", 404, code="JOB_NOT_FOUND", detail=f"job_id={job_id}")
        job.cancel.set()
        return jsonify(ok=True)

    # ---- pages ---------------------------------------------------------------
    @app.get("/api/pages")
    def api_pages():
        return jsonify(pages=[p.to_json() for p in store.list()])

    def _image(pid, thumb):
        path = store.image_path(pid, thumb)
        if path is None:
            return error("الصفحة المطلوبة غير موجودة.", 404, code="PAGE_NOT_FOUND", detail=f"page_id={pid}")
        return send_file(path, mimetype="image/jpeg", max_age=3600)

    @app.get("/api/pages/<pid>/image")
    def api_image(pid):
        return _image(pid, False)

    @app.get("/api/pages/<pid>/thumb")
    def api_thumb(pid):
        return _image(pid, True)

    def _ids(body):
        ids = body.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return None
        return ids

    @app.post("/api/pages/rotate")
    def api_rotate():
        body = request.get_json(silent=True) or {}
        ids = _ids(body)
        if ids is None or body.get("degrees") not in (90, -90, 180):
            return error("الطلب غير صالح.", 400, code="INVALID_REQUEST", detail="ids/degrees missing or malformed")
        store.rotate(ids, body["degrees"])
        return jsonify(pages=[p.to_json() for p in store.list()])

    @app.post("/api/pages/delete")
    def api_delete():
        ids = _ids(request.get_json(silent=True) or {})
        if ids is None:
            return error("الطلب غير صالح.", 400, code="INVALID_REQUEST", detail="ids/degrees missing or malformed")
        store.delete(ids)
        return jsonify(pages=[p.to_json() for p in store.list()])

    @app.post("/api/pages/reorder")
    def api_reorder():
        ids = _ids(request.get_json(silent=True) or {})
        if ids is None:
            return error("الطلب غير صالح.", 400, code="INVALID_REQUEST", detail="ids/degrees missing or malformed")
        store.reorder(ids)
        return jsonify(pages=[p.to_json() for p in store.list()])

    @app.post("/api/pages/trash")
    def api_trash():
        """Delete pages but keep them for a minute so «تراجع» (undo) works."""
        ids = _ids(request.get_json(silent=True) or {})
        if ids is None:
            return error("الطلب غير صالح.", 400, code="INVALID_REQUEST", detail="ids/degrees missing or malformed")
        store.trash(ids)
        return jsonify(pages=[p.to_json() for p in store.list()])

    @app.post("/api/pages/restore")
    def api_restore():
        ids = _ids(request.get_json(silent=True) or {})
        if ids is None:
            return error("الطلب غير صالح.", 400, code="INVALID_REQUEST", detail="ids/degrees missing or malformed")
        store.restore(ids)
        return jsonify(pages=[p.to_json() for p in store.list()])

    @app.post("/api/pages/clear")
    def api_clear():
        if jobs.active():
            return error("انتظر حتى تنتهي عملية المسح الجارية.", 409, code="SCAN_IN_PROGRESS")
        store.clear()
        return jsonify(pages=[])

    # ---- PDF -----------------------------------------------------------------
    @app.post("/api/pdf")
    def api_pdf():
        body = request.get_json(silent=True) or {}
        ids = _ids(body)
        if not ids:
            return error("اختر صفحة واحدة على الأقل.", 400, code="NO_PAGES_SELECTED")
        try:
            name, count = store.build_pdf(ids)
        except ValueError:
            return error("الصفحات المحددة لم تعد موجودة.", 400, code="PAGES_GONE", detail="store.build_pdf raised ValueError")
        size = store.pdf_path(name).stat().st_size
        # What the user typed (cleaned). The internal file name stays scan_<time>.pdf.
        display = sanitize_filename(body.get("name"), default=name)
        return jsonify(
            file=name, display_name=display, pages=count, size=size,
            download_url=f"/api/pdf/{name}",
        )

    @app.get("/api/pdf/<name>")
    def api_pdf_download(name):
        path = store.pdf_path(name)
        if path is None:
            return error("الملف المطلوب غير موجود.", 404, code="FILE_NOT_FOUND", detail=f"name={name}")
        download_name = sanitize_filename(request.args.get("name"), default=name) if request.args.get("name") else name
        return send_file(path, mimetype="application/pdf", as_attachment=True, download_name=download_name)

    @app.post("/api/pdf/<name>/desktop")
    def api_pdf_desktop(name):
        path = store.pdf_path(name)
        if path is None:
            return error("الملف المطلوب غير موجود.", 404, code="FILE_NOT_FOUND", detail=f"name={name}")
        wanted = (request.get_json(silent=True) or {}).get("name")
        try:
            dest = store.save_to_desktop(path, wanted if isinstance(wanted, str) else None)
        except OSError as exc:
            return error("تعذّر حفظ الملف على سطح المكتب.", 500, code="DESKTOP_SAVE_FAILED", detail=f"{type(exc).__name__}: {exc}")
        return jsonify(path=str(dest))

    return app


def pick_port(start: int) -> int:
    for port in range(start, start + 20):
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise SystemExit("No free port found.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Local web scanner")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--demo", action="store_true", help="use a fake scanner (no hardware)")
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("werkzeug").setLevel(logging.WARNING)

    app = create_app(demo=args.demo)
    port = pick_port(args.port)
    url = f"http://127.0.0.1:{port}"
    print(f"\n  Scanner app is running at {url}")
    print("  Keep this window open while you scan. Press Ctrl+C to quit.\n")
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, args=[url]).start()
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
