/** Settings module: Interface Language, Portable Backup (.gameedit), Project Support, 7 Curated Themes, and Full Theme Customizer. */

import { api } from "../bridge.js";
import { SUPPORTED_LANGUAGES, getLanguage, getLanguageMeta, setLanguage, translateDom } from "../i18n.js";
import { openSupportAuthorModal, syncWorkspaceBundle } from "../pro-ui.js";
import {
  DEFAULT_CUSTOM_THEME,
  FONT_PRESETS,
  THEMES,
  customThemeFromPreset,
  decodeCustomThemeCode,
  encodeCustomThemeCode,
  generateRandomCustomTheme,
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

const BANNER_PREVIEWS = [
  {
    id: "converter",
    label: "Конвертер",
    banner: "assets/banners/converter.svg",
    eyebrow: "Aim Calibration · 21 игра",
    title: "Конвертер сенсы и ADS",
    description: "Переносите мышечную память между шутерами с сохранением cm/360°.",
    chips: ["21 игра", "cm/360° · eDPI"],
  },
  {
    id: "games",
    label: "Игры",
    banner: "assets/banners/games.svg",
    eyebrow: "Games Hub · 15 игр",
    title: "Игровой хаб GameEdit",
    description: "Проверенные про-бинды, авто-оптимизация конфига и настройки киберов.",
    chips: ["15 игр", "Про-бинды"],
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
    label: "Оптимизация",
    banner: "assets/banners/tweaks.svg",
    eyebrow: "Оптимизация · Input Lag",
    title: "Оптимизация",
    description: "Безопасная оптимизация для снижения задержки и стабильного FPS.",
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
    description: "Язык интерфейса, перенос профиля (.gameedit), авто-обновление и конструктор тем.",
    chips: ["Кастомизация", "Баннеры"],
  },
];

export function createSettingsView(store) {
  function syncBundle(bundle) {
    syncWorkspaceBundle(store, bundle);
  }

  return function mountSettings(root, { actionsEl }) {
    let mounted = true;
    let unsubUpdate = null;

    // Theme Customizer state
    let customizerOpen = true;
    let previewBannerId = "converter";
    let customDraft = sanitizeCustomTheme(store.activeAccount?.custom_theme);
    let saveTimer = null;
    let saveStatus = "idle"; // idle | saving | saved
    let themeReqSeq = 0;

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
      actionsEl.innerHTML = `
        <button type="button" class="btn btn-ghost btn-sm" id="btn-top-open-github">
          ★ GitHub ↗
        </button>
      `;
      actionsEl.querySelector("#btn-top-open-github")?.addEventListener("click", async () => {
        try {
          await api.openSupportUrl("github");
        } catch (err) {
          showToast(err.message);
        }
      });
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
        id: "local",
        name: "Локальный профиль",
        theme: "cyber_cyan",
        custom_theme: DEFAULT_CUSTOM_THEME,
      };
      const currentTheme = getThemeById(active.theme, active.custom_theme || customDraft);
      const customCardPreview = sanitizeCustomTheme(customDraft);
      const currentLangCode = getLanguage();
      const currentLangMeta = getLanguageMeta(currentLangCode);
      const presetsCount = (store.presets || []).length;
      const crosshairsCount = (store.savedCrosshairs || []).length;

      updateTopbarActions();

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/settings.svg",
            eyebrow: "Настройки · Персонализация",
            title: "Настройки GameEdit",
            description:
              "Все данные хранятся локально на вашем ПК без облачных аккаунтов и телеметрии. Экспортируйте профиль в один файл .gameedit, настраивайте язык, обновления и тему оформления.",
            chips: [
              `Профилей: ${presetsCount} · Прицелов: ${crosshairsCount}`,
              `${currentLangMeta.badge} · ${currentLangMeta.nativeName}`,
            ],
          })}

          <!-- 0. INTERFACE LANGUAGE -->
          <section class="card" id="settings-language-card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Язык интерфейса</h2>
                <div class="card-caption">
                  Выберите язык приложения GameEdit — интерфейс переключится мгновенно без перезапуска.
                </div>
              </div>
              <span class="tag-chip no-i18n">${escapeHtml(currentLangMeta.badge)} · ${escapeHtml(currentLangMeta.nativeName)}</span>
            </div>
            <div class="lang-grid">
              ${SUPPORTED_LANGUAGES.map(
                (lang) => `
                  <button
                    type="button"
                    class="lang-card no-i18n ${lang.code === currentLangCode ? "active" : ""}"
                    data-select-lang="${escapeHtml(lang.code)}"
                    title="${escapeHtml(lang.nativeName)} (${escapeHtml(lang.englishName)})"
                  >
                    <span class="lang-badge">${escapeHtml(lang.badge)}</span>
                    <span class="lang-names">
                      <span class="lang-native">${escapeHtml(lang.nativeName)}</span>
                      <span class="lang-en">${escapeHtml(lang.englishName)}</span>
                    </span>
                    ${lang.code === currentLangCode ? `<span class="lang-check">✓</span>` : ""}
                  </button>
                `
              ).join("")}
            </div>
          </section>

          <!-- 1. PORTABLE WORKSPACE BACKUP (.gameedit) -->
          <section class="card" id="settings-backup-card">
            <div class="card-header" style="flex-wrap:wrap;gap:10px">
              <div>
                <h2 class="card-title">Резервная копия и перенос профиля (.gameedit)</h2>
                <div class="card-caption">
                  Сохраните все профили сенсы, прицелы, хоткеи, правила Game Watcher и тему оформления в один портативный файл — удобно после переустановки Windows или переноса на новый ПК.
                </div>
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap">
                <button type="button" class="btn btn-primary btn-sm" id="btn-export-workspace">⬇ Экспортировать .gameedit</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-import-workspace">⬆ Импортировать из файла</button>
                <input type="file" id="input-import-workspace" accept=".gameedit,.json" class="hidden" />
              </div>
            </div>
            <div class="pro-status-card">
              <div style="display:flex;flex-direction:column;gap:4px">
                <strong style="font-size:14px">Локальное хранилище без облачных аккаунтов</strong>
                <div class="card-caption">
                  Хранится в %APPDATA%\\GameEdit\\state.json · Профилей сенсы: ${presetsCount} · Прицелов: ${crosshairsCount}
                </div>
              </div>
            </div>
          </section>

          <!-- 2. PROJECT SUPPORT -->
          <section class="card">
            <div class="card-header" style="flex-wrap:wrap;gap:10px">
              <div>
                <h2 class="card-title">Поддержка проекта</h2>
                <div class="card-caption">
                  GameEdit работает без Ring-0 драйверов, без слежки и без скрытых сетевых запросов.
                </div>
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap">
                <button type="button" class="btn btn-ghost btn-sm" id="btn-settings-open-github">★ GitHub ↗</button>
                <button type="button" class="btn btn-pro btn-sm" id="btn-settings-open-pro">♥ Поддержать проект</button>
              </div>
            </div>

            <div class="pro-status-card">
              <div style="display:flex;flex-direction:column;gap:5px">
                <strong style="font-size:15px">GameEdit v${escapeHtml(store.app?.version || "1.1.0")}</strong>
                <div class="card-caption">
                  Вы можете предложить новую игру или сообщить о баге на GitHub, либо добровольно поддержать автора.
                </div>
              </div>
              ${
                store.support?.donation_alerts_url
                  ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-settings-open-da">🧡 DonationAlerts ↗</button>`
                  : ""
              }
            </div>
          </section>

          <!-- 3. APP UPDATE (NO SETUP) -->
          <section class="card" id="settings-update-card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Обновление приложения</h2>
                <div class="card-caption">
                  Обновляет GameEdit напрямую без запуска установщика (Setup) — профили, прицелы и настройки сохраняются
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

      root.querySelector("#btn-export-workspace")?.addEventListener("click", async () => {
        try {
          const exp = await api.exportWorkspace();
          const saved = await api.saveTextFile(exp.filename || "gameedit-backup.gameedit", exp.content);
          if (saved?.cancelled) return;
          showToast(saved?.path ? `Резервная копия сохранена: ${saved.path}` : "Резервная копия сохранена");
        } catch (err) {
          showToast(err.message);
        }
      });

      const importInput = root.querySelector("#input-import-workspace");
      root.querySelector("#btn-import-workspace")?.addEventListener("click", () => {
        importInput?.click();
      });
      importInput?.addEventListener("change", async () => {
        const file = importInput.files?.[0];
        if (!file) return;
        try {
          const text = await file.text();
          const res = await api.importWorkspace(text);
          if (res?.bundle) {
            syncBundle(res.bundle);
            customDraft = sanitizeCustomTheme(store.activeAccount?.custom_theme);
          }
          render();
          translateDom(document.body);
          showToast(
            `Импортировано: профилей +${res?.added_presets ?? 0}, прицелов +${res?.added_crosshairs ?? 0}`
          );
        } catch (err) {
          showToast(err.message);
        } finally {
          importInput.value = "";
        }
      });

      root.querySelector("#btn-settings-open-github")?.addEventListener("click", async () => {
        try {
          await api.openSupportUrl("github");
          showToast("Открыт репозиторий GameEdit на GitHub");
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-settings-open-pro")?.addEventListener("click", () => {
        openSupportAuthorModal(store);
      });

      root.querySelector("#btn-settings-open-da")?.addEventListener("click", async () => {
        try {
          await api.openSupportUrl("donationalerts");
          showToast("Открыта страница DonationAlerts в браузере");
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelectorAll("[data-select-lang]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const langCode = btn.dataset.selectLang;
          if (!langCode || langCode === getLanguage()) return;
          const scrollHost = root.closest(".view-root");
          const prevScrollTop = scrollHost ? scrollHost.scrollTop : 0;
          try {
            const prefs = await api.updatePreferences({ language: langCode });
            if (prefs) store.preferences = prefs;
            const applied = await setLanguage(prefs?.language || langCode);
            const meta = getLanguageMeta(applied);
            render();
            translateDom(document.body);
            if (scrollHost) scrollHost.scrollTop = prevScrollTop;
            showToast(`${meta.nativeName} (${meta.badge})`);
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

    render();

    return () => {
      mounted = false;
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
