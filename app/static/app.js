const DownloadUI = (() => {
  let pollTimer = null;

  async function startDownload() {
    const btn = document.getElementById("download-btn");
    if (btn) btn.disabled = true;
    try {
      const res = await fetch("/api/download/start", { method: "POST" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Не удалось начать скачивание");
      renderStatus(data);
      startPolling();
      toast("Скачивание запущено");
    } catch (err) {
      toast(err.message || String(err), true);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function startPolling() {
    stopPolling();
    pollTimer = setInterval(refreshStatus, 1000);
    refreshStatus();
  }

  function stopPolling() {
    if (pollTimer) {
      clearInterval(pollTimer);
      pollTimer = null;
    }
  }

  async function refreshStatus() {
    try {
      const res = await fetch("/api/download/status");
      const data = await res.json();
      renderStatus(data);
      if (data.status !== "running") {
        stopPolling();
        if (data.status === "failed") checkAccessOnLoad({ refresh: false });
      }
    } catch (_) {
      /* ignore transient poll errors */
    }
  }

  function renderStatus(data) {
    const started = document.getElementById("started-at");
    const status = document.getElementById("status-text");
    const names = document.getElementById("names-received");
    const downloaded = document.getElementById("downloaded-count");
    const message = document.getElementById("progress-message");
    const bar = document.getElementById("progress-bar");
    if (!started) return;

    started.textContent = data.started_at_nsk || "—";
    status.textContent = data.status || "—";
    names.textContent = data.names_received ?? 0;
    downloaded.textContent = data.downloaded_count ?? 0;
    message.textContent = data.message || "";

    const n = data.names_received || 0;
    const m = data.downloaded_count || 0;
    const pct = n > 0 ? Math.min(100, Math.round((m / n) * 100)) : data.status === "completed" ? 100 : 0;
    bar.style.width = `${pct}%`;
  }

  function initProgressPage() {
    refreshStatus().then((_) => {
      fetch("/api/download/status")
        .then((r) => r.json())
        .then((data) => {
          if (data.status === "running") startPolling();
        });
    });
  }

  return { startDownload, initProgressPage, refreshStatus };
})();

const FilesUI = (() => {
  let page = 1;
  let pageSize = 20;
  let totalPages = 1;
  let selectAllMode = false;
  const selected = new Set();

  async function init() {
    document.getElementById("prev-page").addEventListener("click", () => {
      if (page > 1) {
        page -= 1;
        loadFiles();
      }
    });
    document.getElementById("next-page").addEventListener("click", () => {
      if (page < totalPages) {
        page += 1;
        loadFiles();
      }
    });
    document.getElementById("select-page").addEventListener("change", (e) => {
      const checked = e.target.checked;
      document.querySelectorAll(".row-check").forEach((el) => {
        el.checked = checked;
        const id = Number(el.value);
        if (checked) selected.add(id);
        else selected.delete(id);
      });
      if (!checked) {
        selectAllMode = false;
        document.getElementById("select-all").checked = false;
      }
    });
    document.getElementById("select-all").addEventListener("change", (e) => {
      selectAllMode = e.target.checked;
      if (selectAllMode) {
        document.getElementById("select-page").checked = true;
        document.querySelectorAll(".row-check").forEach((el) => {
          el.checked = true;
          selected.add(Number(el.value));
        });
      } else {
        selected.clear();
        document.getElementById("select-page").checked = false;
        document.querySelectorAll(".row-check").forEach((el) => {
          el.checked = false;
        });
      }
    });
    document.getElementById("calculate-btn").addEventListener("click", calculate);
    await loadFiles();
  }

  async function loadFiles() {
    const body = document.getElementById("files-body");
    body.innerHTML = `<tr><td colspan="3">Загрузка…</td></tr>`;
    const res = await fetch(`/api/files?page=${page}&page_size=${pageSize}`);
    const data = await res.json();
    page = data.page;
    pageSize = data.page_size;
    totalPages = data.total_pages;
    document.getElementById("page-info").textContent =
      `стр. ${page} из ${totalPages} · всего ${data.total}`;

    if (!data.items.length) {
      body.innerHTML = `<tr><td colspan="3">Файлов пока нет. Сначала скачайте каталог.</td></tr>`;
      return;
    }

    body.innerHTML = data.items
      .map((item) => {
        const checked = selectAllMode || selected.has(item.id);
        if (checked) selected.add(item.id);
        return `<tr>
          <td><input class="row-check" type="checkbox" value="${item.id}" ${checked ? "checked" : ""} /></td>
          <td>${escapeHtml(item.name)}</td>
          <td>${formatTime(item.downloaded_at)}</td>
        </tr>`;
      })
      .join("");

    document.querySelectorAll(".row-check").forEach((el) => {
      el.addEventListener("change", () => {
        const id = Number(el.value);
        if (el.checked) selected.add(id);
        else {
          selected.delete(id);
          selectAllMode = false;
          document.getElementById("select-all").checked = false;
        }
        syncPageCheckbox();
      });
    });
    syncPageCheckbox();
  }

  function syncPageCheckbox() {
    const boxes = [...document.querySelectorAll(".row-check")];
    const allChecked = boxes.length > 0 && boxes.every((b) => b.checked);
    document.getElementById("select-page").checked = allChecked;
  }

  async function calculate() {
    const payload = selectAllMode
      ? { mode: "all" }
      : { mode: "ids", ids: [...selected] };

    if (payload.mode === "ids" && !payload.ids.length) {
      toast("Выберите хотя бы один файл", true);
      return;
    }

    const btn = document.getElementById("calculate-btn");
    btn.disabled = true;
    try {
      const res = await fetch("/api/files/calculate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Ошибка расчёта");
      renderStats(data);
    } catch (err) {
      toast(err.message || String(err), true);
    } finally {
      btn.disabled = false;
    }
  }

  function renderStats(data) {
    const panel = document.getElementById("stats-panel");
    panel.hidden = false;
    document.getElementById("stats-summary").textContent =
      `Выбрано файлов: ${data.selected_count}`;
    document.getElementById("total-stats").innerHTML = digitGrid(data.total.counts);
    document.getElementById("file-stats").innerHTML = data.files
      .map(
        (f) => `<div class="file-stat">
          <h4>${escapeHtml(f.name)}</h4>
          <div class="digit-grid">${digitGrid(f.counts)}</div>
        </div>`
      )
      .join("");
  }

  function digitGrid(counts) {
    return Object.keys(counts)
      .sort()
      .map(
        (d) => `<div class="digit-card"><span class="d">${d}</span><span class="v">${counts[d]}</span></div>`
      )
      .join("");
  }

  function formatTime(iso) {
    try {
      return new Date(iso).toLocaleString("ru-RU", { timeZone: "Asia/Novosibirsk" });
    } catch (_) {
      return iso;
    }
  }

  function escapeHtml(s) {
    return String(s)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  return { init };
})();

function toast(text, isError = false) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.hidden = false;
  el.textContent = text;
  el.classList.toggle("error", !!isError);
  clearTimeout(toast._t);
  toast._t = setTimeout(() => {
    el.hidden = true;
  }, 3500);
}

async function checkAccessOnLoad({ refresh = false } = {}) {
  const banner = document.getElementById("access-banner");
  const btn = document.getElementById("download-btn");
  if (!banner) return;
  stopBanCountdown();

  try {
    const url = refresh ? "/api/download/access?refresh=1" : "/api/download/access";
    const res = await fetch(url);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Не удалось проверить доступ");

    banner.hidden = false;
    banner.classList.remove("is-ok", "is-warn", "is-error");

    if (data.ok) {
      banner.classList.add("is-ok");
      banner.textContent = "Внешнее API доступно — можно скачивать.";
      if (btn) btn.disabled = false;
      return;
    }

    if (data.blocked) {
      banner.classList.add("is-error");
      if (btn) btn.disabled = true;
      const base =
        stripWaitText(data.detail) || "Вы заблокированы за слишком частые запросы";
      renderBanBanner(banner, base, data.retry_after_seconds);
      return;
    }

    if (data.throttled) {
      banner.classList.add("is-warn");
      if (btn) btn.disabled = false;
      const base = stripWaitText(data.detail) || "Слишком частые запросы";
      const wait = data.retry_after_human ? ` Повторите через ${data.retry_after_human}.` : "";
      banner.textContent = `${base}.${wait}`;
      return;
    }

    banner.classList.add("is-warn");
    banner.textContent = data.detail || "Внешнее API сейчас недоступно.";
  } catch (err) {
    banner.hidden = false;
    banner.classList.add("is-warn");
    banner.textContent = err.message || "Не удалось проверить доступ к внешнему API.";
  }
}

function stripWaitText(detail) {
  return String(detail || "")
    .replace(/\s*Блокировка будет снята через[^.]*\.?/gi, "")
    .replace(/\s*Разблокировка примерно через[^.]*\.?/gi, "")
    .replace(/\s*Повторите через[^.]*\.?/gi, "")
    .replace(/\s*\(Retry-After:\s*\d+s\)/gi, "")
    .replace(/\.+$/, "")
    .trim();
}

function formatRetry(seconds) {
  const total = Math.max(Math.ceil(seconds), 0);
  const minutes = Math.floor(total / 60);
  const secs = total % 60;
  if (minutes >= 60) {
    const hours = Math.floor(minutes / 60);
    const m = minutes % 60;
    return `${hours} ч ${m} мин`;
  }
  if (minutes > 0) return `${minutes} мин ${secs} сек`;
  return `${secs} сек`;
}

let banCountdownTimer = null;

function stopBanCountdown() {
  if (banCountdownTimer) {
    clearInterval(banCountdownTimer);
    banCountdownTimer = null;
  }
}

function renderBanBanner(banner, base, retryAfterSeconds) {
  let left = Number(retryAfterSeconds);
  if (!Number.isFinite(left) || left <= 0) {
    banner.textContent = `${base}.`;
    return;
  }

  const paint = () => {
    banner.textContent = `${base}. Блокировка будет снята через ${formatRetry(left)}.`;
  };
  paint();

  banCountdownTimer = setInterval(() => {
    left -= 1;
    if (left <= 0) {
      stopBanCountdown();
      banner.classList.remove("is-error");
      banner.classList.add("is-warn");
      banner.textContent = "Бан истек — обновляю статус…";
      checkAccessOnLoad({ refresh: true });
      return;
    }
    paint();
  }, 1000);
}

document.addEventListener("DOMContentLoaded", () => {
  const btn = document.getElementById("download-btn");
  if (btn) btn.addEventListener("click", () => DownloadUI.startDownload());
  checkAccessOnLoad();
});
