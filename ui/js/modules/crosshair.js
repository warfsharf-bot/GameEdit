/** Dedicated Crosshair Lab, Saved Collection, Curated Pro Catalog & Native Win32 Screen Overlay module. */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { handleProError, isPro, openProUpgradeModal, proBadgeHtml } from "../pro-ui.js";
import { copyToClipboard, escapeHtml, openModal, renderSectionHero, showToast } from "../ui-helpers.js";

const CROSSHAIR_SWATCHES = [
  { name: "Зелёный", hex: "#22ff55", r: 34, g: 255, b: 85, valIdx: 1 },
  { name: "Циан", hex: "#00f0ff", r: 0, g: 240, b: 255, valIdx: 5 },
  { name: "Белый", hex: "#ffffff", r: 255, g: 255, b: 255, valIdx: 0 },
  { name: "Жёлтый", hex: "#ffe600", r: 255, g: 230, b: 0, valIdx: 2 },
  { name: "Розовый", hex: "#ff33aa", r: 255, g: 51, b: 170, valIdx: 6 },
  { name: "Красный", hex: "#ff3333", r: 255, g: 51, b: 51, valIdx: 7 },
];

const CROSSHAIR_PRESETS = {
  classic: { length: 4, thickness: 1, gap: -2, outline: true, outlineThickness: 1, dot: false, tStyle: false, alpha: 255, colorIdx: 0 },
  donk: { length: 2.5, thickness: 0.5, gap: -3, outline: false, outlineThickness: 1, dot: false, tStyle: false, alpha: 255, colorIdx: 1 },
  dot: { length: 0, thickness: 1.5, gap: 0, outline: true, outlineThickness: 1, dot: true, tStyle: false, alpha: 255, colorIdx: 2 },
  tshape: { length: 4, thickness: 1, gap: -1, outline: true, outlineThickness: 1, dot: false, tStyle: true, alpha: 240, colorIdx: 3 },
  neon_cross: { length: 3, thickness: 1, gap: -1.5, outline: true, outlineThickness: 1, dot: true, tStyle: false, alpha: 255, colorIdx: 4 },
};

const CATALOG_CATEGORIES = [
  { id: "all", label: "Все" },
  { id: "cs2_pro", label: "CS2 Pro" },
  { id: "val_pro", label: "VALORANT Pro" },
  { id: "dot", label: "Точки" },
  { id: "tstyle", label: "T-стиль" },
  { id: "tactical", label: "Оверлей / Тактика" },
];

function buildOverlayPayload(s) {
  const col = CROSSHAIR_SWATCHES[s.colorIdx] || CROSSHAIR_SWATCHES[0];
  return {
    length: s.length,
    thickness: s.thickness,
    gap: s.gap,
    outline: s.outline,
    outline_thickness: s.outlineThickness ?? 1,
    dot: s.dot,
    t_style: s.tStyle,
    alpha: s.alpha,
    r: col.r,
    g: col.g,
    b: col.b,
    scale: s.overlayScale ?? 1.0,
    offset_x: s.offsetX ?? 0,
    offset_y: s.offsetY ?? 0,
    monitor_index: s.monitorIndex ?? 0,
  };
}

function buildCs2CrosshairCommands(s) {
  const col = CROSSHAIR_SWATCHES[s.colorIdx] || CROSSHAIR_SWATCHES[0];
  return [
    "cl_crosshairstyle 4",
    `cl_crosshairsize ${s.length}`,
    `cl_crosshairthickness ${s.thickness}`,
    `cl_crosshairgap ${s.gap}`,
    `cl_crosshair_drawoutline ${s.outline ? 1 : 0}`,
    `cl_crosshair_outlinethickness ${s.outlineThickness ?? 1}`,
    `cl_crosshairdot ${s.dot ? 1 : 0}`,
    `cl_crosshair_t ${s.tStyle ? 1 : 0}`,
    "cl_crosshairusealpha 1",
    `cl_crosshairalpha ${s.alpha}`,
    "cl_crosshaircolor 5",
    `cl_crosshaircolor_r ${col.r}`,
    `cl_crosshaircolor_g ${col.g}`,
    `cl_crosshaircolor_b ${col.b}`,
  ].join("\n");
}

function buildValorantCrosshairCode(s) {
  const col = CROSSHAIR_SWATCHES[s.colorIdx] || CROSSHAIR_SWATCHES[0];
  const opacity = (s.alpha / 255).toFixed(2);
  const valLen = Math.max(0, Math.min(20, Math.round(s.length * 1.4)));
  const valThick = Math.max(1, Math.min(10, Math.round(s.thickness * 2)));
  const valOffset = Math.max(0, Math.min(20, Math.round(s.gap + 4)));
  return [
    "0",
    "P",
    `c;${col.valIdx}`,
    `o;${s.outline ? 1 : 0}`,
    `d;${s.dot ? 1 : 0}`,
    `0t;${valThick}`,
    `0l;${valLen}`,
    `0o;${valOffset}`,
    `0a;${opacity}`,
    "0f;0",
    "1b;0",
  ].join(";");
}

function drawCrosshairOnCanvas(canvas, settings, bg = "mirage", scaleFactor = 1.0) {
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  const cx = Math.round(w / 2);
  const cy = Math.round(h / 2);

  if (bg === "dust") {
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, "#c8a97e");
    grad.addColorStop(0.55, "#b18d62");
    grad.addColorStop(1, "#7c6042");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);
    ctx.fillStyle = "rgba(45, 34, 22, 0.35)";
    ctx.fillRect(0, cy + Math.round(36 * scaleFactor), w, h);
    ctx.fillStyle = "rgba(255, 240, 210, 0.14)";
    ctx.fillRect(cx - 120 * scaleFactor, 26 * scaleFactor, 240 * scaleFactor, 110 * scaleFactor);
  } else if (bg === "bright") {
    ctx.fillStyle = "#dbe4ee";
    ctx.fillRect(0, 0, w, h);
  } else if (bg === "target") {
    ctx.fillStyle = "#1e2636";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    for (let x = 0; x < w; x += 26) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    for (let y = 0; y < h; y += 26) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }
    ctx.fillStyle = "#475569";
    ctx.beginPath();
    ctx.arc(cx, cy, 16 * scaleFactor, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillRect(cx - 24 * scaleFactor, cy + 18 * scaleFactor, 48 * scaleFactor, 56 * scaleFactor);
  } else {
    const grad = ctx.createLinearGradient(0, 0, w, h);
    grad.addColorStop(0, "#121824");
    grad.addColorStop(1, "#1f2a3e");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(255,255,255,0.04)";
    for (let x = 0; x < w; x += 28) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    for (let y = 0; y < h; y += 28) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }
  }

  const col = CROSSHAIR_SWATCHES[settings.colorIdx] || CROSSHAIR_SWATCHES[0];
  const alpha = (settings.alpha ?? 255) / 255;
  const fill = `rgba(${col.r},${col.g},${col.b},${alpha})`;
  const stroke = `rgba(0,0,0,${Math.min(1, alpha * 0.95)})`;

  const len = (settings.length ?? 0) * 4 * scaleFactor;
  const thick = Math.max(1, (settings.thickness ?? 1) * 2.5 * scaleFactor);
  const gap = Math.max(0, ((settings.gap ?? 0) + 4) * 2.4 * scaleFactor);

  const drawRect = (x, y, rw, rh) => {
    if (settings.outline) {
      ctx.fillStyle = stroke;
      ctx.fillRect(x - 1, y - 1, rw + 2, rh + 2);
    }
    ctx.fillStyle = fill;
    ctx.fillRect(x, y, rw, rh);
  };

  if (len > 0) {
    drawRect(cx - gap - len, cy - thick / 2, len, thick);
    drawRect(cx + gap, cy - thick / 2, len, thick);
    drawRect(cx - thick / 2, cy + gap, thick, len);
    if (!settings.tStyle) {
      drawRect(cx - thick / 2, cy - gap - len, thick, len);
    }
  }

  if (settings.dot) {
    drawRect(cx - thick / 2, cy - thick / 2, thick, thick);
  }
}

function extractCoreSettings(s) {
  return {
    length: Number(s.length ?? 4),
    thickness: Number(s.thickness ?? 1),
    gap: Number(s.gap ?? -2),
    outline: Boolean(s.outline ?? true),
    outlineThickness: Number(s.outlineThickness ?? 1),
    dot: Boolean(s.dot ?? false),
    tStyle: Boolean(s.tStyle ?? false),
    alpha: Number(s.alpha ?? 255),
    colorIdx: Number(s.colorIdx ?? 0),
  };
}

function formatSpecChips(s) {
  const chips = [
    `L ${s.length}`,
    `T ${s.thickness}`,
    `Gap ${s.gap}`,
  ];
  if (s.outline) chips.push("Обводка");
  if (s.dot) chips.push("Точка");
  if (s.tStyle) chips.push("T-стиль");
  return chips.map((c) => `<span class="crosshair-spec-chip">${escapeHtml(c)}</span>`).join("");
}

export function createCrosshairView(store) {
  let activeTab = "editor";
  let cardPreviewBg = "mirage";
  let catalogCategory = "all";
  let catalogSearch = "";
  let savedSearch = "";
  let editingSavedId = null;

  return function mountCrosshair(root, { actionsEl }) {
    const chState = {
      ...CROSSHAIR_PRESETS.classic,
      bg: "dust",
      overlayScale: 1.0,
      offsetX: 0,
      offsetY: 0,
      monitorIndex: 0,
      ...(store.crosshairSettings || {}),
    };

    const overlayState = store.overlay || { active: false, monitors: [] };
    const monitors = overlayState.monitors?.length
      ? overlayState.monitors
      : [{ index: 0, label: "Монитор 1 (Основной)" }];

    let saveTimer = null;
    function persistCrosshair() {
      store.crosshairSettings = { ...chState };
      clearTimeout(saveTimer);
      saveTimer = setTimeout(() => {
        api.updateCrosshairSettings(chState).catch(() => {});
      }, 260);
    }

    function applySettingsToEditor(settings, { switchToEditor = false, label = "" } = {}) {
      Object.assign(chState, extractCoreSettings(settings));
      persistCrosshair();
      if (store.overlay?.active) {
        api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
      }
      if (switchToEditor) {
        activeTab = "editor";
      }
      render();
      if (label) {
        showToast(`Применён прицел «${label}»`);
      }
    }

    async function applyAndLaunchOverlay(settings, label = "") {
      Object.assign(chState, extractCoreSettings(settings));
      persistCrosshair();
      try {
        if (store.overlay?.active) {
          store.overlay = await api.updateOverlay(buildOverlayPayload(chState));
          showToast(label ? `Оверлей обновлён: «${label}»` : "Оверлей обновлён");
        } else {
          store.overlay = await api.startOverlay(buildOverlayPayload(chState));
          showToast(label ? `Прицел «${label}» выведен на монитор` : "Прицел выведен на монитор");
        }
        render();
      } catch (err) {
        handleProError(err, store, () => render());
      }
    }

    function openSaveCrosshairModal(existingItem = null, overrideSettings = null) {
      const isEdit = Boolean(existingItem);
      const freeLimit = store.license?.limits?.free_max_crosshairs ?? 3;
      if (!isEdit && !isPro(store) && (store.savedCrosshairs || []).length >= freeLimit) {
        openProUpgradeModal(store, { featureId: "unlimited_storage", onActivated: () => render() });
        return;
      }
      const settingsToSave = extractCoreSettings(overrideSettings || existingItem?.settings || chState);
      const defaultName = existingItem?.name || "";
      const defaultGame = existingItem?.game || "CS2 / VALORANT";
      const defaultTag = existingItem?.tag || "Свой";
      const defaultNotes = existingItem?.notes || "";

      openModal(
        isEdit ? "Редактировать прицел" : "Сохранить прицел в коллекцию",
        `
          <div class="crosshair-mini-wrap" style="height:104px">
            <canvas id="modal-ch-preview" width="380" height="104"></canvas>
            <span class="crosshair-mini-badge">Превью</span>
          </div>
          <div class="field">
            <label class="field-label" for="save-ch-name">Название прицела</label>
            <input id="save-ch-name" class="input-box" type="text" maxlength="48" placeholder="Например: Основной CS2 / Ван-тап точка" value="${escapeHtml(defaultName)}" />
          </div>
          <div class="grid-2" style="gap:10px">
            <div class="field">
              <label class="field-label" for="save-ch-game">Игра</label>
              <input id="save-ch-game" class="input-box" type="text" maxlength="28" placeholder="CS2 / VALORANT / Rust" value="${escapeHtml(defaultGame)}" />
            </div>
            <div class="field">
              <label class="field-label" for="save-ch-tag">Тег</label>
              <input id="save-ch-tag" class="input-box" type="text" maxlength="20" placeholder="Rifle / AWP / Оверлей" value="${escapeHtml(defaultTag)}" />
            </div>
          </div>
          <div class="field">
            <label class="field-label" for="save-ch-notes">Заметка (необязательно)</label>
            <input id="save-ch-notes" class="input-box" type="text" maxlength="160" placeholder="Например: Для 1280×960 4:3 или стрельбы от бедра" value="${escapeHtml(defaultNotes)}" />
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-ghost" id="save-ch-cancel">Отмена</button>
            <button type="button" class="btn btn-primary" id="save-ch-confirm">${isEdit ? "Сохранить изменения" : "Сохранить прицел"}</button>
          </div>
        `,
        (bodyEl, close) => {
          const previewCanvas = bodyEl.querySelector("#modal-ch-preview");
          drawCrosshairOnCanvas(previewCanvas, settingsToSave, "mirage", 0.9);

          bodyEl.querySelector("#save-ch-cancel").addEventListener("click", close);
          bodyEl.querySelector("#save-ch-confirm").addEventListener("click", async () => {
            const name = bodyEl.querySelector("#save-ch-name").value.trim();
            const game = bodyEl.querySelector("#save-ch-game").value.trim() || "CS2 / VALORANT";
            const tag = bodyEl.querySelector("#save-ch-tag").value.trim() || "Свой";
            const notes = bodyEl.querySelector("#save-ch-notes").value.trim();

            if (!name) {
              showToast("Введите название прицела");
              return;
            }
            try {
              const saved = await api.saveCrosshair({
                id: existingItem?.id || undefined,
                name,
                game,
                tag,
                notes,
                settings: settingsToSave,
              });
              store.savedCrosshairs = await api.listSavedCrosshairs();
              editingSavedId = saved.id;
              close();
              render();
              showToast(isEdit ? `Прицел «${name}» обновлён` : `Прицел «${name}» сохранён`);
            } catch (err) {
              close();
              handleProError(err, store, () => render());
            }
          });
        }
      );
    }

    function openImportCrosshairsModal() {
      const freeLimit = store.license?.limits?.free_max_crosshairs ?? 3;
      if (!isPro(store) && (store.savedCrosshairs || []).length >= freeLimit) {
        openProUpgradeModal(store, { featureId: "unlimited_storage", onActivated: () => render() });
        return;
      }
      openModal(
        "Импорт коллекции прицелов (JSON)",
        `
          <div class="field">
            <label class="field-label" for="import-ch-json">Вставьте JSON, экспортированный из GameEdit</label>
            <textarea id="import-ch-json" class="code-block" placeholder='{"crosshairs": [...]}'></textarea>
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-ghost" id="imp-ch-cancel">Отмена</button>
            <button type="button" class="btn btn-primary" id="imp-ch-confirm">Импортировать</button>
          </div>
        `,
        (bodyEl, close) => {
          bodyEl.querySelector("#imp-ch-cancel").addEventListener("click", close);
          bodyEl.querySelector("#imp-ch-confirm").addEventListener("click", async () => {
            const raw = bodyEl.querySelector("#import-ch-json").value.trim();
            if (!raw) {
              showToast("Вставьте JSON со списком прицелов");
              return;
            }
            try {
              const res = await api.importCrosshairs(raw);
              store.savedCrosshairs = res.crosshairs || [];
              close();
              render();
              showToast(`Импортировано прицелов: ${res.added}`);
            } catch (err) {
              close();
              handleProError(err, store, () => render());
            }
          });
        }
      );
    }

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-primary btn-sm" id="btn-top-save-ch">+ Сохранить текущий прицел</button>
    `;
    actionsEl.querySelector("#btn-top-save-ch").addEventListener("click", () => {
      openSaveCrosshairModal(null, chState);
    });

    function renderEditorTab() {
      const editingItem = editingSavedId
        ? (store.savedCrosshairs || []).find((c) => c.id === editingSavedId)
        : null;

      return `
        <section class="card">
          <div class="card-header" style="flex-wrap:wrap">
            <div>
              <h2 class="card-title">Редактор прицела</h2>
              <div class="card-caption">
                ${
                  editingItem
                    ? `Редактируете сохранённый прицел «${escapeHtml(editingItem.name)}» — можно обновить его или сохранить как новый`
                    : "Все изменения автоматически сохраняются в ваш активный аккаунт"
                }
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
              ${
                editingItem
                  ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-update-editing-ch">Обновить «${escapeHtml(editingItem.name)}»</button>`
                  : ""
              }
              <button type="button" class="btn btn-primary btn-sm" id="btn-save-ch-editor">Сохранить прицел</button>
            </div>
          </div>

          <div class="field-row" style="margin-bottom:14px;flex-wrap:wrap">
            <span class="field-label">Быстрые заготовки</span>
            <div class="pill-group" id="ch-presets">
              <button type="button" class="pill-btn" data-preset="classic">Классика</button>
              <button type="button" class="pill-btn" data-preset="donk">Тонкий Pro</button>
              <button type="button" class="pill-btn" data-preset="dot">Точка</button>
              <button type="button" class="pill-btn" data-preset="tshape">T-прицел</button>
              <button type="button" class="pill-btn" data-preset="neon_cross">Неон-крест</button>
            </div>
          </div>

          <div class="crosshair-stage">
            <div class="stack-lg" style="gap:12px">
              <div class="crosshair-canvas-wrap">
                <canvas id="ch-canvas" width="520" height="290"></canvas>
              </div>

              <div class="field-row">
                <span class="field-label">Фон превью</span>
                <div class="pill-group" id="ch-bg-pills">
                  <button type="button" class="pill-btn ${chState.bg === "dust" ? "active" : ""}" data-bg="dust">Dust2</button>
                  <button type="button" class="pill-btn ${chState.bg === "mirage" ? "active" : ""}" data-bg="mirage">Тёмный</button>
                  <button type="button" class="pill-btn ${chState.bg === "bright" ? "active" : ""}" data-bg="bright">Светлый</button>
                  <button type="button" class="pill-btn ${chState.bg === "target" ? "active" : ""}" data-bg="target">Мишень</button>
                </div>
              </div>

              <div class="field">
                <div class="field-row">
                  <span class="field-label">Код для VALORANT</span>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-val-ch">Копировать код</button>
                </div>
                <input id="ch-val-code" class="input-box tabular" style="font-family:var(--font-mono);font-size:12px" readonly />
              </div>

              <div class="field">
                <div class="field-row">
                  <span class="field-label">Команды для CS2 (консоль)</span>
                  <button type="button" class="btn btn-primary btn-sm" id="btn-copy-cs2-ch">Копировать</button>
                </div>
                <textarea id="ch-cs2-cmds" class="code-block" readonly></textarea>
              </div>
            </div>

            <div class="stack-lg" style="gap:14px">
              <div class="field">
                <span class="field-label">Цвет прицела</span>
                <div class="swatch-row" id="ch-swatches">
                  ${CROSSHAIR_SWATCHES.map(
                    (sw, idx) => `
                    <button
                      type="button"
                      class="swatch-btn ${idx === chState.colorIdx ? "active" : ""}"
                      data-color-idx="${idx}"
                      style="background:${sw.hex}"
                      title="${escapeHtml(sw.name)}"
                    ></button>`
                  ).join("")}
                </div>
              </div>

              <div class="range-field">
                <div class="field-row">
                  <span class="field-label">Длина линий</span>
                  <span class="field-hint tabular" id="val-ch-length">${chState.length}</span>
                </div>
                <input type="range" id="ch-length" min="0" max="12" step="0.5" value="${chState.length}" />
              </div>

              <div class="range-field">
                <div class="field-row">
                  <span class="field-label">Толщина</span>
                  <span class="field-hint tabular" id="val-ch-thickness">${chState.thickness}</span>
                </div>
                <input type="range" id="ch-thickness" min="0.5" max="4" step="0.5" value="${chState.thickness}" />
              </div>

              <div class="range-field">
                <div class="field-row">
                  <span class="field-label">Зазор (Gap)</span>
                  <span class="field-hint tabular" id="val-ch-gap">${chState.gap}</span>
                </div>
                <input type="range" id="ch-gap" min="-5" max="8" step="0.5" value="${chState.gap}" />
              </div>

              <div class="range-field">
                <div class="field-row">
                  <span class="field-label">Прозрачность (Alpha)</span>
                  <span class="field-hint tabular" id="val-ch-alpha">${chState.alpha}</span>
                </div>
                <input type="range" id="ch-alpha" min="40" max="255" step="5" value="${chState.alpha}" />
              </div>

              <div class="grid-2" style="gap:10px">
                <label class="toggle-label"><input type="checkbox" id="ch-outline" ${chState.outline ? "checked" : ""} /> Обводка (Outline)</label>
                <label class="toggle-label"><input type="checkbox" id="ch-dot" ${chState.dot ? "checked" : ""} /> Точка в центре</label>
                <label class="toggle-label"><input type="checkbox" id="ch-tstyle" ${chState.tStyle ? "checked" : ""} /> T-образный стиль</label>
              </div>

              <div style="border-top:1px solid var(--border-subtle);padding-top:14px;display:flex;flex-direction:column;gap:12px">
                <div class="field-row">
                  <span class="field-label">Настройки оверлея на мониторе</span>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-reset-overlay-pos">Центр (0, 0)</button>
                </div>

                <div class="field">
                  <label class="field-label" for="ov-monitor">Монитор</label>
                  <select id="ov-monitor" class="input-box">
                    ${monitors
                      .map(
                        (m) =>
                          `<option value="${m.index}" ${m.index === chState.monitorIndex ? "selected" : ""}>${escapeHtml(m.label)}</option>`
                      )
                      .join("")}
                  </select>
                </div>

                <div class="range-field">
                  <div class="field-row">
                    <span class="field-label">Масштаб оверлея</span>
                    <span class="field-hint tabular" id="val-ov-scale">${Number(chState.overlayScale).toFixed(2)}×</span>
                  </div>
                  <input type="range" id="ov-scale" min="0.5" max="2.5" step="0.1" value="${chState.overlayScale}" />
                </div>

                <div class="grid-2" style="gap:10px">
                  <div class="field">
                    <label class="field-label" for="ov-off-x">Смещение X (px)</label>
                    <input id="ov-off-x" class="input-box tabular" type="number" min="-200" max="200" step="1" value="${chState.offsetX}" />
                  </div>
                  <div class="field">
                    <label class="field-label" for="ov-off-y">Смещение Y (px)</label>
                    <input id="ov-off-y" class="input-box tabular" type="number" min="-200" max="200" step="1" value="${chState.offsetY}" />
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderSavedTab() {
      const allSaved = store.savedCrosshairs || [];
      const q = savedSearch.trim().toLowerCase();
      const filtered = q
        ? allSaved.filter((item) =>
            `${item.name} ${item.game} ${item.tag} ${item.notes}`.toLowerCase().includes(q)
          )
        : allSaved;

      return `
        <section class="card">
          <div class="card-header" style="flex-wrap:wrap">
            <div>
              <h2 class="card-title">Мои сохранённые прицелы</h2>
              <div class="card-caption">Хранятся отдельно для активного аккаунта «${escapeHtml(store.activeAccount?.email || store.activeAccount?.name || "Гость")}»</div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-import-ch">Импорт JSON</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-export-ch">Экспорт JSON</button>
              <button type="button" class="btn btn-primary btn-sm" id="btn-save-new-from-saved">+ Сохранить текущий</button>
            </div>
          </div>

          <div class="filter-toolbar" style="justify-content:space-between;margin-bottom:16px">
            <input
              id="saved-ch-search"
              class="input-box"
              type="search"
              placeholder="Поиск по названию, игре или тегу..."
              value="${escapeHtml(savedSearch)}"
            />
            <div class="pill-group" data-card-bg-group="1">
              <button type="button" class="pill-btn ${cardPreviewBg === "mirage" ? "active" : ""}" data-card-bg="mirage">Тёмный</button>
              <button type="button" class="pill-btn ${cardPreviewBg === "dust" ? "active" : ""}" data-card-bg="dust">Dust2</button>
              <button type="button" class="pill-btn ${cardPreviewBg === "bright" ? "active" : ""}" data-card-bg="bright">Светлый</button>
            </div>
          </div>

          ${
            allSaved.length === 0
              ? `
              <div class="empty-state">
                <div style="font-size:15px;font-weight:700;color:var(--text-primary);margin-bottom:6px">
                  Коллекция прицелов пока пуста
                </div>
                <div style="margin-bottom:14px">
                  Настройте свой прицел в редакторе и нажмите «Сохранить прицел», либо добавьте готовые варианты из каталога про-игроков.
                </div>
                <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap">
                  <button type="button" class="btn btn-primary btn-sm" id="btn-empty-save-current">Сохранить текущий прицел</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-empty-open-catalog">Открыть каталог прицелов</button>
                </div>
              </div>
              `
              : filtered.length === 0
                ? `<div class="empty-state">По запросу «${escapeHtml(savedSearch)}» ничего не найдено.</div>`
                : `
                <div class="crosshair-grid">
                  ${filtered
                    .map((item) => {
                      const col = CROSSHAIR_SWATCHES[item.settings?.colorIdx] || CROSSHAIR_SWATCHES[0];
                      return `
                      <article class="crosshair-card ${editingSavedId === item.id ? "active" : ""}">
                        <div class="crosshair-mini-wrap">
                          <canvas data-mini-ch-saved="${escapeHtml(item.id)}" width="300" height="112"></canvas>
                          <span class="crosshair-mini-badge">${escapeHtml(item.game || "CS2 / VAL")}</span>
                          <span class="crosshair-mini-color" style="background:${col.hex}" title="${escapeHtml(col.name)}"></span>
                        </div>
                        <div class="crosshair-card-head">
                          <div style="min-width:0">
                            <h3 class="crosshair-card-title">${escapeHtml(item.name)}</h3>
                            <div class="crosshair-card-sub">${escapeHtml(item.tag || "Свой")}</div>
                          </div>
                          <button type="button" class="btn btn-ghost btn-sm" data-edit-saved-ch="${escapeHtml(item.id)}" title="Изменить название и заметку">Изм.</button>
                        </div>
                        ${item.notes ? `<p class="crosshair-card-desc">${escapeHtml(item.notes)}</p>` : ""}
                        <div class="crosshair-specs">${formatSpecChips(item.settings || {})}</div>
                        <div class="crosshair-card-actions">
                          <div class="crosshair-card-actions-group">
                            <button type="button" class="btn btn-primary btn-sm" data-apply-saved-ch="${escapeHtml(item.id)}">Применить</button>
                            <button type="button" class="btn btn-ghost btn-sm" data-overlay-saved-ch="${escapeHtml(item.id)}">В оверлей</button>
                          </div>
                          <div class="crosshair-card-actions-group">
                            <button type="button" class="btn btn-ghost btn-sm" data-copy-saved-cs2="${escapeHtml(item.id)}" title="Копировать команды CS2">CS2</button>
                            <button type="button" class="btn btn-ghost btn-sm" data-copy-saved-val="${escapeHtml(item.id)}" title="Копировать код VALORANT">VAL</button>
                            <button type="button" class="btn btn-danger-ghost btn-sm" data-del-saved-ch="${escapeHtml(item.id)}" title="Удалить">✕</button>
                          </div>
                        </div>
                      </article>
                    `;
                    })
                    .join("")}
                </div>
                `
          }
        </section>
      `;
    }

    function renderCatalogTab() {
      const catalog = store.crosshairCatalog || [];
      const q = catalogSearch.trim().toLowerCase();
      const filtered = catalog.filter((item) => {
        if (catalogCategory !== "all" && item.category !== catalogCategory) return false;
        if (!q) return true;
        return `${item.name} ${item.subtitle} ${item.game} ${item.description}`.toLowerCase().includes(q);
      });

      const savedNames = new Set((store.savedCrosshairs || []).map((c) => c.name.toLowerCase()));

      return `
        <section class="card">
          <div class="card-header" style="flex-wrap:wrap">
            <div>
              <h2 class="card-title">Каталог прицелов</h2>
              <div class="card-caption">
                Популярные про-прицелы CS2, VALORANT, ван-тап точки, T-стиль и готовые тактические оверлеи
              </div>
            </div>
            <div class="pill-group" data-card-bg-group="1">
              <button type="button" class="pill-btn ${cardPreviewBg === "mirage" ? "active" : ""}" data-card-bg="mirage">Тёмный</button>
              <button type="button" class="pill-btn ${cardPreviewBg === "dust" ? "active" : ""}" data-card-bg="dust">Dust2</button>
              <button type="button" class="pill-btn ${cardPreviewBg === "bright" ? "active" : ""}" data-card-bg="bright">Светлый</button>
            </div>
          </div>

          <div class="filter-toolbar" style="justify-content:space-between;margin-bottom:16px">
            <div class="pill-group" id="catalog-cat-pills">
              ${CATALOG_CATEGORIES.map(
                (cat) => `
                <button type="button" class="pill-btn ${catalogCategory === cat.id ? "active" : ""}" data-cat="${cat.id}">
                  ${escapeHtml(cat.label)}
                </button>`
              ).join("")}
            </div>
            <input
              id="catalog-ch-search"
              class="input-box"
              type="search"
              placeholder="Поиск игрока или стиля (donk, TenZ, точка)..."
              value="${escapeHtml(catalogSearch)}"
            />
          </div>

          ${
            filtered.length === 0
              ? `<div class="empty-state">В каталоге не найдено прицелов по заданному фильтру.</div>`
              : `
              <div class="crosshair-grid">
                ${filtered
                  .map((item) => {
                    const col = CROSSHAIR_SWATCHES[item.settings?.colorIdx] || CROSSHAIR_SWATCHES[0];
                    const alreadySaved = savedNames.has(item.name.toLowerCase());
                    return `
                    <article class="crosshair-card">
                      <div class="crosshair-mini-wrap">
                        <canvas data-mini-ch-cat="${escapeHtml(item.id)}" width="300" height="112"></canvas>
                        <span class="crosshair-mini-badge">${escapeHtml(item.game)}</span>
                        <span class="crosshair-mini-color" style="background:${col.hex}" title="${escapeHtml(col.name)}"></span>
                      </div>
                      <div class="crosshair-card-head">
                        <div style="min-width:0">
                          <h3 class="crosshair-card-title">${escapeHtml(item.name)}</h3>
                          <div class="crosshair-card-sub">${escapeHtml(item.subtitle)}</div>
                        </div>
                        ${alreadySaved ? `<span class="tag-chip">В коллекции</span>` : ""}
                      </div>
                      <p class="crosshair-card-desc">${escapeHtml(item.description)}</p>
                      <div class="crosshair-specs">${formatSpecChips(item.settings || {})}</div>
                      <div class="crosshair-card-actions">
                        <div class="crosshair-card-actions-group">
                          <button type="button" class="btn btn-primary btn-sm" data-apply-cat-ch="${escapeHtml(item.id)}">Применить</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-save-cat-ch="${escapeHtml(item.id)}">
                            ${alreadySaved ? "Сохранить ещё" : "+ В мои"}
                          </button>
                        </div>
                        <div class="crosshair-card-actions-group">
                          <button type="button" class="btn btn-ghost btn-sm" data-overlay-cat-ch="${escapeHtml(item.id)}" title="Вывести на монитор">Оверлей</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-copy-cat-cs2="${escapeHtml(item.id)}" title="Копировать CS2">CS2</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-copy-cat-val="${escapeHtml(item.id)}" title="Копировать VALORANT">VAL</button>
                        </div>
                      </div>
                    </article>
                  `;
                  })
                  .join("")}
              </div>
              `
          }
        </section>
      `;
    }

    function bindEditorEvents() {
      const canvas = root.querySelector("#ch-canvas");

      function drawEditor() {
        drawCrosshairOnCanvas(canvas, chState, chState.bg, 1.0);
        const cs2El = root.querySelector("#ch-cs2-cmds");
        const valEl = root.querySelector("#ch-val-code");
        if (cs2El) cs2El.value = buildCs2CrosshairCommands(chState);
        if (valEl) valEl.value = buildValorantCrosshairCode(chState);

        if (store.overlay?.active) {
          api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
        }
      }

      function syncControls() {
        root.querySelector("#ch-length").value = chState.length;
        root.querySelector("#val-ch-length").textContent = chState.length;
        root.querySelector("#ch-thickness").value = chState.thickness;
        root.querySelector("#val-ch-thickness").textContent = chState.thickness;
        root.querySelector("#ch-gap").value = chState.gap;
        root.querySelector("#val-ch-gap").textContent = chState.gap;
        root.querySelector("#ch-alpha").value = chState.alpha;
        root.querySelector("#val-ch-alpha").textContent = chState.alpha;
        root.querySelector("#ch-outline").checked = chState.outline;
        root.querySelector("#ch-dot").checked = chState.dot;
        root.querySelector("#ch-tstyle").checked = chState.tStyle;
        root.querySelectorAll("#ch-swatches .swatch-btn").forEach((b) => {
          b.classList.toggle("active", Number(b.dataset.colorIdx) === Number(chState.colorIdx));
        });
      }

      root.querySelector("#btn-save-ch-editor").addEventListener("click", () => {
        openSaveCrosshairModal(null, chState);
      });

      const updateBtn = root.querySelector("#btn-update-editing-ch");
      if (updateBtn) {
        updateBtn.addEventListener("click", async () => {
          const item = (store.savedCrosshairs || []).find((c) => c.id === editingSavedId);
          if (!item) return;
          try {
            await api.saveCrosshair({
              id: item.id,
              name: item.name,
              game: item.game,
              tag: item.tag,
              notes: item.notes,
              settings: extractCoreSettings(chState),
            });
            store.savedCrosshairs = await api.listSavedCrosshairs();
            showToast(`Прицел «${item.name}» обновлён`);
          } catch (err) {
            showToast(err.message);
          }
        });
      }

      root.querySelector("#ov-monitor").addEventListener("change", (e) => {
        chState.monitorIndex = parseInt(e.target.value, 10) || 0;
        persistCrosshair();
        if (store.overlay?.active) {
          api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
        }
      });

      root.querySelector("#ov-scale").addEventListener("input", (e) => {
        chState.overlayScale = parseFloat(e.target.value) || 1.0;
        root.querySelector("#val-ov-scale").textContent = `${chState.overlayScale.toFixed(2)}×`;
        persistCrosshair();
        if (store.overlay?.active) {
          api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
        }
      });

      root.querySelector("#ov-off-x").addEventListener("input", (e) => {
        chState.offsetX = parseInt(e.target.value, 10) || 0;
        persistCrosshair();
        if (store.overlay?.active) {
          api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
        }
      });

      root.querySelector("#ov-off-y").addEventListener("input", (e) => {
        chState.offsetY = parseInt(e.target.value, 10) || 0;
        persistCrosshair();
        if (store.overlay?.active) {
          api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
        }
      });

      root.querySelector("#btn-reset-overlay-pos").addEventListener("click", () => {
        chState.offsetX = 0;
        chState.offsetY = 0;
        chState.overlayScale = 1.0;
        root.querySelector("#ov-off-x").value = 0;
        root.querySelector("#ov-off-y").value = 0;
        root.querySelector("#ov-scale").value = 1.0;
        root.querySelector("#val-ov-scale").textContent = "1.00×";
        persistCrosshair();
        if (store.overlay?.active) {
          api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
        }
        showToast("Позиция оверлея сброшена в центр");
      });

      const bindRange = (id, key, labelId) => {
        root.querySelector(`#${id}`).addEventListener("input", (e) => {
          chState[key] = parseFloat(e.target.value);
          root.querySelector(`#${labelId}`).textContent = chState[key];
          drawEditor();
          persistCrosshair();
        });
      };
      bindRange("ch-length", "length", "val-ch-length");
      bindRange("ch-thickness", "thickness", "val-ch-thickness");
      bindRange("ch-gap", "gap", "val-ch-gap");
      bindRange("ch-alpha", "alpha", "val-ch-alpha");

      root.querySelector("#ch-outline").addEventListener("change", (e) => {
        chState.outline = e.target.checked;
        drawEditor();
        persistCrosshair();
      });
      root.querySelector("#ch-dot").addEventListener("change", (e) => {
        chState.dot = e.target.checked;
        drawEditor();
        persistCrosshair();
      });
      root.querySelector("#ch-tstyle").addEventListener("change", (e) => {
        chState.tStyle = e.target.checked;
        drawEditor();
        persistCrosshair();
      });

      root.querySelectorAll("#ch-swatches .swatch-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          chState.colorIdx = Number(btn.dataset.colorIdx);
          syncControls();
          drawEditor();
          persistCrosshair();
        });
      });

      root.querySelectorAll("#ch-bg-pills .pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          chState.bg = btn.dataset.bg;
          root.querySelectorAll("#ch-bg-pills .pill-btn").forEach((b) =>
            b.classList.toggle("active", b.dataset.bg === chState.bg)
          );
          drawEditor();
          persistCrosshair();
        });
      });

      root.querySelectorAll("#ch-presets .pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const preset = CROSSHAIR_PRESETS[btn.dataset.preset];
          if (!preset) return;
          editingSavedId = null;
          Object.assign(chState, preset);
          syncControls();
          drawEditor();
          persistCrosshair();
          showToast(`Применён пресет «${btn.textContent}»`);
        });
      });

      root.querySelector("#btn-copy-val-ch").addEventListener("click", async () => {
        await copyToClipboard(root.querySelector("#ch-val-code").value);
        showToast("Код прицела VALORANT скопирован");
      });

      root.querySelector("#btn-copy-cs2-ch").addEventListener("click", async () => {
        await copyToClipboard(root.querySelector("#ch-cs2-cmds").value);
        showToast("Команды прицела CS2 скопированы");
      });

      drawEditor();
    }

    function bindSavedEvents() {
      const savedMap = new Map((store.savedCrosshairs || []).map((c) => [c.id, c]));

      root.querySelectorAll("canvas[data-mini-ch-saved]").forEach((canvas) => {
        const item = savedMap.get(canvas.dataset.miniChSaved);
        if (item) {
          drawCrosshairOnCanvas(canvas, item.settings || {}, cardPreviewBg, 0.92);
        }
      });

      root.querySelector("#btn-save-new-from-saved")?.addEventListener("click", () => {
        openSaveCrosshairModal(null, chState);
      });

      root.querySelector("#btn-empty-save-current")?.addEventListener("click", () => {
        openSaveCrosshairModal(null, chState);
      });

      root.querySelector("#btn-empty-open-catalog")?.addEventListener("click", () => {
        activeTab = "catalog";
        render();
      });

      root.querySelector("#btn-export-ch")?.addEventListener("click", async () => {
        try {
          const { filename, content } = await api.exportCrosshairs();
          const saved = await api.saveTextFile(filename, content);
          if (saved.saved) {
            showToast(`Коллекция прицелов сохранена: ${saved.path}`);
          }
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-import-ch")?.addEventListener("click", openImportCrosshairsModal);

      const searchEl = root.querySelector("#saved-ch-search");
      if (searchEl) {
        searchEl.addEventListener("input", (e) => {
          savedSearch = e.target.value;
          const pos = e.target.selectionStart;
          render();
          const nextEl = root.querySelector("#saved-ch-search");
          if (nextEl) {
            nextEl.focus();
            nextEl.setSelectionRange(pos, pos);
          }
        });
      }

      root.querySelectorAll("[data-card-bg]").forEach((btn) => {
        btn.addEventListener("click", () => {
          cardPreviewBg = btn.dataset.cardBg;
          render();
        });
      });

      root.querySelectorAll("[data-apply-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = savedMap.get(btn.dataset.applySavedCh);
          if (!item) return;
          editingSavedId = item.id;
          applySettingsToEditor(item.settings, { switchToEditor: true, label: item.name });
        });
      });

      root.querySelectorAll("[data-overlay-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = savedMap.get(btn.dataset.overlaySavedCh);
          if (!item) return;
          editingSavedId = item.id;
          applyAndLaunchOverlay(item.settings, item.name);
        });
      });

      root.querySelectorAll("[data-edit-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = savedMap.get(btn.dataset.editSavedCh);
          if (item) openSaveCrosshairModal(item, item.settings);
        });
      });

      root.querySelectorAll("[data-copy-saved-cs2]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const item = savedMap.get(btn.dataset.copySavedCs2);
          if (!item) return;
          await copyToClipboard(buildCs2CrosshairCommands(item.settings));
          showToast(`Команды CS2 для «${item.name}» скопированы`);
        });
      });

      root.querySelectorAll("[data-copy-saved-val]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const item = savedMap.get(btn.dataset.copySavedVal);
          if (!item) return;
          await copyToClipboard(buildValorantCrosshairCode(item.settings));
          showToast(`Код VALORANT для «${item.name}» скопирован`);
        });
      });

      root.querySelectorAll("[data-del-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = btn.dataset.delSavedCh;
          const item = savedMap.get(id);
          try {
            await api.deleteSavedCrosshair(id);
            if (editingSavedId === id) editingSavedId = null;
            store.savedCrosshairs = await api.listSavedCrosshairs();
            render();
            showToast(item ? `Прицел «${item.name}» удалён` : "Прицел удалён");
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    }

    function bindCatalogEvents() {
      const catMap = new Map((store.crosshairCatalog || []).map((c) => [c.id, c]));

      root.querySelectorAll("canvas[data-mini-ch-cat]").forEach((canvas) => {
        const item = catMap.get(canvas.dataset.miniChCat);
        if (item) {
          drawCrosshairOnCanvas(canvas, item.settings || {}, cardPreviewBg, 0.92);
        }
      });

      root.querySelectorAll("#catalog-cat-pills .pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          catalogCategory = btn.dataset.cat;
          render();
        });
      });

      root.querySelectorAll("[data-card-bg]").forEach((btn) => {
        btn.addEventListener("click", () => {
          cardPreviewBg = btn.dataset.cardBg;
          render();
        });
      });

      const searchEl = root.querySelector("#catalog-ch-search");
      if (searchEl) {
        searchEl.addEventListener("input", (e) => {
          catalogSearch = e.target.value;
          const pos = e.target.selectionStart;
          render();
          const nextEl = root.querySelector("#catalog-ch-search");
          if (nextEl) {
            nextEl.focus();
            nextEl.setSelectionRange(pos, pos);
          }
        });
      }

      root.querySelectorAll("[data-apply-cat-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.applyCatCh);
          if (!item) return;
          editingSavedId = null;
          applySettingsToEditor(item.settings, { switchToEditor: true, label: item.name });
        });
      });

      root.querySelectorAll("[data-overlay-cat-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.overlayCatCh);
          if (!item) return;
          editingSavedId = null;
          applyAndLaunchOverlay(item.settings, item.name);
        });
      });

      root.querySelectorAll("[data-save-cat-ch]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.saveCatCh);
          if (!item) return;
          try {
            await api.saveCrosshair({
              name: item.name,
              game: item.game,
              tag: "Каталог",
              notes: item.description,
              settings: item.settings,
              from_catalog: true,
            });
            store.savedCrosshairs = await api.listSavedCrosshairs();
            render();
            showToast(`Прицел «${item.name}» добавлен в «Мои прицелы»`);
          } catch (err) {
            handleProError(err, store, () => render());
          }
        });
      });

      root.querySelectorAll("[data-copy-cat-cs2]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.copyCatCs2);
          if (!item) return;
          await copyToClipboard(buildCs2CrosshairCommands(item.settings));
          showToast(`Команды CS2 для «${item.name}» скопированы`);
        });
      });

      root.querySelectorAll("[data-copy-cat-val]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.copyCatVal);
          if (!item) return;
          await copyToClipboard(buildValorantCrosshairCode(item.settings));
          showToast(`Код VALORANT для «${item.name}» скопирован`);
        });
      });
    }

    function render() {
      const activeOverlay = Boolean(store.overlay?.active);
      const savedCount = (store.savedCrosshairs || []).length;
      const catalogCount = (store.crosshairCatalog || []).length;

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/crosshair.svg",
            eyebrow: "Crosshair Lab · Коллекция · Каталог",
            title: "Лаборатория прицелов",
            description:
              "Создавайте и сохраняйте личные прицелы, выбирайте проверенные пресеты про-игроков из каталога и выводите click-through оверлей прямо на монитор.",
            chips: [
              isPro(store)
                ? `Мои прицелы: ${savedCount}`
                : `Мои прицелы: ${savedCount} / ${store.license?.limits?.free_max_crosshairs ?? 3} (Free)`,
              `Каталог: ${catalogCount}`,
              activeOverlay ? "Оверлей активен" : "Win32 Оверлей",
            ],
          })}

          <!-- Screen Overlay Control Banner -->
          <section class="tweaks-banner ${activeOverlay ? "admin-ok" : ""}" id="overlay-banner">
            <div class="tweaks-banner-left">
              <span class="status-dot ${activeOverlay ? "ok" : "warn"}" id="overlay-dot"></span>
              <div>
                <div style="font-weight:700" id="overlay-status-title">
                  ${activeOverlay ? "Экранный прицел активен на мониторе" : "Экранный оверлей выключен"}
                </div>
                <div class="card-caption">
                  Поверх окон, полностью прозрачен для кликов мыши, обновляется мгновенно. Для игр используйте режим «Окно без рамки» (Borderless).
                </div>
              </div>
            </div>
            <button
              type="button"
              class="btn ${activeOverlay ? "btn-ghost" : "btn-primary"}"
              id="btn-toggle-overlay"
            >
              ${activeOverlay ? "Выключить оверлей" : "Поставить на монитор"}
            </button>
          </section>

          <!-- Subtabs -->
          <div class="subtabs" id="crosshair-subtabs">
            <button type="button" class="subtab-btn ${activeTab === "editor" ? "active" : ""}" data-ch-tab="editor">
              Редактор и оверлей
            </button>
            <button type="button" class="subtab-btn ${activeTab === "saved" ? "active" : ""}" data-ch-tab="saved">
              Мои прицелы <span class="subtab-count">${isPro(store) ? savedCount : `${savedCount}/${store.license?.limits?.free_max_crosshairs ?? 3}`}</span>
            </button>
            <button type="button" class="subtab-btn ${activeTab === "catalog" ? "active" : ""}" data-ch-tab="catalog">
              Каталог прицелов ${!isPro(store) ? proBadgeHtml() : ""} <span class="subtab-count">${catalogCount}</span>
            </button>
          </div>

          ${
            activeTab === "editor"
              ? renderEditorTab()
              : activeTab === "saved"
                ? renderSavedTab()
                : renderCatalogTab()
          }

          ${renderAdBannerHtml(store, "tools_banner")}
        </div>
      `;

      bindAdBanners(root, store, () =>
        openProUpgradeModal(store, { onActivated: () => render() })
      );

      root.querySelectorAll("#crosshair-subtabs .subtab-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTab = btn.dataset.chTab;
          render();
        });
      });

      root.querySelector("#btn-toggle-overlay").addEventListener("click", async () => {
        try {
          if (store.overlay?.active) {
            store.overlay = await api.stopOverlay();
            showToast("Оверлей прицела выключен");
          } else {
            store.overlay = await api.startOverlay(buildOverlayPayload(chState));
            showToast("Прицел установлен на монитор");
          }
          render();
        } catch (err) {
          handleProError(err, store, () => render());
        }
      });

      if (activeTab === "editor") {
        bindEditorEvents();
      } else if (activeTab === "saved") {
        bindSavedEvents();
      } else {
        bindCatalogEvents();
      }
    }

    render();
  };
}
