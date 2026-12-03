/* واجهة موحّدة لعرض الأخطاء:
 *  - للمستخدم: عبارة «حدث خطأ» + شرح مبسّط بالعربية الفصحى.
 *  - للدعم الفني: سهم لتوسيع قسم «تفاصيل الخطأ» (رمز الحالة HTTP مثل 403 / 404 / 409 / 500،
 *    رمز الخطأ، الرسالة التقنية الأصلية، الوقت، الجهاز ...) مع زر لنسخها.
 * يُستخدم في صفحة المسح وصفحة الإعدادات.
 */
(() => {
  "use strict";

  // معنى رمز الحالة بلغة مبسّطة (يظهر في قسم التفاصيل فقط).
  const HTTP_MEANINGS = {
    0: "تعذّر الوصول إلى خدمة المسح (لا يوجد اتصال).",
    400: "طلب غير صالح (Bad Request).",
    401: "غير مصرَّح (Unauthorized).",
    403: "محظور: مصدر الطلب أو العنوان غير مسموح به (Forbidden).",
    404: "غير موجود (Not Found).",
    405: "طريقة الطلب غير مسموح بها (Method Not Allowed).",
    408: "انتهت مهلة الطلب (Request Timeout).",
    409: "تعارض: توجد عملية مسح قيد التنفيذ أو الجهاز مشغول (Conflict).",
    413: "حجم الطلب كبير جداً (Payload Too Large).",
    429: "طلبات كثيرة خلال وقت قصير (Too Many Requests).",
    500: "خطأ داخلي في خدمة المسح (Internal Server Error).",
    502: "استجابة غير صالحة من الجهاز (Bad Gateway).",
    503: "الخدمة أو الماسح الضوئي غير متاح أو مشغول (Service Unavailable).",
    504: "انتهت مهلة استجابة الجهاز (Gateway Timeout).",
  };

  const api = { version: "", HTTP_MEANINGS };

  function httpLabel(status) {
    if (status === null || status === undefined || status === "") return "—";
    const meaning = HTTP_MEANINGS[status];
    return meaning ? `${status} — ${meaning}` : String(status);
  }

  /** يبني خطأً يحمل رمزاً وتفاصيل تقنية (لأخطاء لا تأتي من الخادم). */
  api.makeError = (message, { code, detail, status } = {}) => {
    const err = new Error(message);
    err.status = status === undefined ? null : status;
    err.data = { code: code || "CLIENT_ERROR", detail: detail || null, time: nowText() };
    return err;
  };

  function nowText() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  /** من استثناء قادم من fetch / api() إلى بنية معلومات موحّدة. */
  api.infoFromError = (err) => {
    const data = (err && err.data) || {};
    const req = (err && err.request) || {};
    return {
      message: (err && err.message) || "حدث خطأ غير متوقع.",
      status: err && err.status !== undefined ? err.status : null,
      code: data.code || (err && err.status ? `HTTP_${err.status}` : "CLIENT_ERROR"),
      detail: data.detail || null,
      time: data.time || nowText(),
      method: data.method || req.method || null,
      path: data.path || req.url || null,
    };
  };

  /** من مهمة مسح فاشلة (job.error + job.error_info) إلى البنية نفسها. */
  api.infoFromJob = (job) => {
    const e = job.error_info || {};
    return {
      message: job.error || job.message || "حدث خطأ غير متوقع.",
      status: e.http_status === undefined ? null : e.http_status,
      code: e.code || "SCAN_FAILED",
      detail: e.detail || null,
      time: e.time || nowText(),
      device: e.device || job.device || null,
      backend: e.backend || null,
      jobId: e.job_id || job.id || null,
      log: Array.isArray(job.log) ? job.log : null,
    };
  };

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  }

  function plainText(info) {
    const lines = [
      "HomsScanner — تفاصيل الخطأ",
      `الرسالة: ${info.message}`,
      `رمز الحالة (HTTP): ${info.status === null || info.status === undefined ? "-" : info.status}`,
      `رمز الخطأ: ${info.code}`,
      `الوقت: ${info.time}`,
    ];
    if (info.method || info.path) lines.push(`الطلب: ${info.method || ""} ${info.path || ""}`.trim());
    if (info.device) lines.push(`الجهاز: ${info.device}`);
    if (info.backend) lines.push(`طريقة الاتصال: ${info.backend}`);
    if (info.jobId) lines.push(`معرّف المهمة: ${info.jobId}`);
    if (api.version) lines.push(`إصدار الخدمة: ${api.version}`);
    lines.push(`المتصفح: ${navigator.userAgent}`);
    if (info.detail) lines.push("", "التفاصيل التقنية:", info.detail);
    if (info.log && info.log.length) lines.push("", "سجل المهمة:", ...info.log.map((l) => "  " + l));
    return lines.join("\n");
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.cssText = "position:fixed;opacity:0;top:0;left:0";
      document.body.append(ta);
      ta.select();
      let ok = false;
      try { ok = document.execCommand("copy"); } catch (_) { /* ignore */ }
      ta.remove();
      return ok;
    }
  }

  let uid = 0;

  /**
   * يبني صندوق الخطأ.
   * opts.compact: بدون العنوان «حدث خطأ» (حين يكون العنوان معروضاً في مكان آخر).
   * opts.onClose: يضيف زر إغلاق.
   */
  api.render = (info, opts = {}) => {
    const id = `errd-${++uid}`;
    const box = el("div", "errbox");
    box.setAttribute("role", "alert");

    if (!opts.compact) {
      const head = el("div", "err-head");
      head.append(el("span", "err-icon", "!"), el("strong", "err-title", "حدث خطأ"));
      if (opts.onClose) {
        const close = el("button", "err-close", "×");
        close.type = "button";
        close.setAttribute("aria-label", "إغلاق");
        close.addEventListener("click", opts.onClose);
        head.append(close);
      }
      box.append(head);
    }

    box.append(el("p", "err-msg", info.message));

    const toggle = el("button", "err-toggle");
    toggle.type = "button";
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-controls", id);
    toggle.append(el("span", "err-toggle-text", "تفاصيل الخطأ (للدعم الفني)"));
    const chevron = el("span", "err-chevron");
    chevron.setAttribute("aria-hidden", "true");
    chevron.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg>';
    toggle.append(chevron);

    const details = el("div", "err-details");
    details.id = id;
    details.hidden = true;

    const grid = el("dl", "err-grid");
    const row = (label, value, ltr) => {
      if (value === null || value === undefined || value === "") return;
      const dt = el("dt", null, label);
      const dd = el("dd", null, String(value));
      if (ltr) dd.dir = "ltr";
      grid.append(dt, dd);
    };
    row("رمز الحالة (HTTP)", httpLabel(info.status));
    row("رمز الخطأ", info.code, true);
    row("الوقت", info.time, true);
    if (info.method || info.path) row("الطلب", `${info.method || ""} ${info.path || ""}`.trim(), true);
    row("الجهاز", info.device);
    row("طريقة الاتصال", info.backend, true);
    row("معرّف المهمة", info.jobId, true);
    row("إصدار الخدمة", api.version, true);
    details.append(grid);

    if (info.detail) {
      details.append(el("div", "err-sub", "التفاصيل التقنية"));
      const pre = el("pre", "err-pre", info.detail);
      pre.dir = "ltr";
      details.append(pre);
    }
    if (info.log && info.log.length) {
      details.append(el("div", "err-sub", "سجل المهمة"));
      const pre = el("pre", "err-pre", info.log.join("\n"));
      pre.dir = "auto";
      details.append(pre);
    }

    const copy = el("button", "btn ghost small", "نسخ التفاصيل");
    copy.type = "button";
    copy.addEventListener("click", async () => {
      const ok = await copyText(plainText(info));
      copy.textContent = ok ? "تم النسخ ✓" : "تعذّر النسخ";
      setTimeout(() => { copy.textContent = "نسخ التفاصيل"; }, 2000);
    });
    details.append(copy);

    toggle.addEventListener("click", () => {
      const open = details.hidden;
      details.hidden = !open;
      toggle.setAttribute("aria-expanded", String(open));
      box.classList.toggle("open", open);
    });

    box.append(toggle, details);
    return box;
  };

  /** لوحة خطأ عائمة (بديل رسائل toast الحمراء). تبقى حتى يغلقها المستخدم. */
  api.show = (errOrInfo) => {
    const info = errOrInfo instanceof Error ? api.infoFromError(errOrInfo) : errOrInfo;
    let panel = document.getElementById("errPanel");
    if (!panel) {
      panel = el("div", "err-panel");
      panel.id = "errPanel";
      document.body.append(panel);
    }
    panel.replaceChildren(api.render(info, { onClose: () => { panel.hidden = true; } }));
    panel.hidden = false;
  };

  api.hide = () => {
    const panel = document.getElementById("errPanel");
    if (panel) panel.hidden = true;
  };

  window.HomsErrors = api;
})();
