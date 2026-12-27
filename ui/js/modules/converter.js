/** Sensitivity Converter module view. */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { openImportSetupCardModal, openShareSetupCardModal } from "../setup-card-ui.js";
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
  return function mountConverter(root, { actionsEl, params, navigate }) {
    const gamesById = Object.fromEntries(store.games.map((g) => [g.id, g]));

    let disposed = false;
    let convTimer = null;
    let adsTimer = null;
    let stretchTimer = null;

    function scheduleConversion(delayMs = 140) {
      if (convTimer) clearTimeout(convTimer);
      convTimer = setTimeout(() => {
        convTimer = null;
        if (!disposed) runConversion();
      }, delayMs);
    }
    function scheduleAds(delayMs = 120) {
      if (adsTimer) clearTimeout(adsTimer);
      adsTimer = setTimeout(() => {
        adsTimer = null;
        if (!disposed) computeAds();
      }, delayMs);
    }
    function scheduleStretch(delayMs = 120) {
      if (stretchTimer) clearTimeout(stretchTimer);
      stretchTimer = setTimeout(() => {
        stretchTimer = null;
        if (!disposed) computeStretch();
      }, delayMs);
    }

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
      sourceFov:
        params?.fov !== undefined
          ? params.fov
          : params?.sourceGameId
            ? null
            : (store.preferences.last_source_fov ?? null),
      targetFov: params?.targetGameId ? null : (store.preferences.last_target_fov ?? null),
      showAllMatrix: false,
      lastResult: null,
    };

    if (!gamesById[state.sourceGameId]) state.sourceGameId = store.games[0].id;
    if (!gamesById[state.targetGameId]) state.targetGameId = store.games[1]?.id || store.games[0].id;

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="btn-import-setup-card">Импорт GESETUP</button>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-share-setup-card">Share-карточка PNG</button>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-save-source-preset">Сохранить исходную</button>
      <button type="button" class="btn btn-primary btn-sm" id="btn-save-target-preset">Сохранить результат</button>
    `;

    const scopes = store.scopeProfiles || [];
    const adsState = {
      scopeId: scopes[0]?.id || "cs2_awp_1",
      monitorDistance: 0,
      hipfireCm: null,
      manualHipfire: false,
      lastAds: null,
    };

    root.innerHTML = `
      <div class="stack-lg">
        ${renderSectionHero({
          banner: "assets/banners/converter.svg",
          eyebrow: "Aim Calibration · 21 игра",
          title: "Конвертер сенсы и ADS",
          description:
            "Переносите мышечную память между шутерами с сохранением cm/360° и подбирайте точный множитель для оптики и прицелов.",
          chips: [`${store.games.length} игр в базе`, "cm/360° · eDPI", "ADS / Scope"],
        })}

        <div class="subtabs" id="converter-subtabs">
          <button type="button" class="subtab-btn active" data-conv-tab="sens">Конвертер сенсы</button>
          <button type="button" class="subtab-btn" data-conv-tab="psa">Подбор сенсы (PSA)</button>
          <button type="button" class="subtab-btn" data-conv-tab="ads">ADS и прицелы</button>
          <button type="button" class="subtab-btn" data-conv-tab="tools">4:3 Stretch (m_yaw)</button>
        </div>

        ${renderAdBannerHtml(store, "main_leaderboard")}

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

            <div class="alert alert-warning hidden" id="src-range-warning"></div>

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

            <div class="config-sync-bar" id="src-config-sync-bar">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-read-src-config">
                Считать сенсу из конфига
              </button>
              <span class="field-hint" id="src-config-sync-hint">Авто-чтение из файла игры</span>
            </div>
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

            <div class="config-sync-bar" id="tgt-config-sync-bar">
              <button type="button" class="btn btn-primary btn-sm" id="btn-write-tgt-config">
                Записать в конфиг игры
              </button>
              <button type="button" class="btn btn-ghost btn-sm hidden" id="btn-restore-tgt-config">
                Откатить бэкап
              </button>
              <span class="field-hint" id="tgt-config-sync-hint">С авто-бэкапом .bak</span>
            </div>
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
            <button type="button" class="btn btn-ghost btn-sm" id="btn-toggle-matrix">Показать все ${Math.max(1, store.games.length - 1)} игр</button>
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
                  <span class="field-hint" id="ads-sync-hint">Синхронизировано с конвертером</span>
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

        <!-- 4:3 Stretch Calculator pane -->
        <div id="conv-pane-tools" class="stack-lg hidden">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Калькулятор 4:3 Stretch и m_yaw</h2>
                <div class="card-caption">Сравните нативное разрешение монитора и растянутое разрешение в игре: потеря hFOV, нагрузка на GPU и компенсация m_yaw</div>
              </div>
            </div>

            <div class="grid-2">
              <div class="field">
                <div class="field-row">
                  <label class="field-label">Нативное разрешение монитора</label>
                  <div class="pill-group" id="stretch-native-pills">
                    <button type="button" class="pill-btn active" data-nw="1920" data-nh="1080">1080p</button>
                    <button type="button" class="pill-btn" data-nw="2560" data-nh="1440">1440p</button>
                    <button type="button" class="pill-btn" data-nw="3840" data-nh="2160">4K</button>
                  </div>
                </div>
                <div class="grid-2">
                  <input id="stretch-nw" class="input-box tabular" type="number" min="640" max="7680" value="1920" placeholder="Ширина" />
                  <input id="stretch-nh" class="input-box tabular" type="number" min="480" max="4320" value="1080" placeholder="Высота" />
                </div>
              </div>

              <div class="field">
                <div class="field-row">
                  <label class="field-label">Разрешение в игре (Stretch)</label>
                  <div class="pill-group" id="stretch-game-pills">
                    <button type="button" class="pill-btn active" data-gw="1280" data-gh="960">1280×960 (4:3)</button>
                    <button type="button" class="pill-btn" data-gw="1440" data-gh="1080">1440×1080 (4:3)</button>
                    <button type="button" class="pill-btn" data-gw="1024" data-gh="768">1024×768</button>
                    <button type="button" class="pill-btn" data-gw="1680" data-gh="1050">16:10</button>
                  </div>
                </div>
                <div class="grid-2">
                  <input id="stretch-gw" class="input-box tabular" type="number" min="640" max="7680" value="1280" placeholder="Ширина" />
                  <input id="stretch-gh" class="input-box tabular" type="number" min="480" max="4320" value="960" placeholder="Высота" />
                </div>
              </div>
            </div>

            <div class="grid-4" style="margin-top:16px">
              <div class="metric-card">
                <div class="metric-label">Растяжение модели</div>
                <div class="metric-value tabular" id="stretch-factor">—</div>
                <div class="metric-sub tabular" id="stretch-percent">—</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Горизонтальный FOV</div>
                <div class="metric-value tabular" id="stretch-hfov">—</div>
                <div class="metric-sub tabular" id="stretch-fov-diff">—</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Компенсированный m_yaw</div>
                <div class="metric-value tabular" id="stretch-myaw">—</div>
                <div class="metric-sub">Стандарт: 0.022</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Нагрузка пикселей GPU</div>
                <div class="metric-value tabular" id="stretch-gpu">—</div>
                <div class="metric-sub" id="stretch-ar-labels">—</div>
              </div>
            </div>

            <div class="alert alert-info" id="stretch-recommendation" style="margin-top:14px"></div>

            <div class="btn-row" style="margin-top:12px">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-myaw">Скопировать m_yaw</button>
              <button type="button" class="btn btn-primary btn-sm" id="btn-apply-myaw-autoexec">Открыть Сборщик CS2 с этим m_yaw →</button>
            </div>
          </section>
        </div>

        <!-- PSA Method Sensitivity Finder (7 iterations) -->
        <div id="conv-pane-psa" class="stack-lg hidden">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Мастер подбора идеальной сенсы (PSA Method)</h2>
                <div class="card-caption">Классический киберспортивный метод за 7 итераций: сравнивайте «Ниже» и «Выше» в игре или тире, пока сенса не сойдётся к вашей естественной мышечной памяти</div>
              </div>
              <div class="btn-row">
                <button type="button" class="btn btn-ghost btn-sm" id="btn-psa-from-conv">Взять из конвертера</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-psa-reset">Сначала</button>
              </div>
            </div>

            <div class="grid-3">
              <div class="field">
                <label class="field-label" for="psa-game">Игра</label>
                <select id="psa-game" class="input-box">
                  ${store.games
                    .map(
                      (g) =>
                        `<option value="${escapeHtml(g.id)}" ${g.id === state.sourceGameId ? "selected" : ""}>${escapeHtml(g.name)}</option>`
                    )
                    .join("")}
                </select>
              </div>
              <div class="field">
                <label class="field-label" for="psa-base-sens">Стартовая сенса (1 проход коврика ≈ 360°)</label>
                <input id="psa-base-sens" class="input-box tabular" type="number" step="any" min="0.001" value="${escapeHtml(state.sensitivity)}" />
              </div>
              <div class="field">
                <label class="field-label" for="psa-dpi">DPI мыши</label>
                <input id="psa-dpi" class="input-box tabular" type="number" step="50" min="50" max="32000" value="${escapeHtml(state.sourceDpi)}" />
              </div>
            </div>

            <div style="margin-top:14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
              <span class="field-hint" id="psa-step-label">Итерация 1 из 7 · Базовая: —</span>
              <div class="btn-row">
                <button type="button" class="btn btn-ghost btn-sm" id="btn-psa-undo" disabled>← Шаг назад</button>
                <button type="button" class="btn btn-primary btn-sm" id="btn-psa-start">Начать / пересчитать</button>
              </div>
            </div>

            <div class="psa-progress-track" style="margin-top:10px">
              <div class="psa-progress-fill" id="psa-progress-fill" style="width:14%"></div>
            </div>

            <!-- Active iteration comparison -->
            <div id="psa-active-stage" class="grid-2" style="margin-top:18px">
              <div class="psa-choice-card">
                <div class="panel-eyebrow">
                  <span>Вариант A · НИЖЕ</span>
                  <span class="tabular" id="psa-low-mult">×0.50</span>
                </div>
                <div class="psa-big-val tabular" id="psa-low-val">—</div>
                <div class="field-hint tabular" id="psa-low-cm">— см/360°</div>
                <div class="btn-row" style="margin-top:14px">
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-psa-copy-low">Копировать</button>
                  <button type="button" class="btn btn-primary" id="btn-psa-pick-low" style="flex:1">Ниже ощущается лучше</button>
                </div>
              </div>

              <div class="psa-choice-card">
                <div class="panel-eyebrow">
                  <span>Вариант B · ВЫШЕ</span>
                  <span class="tabular" id="psa-high-mult">×1.50</span>
                </div>
                <div class="psa-big-val tabular" id="psa-high-val">—</div>
                <div class="field-hint tabular" id="psa-high-cm">— см/360°</div>
                <div class="btn-row" style="margin-top:14px">
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-psa-copy-high">Копировать</button>
                  <button type="button" class="btn btn-primary" id="btn-psa-pick-high" style="flex:1">Выше ощущается лучше</button>
                </div>
              </div>
            </div>

            <!-- Final result stage -->
            <div id="psa-done-stage" class="psa-done-card hidden" style="margin-top:18px">
              <div class="panel-eyebrow">
                <span>ПОДБОР ЗАВЕРШЁН (7 / 7)</span>
                <span id="psa-done-game"></span>
              </div>
              <div class="psa-final-row">
                <div>
                  <div class="field-hint">Ваша идеальная чувствительность (PSA)</div>
                  <div class="psa-final-val tabular" id="psa-final-val">—</div>
                  <div class="field-hint tabular" id="psa-final-meta">—</div>
                </div>
                <div class="btn-row" style="flex-wrap:wrap">
                  <button type="button" class="btn btn-primary" id="btn-psa-apply-conv">Применить в Конвертер</button>
                  <button type="button" class="btn btn-ghost" id="btn-psa-save-preset">Сохранить профиль</button>
                  <button type="button" class="btn btn-ghost" id="btn-psa-share-card">Share-карточка PNG</button>
                </div>
              </div>
            </div>

            <div id="psa-history-wrap" style="margin-top:18px"></div>
          </section>
        </div>
      </div>
    `;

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

    let sourceSwitchSeq = 0;

    const sourcePicker = mountGamePicker(root.querySelector("#source-game-picker"), {
      games: store.games,
      selectedId: state.sourceGameId,
      async onChange(nextId) {
        const prevId = state.sourceGameId;
        if (!nextId || nextId === prevId) return;

        const prevGame = gamesById[prevId];
        const nextGame = gamesById[nextId];
        const prevSensVal = parseFloat(String(sensInput.value || "").replace(",", "."));
        const dpiVal = parseInt(srcDpiInput.value, 10) || state.sourceDpi || 800;
        const prevFovVal = prevGame?.fov_dependent
          ? (parseFloat(srcFovInput.value) || state.sourceFov || prevGame.default_fov)
          : null;

        state.sourceGameId = nextId;
        state.sourceFov = null;
        syncGameMetadata();

        const prevAllowZero = Boolean(prevGame && (prevGame.min_sens === 0 || prevGame.formula === "pubg_exp"));
        const prevValid = Number.isFinite(prevSensVal) && (prevAllowZero ? prevSensVal >= 0 : prevSensVal > 0);
        const switchSeq = ++sourceSwitchSeq;

        if (prevGame && nextGame && prevValid) {
          try {
            const converted = await api.convert({
              source_game_id: prevId,
              target_game_id: nextId,
              sensitivity: prevSensVal,
              source_dpi: dpiVal,
              target_dpi: dpiVal,
              source_fov: prevFovVal,
              target_fov: nextGame.fov_dependent ? nextGame.default_fov : null,
              record_history: false,
              persist_preferences: false,
            });
            if (disposed || switchSeq !== sourceSwitchSeq) return;
            const formatted = String(converted?.target_sensitivity_formatted ?? "");
            const parsed = parseFloat(formatted.replace(",", "."));
            const nextAllowZero = nextGame.min_sens === 0 || nextGame.formula === "pubg_exp";
            if (Number.isFinite(parsed) && (nextAllowZero ? parsed >= 0 : parsed > 0)) {
              state.sensitivity = parsed;
              sensInput.value = formatted;
              showToast(`Сенса пересчитана: ${prevGame.short_name} ${prevSensVal} → ${nextGame.short_name} ${formatted}`);
            } else {
              const fallback = nextGame.default_sens ?? nextGame.min_sens ?? 1.25;
              state.sensitivity = fallback;
              sensInput.value = String(fallback);
            }
          } catch {
            if (disposed || switchSeq !== sourceSwitchSeq) return;
            const fallback = nextGame.default_sens ?? nextGame.min_sens ?? 1.25;
            state.sensitivity = fallback;
            sensInput.value = String(fallback);
          }
        } else if (nextGame) {
          const fallback = nextGame.default_sens ?? nextGame.min_sens ?? 1.25;
          state.sensitivity = fallback;
          sensInput.value = String(fallback);
        }

        if (!disposed && switchSeq === sourceSwitchSeq) {
          runConversion();
        }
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

      syncConfigSensButtons();
    }

    function syncConfigSensButtons() {
      const support = store.configSensSupport || {};
      const srcInfo = support[state.sourceGameId];
      const tgtInfo = support[state.targetGameId];

      const readBtn = root.querySelector("#btn-read-src-config");
      const srcHint = root.querySelector("#src-config-sync-hint");
      if (readBtn && srcHint) {
        const supported = Boolean(srcInfo?.supported);
        readBtn.disabled = !supported;
        readBtn.title = supported ? `Считать из ${srcInfo.label}` : (srcInfo?.reason || "Только облачная настройка");
        srcHint.textContent = supported ? srcInfo.label : "Облачный профиль (ввод вручную)";
      }

      const writeBtn = root.querySelector("#btn-write-tgt-config");
      const restoreBtn = root.querySelector("#btn-restore-tgt-config");
      const tgtHint = root.querySelector("#tgt-config-sync-hint");
      if (writeBtn && tgtHint) {
        const supported = Boolean(tgtInfo?.supported);
        writeBtn.disabled = !supported || !state.lastResult;
        writeBtn.title = supported ? `Записать в ${tgtInfo.label}` : (tgtInfo?.reason || "Только облачная настройка");
        tgtHint.textContent = supported ? `${tgtInfo.label} · авто-бэкап` : "Облачный профиль (скопируйте в игру)";
      }
      if (restoreBtn) {
        restoreBtn.classList.toggle("hidden", !tgtInfo?.has_backup);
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
          if (!item || !gamesById[item.source_game_id] || !gamesById[item.target_game_id]) return;
          state.sourceGameId = item.source_game_id;
          state.targetGameId = item.target_game_id;
          state.sensitivity = Number(item.source_sensitivity);
          state.sourceDpi = Number(item.source_dpi);
          state.targetDpi = Number(item.target_dpi);
          state.sourceFov = item.source_fov ?? null;
          state.targetFov = item.target_fov ?? null;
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

    function setResultButtonsEnabled(enabled) {
      const copyBtn = root.querySelector("#btn-copy-result");
      const saveSrcBtn = actionsEl.querySelector("#btn-save-source-preset");
      const saveTgtBtn = actionsEl.querySelector("#btn-save-target-preset");
      const writeBtn = root.querySelector("#btn-write-tgt-config");
      if (copyBtn) copyBtn.disabled = !enabled;
      if (saveSrcBtn) saveSrcBtn.disabled = !enabled;
      if (saveTgtBtn) saveTgtBtn.disabled = !enabled;
      if (writeBtn) {
        const tgtSupported = Boolean((store.configSensSupport || {})[state.targetGameId]?.supported);
        writeBtn.disabled = !enabled || !tgtSupported;
      }
    }

    function clearResultState(message = "Введите корректную чувствительность и DPI для расчёта.") {
      state.lastResult = null;
      setResultButtonsEnabled(false);
      root.querySelector("#result-value").textContent = "—";
      root.querySelector("#result-unit").textContent = "";
      root.querySelector("#result-extra-hint").classList.add("hidden");
      root.querySelector("#range-warning").classList.add("hidden");
      root.querySelector("#metric-cm360").textContent = "— см";
      root.querySelector("#metric-in360").textContent = "— дюйм.";
      root.querySelector("#metric-src-edpi").textContent = "—";
      root.querySelector("#metric-src-edpi-sub").textContent = "DPI × sens";
      root.querySelector("#metric-tgt-edpi").textContent = "—";
      root.querySelector("#metric-tgt-edpi-sub").textContent = "DPI × sens";
      root.querySelector("#metric-counts360").textContent = "—";
      root.querySelector("#metric-deg-count").textContent = "отсчётов / 360°";
      root.querySelector("#feel-label").textContent = "—";
      root.querySelector("#feel-thumb").style.left = "50%";
      matrixGrid.innerHTML = `<div class="empty-state">${escapeHtml(message)}</div>`;
    }

    function syncSourceRangeWarning(srcGame, sensVal) {
      const srcWarnEl = root.querySelector("#src-range-warning");
      if (!srcWarnEl) return;
      if (Number.isFinite(sensVal) && (sensVal < srcGame.min_sens || sensVal > srcGame.max_sens)) {
        srcWarnEl.textContent = `⚠ Значение вне стандартного диапазона ${srcGame.short_name} (${srcGame.min_sens} – ${srcGame.max_sens}${srcGame.unit}).`;
        srcWarnEl.classList.remove("hidden");
      } else {
        srcWarnEl.classList.add("hidden");
      }
    }

    async function runConversion({ recordHistory = false } = {}) {
      if (disposed) return;
      const seq = ++requestSeq;
      const srcGame = gamesById[state.sourceGameId];
      const tgtGame = gamesById[state.targetGameId];
      const sensVal = parseFloat(String(sensInput.value || "").replace(",", "."));
      const srcDpiVal = parseInt(srcDpiInput.value, 10);
      const tgtDpiVal = state.syncDpi ? srcDpiVal : parseInt(tgtDpiInput.value, 10);

      const allowZeroSens = srcGame.min_sens === 0 || srcGame.formula === "pubg_exp";
      const invalidSens = !Number.isFinite(sensVal) || (allowZeroSens ? sensVal < 0 : sensVal <= 0);
      const invalidDpi =
        !Number.isFinite(srcDpiVal) ||
        srcDpiVal <= 0 ||
        !Number.isFinite(tgtDpiVal) ||
        tgtDpiVal <= 0;

      syncSourceRangeWarning(srcGame, sensVal);

      if (invalidSens || invalidDpi) {
        clearResultState();
        return;
      }

      state.sensitivity = sensVal;
      state.sourceDpi = srcDpiVal;
      state.targetDpi = tgtDpiVal;

      const parsedSrcFov = srcGame.fov_dependent ? parseFloat(srcFovInput.value) : null;
      const parsedTgtFov = tgtGame.fov_dependent ? parseFloat(tgtFovInput.value) : null;
      const payload = {
        source_game_id: state.sourceGameId,
        target_game_id: state.targetGameId,
        sensitivity: state.sensitivity,
        source_dpi: state.sourceDpi,
        target_dpi: state.targetDpi,
        source_fov: srcGame.fov_dependent
          ? (Number.isFinite(parsedSrcFov) && parsedSrcFov > 0 ? parsedSrcFov : srcGame.default_fov)
          : null,
        target_fov: tgtGame.fov_dependent
          ? (Number.isFinite(parsedTgtFov) && parsedTgtFov > 0 ? parsedTgtFov : tgtGame.default_fov)
          : null,
        record_history: recordHistory,
      };

      try {
        const [result, matrix] = await Promise.all([
          api.convert(payload),
          api
            .convertToAll({
              source_game_id: payload.source_game_id,
              sensitivity: payload.sensitivity,
              source_dpi: payload.source_dpi,
              target_dpi: payload.target_dpi,
              source_fov: payload.source_fov,
              popular_only: !state.showAllMatrix,
            })
            .catch(() => []),
        ]);

        if (disposed || seq !== requestSeq) return;
        state.lastResult = result;
        setResultButtonsEnabled(true);
        store.preferences = {
          ...store.preferences,
          last_source_game: state.sourceGameId,
          last_target_game: state.targetGameId,
          last_sensitivity: state.sensitivity,
          last_source_dpi: state.sourceDpi,
          last_target_dpi: state.targetDpi,
          last_source_fov: payload.source_fov,
          last_target_fov: payload.target_fov,
          sync_dpi: state.syncDpi,
        };
        store.currentAim = {
          gameId: result.source_game_id,
          sensitivity: result.source_sensitivity,
          dpi: result.source_dpi,
          fov: payload.source_fov,
          cmPer360: result.cm_per_360,
        };
        if (!adsState.manualHipfire && Number.isFinite(result.cm_per_360)) {
          adsHipCmInput.value = Number(result.cm_per_360).toFixed(2);
        }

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
          const updatedHistory = await api.listHistory();
          if (disposed) return;
          store.history = updatedHistory;
          renderHistory();
        }
      } catch (err) {
        if (!disposed) {
          showToast(err.message);
        }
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
              showToast(err.message);
            }
          });
        }
      );
    }

    // Event wiring (debounced on typing to avoid hammering state.json on every keystroke)
    sensInput.addEventListener("input", () => scheduleConversion());
    srcDpiInput.addEventListener("input", () => {
      state.sourceDpi = parseInt(srcDpiInput.value, 10) || 800;
      syncDpiControls();
      scheduleConversion();
    });
    tgtDpiInput.addEventListener("input", () => {
      state.targetDpi = parseInt(tgtDpiInput.value, 10) || 800;
      syncDpiControls();
      scheduleConversion();
    });
    srcFovInput.addEventListener("input", () => {
      state.sourceFov = parseFloat(srcFovInput.value) || null;
      scheduleConversion();
    });
    tgtFovInput.addEventListener("input", () => {
      state.targetFov = parseFloat(tgtFovInput.value) || null;
      scheduleConversion();
    });

    syncDpiToggle.addEventListener("change", () => {
      state.syncDpi = syncDpiToggle.checked;
      store.preferences = { ...store.preferences, sync_dpi: state.syncDpi };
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
      const prevSrcGame = gamesById[prevSrc];
      const prevTgtGame = gamesById[state.targetGameId];
      const currentSrcFov = prevSrcGame?.fov_dependent
        ? (parseFloat(srcFovInput.value) || state.sourceFov || prevSrcGame.default_fov)
        : null;
      const currentTgtFov = prevTgtGame?.fov_dependent
        ? (parseFloat(tgtFovInput.value) || state.targetFov || prevTgtGame.default_fov)
        : null;

      state.sourceGameId = state.targetGameId;
      state.targetGameId = prevSrc;
      state.sourceFov = currentTgtFov;
      state.targetFov = currentSrcFov;

      if (state.lastResult) {
        const nextSrcGame = gamesById[state.sourceGameId];
        let nextSens = Number(state.lastResult.target_sensitivity_formatted);
        const allowZero = nextSrcGame && (nextSrcGame.min_sens === 0 || nextSrcGame.formula === "pubg_exp");
        if (!Number.isFinite(nextSens) || (allowZero ? nextSens < 0 : nextSens <= 0)) {
          nextSens = nextSrcGame?.min_sens ?? 0.01;
          showToast(`Значение ниже минимума ${nextSrcGame?.short_name || "игры"} — установлено ${nextSens}`);
        }
        state.sensitivity = nextSens;
        sensInput.value = state.sensitivity;
      }

      if (!state.syncDpi) {
        const tmpDpi = state.sourceDpi;
        state.sourceDpi = state.targetDpi;
        state.targetDpi = tmpDpi;
        srcDpiInput.value = state.sourceDpi;
        tgtDpiInput.value = state.targetDpi;
      }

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
        : `Показать все ${Math.max(1, store.games.length - 1)} игр`;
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
    actionsEl.querySelector("#btn-share-setup-card").addEventListener("click", () => {
      const g = gamesById[state.sourceGameId];
      const cm = state.lastResult?.cm_per_360 ?? store.currentAim?.cmPer360 ?? 41.56;
      openShareSetupCardModal(store, {
        game_id: state.sourceGameId,
        game_name: g?.name || state.sourceGameId,
        sensitivity: state.sensitivity,
        dpi: state.sourceDpi,
        cm_per_360: cm,
        edpi: Math.round(state.sensitivity * state.sourceDpi * 10) / 10,
        fov: state.sourceFov,
      });
    });
    actionsEl.querySelector("#btn-import-setup-card").addEventListener("click", () => {
      openImportSetupCardModal(store, {
        navigate: (id, navParams) => store._router?.navigate(id, navParams),
      });
    });

    // --- ADS & Scopes subtab logic ---
    const adsPane = root.querySelector("#conv-pane-ads");
    const sensPane = root.querySelector("#conv-pane-sens");
    const adsScopeSel = root.querySelector("#ads-scope-select");
    const adsHipCmInput = root.querySelector("#ads-hip-cm");
    const adsMdRange = root.querySelector("#ads-md-range");
    const adsSyncHint = root.querySelector("#ads-sync-hint");
    const adsCopyBtn = root.querySelector("#btn-copy-ads");

    function updateAdsSyncHint() {
      if (!adsSyncHint) return;
      if (adsState.manualHipfire) {
        adsSyncHint.innerHTML = `Задано вручную · <button type="button" class="ads-sync-link" id="btn-ads-resync">Синхронизировать</button>`;
        adsSyncHint.querySelector("#btn-ads-resync")?.addEventListener("click", () => {
          adsState.manualHipfire = false;
          const liveCm = store.currentAim?.cmPer360;
          if (liveCm && Number.isFinite(liveCm)) {
            adsHipCmInput.value = Number(liveCm).toFixed(2);
          }
          updateAdsSyncHint();
          computeAds();
        });
      } else {
        adsSyncHint.textContent = "Синхронизировано с конвертером";
      }
    }

    function syncAdsMdPills() {
      root.querySelector("#ads-md-val").textContent = `${adsState.monitorDistance}%`;
      root.querySelectorAll("#ads-md-pills .pill-btn").forEach((b) => {
        b.classList.toggle("active", Number(b.dataset.md) === Number(adsState.monitorDistance));
      });
    }

    function clearAdsResult() {
      adsState.lastAds = null;
      if (adsCopyBtn) adsCopyBtn.disabled = true;
      root.querySelector("#ads-setting-name").textContent = "—";
      root.querySelector("#ads-result-val").textContent = "—";
      root.querySelector("#ads-result-unit").textContent = "";
      root.querySelector("#ads-result-note").textContent = "Введите корректное значение хипфайра (> 0 см/360°).";
      root.querySelector("#ads-cm360").textContent = "—";
      root.querySelector("#ads-slowdown").textContent = "—";
      root.querySelector("#ads-hip-fov").textContent = "—";
      root.querySelector("#ads-zoom-fov").textContent = "—";
    }

    let adsRequestSeq = 0;

    async function computeAds() {
      if (disposed) return;
      const seq = ++adsRequestSeq;
      const cm = parseFloat(String(adsHipCmInput.value || "").replace(",", "."));
      if (!Number.isFinite(cm) || cm <= 0) {
        clearAdsResult();
        return;
      }
      adsState.hipfireCm = cm;
      try {
        const res = await api.calculateAds({
          scope_id: adsState.scopeId,
          hipfire_cm_360: cm,
          monitor_distance_pct: adsState.monitorDistance,
        });
        if (disposed || seq !== adsRequestSeq) return;
        adsState.lastAds = res;
        if (adsCopyBtn) adsCopyBtn.disabled = false;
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
        if (!disposed) {
          showToast(err.message);
        }
      }
    }

    adsScopeSel.addEventListener("change", () => {
      adsState.scopeId = adsScopeSel.value;
      computeAds();
    });
    adsHipCmInput.addEventListener("input", () => {
      adsState.manualHipfire = true;
      updateAdsSyncHint();
      scheduleAds();
    });
    adsMdRange.addEventListener("input", () => {
      adsState.monitorDistance = Number(adsMdRange.value);
      syncAdsMdPills();
      scheduleAds(60);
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

    // Config Sensitivity Read / Write / Restore bindings
    root.querySelector("#btn-read-src-config")?.addEventListener("click", async () => {
      try {
        const res = await api.readGameSensitivity(state.sourceGameId);
        if (disposed) return;
        state.sensitivity = Number(res.sensitivity);
        sensInput.value = state.sensitivity;
        await runConversion();
        showToast(`Считано из конфига (${res.sensitivity})${res.note ? ` · ${res.note}` : ""}`);
      } catch (err) {
        if (!disposed) showToast(err.message);
      }
    });

    root.querySelector("#btn-write-tgt-config")?.addEventListener("click", async () => {
      if (!state.lastResult) return;
      try {
        const res = await api.writeGameSensitivity(state.targetGameId, state.lastResult.target_sensitivity);
        if (disposed) return;
        store.configSensSupport = {
          ...(store.configSensSupport || {}),
          [state.targetGameId]: {
            ...((store.configSensSupport || {})[state.targetGameId] || { supported: true }),
            has_backup: Boolean(res.has_backup),
          },
        };
        syncConfigSensButtons();
        showToast(`Сенса ${state.lastResult.target_sensitivity_formatted} записана в конфиг (бэкап создан)!`);
      } catch (err) {
        if (!disposed) showToast(err.message);
      }
    });

    root.querySelector("#btn-restore-tgt-config")?.addEventListener("click", async () => {
      try {
        await api.restoreGameSensitivity(state.targetGameId);
        if (disposed) return;
        store.configSensSupport = {
          ...(store.configSensSupport || {}),
          [state.targetGameId]: {
            ...((store.configSensSupport || {})[state.targetGameId] || { supported: true }),
            has_backup: false,
          },
        };
        syncConfigSensButtons();
        showToast("Исходный конфиг сенсы восстановлен из бэкапа");
      } catch (err) {
        if (!disposed) showToast(err.message);
      }
    });

    // --- 4:3 Stretch Calculator logic ---
    const toolsPane = root.querySelector("#conv-pane-tools");
    const nwInput = root.querySelector("#stretch-nw");
    const nhInput = root.querySelector("#stretch-nh");
    const gwInput = root.querySelector("#stretch-gw");
    const ghInput = root.querySelector("#stretch-gh");
    let lastStretch = null;

    async function computeStretch() {
      if (disposed) return;
      const nw = parseInt(nwInput.value, 10);
      const nh = parseInt(nhInput.value, 10);
      const gw = parseInt(gwInput.value, 10);
      const gh = parseInt(ghInput.value, 10);
      if (!nw || !nh || !gw || !gh) return;
      try {
        const res = await api.calculateStretch({
          native_width: nw,
          native_height: nh,
          game_width: gw,
          game_height: gh,
        });
        if (disposed) return;
        lastStretch = res;
        root.querySelector("#stretch-factor").textContent = `${res.stretch_factor}×`;
        root.querySelector("#stretch-percent").textContent =
          res.stretch_percent > 0 ? `+${res.stretch_percent}% шире` : "1:1 без растяжения";
        root.querySelector("#stretch-hfov").textContent = `${res.game_hfov}°`;
        root.querySelector("#stretch-fov-diff").textContent =
          res.fov_diff < 0 ? `${res.fov_diff}° от ${res.native_hfov}°` : `Нативный ${res.native_hfov}°`;
        root.querySelector("#stretch-myaw").textContent = String(res.matched_m_yaw);
        root.querySelector("#stretch-gpu").textContent = `${res.gpu_pixel_load_pct}%`;
        root.querySelector("#stretch-ar-labels").textContent = `${res.game_label}`;
        root.querySelector("#stretch-recommendation").textContent = res.recommendation;
      } catch (err) {
        if (!disposed) showToast(err.message);
      }
    }

    root.querySelectorAll("#stretch-native-pills .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        nwInput.value = btn.dataset.nw;
        nhInput.value = btn.dataset.nh;
        root.querySelectorAll("#stretch-native-pills .pill-btn").forEach((b) =>
          b.classList.toggle("active", b === btn)
        );
        computeStretch();
      });
    });

    root.querySelectorAll("#stretch-game-pills .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        gwInput.value = btn.dataset.gw;
        ghInput.value = btn.dataset.gh;
        root.querySelectorAll("#stretch-game-pills .pill-btn").forEach((b) =>
          b.classList.toggle("active", b === btn)
        );
        computeStretch();
      });
    });

    [nwInput, nhInput, gwInput, ghInput].forEach((inp) => inp.addEventListener("input", () => scheduleStretch()));

    root.querySelector("#btn-copy-myaw")?.addEventListener("click", async () => {
      if (!lastStretch) return;
      const cmd = `m_yaw ${lastStretch.matched_m_yaw}`;
      await copyToClipboard(cmd);
      showToast(`Скопировано: ${cmd}`);
    });

    root.querySelector("#btn-apply-myaw-autoexec")?.addEventListener("click", () => {
      if (!lastStretch) return;
      navigate("games", { gameId: "cs2", tab: "builder", mYaw: lastStretch.matched_m_yaw });
      showToast(`m_yaw ${lastStretch.matched_m_yaw} передан в Сборщик конфига CS2`);
    });

    // --- PSA Method 7-Iteration Sensitivity Finder ---
    const psaPane = root.querySelector("#conv-pane-psa");
    const psaGameSel = root.querySelector("#psa-game");
    const psaBaseInput = root.querySelector("#psa-base-sens");
    const psaDpiInput = root.querySelector("#psa-dpi");
    const psaStepLabel = root.querySelector("#psa-step-label");
    const psaProgressFill = root.querySelector("#psa-progress-fill");
    const psaActiveStage = root.querySelector("#psa-active-stage");
    const psaDoneStage = root.querySelector("#psa-done-stage");
    const psaHistoryWrap = root.querySelector("#psa-history-wrap");
    const psaUndoBtn = root.querySelector("#btn-psa-undo");

    const psaState = {
      iteration: 1,
      base: Number(state.sensitivity) || 1.25,
      currentStep: null,
      history: [],
      done: false,
      finalSens: null,
    };

    function estimateCm360(gameId, sens, dpi) {
      const g = gamesById[gameId];
      const s = Number(sens);
      const d = Number(dpi);
      if (!g || !Number.isFinite(s) || !Number.isFinite(d) || d <= 0) return null;
      let degPerCount = 0;
      if (g.formula === "pubg_exp") {
        const k = 0.02 * Math.pow(10, (s - 50) / 50);
        degPerCount = k * Number(g.yaw || 0.0022) * (Number(g.default_fov || 90) / 90);
      } else if (g.formula === "fov_linear") {
        const refFov = Number(g.reference_fov || g.default_fov || 90);
        degPerCount = Number(g.yaw || 0) * s * (Number(g.default_fov || refFov) / refFov);
      } else if (g.formula === "minecraft_cubic") {
        const f = s * 0.6 + 0.2;
        degPerCount = f * f * f * 1.2;
      } else {
        if (!g.yaw || s <= 0) return null;
        degPerCount = Number(g.yaw) * s;
      }
      if (!degPerCount || degPerCount <= 0) return null;
      return ((360 / degPerCount) / d) * 2.54;
    }

    async function renderPsaStep() {
      const gid = psaGameSel.value || state.sourceGameId;
      const g = gamesById[gid];
      const dpi = parseInt(psaDpiInput.value, 10) || 800;
      const dec = Math.max(2, Math.min(4, Number(g?.decimals ?? 3)));

      if (psaState.done && psaState.finalSens != null) {
        psaActiveStage.classList.add("hidden");
        psaDoneStage.classList.remove("hidden");
        psaProgressFill.style.width = "100%";
        psaStepLabel.textContent = `Готово! Пройдено 7 из 7 итераций`;
        root.querySelector("#psa-done-game").textContent = g?.name || gid;
        root.querySelector("#psa-final-val").textContent = String(psaState.finalSens);
        const cm = estimateCm360(gid, psaState.finalSens, dpi);
        const edpi = Math.round(psaState.finalSens * dpi * 10) / 10;
        root.querySelector("#psa-final-meta").textContent =
          `DPI: ${dpi} · eDPI: ${edpi}${cm ? ` · ${cm.toFixed(2)} см/360°` : ""}`;
      } else {
        psaActiveStage.classList.remove("hidden");
        psaDoneStage.classList.add("hidden");
        try {
          const step = await api.calculatePsa({
            base_sensitivity: psaState.base,
            iteration: psaState.iteration,
            decimals: dec,
          });
          if (disposed) return;
          psaState.currentStep = step;
          const pct = Math.round((step.iteration / step.total_iterations) * 100);
          psaProgressFill.style.width = `${pct}%`;
          psaStepLabel.textContent = `Итерация ${step.iteration} из ${step.total_iterations} · Текущая база: ${step.base}`;
          root.querySelector("#psa-low-mult").textContent = `×${step.low_mult.toFixed(2)}`;
          root.querySelector("#psa-high-mult").textContent = `×${step.high_mult.toFixed(2)}`;
          root.querySelector("#psa-low-val").textContent = String(step.low);
          root.querySelector("#psa-high-val").textContent = String(step.high);
          const lowCm = estimateCm360(gid, step.low, dpi);
          const highCm = estimateCm360(gid, step.high, dpi);
          root.querySelector("#psa-low-cm").textContent = lowCm
            ? `${lowCm.toFixed(2)} см/360° · eDPI ${Math.round(step.low * dpi)}`
            : `eDPI ${Math.round(step.low * dpi)}`;
          root.querySelector("#psa-high-cm").textContent = highCm
            ? `${highCm.toFixed(2)} см/360° · eDPI ${Math.round(step.high * dpi)}`
            : `eDPI ${Math.round(step.high * dpi)}`;
        } catch (err) {
          showToast(err.message);
        }
      }

      psaUndoBtn.disabled = psaState.history.length === 0;
      if (!psaState.history.length) {
        psaHistoryWrap.innerHTML = `<div class="empty-state">Протестируйте вариант «Ниже» и «Выше» в игре (отслеживайте голову бота при стрейфе) и выберите тот, с которым прицел держится стабильнее.</div>`;
      } else {
        psaHistoryWrap.innerHTML = `
          <table class="data-table">
            <thead>
              <tr><th>Шаг</th><th>База</th><th>Ниже</th><th>Выше</th><th>Выбор</th><th>Новая база</th></tr>
            </thead>
            <tbody>
              ${psaState.history
                .map(
                  (h) => `
                <tr>
                  <td class="tabular">#${h.iteration}</td>
                  <td class="tabular">${h.prevBase}</td>
                  <td class="tabular">${h.low}</td>
                  <td class="tabular">${h.high}</td>
                  <td><strong>${h.choice === "low" ? "Ниже ↓" : "Выше ↑"}</strong></td>
                  <td class="tabular" style="color:var(--accent);font-weight:700">${h.nextBase}</td>
                </tr>`
                )
                .join("")}
            </tbody>
          </table>
        `;
      }
    }

    async function pickPsa(choice) {
      if (!psaState.currentStep || psaState.done) return;
      const gid = psaGameSel.value || state.sourceGameId;
      const g = gamesById[gid];
      const dec = Math.max(2, Math.min(4, Number(g?.decimals ?? 3)));
      const prevBase = psaState.base;
      const curIter = psaState.iteration;
      try {
        const res = await api.calculatePsa({
          base_sensitivity: prevBase,
          iteration: curIter,
          choice,
          decimals: dec,
        });
        if (disposed) return;
        psaState.history.push({
          iteration: curIter,
          prevBase,
          low: res.low,
          high: res.high,
          choice,
          nextBase: res.base,
        });
        psaState.base = res.base;
        if (res.done) {
          psaState.done = true;
          psaState.finalSens = res.final_sensitivity;
          showToast(`Идеальная сенса найдена: ${res.final_sensitivity}`);
        } else {
          psaState.iteration = res.iteration;
        }
        renderPsaStep();
      } catch (err) {
        showToast(err.message);
      }
    }

    function resetPsa(customBase = null) {
      const val = parseFloat(String(customBase ?? psaBaseInput.value).replace(",", "."));
      psaState.base = Number.isFinite(val) && val > 0 ? val : 1.25;
      psaBaseInput.value = psaState.base;
      psaState.iteration = 1;
      psaState.history = [];
      psaState.done = false;
      psaState.finalSens = null;
      renderPsaStep();
    }

    root.querySelector("#btn-psa-start").addEventListener("click", () => resetPsa());
    root.querySelector("#btn-psa-reset").addEventListener("click", () => resetPsa());
    root.querySelector("#btn-psa-from-conv").addEventListener("click", () => {
      psaGameSel.value = state.sourceGameId;
      psaDpiInput.value = state.sourceDpi;
      resetPsa(state.sensitivity);
      showToast("Данные перенесены из Конвертера");
    });
    root.querySelector("#btn-psa-pick-low").addEventListener("click", () => pickPsa("low"));
    root.querySelector("#btn-psa-pick-high").addEventListener("click", () => pickPsa("high"));
    root.querySelector("#btn-psa-copy-low").addEventListener("click", async () => {
      if (!psaState.currentStep) return;
      await copyToClipboard(String(psaState.currentStep.low));
      showToast(`Скопировано (Ниже): ${psaState.currentStep.low}`);
    });
    root.querySelector("#btn-psa-copy-high").addEventListener("click", async () => {
      if (!psaState.currentStep) return;
      await copyToClipboard(String(psaState.currentStep.high));
      showToast(`Скопировано (Выше): ${psaState.currentStep.high}`);
    });
    psaUndoBtn.addEventListener("click", () => {
      if (!psaState.history.length) return;
      const last = psaState.history.pop();
      psaState.base = last.prevBase;
      psaState.iteration = last.iteration;
      psaState.done = false;
      psaState.finalSens = null;
      renderPsaStep();
    });
    root.querySelector("#btn-psa-apply-conv").addEventListener("click", () => {
      if (psaState.finalSens == null) return;
      const gid = psaGameSel.value || state.sourceGameId;
      const dpi = parseInt(psaDpiInput.value, 10) || 800;
      state.sourceGameId = gid;
      state.sensitivity = psaState.finalSens;
      state.sourceDpi = dpi;
      if (state.syncDpi) state.targetDpi = dpi;
      sourcePicker.setValue(gid);
      sensInput.value = psaState.finalSens;
      srcDpiInput.value = dpi;
      syncDpiControls();
      syncGameMetadata();
      runConversion();
      root.querySelector('#converter-subtabs [data-conv-tab="sens"]')?.click();
      showToast(`Сенса PSA (${psaState.finalSens}) применена в Конвертер!`);
    });
    root.querySelector("#btn-psa-save-preset").addEventListener("click", async () => {
      if (psaState.finalSens == null) return;
      const gid = psaGameSel.value || state.sourceGameId;
      const g = gamesById[gid];
      const dpi = parseInt(psaDpiInput.value, 10) || 800;
      try {
        await api.savePreset({
          name: `PSA ${g?.short_name || gid} (${psaState.finalSens})`,
          game_id: gid,
          sensitivity: psaState.finalSens,
          dpi,
          notes: "Подобрано методом PSA (7 итераций)",
        });
        store.presets = await api.listPresets();
        showToast("Идеальная сенса сохранена в Профили!");
      } catch (err) {
        showToast(err.message);
      }
    });
    root.querySelector("#btn-psa-share-card").addEventListener("click", () => {
      if (psaState.finalSens == null) return;
      const gid = psaGameSel.value || state.sourceGameId;
      const g = gamesById[gid];
      const dpi = parseInt(psaDpiInput.value, 10) || 800;
      const cm = estimateCm360(gid, psaState.finalSens, dpi) || 0;
      openShareSetupCardModal(store, {
        game_id: gid,
        game_name: g?.name || gid,
        sensitivity: psaState.finalSens,
        dpi,
        cm_per_360: Math.round(cm * 100) / 100,
        edpi: Math.round(psaState.finalSens * dpi * 10) / 10,
        notes: "Подобрано PSA Method в GameEdit",
      });
    });
    [psaGameSel, psaDpiInput].forEach((el) => el.addEventListener("change", renderPsaStep));

    function switchConvTab(tab) {
      root.querySelectorAll("#converter-subtabs .subtab-btn").forEach((b) =>
        b.classList.toggle("active", b.dataset.convTab === tab)
      );
      sensPane.classList.toggle("hidden", tab !== "sens");
      psaPane.classList.toggle("hidden", tab !== "psa");
      adsPane.classList.toggle("hidden", tab !== "ads");
      toolsPane.classList.toggle("hidden", tab !== "tools");
      if (tab === "ads") {
        if (!adsState.manualHipfire) {
          const liveCm = store.currentAim?.cmPer360;
          if (liveCm && Number.isFinite(liveCm)) {
            adsHipCmInput.value = Number(liveCm).toFixed(2);
          }
        }
        updateAdsSyncHint();
        computeAds();
      } else if (tab === "tools") {
        computeStretch();
      } else if (tab === "psa") {
        renderPsaStep();
      }
    }

    root.querySelectorAll("#converter-subtabs .subtab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchConvTab(btn.dataset.convTab));
    });

    if (params?.tab && ["sens", "psa", "ads", "tools"].includes(params.tab)) {
      switchConvTab(params.tab);
    }

    bindAdBanners(root);
    syncDpiControls();
    syncGameMetadata();
    renderHistory();
    runConversion();
    updateAdsSyncHint();
    syncAdsMdPills();

    return () => {
      disposed = true;
      if (convTimer) clearTimeout(convTimer);
      if (adsTimer) clearTimeout(adsTimer);
      if (stretchTimer) clearTimeout(stretchTimer);
      sourcePicker.destroy();
      targetPicker.destroy();
    };
  };
}
