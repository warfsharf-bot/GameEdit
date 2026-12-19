/** Settings module: 1-Click Google Sign-In, 7 Curated Themes, and Full Theme Customizer. */

import { api } from "../bridge.js";
import { openProUpgradeModal, proBadgeHtml, syncProBundle } from "../pro-ui.js";
import {
  DEFAULT_CUSTOM_THEME,
  FONT_PRESETS,
  GOOGLE_G_SVG,
  THEMES,
  customThemeFromPreset,
  decodeCustomThemeCode,
  encodeCustomThemeCode,
  generateRandomCustomTheme,
  getInitials,
  getThemeById,
  isLightColor,
  normalizeHex,
  previewThemeLive,
  sanitizeCustomTheme,
} from "../theme.js";
import { copyToClipboard, escapeHtml, openModal, renderSectionHero, showToast } from "../ui-helpers.js";
import {
  isUpdateBusy,
  onUpdateStateChange,
  renderUpdateStatusHtml,
  triggerInstallUpdate,
  triggerUpdateCheck,
} from "../updater-ui.js";

const GOOGLE_VERIFIED_SVG = `
<svg viewBox="0 0 20 20" width="14" height="14" fill="currentColor" aria-hidden="true">
  <path fill-rule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16zm3.707-9.293a1 1 0 0 0-1.414-1.414L9 10.586 7.707 9.293a1 1 0 0 0-1.414 1.414l2 2a1 1 0 0 0 1.414 0l4-4z" clip-rule="evenodd"/>
</svg>`;

const BANNER_PREVIEWS = [
  {
    id: "converter",
    label: "Конвертер",
    banner: "assets/banners/converter.svg",
    eyebrow: "Aim Calibration · 20 игр",
    title: "Конвертер сенсы и ADS",
    description: "Переносите мышечную память между шутерами с сохранением cm/360°.",
    chips: ["20 игр", "cm/360° · eDPI"],
  },
  {
    id: "games",
    label: "Игры",
    banner: "assets/banners/games.svg",
    eyebrow: "Games Hub · 14 шутеров",
    title: "Игровой хаб GameEdit",
    description: "Проверенные про-бинды, авто-оптимизация конфига и настройки киберов.",
    chips: ["14 игр", "Про-бинды"],
  },
  {
    id: "crosshair",
    label: "Прицелы",
    banner: "assets/banners/crosshair.svg",
    eyebrow: "Crosshair Lab · Оверлей прицела",
    title: "Лаборатория прицелов",
    description: "Настраивайте идеальный прицел с живым оверлеем поверх любых игр.",
    chips: ["12 фонов", "Хоткеи"],
  },
  {
    id: "tweaks",
    label: "Твики",
    banner: "assets/banners/tweaks.svg",
    eyebrow: "Windows Tweaks · Input Lag",
    title: "Оптимизация Windows",
    description: "Безопасные твики для снижения задержки и стабильного FPS.",
    chips: ["Безопасно", "Откат в 1 клик"],
  },
  {
    id: "profiles",
    label: "Профили",
    banner: "assets/banners/profiles.svg",
    eyebrow: "Aim Profiles · Пресеты",
    title: "Сохранённые профили",
    description: "Все ваши связки сенсы, DPI и история конвертаций в одном месте.",
    chips: ["Экспорт JSON", "История"],
  },
  {
    id: "settings",
    label: "Настройки",
    banner: "assets/banners/settings.svg",
    eyebrow: "",
    title: "Настройки GameEdit",
    description: "Google-аккаунт, подписка PRO, авто-обновление и конструктор тем.",
    chips: ["Кастомизация", "Баннеры"],
  },
];

export function createSettingsView(store) {
  function syncBundle(bundle) {
    syncProBundle(store, bundle);
  }

  return function mountSettings(root, { actionsEl, params }) {
    let pollTimer = null;
    let authPending = false;
    let pendingAuthUrl = "";
    let mounted = true;
    let unsubUpdate = null;

    // Theme Customizer state
    let customizerOpen = true;
    let previewBannerId = "converter";
    let customDraft = sanitizeCustomTheme(store.activeAccount?.custom_theme);
    let saveTimer = null;
    let saveStatus = "idle"; // idle | saving | saved
    let themeReqSeq = 0;

    function stopPolling() {
      if (pollTimer !== null) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    }

    function clearSaveTimer() {
      if (saveTimer !== null) {
        clearTimeout(saveTimer);
        saveTimer = null;
      }
    }

    function setSaveStatusText(status) {
      saveStatus = status;
      const el = root.querySelector("#tc-save-status");
      if (!el) return;
      if (status === "saving") {
        el.textContent = "Сохранение...";
      } else if (status === "saved") {
        el.textContent = "Сохранено автоматически";
      } else {
        el.textContent = "Все изменения применяются мгновенно";
      }
    }

    function updateCustomCardPreviewInPlace() {
      const card = root.querySelector('[data-select-theme="custom"]');
      if (!card) return;
      const preview = card.querySelector(".theme-preview");
      const side = card.querySelector(".theme-preview-side");
      const sideAccent = side?.querySelector("span");
      const main = card.querySelector(".theme-preview-main");
      const bar = card.querySelector(".theme-preview-bar");
      const dots = card.querySelectorAll(".theme-preview-dot");
      const nameEl = card.querySelector(".theme-card-name");

      if (preview) preview.style.background = customDraft.bg_app;
      if (side) side.style.background = customDraft.bg_sidebar;
      if (sideAccent) sideAccent.style.background = customDraft.accent;
      if (main) main.style.background = customDraft.bg_surface;
      if (bar) {
        bar.style.background = `linear-gradient(90deg, ${customDraft.accent}, ${customDraft.accent_secondary})`;
      }
      if (dots[0]) dots[0].style.background = customDraft.accent;
      if (dots[1]) dots[1].style.background = customDraft.accent_secondary;
      if (nameEl) nameEl.textContent = customDraft.name || "Своя тема";

      const badgeChip = root.querySelector("#themes-active-chip");
      if (badgeChip && store.activeAccount?.theme === "custom") {
        badgeChip.textContent = customDraft.name || "Своя тема";
      }
    }

    function markCustomCardActiveInPlace() {
      root.querySelectorAll("[data-select-theme]").forEach((btn) => {
        const isCustom = btn.dataset.selectTheme === "custom";
        btn.classList.toggle("active", isCustom);
        const meta = btn.querySelector(".theme-card-meta");
        const existingChip = meta?.querySelector(".tag-chip");
        if (isCustom) {
          if (!existingChip && meta) {
            meta.insertAdjacentHTML("beforeend", `<span class="tag-chip">Выбрана</span>`);
          }
        } else if (existingChip) {
          existingChip.remove();
        }
      });
      const badgeChip = root.querySelector("#themes-active-chip");
      if (badgeChip) badgeChip.textContent = customDraft.name || "Своя тема";
    }

    async function persistCustomTheme({ toast = false } = {}) {
      clearSaveTimer();
      const reqId = ++themeReqSeq;
      setSaveStatusText("saving");
      try {
        const payload = sanitizeCustomTheme(customDraft);
        customDraft = payload;
        const bundle = await api.updateAccount({
          theme: "custom",
          custom_theme: payload,
        });
        if (!mounted || reqId !== themeReqSeq) return;
        syncBundle(bundle);
        setSaveStatusText("saved");
        markCustomCardActiveInPlace();
        updateCustomCardPreviewInPlace();
        if (toast) {
          showToast(`Своя тема «${payload.name}» сохранена`);
        }
      } catch (err) {
        if (!mounted || reqId !== themeReqSeq) return;
        setSaveStatusText("idle");
        showToast(err.message);
      }
    }

    function scheduleCustomSave() {
      clearSaveTimer();
      setSaveStatusText("saving");
      saveTimer = setTimeout(() => {
        persistCustomTheme({ toast: false });
      }, 360);
    }

    function applyDraftLive(patch, { rerender = false, saveNow = false } = {}) {
      customDraft = sanitizeCustomTheme({ ...customDraft, ...patch });
      if (store.activeAccount) {
        store.activeAccount.theme = "custom";
        store.activeAccount.custom_theme = { ...customDraft };
      }
      previewThemeLive("custom", customDraft);
      if (rerender) {
        render();
      } else {
        markCustomCardActiveInPlace();
        updateCustomCardPreviewInPlace();
      }
      if (saveNow) {
        persistCustomTheme({ toast: false });
      } else {
        scheduleCustomSave();
      }
    }

    function updateTopbarActions() {
      const googleAccounts = store.accounts || [];
      actionsEl.innerHTML = `
        <button type="button" class="btn btn-google btn-sm" id="btn-top-google-signin" ${authPending ? "disabled" : ""}>
          <span class="btn-google-icon">${GOOGLE_G_SVG}</span>
          <span>${googleAccounts.length > 0 ? "Добавить аккаунт Google" : "Войти через Google"}</span>
        </button>
      `;

      actionsEl.querySelector("#btn-top-google-signin")?.addEventListener("click", () => {
        beginGoogleSignIn();
      });
    }

    function startPolling() {
      stopPolling();
      pollTimer = setInterval(async () => {
        if (!mounted) {
          stopPolling();
          return;
        }
        try {
          const st = await api.getGoogleAuthStatus();
          if (!mounted) return;
          if (st.status === "pending") {
            return;
          }
          stopPolling();
          authPending = false;
          pendingAuthUrl = "";

          if (st.status === "completed") {
            if (st.bundle) {
              syncBundle(st.bundle);
              customDraft = sanitizeCustomTheme(store.activeAccount?.custom_theme);
            }
            const name = st.profile?.name || store.activeAccount?.name || "Google";
            showToast(`Вы вошли как ${name}`);
            render();
          } else if (st.status === "error") {
            showToast(st.error || "Не удалось выполнить вход через Google");
            render();
          } else if (st.status === "cancelled") {
            showToast("Вход через Google отменён");
            render();
          } else {
            render();
          }
        } catch (err) {
          stopPolling();
          authPending = false;
          pendingAuthUrl = "";
          if (mounted) {
            showToast(err.message);
            render();
          }
        }
      }, 650);
    }

    async function beginGoogleSignIn() {
      if (authPending) return;
      try {
        const res = await api.startGoogleAuth();
        authPending = true;
        pendingAuthUrl = res.auth_url || "";
        render();
        startPolling();
        showToast("Выберите аккаунт Google в открывшемся окне браузера");
      } catch (err) {
        authPending = false;
        pendingAuthUrl = "";
        showToast(err.message);
        render();
      }
    }

    function renderAvatar(acc) {
      const pic = acc.picture_data || acc.picture || "";
      if (pic) {
        return `
          <div class="account-card-avatar is-photo">
            <img src="${escapeHtml(pic)}" alt="${escapeHtml(acc.name)}" referrerpolicy="no-referrer" />
            <span class="account-google-badge" title="Аккаунт Google">${GOOGLE_G_SVG}</span>
          </div>
        `;
      }
      return `
        <div class="account-card-avatar" style="background:linear-gradient(135deg, ${escapeHtml(acc.avatar_color || "#38bdf8")}, var(--accent-secondary))">
          ${escapeHtml(getInitials(acc.name))}
          <span class="account-google-badge" title="Аккаунт Google">${GOOGLE_G_SVG}</span>
        </div>
      `;
    }

    function renderGoogleSection(googleAccounts) {
      if (authPending) {
        return `
          <div class="google-pending-box">
            <div class="google-spinner" aria-hidden="true"></div>
            <div class="google-pending-text">
              <div class="google-pending-title">Выберите аккаунт Google в браузере...</div>
              <div class="card-caption">
                Мы открыли страницу входа Google в вашем браузере. После выбора аккаунта GameEdit войдёт автоматически.
              </div>
            </div>
            <div class="google-pending-actions">
              ${
                pendingAuthUrl
                  ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-reopen-google">Открыть браузер снова</button>`
                  : ""
              }
              <button type="button" class="btn btn-danger-ghost btn-sm" id="btn-cancel-google">Отмена</button>
            </div>
          </div>
        `;
      }

      if (googleAccounts.length === 0) {
        return `
          <div class="google-auth-hero">
            <div class="google-auth-hero-copy">
              <h3 class="google-auth-title">Войдите через аккаунт Google</h3>
              <p class="google-auth-desc">
                Нажмите кнопку ниже — откроется ваш браузер, где вы сможете выбрать нужный аккаунт Google.
                Все ваши профили сенсы, сохранённые прицелы, история и тема оформления сохранятся для выбранного аккаунта.
              </p>

              <div class="google-auth-cta-row">
                <button type="button" class="btn btn-google" id="btn-hero-google-signin">
                  <span class="btn-google-icon">${GOOGLE_G_SVG}</span>
                  <span>Войти через Google</span>
                </button>
              </div>
            </div>
          </div>
        `;
      }

      return `
        <div class="accounts-grid">
          ${googleAccounts
            .map(
              (acc) => `
              <article class="account-card ${acc.is_active ? "active" : ""}">
                <div class="account-card-head">
                  ${renderAvatar(acc)}
                  <div style="min-width:0;flex:1">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                      <strong class="account-card-name">${escapeHtml(acc.name)}</strong>
                      ${acc.is_active ? `<span class="tag-chip">Активен</span>` : ""}
                      ${
                        acc.email_verified
                          ? `<span class="verified-chip" title="Подтверждённый аккаунт Google">${GOOGLE_VERIFIED_SVG} Google</span>`
                          : ""
                      }
                    </div>
                    <div class="account-card-email" title="${escapeHtml(acc.email)}">
                      ${escapeHtml(acc.email)}
                    </div>
                  </div>
                </div>

                <div class="account-card-stats">
                  <span class="tag-chip muted">Профилей: ${acc.presets_count ?? 0}</span>
                  <span class="tag-chip muted">Прицелов: ${acc.crosshairs_count ?? 0}</span>
                  <span class="tag-chip muted">Истории: ${acc.history_count ?? 0}</span>
                </div>

                <div class="account-card-actions">
                  <div style="display:flex;gap:6px;flex-wrap:wrap">
                    ${
                      acc.is_active
                        ? `<button type="button" class="btn btn-ghost btn-sm" data-refresh-google="${escapeHtml(acc.id)}">Обновить профиль</button>`
                        : `<button type="button" class="btn btn-primary btn-sm" data-switch-acc="${escapeHtml(acc.id)}">Переключить</button>`
                    }
                  </div>
                  <button type="button" class="btn btn-danger-ghost btn-sm" data-signout-google="${escapeHtml(acc.id)}">Выйти</button>
                </div>
              </article>
            `
            )
            .join("")}
        </div>
      `;
    }

    function renderColorField(key, label, disabled = false) {
      const val = normalizeHex(customDraft[key], "#000000");
      return `
        <div class="tc-color-item ${disabled ? "is-disabled" : ""}" data-tc-wrap="${escapeHtml(key)}">
          <span class="tc-color-label">${escapeHtml(label)}</span>
          <div class="tc-color-control">
            <input
              type="color"
              class="tc-color-input"
              data-tc-color="${escapeHtml(key)}"
              value="${escapeHtml(val)}"
              aria-label="${escapeHtml(label)}"
            />
            <input
              type="text"
              class="tc-hex-input"
              data-tc-hex="${escapeHtml(key)}"
              value="${escapeHtml(val.toUpperCase())}"
              maxlength="7"
              spellcheck="false"
              autocomplete="off"
              aria-label="${escapeHtml(label)} HEX"
            />
          </div>
        </div>
      `;
    }

    function renderThemeCustomizer() {
      if (!customizerOpen) return "";
      const activePreview =
        BANNER_PREVIEWS.find((b) => b.id === previewBannerId) || BANNER_PREVIEWS[0];
      const bannerAuto = Boolean(customDraft.banner_auto);

      return `
        <div class="theme-customizer-wrap" id="theme-customizer-panel">
          <div class="theme-customizer-head">
            <div>
              <h3 class="card-title">Конструктор своей темы</h3>
              <div class="card-caption">
                Меняйте любые цвета, баннеры разделов, скругление, свечение и шрифт — интерфейс и баннеры обновляются в реальном времени
              </div>
            </div>
            <div class="theme-customizer-actions">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-tc-random-dark">🎲 Случайная тёмная</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-tc-random-light">☀ Случайная светлая</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-tc-share">⇄ Код темы</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-tc-reset">Сбросить</button>
              <button type="button" class="btn btn-primary btn-sm" id="btn-tc-save">Сохранить</button>
            </div>
          </div>

          <div class="tc-preset-strip">
            <span class="tc-preset-label">Взять за основу:</span>
            ${THEMES.map(
              (t) => `
              <button type="button" class="tc-preset-pill" data-tc-seed="${escapeHtml(t.id)}">
                <span class="tc-preset-swatch" style="background:linear-gradient(135deg, ${t.bg} 45%, ${t.accent} 45%)"></span>
                <span>${escapeHtml(t.name)}</span>
              </button>
            `
            ).join("")}
          </div>

          <!-- Live Banner Preview Switcher -->
          <div class="tc-banner-preview-box">
            <div class="tc-banner-tabs">
              <span class="field-label">Живой предпросмотр баннеров под тему</span>
              <div class="pill-group">
                ${BANNER_PREVIEWS.map(
                  (b) => `
                  <button
                    type="button"
                    class="pill-btn ${b.id === activePreview.id ? "active" : ""}"
                    data-tc-banner-tab="${escapeHtml(b.id)}"
                  >${escapeHtml(b.label)}</button>
                `
                ).join("")}
              </div>
            </div>
            <div class="tc-banner-mini" id="tc-banner-preview-slot">
              ${renderSectionHero(activePreview)}
            </div>
          </div>

          <div class="tc-groups-grid">
            <!-- Group 1: Backgrounds -->
            <div class="tc-group">
              <div class="tc-group-head">
                <span class="tc-group-title">Фоны и поверхности</span>
              </div>
              <div class="tc-color-grid">
                ${renderColorField("bg_app", "Фон окна")}
                ${renderColorField("bg_sidebar", "Сайдбар и шапка")}
                ${renderColorField("bg_surface", "Карточки и панели")}
                ${renderColorField("bg_input", "Поля ввода и списки")}
              </div>
            </div>

            <!-- Group 2: Accents & Typography -->
            <div class="tc-group">
              <div class="tc-group-head">
                <span class="tc-group-title">Акценты, текст и границы</span>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-tc-auto-text" title="Подобрать читаемый цвет текста под фон">
                  Авто-контраст
                </button>
              </div>
              <div class="tc-color-grid">
                ${renderColorField("accent", "Основной акцент")}
                ${renderColorField("accent_secondary", "Второй акцент / градиент")}
                ${renderColorField("text_primary", "Основной текст")}
                ${renderColorField("text_secondary", "Второстепенный текст")}
                ${renderColorField("border_color", "Цвет границ")}
              </div>
            </div>

            <!-- Group 3: Banners -->
            <div class="tc-group">
              <div class="tc-group-head">
                <span class="tc-group-title">Баннеры разделов</span>
                <label class="toggle-label">
                  <input type="checkbox" id="tc-banner-auto" ${bannerAuto ? "checked" : ""} />
                  <span>Авто под тему</span>
                </label>
              </div>
              <div class="tc-color-grid">
                ${renderColorField("banner_bg_1", "Градиент баннера (старт)", bannerAuto)}
                ${renderColorField("banner_bg_2", "Градиент баннера (финиш)", bannerAuto)}
              </div>
              <div class="tc-slider-list">
                <div class="tc-slider-row">
                  <div class="tc-slider-head">
                    <span>Яркость векторной графики баннеров</span>
                    <span class="tc-slider-val" id="tc-val-banner_art_opacity">${customDraft.banner_art_opacity}%</span>
                  </div>
                  <input
                    type="range"
                    class="tc-range"
                    data-tc-range="banner_art_opacity"
                    min="0"
                    max="100"
                    step="1"
                    value="${customDraft.banner_art_opacity}"
                  />
                </div>
              </div>
            </div>

            <!-- Group 4: Style, Geometry & Font -->
            <div class="tc-group">
              <div class="tc-group-head">
                <span class="tc-group-title">Стиль, геометрия и шрифт</span>
              </div>
              <div class="field">
                <label class="tc-color-label" for="tc-name-input">Название темы</label>
                <input
                  id="tc-name-input"
                  class="input-box"
                  type="text"
                  maxlength="32"
                  placeholder="Моя тема"
                  value="${escapeHtml(customDraft.name)}"
                />
              </div>
              <div class="tc-slider-list">
                <div class="tc-slider-row">
                  <div class="tc-slider-head">
                    <span>Скругление углов</span>
                    <span class="tc-slider-val" id="tc-val-radius">${customDraft.radius}px</span>
                  </div>
                  <input
                    type="range"
                    class="tc-range"
                    data-tc-range="radius"
                    min="4"
                    max="24"
                    step="1"
                    value="${customDraft.radius}"
                  />
                </div>
                <div class="tc-slider-row">
                  <div class="tc-slider-head">
                    <span>Интенсивность свечения (неон)</span>
                    <span class="tc-slider-val" id="tc-val-glow_intensity">${customDraft.glow_intensity}%</span>
                  </div>
                  <input
                    type="range"
                    class="tc-range"
                    data-tc-range="glow_intensity"
                    min="0"
                    max="150"
                    step="5"
                    value="${customDraft.glow_intensity}"
                  />
                </div>
                <div class="tc-slider-row">
                  <div class="tc-slider-head">
                    <span>Чёткость границ</span>
                    <span class="tc-slider-val" id="tc-val-border_strength">${customDraft.border_strength}%</span>
                  </div>
                  <input
                    type="range"
                    class="tc-range"
                    data-tc-range="border_strength"
                    min="40"
                    max="220"
                    step="5"
                    value="${customDraft.border_strength}"
                  />
                </div>
              </div>
              <div class="field">
                <span class="tc-color-label">Шрифт интерфейса</span>
                <div class="pill-group">
                  ${Object.values(FONT_PRESETS)
                    .map(
                      (fp) => `
                    <button
                      type="button"
                      class="pill-btn ${customDraft.font_preset === fp.id ? "active" : ""}"
                      data-tc-font="${escapeHtml(fp.id)}"
                    >${escapeHtml(fp.label)}</button>
                  `
                    )
                    .join("")}
                </div>
              </div>
            </div>
          </div>

          <div class="tc-status-bar">
            <span class="card-caption" id="tc-save-status">
              ${
                saveStatus === "saved"
                  ? "Сохранено автоматически"
                  : saveStatus === "saving"
                    ? "Сохранение..."
                    : "Все изменения применяются мгновенно"
              }
            </span>
          </div>
        </div>
      `;
    }

    function openShareThemeModal() {
      const currentCode = encodeCustomThemeCode(customDraft);
      openModal(
        "Экспорт / Импорт темы",
        `
          <div class="stack-lg" style="gap:14px">
            <div class="field">
              <div class="field-row">
                <label class="field-label" for="tc-export-code">Код вашей темы</label>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-tc-copy-code">Копировать код</button>
              </div>
              <textarea id="tc-export-code" class="input-box tc-code-textarea" readonly>${escapeHtml(currentCode)}</textarea>
            </div>
            <div class="field">
              <label class="field-label" for="tc-import-code">Вставьте код темы (GETHEME-... или JSON)</label>
              <textarea
                id="tc-import-code"
                class="input-box tc-code-textarea"
                placeholder="GETHEME-eyJuYW1lIjoi..."
                spellcheck="false"
              ></textarea>
              <div class="card-caption" id="tc-import-error" style="color:var(--danger);min-height:16px"></div>
            </div>
            <div style="display:flex;justify-content:flex-end;gap:8px">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-tc-modal-close">Закрыть</button>
              <button type="button" class="btn btn-primary btn-sm" id="btn-tc-apply-import">Применить тему</button>
            </div>
          </div>
        `,
        (bodyEl, close) => {
          bodyEl.querySelector("#btn-tc-copy-code")?.addEventListener("click", async () => {
            const ok = await copyToClipboard(currentCode);
            showToast(ok ? "Код темы скопирован в буфер обмена" : "Не удалось скопировать код");
          });
          bodyEl.querySelector("#btn-tc-modal-close")?.addEventListener("click", close);
          bodyEl.querySelector("#btn-tc-apply-import")?.addEventListener("click", () => {
            const input = bodyEl.querySelector("#tc-import-code");
            const errEl = bodyEl.querySelector("#tc-import-error");
            try {
              const decoded = decodeCustomThemeCode(input?.value || "");
              close();
              customizerOpen = true;
              applyDraftLive(decoded, { rerender: true, saveNow: true });
              showToast(`Тема «${decoded.name}» импортирована`);
            } catch (err) {
              if (errEl) errEl.textContent = err.message || "Неверный формат кода темы.";
            }
          });
        }
      );
    }

    function bindCustomizerEvents() {
      const panel = root.querySelector("#theme-customizer-panel");
      if (!panel) return;

      panel.querySelectorAll("[data-tc-seed]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const seeded = customThemeFromPreset(btn.dataset.tcSeed);
          applyDraftLive(seeded, { rerender: true, saveNow: true });
          showToast(`Палитра «${getThemeById(btn.dataset.tcSeed).name}» загружена в конструктор`);
        });
      });

      panel.querySelectorAll("[data-tc-banner-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          previewBannerId = btn.dataset.tcBannerTab;
          panel.querySelectorAll("[data-tc-banner-tab]").forEach((b) => {
            b.classList.toggle("active", b.dataset.tcBannerTab === previewBannerId);
          });
          const slot = panel.querySelector("#tc-banner-preview-slot");
          const item = BANNER_PREVIEWS.find((b) => b.id === previewBannerId) || BANNER_PREVIEWS[0];
          if (slot) slot.innerHTML = renderSectionHero(item);
        });
      });

      panel.querySelectorAll("[data-tc-color]").forEach((colorInput) => {
        const key = colorInput.dataset.tcColor;
        const hexInput = panel.querySelector(`[data-tc-hex="${key}"]`);
        colorInput.addEventListener("input", () => {
          const val = normalizeHex(colorInput.value, customDraft[key]);
          if (hexInput) hexInput.value = val.toUpperCase();
          applyDraftLive({ [key]: val });
        });
      });

      panel.querySelectorAll("[data-tc-hex]").forEach((hexInput) => {
        const key = hexInput.dataset.tcHex;
        const colorInput = panel.querySelector(`[data-tc-color="${key}"]`);
        hexInput.addEventListener("input", () => {
          const raw = hexInput.value.trim();
          const withHash = raw.startsWith("#") ? raw : `#${raw}`;
          if (/^#[0-9a-fA-F]{6}$/.test(withHash)) {
            const norm = withHash.toLowerCase();
            if (colorInput) colorInput.value = norm;
            applyDraftLive({ [key]: norm });
          }
        });
        hexInput.addEventListener("blur", () => {
          hexInput.value = normalizeHex(customDraft[key], "#000000").toUpperCase();
        });
      });

      panel.querySelectorAll("[data-tc-range]").forEach((slider) => {
        const key = slider.dataset.tcRange;
        const valEl = panel.querySelector(`#tc-val-${key}`);
        slider.addEventListener("input", () => {
          const num = Number(slider.value);
          if (valEl) {
            valEl.textContent = key === "radius" ? `${num}px` : `${num}%`;
          }
          applyDraftLive({ [key]: num });
        });
      });

      const bannerAutoCheck = panel.querySelector("#tc-banner-auto");
      bannerAutoCheck?.addEventListener("change", () => {
        const isAuto = Boolean(bannerAutoCheck.checked);
        panel.querySelector('[data-tc-wrap="banner_bg_1"]')?.classList.toggle("is-disabled", isAuto);
        panel.querySelector('[data-tc-wrap="banner_bg_2"]')?.classList.toggle("is-disabled", isAuto);
        applyDraftLive({ banner_auto: isAuto });
      });

      const nameInput = panel.querySelector("#tc-name-input");
      nameInput?.addEventListener("input", () => {
        const nextName = nameInput.value.slice(0, 32);
        applyDraftLive({ name: nextName || "Моя тема" });
      });

      panel.querySelectorAll("[data-tc-font]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const fontId = btn.dataset.tcFont;
          panel.querySelectorAll("[data-tc-font]").forEach((b) => {
            b.classList.toggle("active", b.dataset.tcFont === fontId);
          });
          applyDraftLive({ font_preset: fontId });
        });
      });

      panel.querySelector("#btn-tc-auto-text")?.addEventListener("click", () => {
        const light = isLightColor(customDraft.bg_surface);
        const textPrimary = light ? "#0f172a" : "#f8fafc";
        const textSecondary = light ? "#475569" : "#94a3b8";
        applyDraftLive({ text_primary: textPrimary, text_secondary: textSecondary }, { rerender: true });
        showToast("Контраст текста подобран автоматически");
      });

      panel.querySelector("#btn-tc-random-dark")?.addEventListener("click", () => {
        const rnd = generateRandomCustomTheme({ light: false });
        applyDraftLive(rnd, { rerender: true, saveNow: true });
        showToast("Сгенерирована новая тёмная палитра");
      });

      panel.querySelector("#btn-tc-random-light")?.addEventListener("click", () => {
        const rnd = generateRandomCustomTheme({ light: true });
        applyDraftLive(rnd, { rerender: true, saveNow: true });
        showToast("Сгенерирована новая светлая палитра");
      });

      panel.querySelector("#btn-tc-share")?.addEventListener("click", () => {
        openShareThemeModal();
      });

      panel.querySelector("#btn-tc-reset")?.addEventListener("click", () => {
        applyDraftLive({ ...DEFAULT_CUSTOM_THEME }, { rerender: true, saveNow: true });
        showToast("Настройки своей темы сброшены");
      });

      panel.querySelector("#btn-tc-save")?.addEventListener("click", () => {
        persistCustomTheme({ toast: true });
      });
    }

    function render() {
      const active = store.activeAccount || {
        id: "guest",
        name: "Гость",
        email: "",
        is_google: false,
        is_guest: true,
        theme: "cyber_cyan",
        custom_theme: DEFAULT_CUSTOM_THEME,
      };
      const googleAccounts = store.accounts || [];
      const currentTheme = getThemeById(active.theme, active.custom_theme || customDraft);
      const customCardPreview = sanitizeCustomTheme(customDraft);

      updateTopbarActions();

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/settings.svg",
            eyebrow: "",
            title: "Настройки GameEdit",
            description:
              "Войдите через аккаунт Google, чтобы хранить профили сенсы и коллекцию прицелов, выбирайте готовую тему или соберите свою в конструкторе.",
            chips: [
              active.is_google ? `Аккаунт: ${active.email || active.name}` : "Вход не выполнен",
            ],
          })}

          <!-- 1. GOOGLE ACCOUNT -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Аккаунт Google</h2>
                <div class="card-caption">
                  У каждого аккаунта собственные профили сенсы, сохранённые прицелы, история конвертаций и тема
                </div>
              </div>
              ${
                googleAccounts.length > 0
                  ? `
                    <button type="button" class="btn btn-google btn-sm" id="btn-card-google-signin" ${authPending ? "disabled" : ""}>
                      <span class="btn-google-icon">${GOOGLE_G_SVG}</span>
                      <span>+ Добавить аккаунт</span>
                    </button>
                  `
                  : ""
              }
            </div>

            ${renderGoogleSection(googleAccounts)}
          </section>

          <!-- 2. PRO SUBSCRIPTION -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Подписка GameEdit ${proBadgeHtml()}</h2>
                <div class="card-caption">
                  Авто-оптимизация 14 игр, каталог 18 про-прицелов, Windows Tweaks, безлимит профилей и без рекламы
                </div>
              </div>
              ${
                store.license?.is_pro
                  ? `<span class="tag-chip">${escapeHtml(store.license.plan_label || "PRO")}</span>`
                  : `<button type="button" class="btn btn-pro btn-sm" id="btn-settings-open-pro">★ Перейти на PRO</button>`
              }
            </div>

            ${
              store.license?.is_pro
                ? `
                <div class="pro-status-card">
                  <div style="display:flex;flex-direction:column;gap:5px">
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                      <span class="status-dot ok"></span>
                      <strong style="font-size:15px">GameEdit ${escapeHtml(store.license.plan_label || "PRO")} активен</strong>
                      <span class="tag-chip muted">${escapeHtml(store.license.license_id || "LIC-PRO")}</span>
                    </div>
                    <div class="card-caption">
                      ${
                        store.license.is_lifetime
                          ? "Пожизненная лицензия — все PRO-функции открыты навсегда."
                          : `Активна · осталось дней: ${escapeHtml(store.license.days_left ?? 0)}`
                      }
                      ${store.license.bound_email ? ` · Привязана к ${escapeHtml(store.license.bound_email)}` : ""}
                    </div>
                    ${
                      store.license.key_preview
                        ? `<div class="card-caption" style="font-family:var(--font-mono)">Ключ: ${escapeHtml(store.license.key_preview)}</div>`
                        : ""
                    }
                  </div>
                  <button type="button" class="btn btn-danger-ghost btn-sm" id="btn-settings-deactivate-pro">Деактивировать ключ</button>
                </div>
                `
                : `
                <div class="pro-status-card is-free">
                  <div style="flex:1;min-width:240px;display:flex;flex-direction:column;gap:8px">
                    <div style="font-weight:700;font-size:14.5px">Текущий тариф: Free</div>
                    <div class="card-caption">
                      Бесплатно: Конвертер сенсы, бинды 14 игр, редактор прицелов, до ${store.license?.limits?.free_max_presets ?? 3} профилей и до ${store.license?.limits?.free_max_crosshairs ?? 3} прицелов.
                    </div>
                    ${
                      store.license?.error
                        ? `<div class="card-caption" style="color:var(--warning)">${escapeHtml(store.license.error)}</div>`
                        : ""
                    }
                    <div class="pro-key-row" style="margin-top:4px">
                      <input
                        id="settings-pro-key"
                        class="input-box"
                        type="text"
                        placeholder="Вставьте ключ GEPRO-..."
                        autocomplete="off"
                        spellcheck="false"
                      />
                      <button type="button" class="btn btn-primary btn-sm" id="btn-settings-activate-pro">Активировать</button>
                    </div>
                  </div>
                </div>
                `
            }
          </section>

          <!-- 3. APP UPDATE (NO SETUP) -->
          <section class="card" id="settings-update-card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Обновление приложения</h2>
                <div class="card-caption">
                  Обновляет GameEdit напрямую без запуска установщика (Setup) — профили, прицелы и PRO-лицензия сохраняются
                </div>
              </div>
              <div class="update-settings-actions" id="settings-update-actions"></div>
            </div>
            <div id="settings-update-body"></div>
          </section>

          <!-- 3B. SYSTEM TRAY & BACKGROUND MODE -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Системный трей и фоновая работа</h2>
                <div class="card-caption">
                  Позволяет скрыть окно GameEdit в область уведомлений Windows (рядом с часами) — Game Watcher, глобальные хоткеи и оверлей прицела продолжат работать в фоне
                </div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-settings-hide-tray" ${store.trayAvailable ? "" : "disabled"}>
                Свернуть в трей
              </button>
            </div>
            <label class="toggle-label" style="font-weight:600">
              <input type="checkbox" id="settings-minimize-tray" ${store.preferences?.minimize_to_tray ? "checked" : ""} />
              Сворачивать в системный трей при нажатии крестика (закрытии окна)
            </label>
          </section>

          <!-- 4. THEMES & FULL CUSTOMIZER -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Темы оформления и кастомизатор</h2>
                <div class="card-caption">Мгновенно меняет палитру, баннеры всех разделов, акценты и стиль интерфейса</div>
              </div>
              <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                <span class="tag-chip" id="themes-active-chip">${escapeHtml(currentTheme.name)}</span>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-toggle-customizer">
                  ${customizerOpen ? "Свернуть конструктор" : "Открыть конструктор"}
                </button>
              </div>
            </div>

            <div class="theme-grid">
              ${THEMES.map(
                (t) => `
                <button type="button" class="theme-card ${t.id === active.theme ? "active" : ""}" data-select-theme="${escapeHtml(t.id)}">
                  <div class="theme-preview" style="background:${t.bg}">
                    <div class="theme-preview-side" style="background:${t.side}">
                      <span style="height:6px;border-radius:3px;background:${t.accent}"></span>
                      <span style="height:5px;border-radius:3px;background:rgba(148,163,184,0.28)"></span>
                      <span style="height:5px;border-radius:3px;background:rgba(148,163,184,0.2)"></span>
                    </div>
                    <div class="theme-preview-main" style="background:${t.surface}">
                      <div class="theme-preview-bar" style="background:linear-gradient(90deg, ${t.accent}, ${t.accent2})"></div>
                      <div class="theme-preview-dots">
                        <span class="theme-preview-dot" style="background:${t.accent}"></span>
                        <span class="theme-preview-dot" style="background:${t.accent2}"></span>
                      </div>
                    </div>
                  </div>
                  <div class="theme-card-meta">
                    <div>
                      <div class="theme-card-name">${escapeHtml(t.name)}</div>
                      <div class="theme-card-sub">${escapeHtml(t.subtitle)}</div>
                    </div>
                    ${t.id === active.theme ? `<span class="tag-chip">Выбрана</span>` : ""}
                  </div>
                </button>`
              ).join("")}

              <!-- 8th Card: Custom Theme -->
              <button
                type="button"
                class="theme-card is-custom-card ${active.theme === "custom" ? "active" : ""}"
                data-select-theme="custom"
              >
                <div class="theme-preview" style="background:${escapeHtml(customCardPreview.bg_app)}">
                  <div class="theme-preview-side" style="background:${escapeHtml(customCardPreview.bg_sidebar)}">
                    <span style="height:6px;border-radius:3px;background:${escapeHtml(customCardPreview.accent)}"></span>
                    <span style="height:5px;border-radius:3px;background:rgba(148,163,184,0.28)"></span>
                    <span style="height:5px;border-radius:3px;background:rgba(148,163,184,0.2)"></span>
                  </div>
                  <div class="theme-preview-main" style="background:${escapeHtml(customCardPreview.bg_surface)}">
                    <div class="theme-preview-bar" style="background:linear-gradient(90deg, ${escapeHtml(customCardPreview.accent)}, ${escapeHtml(customCardPreview.accent_secondary)})"></div>
                    <div class="theme-preview-dots">
                      <span class="theme-preview-dot" style="background:${escapeHtml(customCardPreview.accent)}"></span>
                      <span class="theme-preview-dot" style="background:${escapeHtml(customCardPreview.accent_secondary)}"></span>
                    </div>
                  </div>
                </div>
                <div class="theme-card-meta">
                  <div>
                    <div class="theme-card-name">${escapeHtml(customCardPreview.name || "Своя тема")}</div>
                    <div class="theme-card-sub">Полная настройка ниже</div>
                  </div>
                  ${active.theme === "custom" ? `<span class="tag-chip">Выбрана</span>` : ""}
                </div>
              </button>
            </div>

            ${renderThemeCustomizer()}
          </section>
        </div>
      `;

      renderUpdateCard();

      root.querySelector("#settings-minimize-tray")?.addEventListener("change", async (e) => {
        const val = Boolean(e.target.checked);
        try {
          store.preferences = await api.updatePreferences({ minimize_to_tray: val });
          showToast(
            val
              ? "Окно будет сворачиваться в системный трей при закрытии"
              : "Закрытие окна будет полностью завершать GameEdit"
          );
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-settings-hide-tray")?.addEventListener("click", async () => {
        try {
          const res = await api.hideToTray();
          if (!res?.hidden) {
            showToast("Сворачивание в трей доступно только в десктопном окне GameEdit.exe");
          }
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-hero-google-signin")?.addEventListener("click", () => beginGoogleSignIn());
      root.querySelector("#btn-card-google-signin")?.addEventListener("click", () => beginGoogleSignIn());

      root.querySelector("#btn-settings-open-pro")?.addEventListener("click", () => {
        openProUpgradeModal(store, { onActivated: () => render() });
      });

      root.querySelector("#btn-settings-activate-pro")?.addEventListener("click", async () => {
        const input = root.querySelector("#settings-pro-key");
        const key = input?.value?.trim() || "";
        if (!key) {
          showToast("Введите лицензионный ключ GEPRO-...");
          return;
        }
        try {
          const bundle = await api.activateLicense(key);
          syncBundle(bundle);
          render();
          showToast(`GameEdit ${bundle.license?.plan_label || "PRO"} активирован!`);
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-settings-deactivate-pro")?.addEventListener("click", async () => {
        try {
          const bundle = await api.deactivateLicense();
          syncBundle(bundle);
          render();
          showToast("Лицензионный ключ деактивирован");
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-reopen-google")?.addEventListener("click", async () => {
        if (!pendingAuthUrl) return;
        try {
          await api.openGoogleUrl(pendingAuthUrl);
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-cancel-google")?.addEventListener("click", async () => {
        stopPolling();
        authPending = false;
        pendingAuthUrl = "";
        try {
          await api.cancelGoogleAuth();
        } catch {
          // ignore
        }
        render();
        showToast("Вход через Google отменён");
      });

      root.querySelectorAll("[data-switch-acc]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            const bundle = await api.switchAccount(btn.dataset.switchAcc);
            syncBundle(bundle);
            customDraft = sanitizeCustomTheme(store.activeAccount?.custom_theme);
            render();
            showToast(`Активный аккаунт: ${bundle.active_account.name}`);
          } catch (err) {
            showToast(err.message);
          }
        });
      });

      root.querySelectorAll("[data-refresh-google]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          btn.disabled = true;
          try {
            const bundle = await api.refreshGoogleAccount(btn.dataset.refreshGoogle);
            syncBundle(bundle);
            render();
            showToast("Профиль Google обновлён");
          } catch (err) {
            btn.disabled = false;
            showToast(err.message);
          }
        });
      });

      root.querySelectorAll("[data-signout-google]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const target = (store.accounts || []).find((a) => a.id === btn.dataset.signoutGoogle);
          try {
            const bundle = await api.signOutGoogleAccount(btn.dataset.signoutGoogle);
            syncBundle(bundle);
            customDraft = sanitizeCustomTheme(store.activeAccount?.custom_theme);
            render();
            showToast(`Вы вышли из аккаунта ${target?.email || target?.name || "Google"}`);
          } catch (err) {
            showToast(err.message);
          }
        });
      });

      root.querySelector("#btn-toggle-customizer")?.addEventListener("click", () => {
        customizerOpen = !customizerOpen;
        render();
      });

      root.querySelectorAll("[data-select-theme]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const themeId = btn.dataset.selectTheme;
          if (!themeId) return;
          clearSaveTimer();
          const reqId = ++themeReqSeq;

          // Instant optimistic switch so UI responds in 0ms and never lags behind disk writes
          const cleanCustom = sanitizeCustomTheme(customDraft);
          if (store.activeAccount) {
            store.activeAccount.theme = themeId;
            if (themeId === "custom") {
              store.activeAccount.custom_theme = { ...cleanCustom };
            }
          }
          if (themeId === "custom") {
            customizerOpen = true;
          }
          previewThemeLive(themeId, cleanCustom);
          render();

          try {
            const payload =
              themeId === "custom"
                ? { theme: "custom", custom_theme: cleanCustom }
                : { theme: themeId };
            const bundle = await api.updateAccount(payload);
            if (!mounted || reqId !== themeReqSeq) return;
            syncBundle(bundle);
            if (themeId === "custom") {
              saveStatus = "saved";
            }
            render();
            showToast(
              `Тема «${getThemeById(themeId, store.activeAccount?.custom_theme).name}» применена`
            );
          } catch (err) {
            if (!mounted || reqId !== themeReqSeq) return;
            showToast(err.message);
          }
        });
      });

      bindCustomizerEvents();
    }

    function renderUpdateCard() {
      const actionsBox = root.querySelector("#settings-update-actions");
      const bodyBox = root.querySelector("#settings-update-body");
      if (!actionsBox || !bodyBox) return;

      const u = store.update || { current_version: store.app?.version || "1.1.0", status: "idle" };
      const busy = isUpdateBusy(u);

      actionsBox.innerHTML = `
        <button type="button" class="btn btn-ghost btn-sm" id="btn-settings-check-update" ${busy ? "disabled" : ""}>
          ${u.status === "checking" ? "Проверка..." : "Проверить обновления"}
        </button>
        ${
          u.update_available
            ? `
              <button type="button" class="btn btn-primary btn-sm" id="btn-settings-install-update" ${busy ? "disabled" : ""}>
                ${busy ? "Обновляем..." : `Обновить до v${escapeHtml(u.latest_version)}`}
              </button>
            `
            : ""
        }
      `;

      bodyBox.innerHTML = `<div class="update-modal-content">${renderUpdateStatusHtml(u)}</div>`;

      actionsBox.querySelector("#btn-settings-check-update")?.addEventListener("click", () => {
        triggerUpdateCheck(store, { silent: false });
      });
      actionsBox.querySelector("#btn-settings-install-update")?.addEventListener("click", () => {
        triggerInstallUpdate(store);
      });
    }

    unsubUpdate = onUpdateStateChange(() => {
      if (mounted) renderUpdateCard();
    });

    // Resume pending auth if already in progress, or auto-start if clicked from sidebar "Войти через Google"
    api
      .getGoogleAuthStatus()
      .then((st) => {
        if (!mounted) return;
        if (st.status === "pending") {
          authPending = true;
          pendingAuthUrl = st.auth_url || "";
          render();
          startPolling();
        } else if (st.status === "completed" && st.bundle) {
          syncBundle(st.bundle);
          customDraft = sanitizeCustomTheme(store.activeAccount?.custom_theme);
          render();
        } else if (params?.autoSignIn && (store.accounts || []).length === 0) {
          beginGoogleSignIn();
        }
      })
      .catch(() => {});

    render();

    return () => {
      mounted = false;
      stopPolling();
      if (saveTimer !== null) {
        clearSaveTimer();
        // Flush pending custom theme edit before leaving Settings view
        api
          .updateAccount({ theme: "custom", custom_theme: sanitizeCustomTheme(customDraft) })
          .then((bundle) => syncBundle(bundle))
          .catch(() => {});
      }
      if (unsubUpdate) {
        unsubUpdate();
        unsubUpdate = null;
      }
    };
  };
}
