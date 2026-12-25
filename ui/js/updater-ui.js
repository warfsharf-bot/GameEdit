/** In-place App Updater UI: sidebar update button, live progress modal, and state sync. */

import { api } from "./bridge.js";
import { getLanguage, translateText } from "./i18n.js";
import { escapeHtml, openModal, showToast } from "./ui-helpers.js";

const UPDATE_ICON_SVG = `
<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <path d="M21 12a9 9 0 1 1-2.64-6.36"/>
  <polyline points="21 3 21 9 15 9"/>
</svg>`;

const ACTIVE_STATES = new Set(["downloading", "verifying", "extracting", "applying"]);

let pollTimer = null;
const listeners = new Set();

export function onUpdateStateChange(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function notifyListeners(store) {
  for (const fn of listeners) {
    try {
      fn(store.update);
    } catch {
      // ignore listener errors
    }
  }
}

export function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n <= 0) return "";
  const isRu = getLanguage() === "ru";
  if (n < 1024) return isRu ? `${n} Б` : `${n} B`;
  if (n < 1024 * 1024) return isRu ? `${(n / 1024).toFixed(1)} КБ` : `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) {
    return isRu ? `${(n / (1024 * 1024)).toFixed(1)} МБ` : `${(n / (1024 * 1024)).toFixed(1)} MB`;
  }
  return isRu ? `${(n / (1024 * 1024 * 1024)).toFixed(2)} ГБ` : `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

const CYRILLIC_RE = /[А-Яа-яЁё]/;

function extractLanguageSection(raw, lang) {
  const text = String(raw || "").replace(/\r\n/g, "\n").trim();
  if (!text) return "";

  // 1. Explicit HTML comment markers: <!-- lang:en --> ... <!-- lang:ru -->
  const commentRe = /<!--\s*(?:lang\s*:\s*)?(ru|en)\s*-->/gi;
  const commentMatches = [...text.matchAll(commentRe)];
  if (commentMatches.length >= 2) {
    const sections = {};
    for (let i = 0; i < commentMatches.length; i += 1) {
      const code = commentMatches[i][1].toLowerCase();
      const start = commentMatches[i].index + commentMatches[i][0].length;
      const end = i + 1 < commentMatches.length ? commentMatches[i + 1].index : text.length;
      sections[code] = text.slice(start, end).trim();
    }
    if (sections[lang]) return sections[lang];
  }

  // 2. Bilingual markdown headings: ## English / ## Русский (or ## EN / ## RU)
  const headingRe = /^#{1,3}\s+(English|EN|Русский|RU)\s*$/gim;
  const headingMatches = [...text.matchAll(headingRe)];
  if (headingMatches.length >= 2) {
    const sections = {};
    for (let i = 0; i < headingMatches.length; i += 1) {
      const label = headingMatches[i][1].toLowerCase();
      const code = label === "english" || label === "en" ? "en" : "ru";
      const start = headingMatches[i].index + headingMatches[i][0].length;
      const end = i + 1 < headingMatches.length ? headingMatches[i + 1].index : text.length;
      sections[code] = text.slice(start, end).trim();
    }
    if (sections[lang]) return sections[lang];
  }

  return text;
}

function formatInlineReleaseMd(text) {
  let html = escapeHtml(text);
  // Inline code spans: `code`
  html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
  // Bold spans: **text**
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  return html;
}

function translateReleaseLine(line, lang) {
  if (lang === "ru" || !CYRILLIC_RE.test(line)) return line;
  const direct = translateText(line);
  if (direct !== line) return direct;
  // Also try matching without bold/code markdown wrappers around a bullet title: "**Title**: desc"
  const leadBold = /^\*\*([^*]+)\*\*(\s*[:—–-]\s*)(.+)$/.exec(line);
  if (leadBold) {
    const trTitle = translateText(leadBold[1].trim());
    const trRest = translateText(leadBold[3].trim());
    if (trTitle !== leadBold[1].trim() || trRest !== leadBold[3].trim()) {
      return `**${trTitle}**${leadBold[2]}${trRest}`;
    }
  }
  return line;
}

function renderMarkdownBlocks(rawText, lang) {
  const lines = String(rawText || "").replace(/\r\n/g, "\n").split("\n");
  const blocks = [];
  let listItems = [];
  let translatedPlain = "";

  const flushList = () => {
    if (!listItems.length) return;
    blocks.push(`<ul class="update-notes-list">${listItems.join("")}</ul>`);
    listItems = [];
  };

  for (const rawLine of lines) {
    const trimmed = rawLine.trim();
    if (!trimmed) {
      flushList();
      continue;
    }

    const hMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (hMatch) {
      flushList();
      const level = hMatch[1].length <= 2 ? "h4" : "h5";
      const content = translateReleaseLine(hMatch[2].trim(), lang);
      translatedPlain += ` ${content}`;
      blocks.push(`<${level} class="update-notes-heading">${formatInlineReleaseMd(content)}</${level}>`);
      continue;
    }

    const liMatch = /^[-*•]\s+(.+)$/.exec(trimmed);
    if (liMatch) {
      const content = translateReleaseLine(liMatch[1].trim(), lang);
      translatedPlain += ` ${content}`;
      listItems.push(`<li>${formatInlineReleaseMd(content)}</li>`);
      continue;
    }

    flushList();
    const content = translateReleaseLine(trimmed, lang);
    translatedPlain += ` ${content}`;
    blocks.push(`<p class="update-notes-para">${formatInlineReleaseMd(content)}</p>`);
  }
  flushList();

  return { html: blocks.join(""), plainText: translatedPlain.trim() };
}

function renderReleaseNotesHtml(rawNotes) {
  const lang = getLanguage();
  const scoped = extractLanguageSection(rawNotes, lang);
  if (!scoped) return "";

  const { html, plainText } = renderMarkdownBlocks(scoped, lang);
  if (lang !== "ru" && CYRILLIC_RE.test(plainText)) {
    const letters = (plainText.match(/[A-Za-zА-Яа-яЁё]/g) || []).length;
    const cyr = (plainText.match(/[А-Яа-яЁё]/g) || []).length;
    if (letters > 0 && cyr / letters > 0.25) {
      return `
        <div class="update-notes-fallback">
          <p class="update-notes-para">${escapeHtml(translateText("Описание этого обновления доступно только на русском языке."))}</p>
          <details class="update-notes-original">
            <summary>${escapeHtml(translateText("Показать оригинал"))}</summary>
            <div class="update-notes-md no-i18n" data-no-i18n="1">${html}</div>
          </details>
        </div>
      `;
    }
  }
  return `<div class="update-notes-md">${html}</div>`;
}

export function isUpdateBusy(state) {
  return Boolean(state && (state.status === "checking" || ACTIVE_STATES.has(state.status)));
}

export function syncUpdateState(store, nextState) {
  if (!nextState || typeof nextState !== "object") return;
  store.update = { ...(store.update || {}), ...nextState };
  updateSidebarUpdateButton(store);
  notifyListeners(store);
}

export function updateSidebarUpdateButton(store) {
  const btn = document.getElementById("sidebar-update-btn");
  const versionText = document.getElementById("sidebar-version-text");
  const actionLabel = document.getElementById("sidebar-update-label");
  if (!btn) return;

  const u = store.update || {};
  const curVer = u.current_version || store.app?.version || "1.1.0";
  const latestVer = u.latest_version || curVer;
  const status = u.status || "idle";

  btn.classList.remove("has-update", "is-busy", "is-error");

  if (versionText) {
    versionText.textContent = `v${curVer}`;
  }

  if (status === "checking") {
    btn.classList.add("is-busy");
    if (actionLabel) actionLabel.textContent = "Проверка...";
    btn.title = "Проверяем наличие новой версии GameEdit";
    return;
  }

  if (ACTIVE_STATES.has(status)) {
    btn.classList.add("has-update", "is-busy");
    const pct = Number(u.progress_pct || 0);
    if (actionLabel) {
      if (status === "downloading") {
        actionLabel.textContent = pct > 0 ? `Загрузка ${pct}%` : "Загрузка...";
      } else if (status === "verifying") {
        actionLabel.textContent = "Проверка...";
      } else if (status === "extracting") {
        actionLabel.textContent = "Распаковка...";
      } else {
        actionLabel.textContent = "Перезапуск...";
      }
    }
    btn.title = u.message || "Идёт обновление GameEdit без сетапа";
    return;
  }

  if (u.update_available) {
    btn.classList.add("has-update");
    if (actionLabel) actionLabel.textContent = `Обновить v${latestVer}`;
    btn.title = `Доступна новая версия GameEdit v${latestVer} — нажмите для обновления без сетапа`;
    return;
  }

  if (status === "error") {
    btn.classList.add("is-error");
    if (actionLabel) actionLabel.textContent = "Обновить";
    btn.title = u.error || "Ошибка проверки обновлений — нажмите, чтобы повторить";
    return;
  }

  if (actionLabel) actionLabel.textContent = "Обновить";
  btn.title = `GameEdit v${curVer} — проверить и установить обновления без сетапа`;
}

function stopPolling() {
  if (pollTimer !== null) {
    clearInterval(pollTimer);
    pollTimer = null;
  }
}

export function startUpdatePolling(store) {
  stopPolling();
  pollTimer = setInterval(async () => {
    try {
      const st = await api.getUpdateStatus();
      syncUpdateState(store, st);
      if (!ACTIVE_STATES.has(st.status) && st.status !== "checking") {
        stopPolling();
        if (st.status === "error" && st.error) {
          showToast(st.error);
        }
      }
    } catch {
      stopPolling();
    }
  }, 450);
}

export async function triggerUpdateCheck(store, { silent = false } = {}) {
  if (isUpdateBusy(store.update)) {
    return store.update;
  }
  syncUpdateState(store, {
    status: "checking",
    error: "",
    message: "Проверяем наличие обновлений...",
  });
  try {
    const st = await api.checkForUpdates();
    syncUpdateState(store, st);
    if (st.status === "error") {
      if (!silent) showToast(st.error || "Не удалось проверить обновления");
    } else if (st.update_available) {
      showToast(`Доступно обновление GameEdit v${st.latest_version}!`);
    } else if (!silent) {
      showToast(st.message || `Установлена актуальная версия v${st.current_version}`);
    }
    return st;
  } catch (err) {
    syncUpdateState(store, {
      status: "error",
      error: err.message,
      message: "",
    });
    if (!silent) showToast(err.message);
    return store.update;
  }
}

export async function triggerInstallUpdate(store) {
  if (ACTIVE_STATES.has(store.update?.status)) {
    return store.update;
  }
  try {
    const st = await api.installAppUpdate();
    syncUpdateState(store, st);
    if (ACTIVE_STATES.has(st.status)) {
      startUpdatePolling(store);
      showToast(`Обновление до v${st.latest_version} запущено — сетап не потребуется`);
    } else if (st.status === "up_to_date") {
      showToast(st.message || "У вас уже установлена последняя версия");
    }
    return st;
  } catch (err) {
    syncUpdateState(store, {
      status: "error",
      error: err.message,
      message: "",
    });
    showToast(err.message);
    return store.update;
  }
}

export function renderUpdateStatusHtml(u) {
  const curVer = u.current_version || "1.1.0";
  const latestVer = u.latest_version || curVer;
  const status = u.status || "idle";
  const busy = ACTIVE_STATES.has(status);
  const pct = Math.max(0, Math.min(100, Number(u.progress_pct || 0)));
  const sizeText = formatBytes(u.size_bytes);
  const dlText = formatBytes(u.downloaded_bytes);
  const totalText = formatBytes(u.total_bytes || u.size_bytes);

  const badgeHtml = u.verified_signature
    ? `<span class="tag-chip">Подпись Ed25519</span>`
    : u.has_checksum
      ? `<span class="tag-chip">Проверка SHA-256</span>`
      : "";

  const progressBlock = busy
    ? `
      <div class="update-progress-wrap">
        <div class="update-progress-head">
          <span>${escapeHtml(u.message || "Обновление...")}</span>
          <span class="tabular">${status === "downloading" && totalText ? `${dlText} / ${totalText} · ` : ""}${pct}%</span>
        </div>
        <div class="update-progress-track">
          <div class="update-progress-fill ${status !== "downloading" ? "indeterminate" : ""}" style="width:${status === "downloading" ? pct : 100}%"></div>
        </div>
      </div>
    `
    : "";

  const notesBlock = u.release_notes
    ? `
      <div class="update-notes-box">
        <div class="update-notes-title">Что нового в v${escapeHtml(latestVer)}</div>
        <div class="update-notes-text">${renderReleaseNotesHtml(u.release_notes)}</div>
      </div>
    `
    : "";

  const errorBlock =
    status === "error" && u.error
      ? `<div class="update-alert is-error">${escapeHtml(u.error)}</div>`
      : "";

  const devNote =
    u.can_self_update === false
      ? `<div class="update-alert is-info">Запущен режим разработки (<code>python main.py</code>). Мгновенная замена файлов без сетапа активна в собранной версии <code>GameEdit.exe</code>.</div>`
      : "";

  const lowIntNote = u.is_low_integrity
    ? `<div class="update-alert is-warn">Обнаружен режим Windows Low Integrity. Если обновление не сможет перезаписать папку, установите GameEdit в <code>C:\\Program Files\\GameEdit</code>.</div>`
    : "";

  return `
    <div class="update-summary-row">
      <div class="update-version-pills">
        <span class="tag-chip muted">Текущая: v${escapeHtml(curVer)}</span>
        ${
          u.update_available
            ? `<span class="update-arrow">→</span><span class="tag-chip update-chip-new">Новая: v${escapeHtml(latestVer)}</span>`
            : ""
        }
        ${sizeText && u.update_available ? `<span class="tag-chip muted">${escapeHtml(sizeText)}</span>` : ""}
        ${badgeHtml}
      </div>
      <div class="card-caption" style="margin-top:6px">
        ${escapeHtml(
          u.message ||
            (u.update_available
              ? `Доступно обновление до v${latestVer}. Программа обновится и перезапустится сама — профили, прицелы и лицензия сохранятся.`
              : "Нажмите «Проверить обновления», чтобы найти новую версию GameEdit.")
        )}
      </div>
    </div>
    ${progressBlock}
    ${errorBlock}
    ${notesBlock}
    ${devNote}
    ${lowIntNote}
  `;
}

export function openAppUpdateModal(store, { autoCheck = true } = {}) {
  let unsubscribe = null;

  const buildBody = (u) => {
    const busy = isUpdateBusy(u);
    const canInstall = Boolean(u.update_available && !busy);
    return `
      <div class="update-modal-content">
        ${renderUpdateStatusHtml(u)}
        <div class="modal-actions" style="margin-top:12px">
          <button type="button" class="btn btn-ghost btn-sm" id="modal-update-check" ${busy ? "disabled" : ""}>
            ${u.status === "checking" ? "Проверка..." : "Проверить снова"}
          </button>
          ${
            u.update_available
              ? `
                <button type="button" class="btn btn-primary btn-sm" id="modal-update-install" ${!canInstall ? "disabled" : ""}>
                  ${ACTIVE_STATES.has(u.status) ? "Обновляем..." : `Обновить до v${escapeHtml(u.latest_version)}`}
                </button>
              `
              : ""
          }
        </div>
      </div>
    `;
  };

  openModal("Обновление GameEdit (без сетапа)", buildBody(store.update || {}), (bodyEl, close) => {
    const bindButtons = () => {
      bodyEl.querySelector("#modal-update-check")?.addEventListener("click", () => {
        triggerUpdateCheck(store, { silent: false });
      });
      bodyEl.querySelector("#modal-update-install")?.addEventListener("click", () => {
        triggerInstallUpdate(store);
      });
    };

    const rerender = (nextState) => {
      const backdrop = document.getElementById("modal-backdrop");
      if (!backdrop || backdrop.classList.contains("hidden")) {
        if (unsubscribe) {
          unsubscribe();
          unsubscribe = null;
        }
        return;
      }
      bodyEl.innerHTML = buildBody(nextState || store.update || {});
      bindButtons();
    };

    unsubscribe = onUpdateStateChange(rerender);
    bindButtons();

    const backdropEl = document.getElementById("modal-backdrop");
    const onCleanup = () => {
      if (unsubscribe) {
        unsubscribe();
        unsubscribe = null;
      }
    };
    if (backdropEl) {
      const obs = new MutationObserver(() => {
        if (backdropEl.classList.contains("hidden")) {
          onCleanup();
          obs.disconnect();
        }
      });
      obs.observe(backdropEl, { attributes: true, attributeFilter: ["class"] });
    }

    const curStatus = store.update?.status || "idle";
    if (autoCheck && !isUpdateBusy(store.update) && !store.update?.update_available && curStatus !== "available") {
      triggerUpdateCheck(store, { silent: true });
    }
  });
}

export { UPDATE_ICON_SVG };
