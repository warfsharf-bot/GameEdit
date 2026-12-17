/** Sensitivity Converter module view. */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { handleProError, openProUpgradeModal } from "../pro-ui.js";
import {
  copyToClipboard,
  escapeHtml,
  iconSvg,
  mountGamePicker,
  openModal,
  renderGameThumb,
  renderSectionHero,
  showToast,
} from "../ui-helpers.js";

const COMMON_DPI = [400, 800, 1200, 1600, 3200];

export function createConverterView(store) {
  return function mountConverter(root, { actionsEl, params }) {
    const gamesById = Object.fromEntries(store.games.map((g) => [g.id, g]));

    const state = {
      sourceGameId: params?.sourceGameId || store.preferences.last_source_game || "cs2",
      targetGameId: params?.targetGameId || store.preferences.last_target_game || "valorant",
      sensitivity:
        params?.sensitivity !== undefined
          ? Number(params.sensitivity)
          : Number(store.preferences.last_sensitivity ?? 1.25),
      sourceDpi:
        params?.dpi !== undefined
          ? Number(params.dpi)
          : Number(store.preferences.last_source_dpi ?? 800),
      targetDpi:
        params?.dpi !== undefined
          ? Number(params.dpi)
          : Number(store.preferences.last_target_dpi ?? 800),
      syncDpi: params?.dpi !== undefined ? true : Boolean(store.preferences.sync_dpi ?? true),
      sourceFov: params?.fov ?? null,
      targetFov: null,
      showAllMatrix: false,
      lastResult: null,
    };

    if (!gamesById[state.sourceGameId]) state.sourceGameId = store.games[0].id;
    if (!gamesById[state.targetGameId]) state.targetGameId = store.games[1]?.id || store.games[0].id;

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="btn-save-source-preset">Сохранить исходную</button>
      <button type="button" class="btn btn-primary btn-sm" id="btn-save-target-preset">Сохранить результат</button>
    `;

    const scopes = store.scopeProfiles || [];
    const adsState = {
      scopeId: scopes[0]?.id || "cs2_awp_1",
      monitorDistance: 0,
      hipfireCm: null,
      lastAds: null,
    };

    root.innerHTML = `
      <div class="stack-lg">
        ${renderSectionHero({
          banner: "assets/banners/converter.svg",
          eyebrow: "Aim Calibration · 20 игр",
          title: "Конвертер сенсы и ADS",
          description:
            "Переносите мышечную память между шутерами с сохранением cm/360° и подбирайте точный множитель для оптики и прицелов.",
          chips: [`${store.games.length} игр в базе`, "cm/360° · eDPI", "ADS / Scope"],
        })}

        <div class="subtabs" id="converter-subtabs">
          <button type="button" class="subtab-btn active" data-conv-tab="sens">Конвертер сенсы</button>
          <button type="button" class="subtab-btn" data-conv-tab="ads">ADS и прицелы</button>
        </div>

        <div id="conv-pane-sens" class="stack-lg">
        <!-- Main conversion studio -->
        <section class="converter-stage">
          <!-- Source game card -->
          <div class="card converter-panel">
            <div class="panel-eyebrow">
              <span>Из какой игры</span>
              <span id="src-engine-tag"></span>
            </div>

            <div id="source-game-picker"></div>

            <div class="field">
              <div class="field-row">
                <label class="field-label" for="input-sens">Ваша чувствительность</label>
                <span class="field-hint tabular" id="src-range-hint"></span>
              </div>
              <div class="input-with-unit">
                <input
                  id="input-sens"
                  class="input-box sens-hero-input tabular"
                  type="number"
                  step="any"
                  min="0"
                  value="${escapeHtml(state.sensitivity)}"
                />
                <span id="src-unit-tag" class="input-unit-tag"></span>
              </div>
            </div>

            <div class="field">
              <div class="field-row">
                <label class="field-label" for="input-src-dpi">DPI мыши</label>
                <label class="toggle-label">
                  <input type="checkbox" id="toggle-sync-dpi" ${state.syncDpi ? "checked" : ""} />
                  Одинаковый DPI
                </label>
              </div>
              <div class="dpi-row">
                <input
                  id="input-src-dpi"
                  class="input-box tabular"
                  type="number"
                  min="50"
                  max="32000"
                  step="50"
                  value="${escapeHtml(state.sourceDpi)}"
                />
                <div class="pill-group" id="src-dpi-pills">
                  ${COMMON_DPI.map(
                    (dpi) => `<button type="button" class="pill-btn tabular" data-dpi="${dpi}">${dpi}</button>`
                  ).join("")}
                </div>
              </div>
            </div>

            <div class="field hidden" id="src-fov-wrap">
              <div class="field-row">
                <label class="field-label" for="input-src-fov">FOV в исходной игре</label>
                <span class="field-hint" id="src-fov-hint"></span>
              </div>
              <input id="input-src-fov" class="input-box tabular" type="number" step="1" />
            </div>

            <div class="alert alert-info hidden" id="src-game-note"></div>
          </div>

          <!-- Swap button -->
          <div class="swap-column">
            <button type="button" class="swap-btn" id="btn-swap-games" title="Поменять игры местами">
              ${iconSvg("swap")}
            </button>
          </div>

          <!-- Target game card -->
          <div class="card converter-panel target-panel">
            <div class="panel-eyebrow">
              <span>В какую игру</span>
              <span id="tgt-engine-tag"></span>
            </div>

            <div id="target-game-picker"></div>

            <div class="field">
              <div class="field-row">
                <span class="field-label">Новая чувствительность</span>
                <span class="field-hint tabular" id="tgt-range-hint"></span>
              </div>
              <div class="result-box">
                <div class="result-value-wrap">
                  <div>
                    <span id="result-value" class="result-value tabular">—</span>
                    <span id="result-unit" class="result-unit"></span>
                  </div>
                  <div id="result-extra-hint" class="result-sub hidden"></div>
                </div>
                <div class="result-actions">
                  <button type="button" class="btn btn-primary btn-sm" id="btn-copy-result">
                    ${iconSvg("copy")} Копировать
                  </button>
                </div>
              </div>
            </div>

            <div class="alert alert-warning hidden" id="range-warning"></div>

            <div class="field" id="tgt-dpi-wrap">
              <div class="field-row">
                <label class="field-label" for="input-tgt-dpi">DPI для целевой игры</label>
                <span class="field-hint" id="tgt-dpi-sync-hint">Синхронизирован с исходным</span>
              </div>
              <div class="dpi-row">
                <input
                  id="input-tgt-dpi"
                  class="input-box tabular"
                  type="number"
                  min="50"
                  max="32000"
                  step="50"
                  value="${escapeHtml(state.targetDpi)}"
                />
                <div class="pill-group" id="tgt-dpi-pills">
                  ${COMMON_DPI.map(
                    (dpi) => `<button type="button" class="pill-btn tabular" data-dpi="${dpi}">${dpi}</button>`
                  ).join("")}
                </div>
              </div>
            </div>

            <div class="field hidden" id="tgt-fov-wrap">
              <div class="field-row">
                <label class="field-label" for="input-tgt-fov">FOV в целевой игре</label>
                <span class="field-hint" id="tgt-fov-hint"></span>
              </div>
              <input id="input-tgt-fov" class="input-box tabular" type="number" step="1" />
            </div>

            <div class="alert alert-info hidden" id="tgt-game-note"></div>
          </div>
        </section>

        <!-- Physical feel & metrics -->
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Физика и метрики мыши</h2>
              <div class="card-caption">Физическое расстояние на коврике остаётся идентичным между играми</div>
            </div>
          </div>

          <div class="grid-4">
            <div class="metric-card">
              <div class="metric-label">Полный оборот (360°)</div>
              <div class="metric-value tabular" id="metric-cm360">— см</div>
              <div class="metric-sub tabular" id="metric-in360">— дюйм.</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">eDPI (исходная игра)</div>
              <div class="metric-value tabular" id="metric-src-edpi">—</div>
              <div class="metric-sub" id="metric-src-edpi-sub">DPI × sens</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">eDPI (целевая игра)</div>
              <div class="metric-value tabular" id="metric-tgt-edpi">—</div>
              <div class="metric-sub" id="metric-tgt-edpi-sub">DPI × sens</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Точность поворота</div>
              <div class="metric-value tabular" id="metric-counts360">—</div>
              <div class="metric-sub tabular" id="metric-deg-count">отсчётов / 360°</div>
            </div>
          </div>

          <div class="feel-bar-wrap">
            <div class="feel-header">
              <span>Ощущение чувствительности</span>
              <span class="feel-tag" id="feel-label">—</span>
            </div>
            <div class="feel-track">
              <div class="feel-thumb" id="feel-thumb" style="left: 50%"></div>
            </div>
            <div class="feel-scale-labels">
              <span>75+ см (Очень низкая)</span>
              <span>45 см (Тактика)</span>
              <span>25 см (Баланс)</span>
              <span>10 см (Высокая)</span>
            </div>
          </div>
        </section>

        <!-- Quick matrix across games -->
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Быстрый перевод во все игры</h2>
              <div class="card-caption">Нажмите на любую игру, чтобы выбрать её целевой или скопировать значение</div>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-toggle-matrix">Показать все ${store.games.length} игр</button>
          </div>
          <div id="matrix-grid" class="matrix-grid"></div>
        </section>

        <!-- Recent history -->
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Недавние конвертации</h2>
              <div class="card-caption">Сохраняются при копировании результата — удобно возвращаться к прошлым расчётам</div>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-clear-history">Очистить</button>
          </div>
          <div id="history-container"></div>
        </section>
        </div>

        <!-- ADS & Scope Calculator pane (moved from Utilities) -->
        <div id="conv-pane-ads" class="stack-lg hidden">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Калькулятор прицелов (ADS / Scope)</h2>
                <div class="card-caption">Расчёт точного множителя чувствительности в прицеле по методам Focal Length (0% MD) и Monitor Distance</div>
              </div>
            </div>

            <div class="grid-2">
              <div class="field">
                <label class="field-label" for="ads-scope-select">Игра и прицел</label>
                <select id="ads-scope-select" class="input-box">
                  ${scopes
                    .map(
                      (s) =>
                        `<option value="${escapeHtml(s.id)}" ${s.id === adsState.scopeId ? "selected" : ""}>${escapeHtml(s.game_name)} — ${escapeHtml(s.scope_name)}</option>`
                    )
                    .join("")}
                </select>
              </div>

              <div class="field">
                <div class="field-row">
                  <label class="field-label" for="ads-hip-cm">Ваш текущий хипфайр (cm/360°)</label>
                  <span class="field-hint">Синхронизировано с конвертером</span>
                </div>
                <input id="ads-hip-cm" class="input-box tabular" type="number" step="0.1" min="1" value="${escapeHtml(store.currentAim?.cmPer360 ?? 41.56)}" />
              </div>
            </div>

            <div class="field" style="margin-top:16px">
              <div class="field-row">
                <label class="field-label" for="ads-md-range">Метод совпадения — Monitor Distance: <strong id="ads-md-val" class="tabular">0%</strong></label>
                <div class="pill-group" id="ads-md-pills">
                  <button type="button" class="pill-btn active" data-md="0">0% (Focal Length · Точность)</button>
                  <button type="button" class="pill-btn" data-md="75">75% (CS / CoD)</button>
                  <button type="button" class="pill-btn" data-md="100">100% (Край экрана)</button>
                  <button type="button" class="pill-btn" data-md="133">133% (Classic)</button>
                </div>
              </div>
              <input id="ads-md-range" type="range" min="0" max="150" step="1" value="0" style="width:100%;accent-color:var(--accent)" />
            </div>

            <div class="result-box" style="margin-top:18px">
              <div class="result-value-wrap">
                <div class="field-label" id="ads-setting-name">—</div>
                <div>
                  <span id="ads-result-val" class="result-value tabular">—</span>
                  <span id="ads-result-unit" class="result-unit"></span>
                </div>
                <div id="ads-result-note" class="result-sub"></div>
              </div>
              <div class="result-actions">
                <button type="button" class="btn btn-primary btn-sm" id="btn-copy-ads">Копировать</button>
              </div>
            </div>

            <div class="grid-4" style="margin-top:16px">
              <div class="metric-card">
                <div class="metric-label">cm/360° в прицеле</div>
                <div class="metric-value tabular" id="ads-cm360">—</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Замедление в зуме</div>
                <div class="metric-value tabular" id="ads-slowdown">—</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">FOV без прицела</div>
                <div class="metric-value tabular" id="ads-hip-fov">—</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">FOV в прицеле</div>
                <div class="metric-value tabular" id="ads-zoom-fov">—</div>
              </div>
            </div>
          </section>
        </div>

        ${renderAdBannerHtml(store, "main_leaderboard")}
      </div>
    `;

    bindAdBanners(root, store, () =>
      openProUpgradeModal(store, {
        onActivated: () => store._router?.navigate("converter"),
      })
    );

    // Element references
    const sensInput = root.querySelector("#input-sens");
    const srcDpiInput = root.querySelector("#input-src-dpi");
    const tgtDpiInput = root.querySelector("#input-tgt-dpi");
    const syncDpiToggle = root.querySelector("#toggle-sync-dpi");
    const srcFovWrap = root.querySelector("#src-fov-wrap");
    const srcFovInput = root.querySelector("#input-src-fov");
    const tgtFovWrap = root.querySelector("#tgt-fov-wrap");
    const tgtFovInput = root.querySelector("#input-tgt-fov");
    const matrixGrid = root.querySelector("#matrix-grid");
    const toggleMatrixBtn = root.querySelector("#btn-toggle-matrix");
    const historyContainer = root.querySelector("#history-container");

    const sourcePicker = mountGamePicker(root.querySelector("#source-game-picker"), {
      games: store.games,
      selectedId: state.sourceGameId,
      onChange(nextId) {
        state.sourceGameId = nextId;
        state.sourceFov = null;
        syncGameMetadata();
        runConversion();
      },
    });

    const targetPicker = mountGamePicker(root.querySelector("#target-game-picker"), {
      games: store.games,
      selectedId: state.targetGameId,
      onChange(nextId) {
        state.targetGameId = nextId;
        state.targetFov = null;
        syncGameMetadata();
        runConversion();
      },
    });

    function syncDpiControls() {
      if (state.syncDpi) {
        state.targetDpi = state.sourceDpi;
        tgtDpiInput.value = state.targetDpi;
      }
      tgtDpiInput.disabled = state.syncDpi;
      root.querySelector("#tgt-dpi-sync-hint").textContent = state.syncDpi
        ? "Синхронизирован с исходным"
        : "Независимый пересчёт DPI";

      root.querySelectorAll("#src-dpi-pills .pill-btn").forEach((btn) => {
        btn.classList.toggle("active", Number(btn.dataset.dpi) === Number(state.sourceDpi));
      });
      root.querySelectorAll("#tgt-dpi-pills .pill-btn").forEach((btn) => {
        btn.disabled = state.syncDpi;
        btn.classList.toggle("active", Number(btn.dataset.dpi) === Number(state.targetDpi));
      });
    }

    function syncGameMetadata() {
      const src = gamesById[state.sourceGameId];
      const tgt = gamesById[state.targetGameId];

      root.querySelector("#src-engine-tag").textContent = src.engine;
      root.querySelector("#tgt-engine-tag").textContent = tgt.engine;
      root.querySelector("#src-range-hint").textContent = `Диапазон: ${src.min_sens} – ${src.max_sens}${src.unit}`;
      root.querySelector("#tgt-range-hint").textContent = `Диапазон: ${tgt.min_sens} – ${tgt.max_sens}${tgt.unit}`;
      root.querySelector("#src-unit-tag").textContent = src.unit;

      const srcNote = root.querySelector("#src-game-note");
      if (src.notes) {
        srcNote.textContent = src.notes;
        srcNote.classList.remove("hidden");
      } else {
        srcNote.classList.add("hidden");
      }

      const tgtNote = root.querySelector("#tgt-game-note");
      if (tgt.notes) {
        tgtNote.textContent = tgt.notes;
        tgtNote.classList.remove("hidden");
      } else {
        tgtNote.classList.add("hidden");
      }

      if (src.fov_dependent) {
        srcFovWrap.classList.remove("hidden");
        srcFovInput.min = src.fov_min;
        srcFovInput.max = src.fov_max;
        srcFovInput.value = state.sourceFov ?? src.default_fov;
        root.querySelector("#src-fov-hint").textContent = `По умолчанию ${src.default_fov}° (${src.fov_min}–${src.fov_max})`;
      } else {
        srcFovWrap.classList.add("hidden");
      }

      if (tgt.fov_dependent) {
        tgtFovWrap.classList.remove("hidden");
        tgtFovInput.min = tgt.fov_min;
        tgtFovInput.max = tgt.fov_max;
        tgtFovInput.value = state.targetFov ?? tgt.default_fov;
        root.querySelector("#tgt-fov-hint").textContent = `По умолчанию ${tgt.default_fov}° (${tgt.fov_min}–${tgt.fov_max})`;
      } else {
        tgtFovWrap.classList.add("hidden");
      }
    }

    function renderHistory() {
      const items = store.history || [];
      if (!items.length) {
        historyContainer.innerHTML = `<div class="empty-state">История пока пуста — скопируйте любой результат, чтобы он сохранился здесь.</div>`;
        return;
      }

      historyContainer.innerHTML = `
        <table class="data-table">
          <thead>
            <tr>
              <th>Исходная игра</th>
              <th>Целевая игра</th>
              <th>DPI</th>
              <th>cm/360°</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            ${items
              .slice(0, 8)
              .map(
                (item, idx) => `
              <tr>
                <td><strong>${escapeHtml(item.source_game_name)}</strong> · <span class="tabular">${escapeHtml(item.source_sensitivity)}</span></td>
                <td><strong>${escapeHtml(item.target_game_name)}</strong> · <span class="tabular" style="color:var(--accent);font-weight:700">${escapeHtml(item.target_sensitivity_formatted)}${escapeHtml(item.target_unit || "")}</span></td>
                <td class="tabular">${escapeHtml(item.source_dpi)}${item.target_dpi !== item.source_dpi ? ` → ${escapeHtml(item.target_dpi)}` : ""}</td>
                <td class="tabular">${escapeHtml(item.cm_per_360)} см</td>
                <td style="text-align:right">
                  <button type="button" class="btn btn-ghost btn-sm" data-restore="${idx}">Открыть</button>
                </td>
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
      `;

      historyContainer.querySelectorAll("[data-restore]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = items[Number(btn.dataset.restore)];
          if (!item) return;
          state.sourceGameId = item.source_game_id;
          state.targetGameId = item.target_game_id;
          state.sensitivity = Number(item.source_sensitivity);
          state.sourceDpi = Number(item.source_dpi);
          state.targetDpi = Number(item.target_dpi);
          state.syncDpi = state.sourceDpi === state.targetDpi;
          sourcePicker.setValue(state.sourceGameId);
          targetPicker.setValue(state.targetGameId);
          sensInput.value = state.sensitivity;
          srcDpiInput.value = state.sourceDpi;
          tgtDpiInput.value = state.targetDpi;
          syncDpiToggle.checked = state.syncDpi;
          syncDpiControls();
          syncGameMetadata();
          runConversion();
          showToast("Конвертация восстановлена");
        });
      });
    }

    let requestSeq = 0;

    async function runConversion({ recordHistory = false } = {}) {
      const seq = ++requestSeq;
      const sensVal = parseFloat(sensInput.value);
      const srcDpiVal = parseInt(srcDpiInput.value, 10);
      const tgtDpiVal = state.syncDpi ? srcDpiVal : parseInt(tgtDpiInput.value, 10);

      if (!Number.isFinite(sensVal) || sensVal <= 0 || !Number.isFinite(srcDpiVal) || srcDpiVal <= 0 || !Number.isFinite(tgtDpiVal) || tgtDpiVal <= 0) {
        root.querySelector("#result-value").textContent = "—";
        root.querySelector("#result-unit").textContent = "";
        return;
      }

      state.sensitivity = sensVal;
      state.sourceDpi = srcDpiVal;
      state.targetDpi = tgtDpiVal;

      const srcGame = gamesById[state.sourceGameId];
      const tgtGame = gamesById[state.targetGameId];
      const payload = {
        source_game_id: state.sourceGameId,
        target_game_id: state.targetGameId,
        sensitivity: state.sensitivity,
        source_dpi: state.sourceDpi,
        target_dpi: state.targetDpi,
        source_fov: srcGame.fov_dependent ? parseFloat(srcFovInput.value) || srcGame.default_fov : null,
        target_fov: tgtGame.fov_dependent ? parseFloat(tgtFovInput.value) || tgtGame.default_fov : null,
        record_history: recordHistory,
      };

      try {
        const [result, matrix] = await Promise.all([
          api.convert(payload),
          api.convertToAll({
            source_game_id: payload.source_game_id,
            sensitivity: payload.sensitivity,
            source_dpi: payload.source_dpi,
            target_dpi: payload.target_dpi,
            source_fov: payload.source_fov,
            popular_only: !state.showAllMatrix,
          }),
        ]);

        if (seq !== requestSeq) return;
        state.lastResult = result;
        store.currentAim = {
          gameId: result.source_game_id,
          sensitivity: result.source_sensitivity,
          dpi: result.source_dpi,
          cmPer360: result.cm_per_360,
        };

        root.querySelector("#result-value").textContent = result.target_sensitivity_formatted;
        root.querySelector("#result-unit").textContent = result.target_unit || "";

        const extraEl = root.querySelector("#result-extra-hint");
        if (result.extras?.hint) {
          extraEl.textContent = result.extras.hint;
          extraEl.classList.remove("hidden");
        } else {
          extraEl.classList.add("hidden");
        }

        const warnEl = root.querySelector("#range-warning");
        if (result.out_of_range && result.range_warning) {
          warnEl.textContent = `⚠ ${result.range_warning}`;
          warnEl.classList.remove("hidden");
        } else {
          warnEl.classList.add("hidden");
        }

        root.querySelector("#metric-cm360").textContent = `${result.cm_per_360} см`;
        root.querySelector("#metric-in360").textContent = `${result.in_per_360} дюйм.`;
        root.querySelector("#metric-src-edpi").textContent = result.source_edpi;
        root.querySelector("#metric-src-edpi-sub").textContent = `${result.source_dpi} DPI × ${result.source_sensitivity}`;
        root.querySelector("#metric-tgt-edpi").textContent = result.target_edpi;
        root.querySelector("#metric-tgt-edpi-sub").textContent = `${result.target_dpi} DPI × ${result.target_sensitivity_formatted}`;
        root.querySelector("#metric-counts360").textContent = Math.round(result.counts_per_360).toLocaleString("ru-RU");
        root.querySelector("#metric-deg-count").textContent = `${result.deg_per_count_target}° / отсчёт`;

        // Feel bar: 75cm -> 0%, 10cm -> 100%
        const pct = Math.max(3, Math.min(97, ((75 - result.cm_per_360) / 65) * 100));
        root.querySelector("#feel-label").textContent = result.feel_label;
        root.querySelector("#feel-thumb").style.left = `${pct}%`;

        // Batch matrix
        matrixGrid.innerHTML = matrix
          .map(
            (row) => `
          <button type="button" class="matrix-item" data-game-id="${escapeHtml(row.game_id)}" data-val="${escapeHtml(row.sensitivity_formatted)}">
            <span class="matrix-left">
              ${renderGameThumb(row, "sm")}
              <span class="matrix-name">${escapeHtml(row.game_name)}</span>
            </span>
            <span class="matrix-val tabular ${row.out_of_range ? "warn" : ""}">
              ${escapeHtml(row.sensitivity_formatted)}${escapeHtml(row.unit || "")}
            </span>
          </button>`
          )
          .join("");

        matrixGrid.querySelectorAll(".matrix-item").forEach((btn) => {
          btn.addEventListener("click", () => {
            state.targetGameId = btn.dataset.gameId;
            state.targetFov = null;
            targetPicker.setValue(state.targetGameId);
            syncGameMetadata();
            runConversion();
          });
        });

        if (recordHistory) {
          store.history = await api.listHistory();
          renderHistory();
        }
      } catch (err) {
        showToast(err.message);
      }
    }

    function openSavePresetDialog(mode) {
      if (!state.lastResult) return;
      const isTarget = mode === "target";
      const gameId = isTarget ? state.lastResult.target_game_id : state.lastResult.source_game_id;
      const gameName = isTarget ? state.lastResult.target_game_name : state.lastResult.source_game_name;
      const sens = isTarget ? state.lastResult.target_sensitivity : state.lastResult.source_sensitivity;
      const dpi = isTarget ? state.lastResult.target_dpi : state.lastResult.source_dpi;
      const fov = isTarget ? state.lastResult.target_fov : state.lastResult.source_fov;

      openModal(
        `Сохранить пресет · ${gameName}`,
        `
          <div class="field">
            <label class="field-label" for="preset-name">Название пресета</label>
            <input id="preset-name" class="input-box" type="text" value="Основная · ${escapeHtml(gameName)}" />
          </div>
          <div class="field">
            <label class="field-label" for="preset-notes">Заметка (необязательно)</label>
            <input id="preset-notes" class="input-box" type="text" placeholder="Например: Logitech G Pro · 800 DPI" />
          </div>
          <div class="alert alert-info tabular">
            Сенса: <strong>${escapeHtml(Number(sens).toFixed(3))}</strong> · DPI: <strong>${escapeHtml(dpi)}</strong> · cm/360°: <strong>${escapeHtml(state.lastResult.cm_per_360)} см</strong>
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-ghost" id="preset-cancel">Отмена</button>
            <button type="button" class="btn btn-primary" id="preset-confirm">Сохранить</button>
          </div>
        `,
        (bodyEl, close) => {
          bodyEl.querySelector("#preset-cancel").addEventListener("click", close);
          bodyEl.querySelector("#preset-confirm").addEventListener("click", async () => {
            try {
              const name = bodyEl.querySelector("#preset-name").value;
              const notes = bodyEl.querySelector("#preset-notes").value;
              await api.savePreset({ name, game_id: gameId, sensitivity: sens, dpi, fov, notes });
              store.presets = await api.listPresets();
              close();
              showToast(`Пресет «${name || gameName}» сохранён в Профилях`);
            } catch (err) {
              close();
              handleProError(err, store);
            }
          });
        }
      );
    }

    // Event wiring
    sensInput.addEventListener("input", () => runConversion());
    srcDpiInput.addEventListener("input", () => {
      state.sourceDpi = parseInt(srcDpiInput.value, 10) || 800;
      syncDpiControls();
      runConversion();
    });
    tgtDpiInput.addEventListener("input", () => {
      state.targetDpi = parseInt(tgtDpiInput.value, 10) || 800;
      syncDpiControls();
      runConversion();
    });
    srcFovInput.addEventListener("input", () => {
      state.sourceFov = parseFloat(srcFovInput.value) || null;
      runConversion();
    });
    tgtFovInput.addEventListener("input", () => {
      state.targetFov = parseFloat(tgtFovInput.value) || null;
      runConversion();
    });

    syncDpiToggle.addEventListener("change", () => {
      state.syncDpi = syncDpiToggle.checked;
      api.updatePreferences({ sync_dpi: state.syncDpi }).catch(() => {});
      syncDpiControls();
      runConversion();
    });

    root.querySelectorAll("#src-dpi-pills .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.sourceDpi = Number(btn.dataset.dpi);
        srcDpiInput.value = state.sourceDpi;
        syncDpiControls();
        runConversion();
      });
    });

    root.querySelectorAll("#tgt-dpi-pills .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (state.syncDpi) return;
        state.targetDpi = Number(btn.dataset.dpi);
        tgtDpiInput.value = state.targetDpi;
        syncDpiControls();
        runConversion();
      });
    });

    root.querySelector("#btn-swap-games").addEventListener("click", () => {
      const prevSrc = state.sourceGameId;
      state.sourceGameId = state.targetGameId;
      state.targetGameId = prevSrc;

      if (state.lastResult) {
        state.sensitivity = Number(state.lastResult.target_sensitivity_formatted);
        sensInput.value = state.sensitivity;
      }

      if (!state.syncDpi) {
        const tmpDpi = state.sourceDpi;
        state.sourceDpi = state.targetDpi;
        state.targetDpi = tmpDpi;
        srcDpiInput.value = state.sourceDpi;
        tgtDpiInput.value = state.targetDpi;
      }

      state.sourceFov = null;
      state.targetFov = null;
      sourcePicker.setValue(state.sourceGameId);
      targetPicker.setValue(state.targetGameId);
      syncDpiControls();
      syncGameMetadata();
      runConversion();
    });

    root.querySelector("#btn-copy-result").addEventListener("click", async () => {
      if (!state.lastResult) return;
      const value = state.lastResult.target_sensitivity_formatted;
      await copyToClipboard(value);
      showToast(`Скопировано: ${value}${state.lastResult.target_unit || ""}`);
      runConversion({ recordHistory: true });
    });

    toggleMatrixBtn.addEventListener("click", () => {
      state.showAllMatrix = !state.showAllMatrix;
      toggleMatrixBtn.textContent = state.showAllMatrix
        ? "Только популярные"
        : `Показать все ${store.games.length} игр`;
      runConversion();
    });

    root.querySelector("#btn-clear-history").addEventListener("click", async () => {
      await api.clearHistory();
      store.history = [];
      renderHistory();
      showToast("История очищена");
    });

    actionsEl.querySelector("#btn-save-source-preset").addEventListener("click", () => openSavePresetDialog("source"));
    actionsEl.querySelector("#btn-save-target-preset").addEventListener("click", () => openSavePresetDialog("target"));

    // --- ADS & Scopes subtab logic ---
    const adsPane = root.querySelector("#conv-pane-ads");
    const sensPane = root.querySelector("#conv-pane-sens");
    const adsScopeSel = root.querySelector("#ads-scope-select");
    const adsHipCmInput = root.querySelector("#ads-hip-cm");
    const adsMdRange = root.querySelector("#ads-md-range");

    function syncAdsMdPills() {
      root.querySelector("#ads-md-val").textContent = `${adsState.monitorDistance}%`;
      root.querySelectorAll("#ads-md-pills .pill-btn").forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.md) === Number(adsState.monitorDistance));
      });
    }

    async function computeAds() {
      const cm = parseFloat(adsHipCmInput.value);
      if (!Number.isFinite(cm) || cm <= 0) return;
      adsState.hipfireCm = cm;
      try {
        const res = await api.calculateAds({
          scope_id: adsState.scopeId,
          hipfire_cm_360: cm,
          monitor_distance_pct: adsState.monitorDistance,
        });
        adsState.lastAds = res;
        root.querySelector("#ads-setting-name").textContent = `${res.game_name} · ${res.setting_name}`;
        root.querySelector("#ads-result-val").textContent = res.setting_formatted;
        root.querySelector("#ads-result-unit").textContent = res.unit || "";
        root.querySelector("#ads-result-note").textContent =
          res.notes || `${res.scope_name} · ${res.monitor_distance_pct}% Monitor Distance`;
        root.querySelector("#ads-cm360").textContent = `${res.ads_cm_360} см`;
        root.querySelector("#ads-slowdown").textContent = `${res.slowdown_factor}×`;
        root.querySelector("#ads-hip-fov").textContent = `${res.hipfire_fov}°`;
        root.querySelector("#ads-zoom-fov").textContent = `${res.ads_fov}°`;
      } catch (err) {
        showToast(err.message);
      }
    }

    adsScopeSel.addEventListener("change", () => {
      adsState.scopeId = adsScopeSel.value;
      computeAds();
    });
    adsHipCmInput.addEventListener("input", computeAds);
    adsMdRange.addEventListener("input", () => {
      adsState.monitorDistance = Number(adsMdRange.value);
      syncAdsMdPills();
      computeAds();
    });
    root.querySelectorAll("#ads-md-pills .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        adsState.monitorDistance = Number(btn.dataset.md);
        adsMdRange.value = adsState.monitorDistance;
        syncAdsMdPills();
        computeAds();
      });
    });
    root.querySelector("#btn-copy-ads").addEventListener("click", async () => {
      if (!adsState.lastAds) return;
      await copyToClipboard(adsState.lastAds.setting_formatted);
      showToast(`Скопировано: ${adsState.lastAds.setting_formatted}${adsState.lastAds.unit || ""}`);
    });

    root.querySelectorAll("#converter-subtabs .subtab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.dataset.convTab;
        root.querySelectorAll("#converter-subtabs .subtab-btn").forEach((b) =>
          b.classList.toggle("active", b.dataset.convTab === tab)
        );
        sensPane.classList.toggle("hidden", tab !== "sens");
        adsPane.classList.toggle("hidden", tab !== "ads");
        if (tab === "ads") {
          const liveCm = store.currentAim?.cmPer360;
          if (liveCm && Number.isFinite(liveCm)) {
            adsHipCmInput.value = Number(liveCm).toFixed(2);
          }
          computeAds();
        }
      });
    });

    syncDpiControls();
    syncGameMetadata();
    renderHistory();
    runConversion();
    syncAdsMdPills();
    computeAds();

    return () => {
      sourcePicker.destroy();
      targetPicker.destroy();
    };
  };
}
