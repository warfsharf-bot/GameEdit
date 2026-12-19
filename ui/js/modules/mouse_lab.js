/** Mouse Lab (Polling Rate Hz, Double-Click Switches, Reaction Time, Real DPI) + Game Watcher module. */

import { api } from "../bridge.js";
import { handleProError, isPro, openProUpgradeModal, proBadgeHtml } from "../pro-ui.js";
import { escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

const POLLING_TIERS = [125, 250, 500, 1000, 2000, 4000, 8000];

function nearestPollingTier(hz) {
  if (!hz || hz < 60) return "—";
  let best = POLLING_TIERS[0];
  let bestDiff = Math.abs(hz - best);
  for (const tier of POLLING_TIERS) {
    const diff = Math.abs(hz - tier);
    if (diff < bestDiff) {
      best = tier;
      bestDiff = diff;
    }
  }
  return `${best} Hz`;
}

export function createMouseLabView(store) {
  return function mountMouseLab(root, { actionsEl, params, navigate }) {
    let disposed = false;
    let activeTab = params?.tab || "polling";

    const gamesById = Object.fromEntries((store.games || []).map((g) => [g.id, g]));

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="btn-ml-scan-games">Проверить запущенные игры</button>
    `;

    root.innerHTML = `
      <div class="stack-lg">
        ${renderSectionHero({
          banner: "assets/banners/mouse_lab.svg",
          eyebrow: "Hardware Diagnostics & Automation",
          title: "Mouse Lab и Game Watcher",
          description:
            "Проверьте реальную частоту опроса сенсора (Hz), износ микриков на дабл-клик, скорость реакции и реальный DPI — и настройте авто-переключение прицела при запуске игр.",
          chips: ["Polling Rate Hz", "Double-Click Test", "3D Aim Trainer", "Game Watcher"],
        })}

        <div class="subtabs" id="ml-subtabs">
          <button type="button" class="subtab-btn ${activeTab === "polling" ? "active" : ""}" data-ml-tab="polling">Polling Rate (Hz)</button>
          <button type="button" class="subtab-btn ${activeTab === "aim" ? "active" : ""}" data-ml-tab="aim">3D Aim Mini-Test</button>
          <button type="button" class="subtab-btn ${activeTab === "switches" ? "active" : ""}" data-ml-tab="switches">Свитчи (Дабл-клик)</button>
          <button type="button" class="subtab-btn ${activeTab === "reaction" ? "active" : ""}" data-ml-tab="reaction">Реакция (мс)</button>
          <button type="button" class="subtab-btn ${activeTab === "dpi" ? "active" : ""}" data-ml-tab="dpi">Реальный DPI</button>
          <button type="button" class="subtab-btn ${activeTab === "watcher" ? "active" : ""}" data-ml-tab="watcher">Game Watcher ${store.gameWatcherProOnly ? proBadgeHtml() : ""}</button>
        </div>

        <!-- 1. POLLING RATE TESTER -->
        <div id="ml-pane-polling" class="stack-lg ${activeTab === "polling" ? "" : "hidden"}">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Тестер частоты опроса мыши (Polling Rate)</h2>
                <div class="card-caption">Быстро двигайте мышью кругами внутри зоны ниже — используются высокоточные события getCoalescedEvents()</div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-poll-reset">Сбросить</button>
            </div>

            <div class="ml-test-pad" id="ml-polling-pad">
              <canvas id="ml-polling-canvas" width="760" height="170"></canvas>
              <div class="ml-pad-overlay" id="ml-polling-hint">Водите мышью здесь быстрыми кругами для замера Hz</div>
            </div>

            <div class="grid-4" style="margin-top:16px">
              <div class="metric-card">
                <div class="metric-label">Текущая частота</div>
                <div class="metric-value tabular" id="ml-hz-now">0 Hz</div>
                <div class="metric-sub" id="ml-hz-tier">Определённый режим: —</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Средняя (за замер)</div>
                <div class="metric-value tabular" id="ml-hz-avg">0 Hz</div>
                <div class="metric-sub tabular" id="ml-hz-samples">0 событий</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Пиковая частота</div>
                <div class="metric-value tabular" id="ml-hz-peak">0 Hz</div>
                <div class="metric-sub tabular" id="ml-hz-interval">Интервал: — мс</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Стабильность сигнала</div>
                <div class="metric-value tabular" id="ml-hz-stability">—</div>
                <div class="metric-sub" id="ml-hz-verdict">Ожидание движения...</div>
              </div>
            </div>
          </section>
        </div>

        <!-- 1B. 3D FPS AIM MINI-TEST (RAW POINTER LOCK + REAL SENSITIVITY) -->
        <div id="ml-pane-aim" class="stack-lg ${activeTab === "aim" ? "" : "hidden"}">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">3D Aim Mini-Test (Raw Pointer Lock)</h2>
                <div class="card-caption">Полноценная 3D-камера с захватом мыши (Pointer Lock + Raw Input): чувствительность считается по формуле игры и не зависит от скорости курсора Windows</div>
              </div>
              <div class="btn-row">
                <div class="pill-group" id="aim-mode-pills">
                  <button type="button" class="pill-btn active" data-aim-mode="flick3">Флики (3 цели)</button>
                  <button type="button" class="pill-btn" data-aim-mode="flick1">Точные флики (1 цель)</button>
                  <button type="button" class="pill-btn" data-aim-mode="track">Трекинг (AD-стрейф)</button>
                </div>
                <button type="button" class="btn btn-primary btn-sm" id="btn-aim-start">Старт 3D (15с)</button>
              </div>
            </div>

            <div class="aim-sens-bar">
              <div class="field">
                <label class="field-label" for="aim-game">Игра (формула yaw)</label>
                <select id="aim-game" class="input-box">
                  ${(store.games || [])
                    .map(
                      (g) =>
                        `<option value="${escapeHtml(g.id)}" ${g.id === (store.currentAim?.gameId || store.preferences?.last_source_game || "cs2") ? "selected" : ""}>${escapeHtml(g.name)}</option>`
                    )
                    .join("")}
                </select>
              </div>
              <div class="field">
                <label class="field-label" for="aim-sens">Сенса в игре</label>
                <input id="aim-sens" class="input-box tabular" type="number" step="any" min="0.001" value="${escapeHtml(store.currentAim?.sensitivity ?? store.preferences?.last_sensitivity ?? 1.25)}" />
              </div>
              <div class="field">
                <label class="field-label" for="aim-dpi">DPI мыши</label>
                <input id="aim-dpi" class="input-box tabular" type="number" step="50" min="50" max="32000" value="${escapeHtml(store.currentAim?.dpi ?? store.preferences?.last_source_dpi ?? 800)}" />
              </div>
              <div class="field">
                <label class="field-label" for="aim-fov">hFOV (°)</label>
                <input id="aim-fov" class="input-box tabular" type="number" step="1" min="65" max="135" value="106" />
              </div>
              <div class="aim-sens-actions">
                <button type="button" class="btn btn-ghost btn-sm" id="btn-aim-sync-from-conv" title="Загрузить текущую игру и сенсу из Конвертера">Из Конвертера</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-aim-apply-to-conv" title="Отправить подобранную сенсу обратно в Конвертер">В Конвертер</button>
              </div>
            </div>

            <div class="aim-settings-bar">
              <div class="field">
                <label class="field-label" for="aim-duration">Время раунда</label>
                <select id="aim-duration" class="input-box">
                  <option value="15">15 сек (быстро)</option>
                  <option value="30">30 сек (разминка)</option>
                  <option value="45">45 сек</option>
                  <option value="60">60 сек (полный)</option>
                  <option value="0">∞ (без таймера)</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label" for="aim-ball-size">Размер шаров</label>
                <div class="aim-range-wrap">
                  <input id="aim-ball-size" type="range" min="45" max="150" step="5" value="100" />
                  <span class="aim-range-badge tabular" id="aim-ball-size-val">100%</span>
                </div>
              </div>
              <div class="field">
                <label class="field-label" for="aim-spread">Зона / Скорость</label>
                <select id="aim-spread" class="input-box">
                  <option value="narrow">Узкая · 0.7×</option>
                  <option value="normal" selected>Стандарт · 1.0×</option>
                  <option value="wide">Широкая · 1.35×</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label">Цвет шаров</label>
                <div class="aim-color-swatches" id="aim-color-swatches">
                  <button type="button" class="aim-color-dot active" data-aim-color="accent" title="Акцент темы" style="background:var(--accent)"></button>
                  <button type="button" class="aim-color-dot" data-aim-color="red" title="Красный" style="background:#ef4444"></button>
                  <button type="button" class="aim-color-dot" data-aim-color="green" title="Зелёный" style="background:#22c55e"></button>
                  <button type="button" class="aim-color-dot" data-aim-color="yellow" title="Жёлтый" style="background:#facc15"></button>
                  <button type="button" class="aim-color-dot" data-aim-color="purple" title="Фиолетовый" style="background:#a855f7"></button>
                </div>
              </div>
              <div class="field">
                <label class="field-label">Опции</label>
                <div class="aim-toggles-col">
                  <label class="toggle-label" style="font-size:12px">
                    <input type="checkbox" id="aim-sound-toggle" checked />
                    Звук
                  </label>
                  <label class="toggle-label" style="font-size:12px" title="Перевернуть вертикальную ось мыши">
                    <input type="checkbox" id="aim-invert-y" />
                    Инверсия Y
                  </label>
                </div>
              </div>
            </div>

            <div class="aim-sens-readout tabular" id="aim-sens-readout">
              Загрузка параметров чувствительности...
            </div>

            <div class="aim-arena-wrap" id="aim-arena-wrap" style="margin-top:12px">
              <canvas id="aim-canvas" width="760" height="380"></canvas>
              <div class="aim-hud-chip" id="aim-lock-chip">3D Raw Input · ESC для выхода</div>
              <div class="aim-arena-overlay" id="aim-overlay">
                <div class="aim-overlay-title" id="aim-ov-title">Нажмите на арену, чтобы захватить мышь (3D FPS)</div>
                <div class="aim-overlay-sub" id="aim-ov-sub">Режим: Флики (3 цели) · 15 секунд · Используется ваш прицел из Crosshair Lab</div>
              </div>
            </div>

            <div class="grid-4" style="margin-top:16px">
              <div class="metric-card">
                <div class="metric-label" id="aim-timer-label">Осталось времени</div>
                <div class="metric-value tabular" id="aim-timer">15.0 с</div>
                <div class="metric-sub" id="aim-record">Рекорд: —</div>
              </div>
              <div class="metric-card">
                <div class="metric-label" id="aim-m1-label">Попаданий</div>
                <div class="metric-value tabular" id="aim-m1-val">0</div>
                <div class="metric-sub tabular" id="aim-m1-sub">Промахов: 0</div>
              </div>
              <div class="metric-card">
                <div class="metric-label" id="aim-m2-label">Точность</div>
                <div class="metric-value tabular" id="aim-m2-val">—</div>
                <div class="metric-sub tabular" id="aim-m2-sub">Средний TTK: —</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Очки / Ранг</div>
                <div class="metric-value tabular" id="aim-score">0</div>
                <div class="metric-sub" id="aim-rank">Готов к разминке</div>
              </div>
            </div>

            <div style="margin-top:14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
              <span class="field-hint">Меняйте сенсу прямо над ареной (отдельно от Windows) — или пройдите пошаговый подбор за 7 итераций в PSA Method.</span>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-aim-goto-psa">Открыть PSA Method →</button>
            </div>
          </section>

          <section class="card">
            <div class="card-header" style="flex-wrap:wrap">
              <div>
                <h2 class="card-title">Сохранённые результаты 3D Aim</h2>
                <div class="card-caption">Результаты автоматически сохраняются в профиль GameEdit — сравнивайте точность и TTK на разных настройках сенсы</div>
              </div>
              <div class="btn-row" style="flex-wrap:wrap">
                <div class="pill-group" id="aim-history-filter">
                  <button type="button" class="pill-btn active" data-aim-filter="all">Все</button>
                  <button type="button" class="pill-btn" data-aim-filter="flick3">Флики (3)</button>
                  <button type="button" class="pill-btn" data-aim-filter="flick1">Флики (1)</button>
                  <button type="button" class="pill-btn" data-aim-filter="track">Трекинг</button>
                </div>
                <button type="button" class="btn btn-primary btn-sm" id="btn-aim-save-last" disabled>Сохранить последний</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-aim-export-history">Экспорт JSON</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-aim-clear-history">Очистить</button>
              </div>
            </div>

            <div class="grid-3" style="margin-bottom:14px">
              <div class="metric-card">
                <div class="metric-label">Сохранено раундов</div>
                <div class="metric-value tabular" id="aim-hist-count">0</div>
                <div class="metric-sub" id="aim-hist-last-at">Завершите раунд для записи</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Лучший результат (Флики)</div>
                <div class="metric-value tabular" id="aim-hist-best-flick">—</div>
                <div class="metric-sub tabular" id="aim-hist-best-ttk">Лучший TTK: —</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Лучший трекинг</div>
                <div class="metric-value tabular" id="aim-hist-best-track">—</div>
                <div class="metric-sub tabular" id="aim-hist-best-streak">Лучшая серия: —</div>
              </div>
            </div>

            <div class="aim-history-list" id="aim-history-list"></div>
          </section>
        </div>

        <!-- 2. DOUBLE-CLICK / SWITCH HEALTH TESTER -->
        <div id="ml-pane-switches" class="stack-lg ${activeTab === "switches" ? "" : "hidden"}">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Детектор дабл-клика и износа свитчей</h2>
                <div class="card-caption">Кликайте ЛКМ, ПКМ или СКМ по зоне ниже — случайные дребезги быстрее порога помечаются красным</div>
              </div>
              <div class="btn-row">
                <label class="field-hint" style="display:flex;align-items:center;gap:6px">
                  Порог (мс):
                  <input id="ml-bounce-ms" class="input-box tabular" type="number" min="20" max="150" value="80" style="width:74px;padding:4px 8px" />
                </label>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-sw-reset">Сбросить</button>
              </div>
            </div>

            <div class="ml-click-pad" id="ml-switch-pad" tabindex="0">
              <div class="ml-click-title" id="ml-switch-status">Кликайте ЛКМ / ПКМ / СКМ в этой области</div>
              <div class="ml-click-sub" id="ml-switch-last">Одиночные уверенные клики · правый клик не открывает контекстное меню</div>
            </div>

            <div class="grid-3" style="margin-top:16px">
              <div class="metric-card">
                <div class="metric-label">ЛКМ (Левая кнопка)</div>
                <div class="metric-value tabular" id="ml-sw-l-cnt">0</div>
                <div class="metric-sub" id="ml-sw-l-dbl">Дабл-кликов: 0</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">ПКМ (Правая кнопка)</div>
                <div class="metric-value tabular" id="ml-sw-r-cnt">0</div>
                <div class="metric-sub" id="ml-sw-r-dbl">Дабл-кликов: 0</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">СКМ (Колесо)</div>
                <div class="metric-value tabular" id="ml-sw-m-cnt">0</div>
                <div class="metric-sub" id="ml-sw-m-dbl">Дабл-кликов: 0</div>
              </div>
            </div>

            <div id="ml-sw-log" class="ml-event-log" style="margin-top:14px"></div>
          </section>
        </div>

        <!-- 3. REACTION TIME TESTER -->
        <div id="ml-pane-reaction" class="stack-lg ${activeTab === "reaction" ? "" : "hidden"}">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Тест скорости реакции (5 раундов)</h2>
                <div class="card-caption">Нажмите на поле, дождитесь зелёного цвета и кликните максимально быстро</div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-rx-reset">Начать заново</button>
            </div>

            <button type="button" class="ml-reaction-pad state-idle" id="ml-reaction-pad">
              <div class="ml-reaction-big" id="ml-rx-title">Нажмите, чтобы начать</div>
              <div class="ml-reaction-sub" id="ml-rx-sub">5 раундов · замер с точностью до 1 мс</div>
            </button>

            <div class="grid-4" style="margin-top:16px">
              <div class="metric-card">
                <div class="metric-label">Раунд</div>
                <div class="metric-value tabular" id="ml-rx-round">0 / 5</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Последний результат</div>
                <div class="metric-value tabular" id="ml-rx-last">—</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Среднее время</div>
                <div class="metric-value tabular" id="ml-rx-avg">—</div>
                <div class="metric-sub" id="ml-rx-rank">—</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Лучший клик</div>
                <div class="metric-value tabular" id="ml-rx-best">—</div>
              </div>
            </div>
          </section>
        </div>

        <!-- 4. REAL DPI ANALYZER -->
        <div id="ml-pane-dpi" class="stack-lg ${activeTab === "dpi" ? "" : "hidden"}">
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Калибровка реального DPI сенсора</h2>
                <div class="card-caption">Поставьте линейку на коврик, зажмите ЛКМ в зоне ниже и плавно проведите мышь ровно на выбранное расстояние вправо</div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-dpi-reset">Сбросить</button>
            </div>

            <div class="grid-3">
              <div class="field">
                <label class="field-label" for="ml-dpi-nominal">Заявленный DPI (в софте мыши)</label>
                <input id="ml-dpi-nominal" class="input-box tabular" type="number" min="100" max="32000" step="50" value="${escapeHtml(store.preferences?.last_source_dpi || 800)}" />
              </div>
              <div class="field">
                <label class="field-label" for="ml-dpi-cm">Физический ход по линейке (см)</label>
                <select id="ml-dpi-cm" class="input-box">
                  <option value="5">5 см (1.97 дюйма)</option>
                  <option value="10" selected>10 см (3.94 дюйма · рекомендуется)</option>
                  <option value="15">15 см (5.91 дюйма)</option>
                </select>
              </div>
              <div class="field" style="justify-content:flex-end">
                <span class="field-hint">Включите Windows 6/11 (без ускорения) для максимальной точности</span>
              </div>
            </div>

            <div class="ml-dpi-pad" id="ml-dpi-pad" style="margin-top:14px">
              <div class="ml-click-title" id="ml-dpi-pad-title">Зажмите ЛКМ здесь и проведите мышь вправо на 10 см</div>
              <div class="ml-click-sub tabular" id="ml-dpi-pad-sub">Пройдено отсчётов: 0 px</div>
            </div>

            <div class="grid-3" style="margin-top:16px">
              <div class="metric-card">
                <div class="metric-label">Измеренный реальный DPI</div>
                <div class="metric-value tabular" id="ml-dpi-real">—</div>
                <div class="metric-sub" id="ml-dpi-dev">Отклонение: —</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Накоплено отсчётов</div>
                <div class="metric-value tabular" id="ml-dpi-counts">0</div>
                <div class="metric-sub">Горизонтальное смещение</div>
              </div>
              <div class="metric-card" style="display:flex;flex-direction:column;justify-content:center;gap:8px">
                <button type="button" class="btn btn-primary btn-sm" id="btn-apply-real-dpi" disabled>Применить DPI в Конвертер</button>
              </div>
            </div>
          </section>
        </div>

        <!-- 5. GAME WATCHER -->
        <div id="ml-pane-watcher" class="stack-lg ${activeTab === "watcher" ? "" : "hidden"}">
          ${
            store.gameWatcherProOnly && !isPro(store)
              ? `
              <div class="pro-lock-banner" id="gw-pro-banner">
                <div style="display:flex;align-items:center;gap:10px">
                  ${proBadgeHtml()}
                  <div>
                    <strong>Автоматизация Game Watcher доступна в GameEdit PRO</strong>
                    <div class="card-caption">Ручная проверка процессов открыта бесплатно, а фоновое авто-переключение прицела и оверлея включается с PRO.</div>
                  </div>
                </div>
                <button type="button" class="btn btn-pro btn-sm" id="btn-gw-unlock-pro">★ Открыть PRO</button>
              </div>
              `
              : ""
          }
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Game Watcher — авто-детектор запущенных игр</h2>
                <div class="card-caption">GameEdit отслеживает запуск игр в фоне (без нагрузки на ЦП) и автоматически включает нужный прицел и оверлей</div>
              </div>
              <div class="btn-row">
                <button type="button" class="btn btn-ghost btn-sm" id="btn-gw-scan">Проверить сейчас</button>
                <label class="toggle-label" style="font-weight:700">
                  <input type="checkbox" id="gw-enabled-toggle" />
                  Включить Game Watcher
                </label>
              </div>
            </div>

            <div class="grid-3">
              <div class="metric-card">
                <div class="metric-label">Текущая активная игра</div>
                <div class="metric-value" id="gw-active-game">Не запущена</div>
                <div class="metric-sub" id="gw-last-scan">Проверка не выполнялась</div>
              </div>
              <div class="metric-card">
                <div class="metric-label">Последнее авто-действие</div>
                <div class="metric-value" style="font-size:14px" id="gw-last-event">Нет событий</div>
                <div class="metric-sub" id="gw-last-event-time"></div>
              </div>
              <div class="metric-card">
                <div class="field">
                  <label class="toggle-label">
                    <input type="checkbox" id="gw-auto-stop-overlay" />
                    Выключать оверлей при выходе из игры
                  </label>
                  <label class="toggle-label" style="margin-top:6px">
                    <input type="checkbox" id="gw-minimize-tray" ${store.preferences?.minimize_to_tray ? "checked" : ""} />
                    Сворачивать GameEdit в системный трей
                  </label>
                  <label class="field-hint" style="margin-top:8px;display:flex;align-items:center;gap:8px">
                    Интервал опроса (сек):
                    <input id="gw-interval" class="input-box tabular" type="number" min="1.5" max="15" step="0.5" value="3" style="width:74px;padding:4px 8px" />
                  </label>
                </div>
              </div>
            </div>
          </section>

          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Правила автоматизации по играм</h2>
                <div class="card-caption">Назначьте сохранённый прицел и авто-запуск оверлея прицела для каждой игры</div>
              </div>
            </div>

            <div class="grid-4" style="align-items:end">
              <div class="field">
                <label class="field-label" for="gw-rule-game">Игра</label>
                <select id="gw-rule-game" class="input-box"></select>
              </div>
              <div class="field">
                <label class="field-label" for="gw-rule-crosshair">Прицел из сохранённых</label>
                <select id="gw-rule-crosshair" class="input-box"></select>
              </div>
              <div class="field">
                <label class="toggle-label" style="margin-bottom:10px">
                  <input type="checkbox" id="gw-rule-overlay" checked />
                  Авто-включать оверлей прицела
                </label>
              </div>
              <div class="field">
                <button type="button" class="btn btn-primary" id="btn-gw-save-rule">Сохранить правило</button>
              </div>
            </div>

            <div id="gw-rules-list" class="stack-sm" style="margin-top:18px"></div>
          </section>
        </div>
      </div>
    `;

    // --- Subtab switching ---
    function switchTab(tab) {
      activeTab = tab;
      root.querySelectorAll("#ml-subtabs .subtab-btn").forEach((b) =>
        b.classList.toggle("active", b.dataset.mlTab === tab)
      );
      ["polling", "aim", "switches", "reaction", "dpi", "watcher"].forEach((id) => {
        root.querySelector(`#ml-pane-${id}`)?.classList.toggle("hidden", id !== tab);
      });
      if (tab !== "aim" && aimRunning) {
        stopAimTest(false);
      }
      if (tab !== "reaction" && rxTimer) {
        clearTimeout(rxTimer);
        rxTimer = null;
      }
      if (tab === "watcher") {
        refreshWatcherUi();
      }
    }

    root.querySelectorAll("#ml-subtabs .subtab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.mlTab));
    });

    // =========================================================================
    // 1. POLLING RATE TESTER
    // =========================================================================
    const pollPad = root.querySelector("#ml-polling-pad");
    const pollCanvas = root.querySelector("#ml-polling-canvas");
    const pollCtx = pollCanvas.getContext("2d");
    const hzNowEl = root.querySelector("#ml-hz-now");
    const hzTierEl = root.querySelector("#ml-hz-tier");
    const hzAvgEl = root.querySelector("#ml-hz-avg");
    const hzSamplesEl = root.querySelector("#ml-hz-samples");
    const hzPeakEl = root.querySelector("#ml-hz-peak");
    const hzIntervalEl = root.querySelector("#ml-hz-interval");
    const hzStabilityEl = root.querySelector("#ml-hz-stability");
    const hzVerdictEl = root.querySelector("#ml-hz-verdict");
    const pollingHintEl = root.querySelector("#ml-polling-hint");
    let cachedAccentColor = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#38bdf8";
    let pollTimestamps = [];
    let pollHead = 0;
    let pollHintHidden = false;
    let pollHistoryHz = [];
    let pollPeakHz = 0;
    let pollAvgSum = 0;
    let pollAvgCnt = 0;
    let pollLastDraw = 0;

    function drawPollingChart() {
      const w = pollCanvas.width;
      const h = pollCanvas.height;
      pollCtx.clearRect(0, 0, w, h);

      // Subtle grid lines
      pollCtx.strokeStyle = "rgba(148, 163, 184, 0.14)";
      pollCtx.lineWidth = 1;
      for (let i = 1; i <= 3; i++) {
        const y = (h / 4) * i;
        pollCtx.beginPath();
        pollCtx.moveTo(0, y);
        pollCtx.lineTo(w, y);
        pollCtx.stroke();
      }

      if (pollHistoryHz.length < 2) return;
      const maxScale = Math.max(1000, pollPeakHz * 1.15);

      pollCtx.beginPath();
      const stepX = w / Math.max(1, pollHistoryHz.length - 1);
      pollHistoryHz.forEach((hz, idx) => {
        const x = idx * stepX;
        const y = h - Math.max(6, Math.min(h - 6, (hz / maxScale) * (h - 14)));
        if (idx === 0) pollCtx.moveTo(x, y);
        else pollCtx.lineTo(x, y);
      });
      pollCtx.strokeStyle = cachedAccentColor;
      pollCtx.lineWidth = 2.2;
      pollCtx.stroke();
    }

    function resetPolling() {
      pollTimestamps = [];
      pollHead = 0;
      pollHintHidden = false;
      pollHistoryHz = [];
      pollPeakHz = 0;
      pollAvgSum = 0;
      pollAvgCnt = 0;
      hzNowEl.textContent = "0 Hz";
      hzTierEl.textContent = "Определённый режим: —";
      hzAvgEl.textContent = "0 Hz";
      hzSamplesEl.textContent = "0 событий";
      hzPeakEl.textContent = "0 Hz";
      hzIntervalEl.textContent = "Интервал: — мс";
      hzStabilityEl.textContent = "—";
      hzVerdictEl.textContent = "Ожидание движения...";
      pollingHintEl.classList.remove("hidden");
      drawPollingChart();
    }

    pollPad.addEventListener("pointermove", (ev) => {
      if (disposed) return;
      const events = typeof ev.getCoalescedEvents === "function" ? ev.getCoalescedEvents() : [ev];
      const now = performance.now();
      for (const ce of events) {
        pollTimestamps.push(ce.timeStamp || now);
      }
      // Keep rolling 1-second window without O(n) Array.shift() on every pointermove
      const cutoff = (pollTimestamps[pollTimestamps.length - 1] || now) - 1000;
      while (pollHead < pollTimestamps.length && pollTimestamps[pollHead] < cutoff) {
        pollHead += 1;
      }
      if (pollHead > 512 && pollHead * 2 >= pollTimestamps.length) {
        pollTimestamps = pollTimestamps.slice(pollHead);
        pollHead = 0;
      }
      if (!pollHintHidden) {
        pollHintHidden = true;
        pollingHintEl.classList.add("hidden");
      }

      if (now - pollLastDraw < 80) return;
      pollLastDraw = now;

      const count = pollTimestamps.length - pollHead;
      if (count < 4) return;
      const spanMs = pollTimestamps[pollTimestamps.length - 1] - pollTimestamps[pollHead];
      if (spanMs < 50) return;
      const hz = Math.round(((count - 1) * 1000) / spanMs);
      if (hz > pollPeakHz) pollPeakHz = hz;
      if (hz >= 80) {
        pollAvgSum += hz;
        pollAvgCnt += 1;
      }
      pollHistoryHz.push(hz);
      if (pollHistoryHz.length > 80) pollHistoryHz.shift();

      const avgHz = pollAvgCnt ? Math.round(pollAvgSum / pollAvgCnt) : hz;
      const intervalMs = hz > 0 ? (1000 / hz).toFixed(2) : "—";
      const deltas = [];
      const startIdx = Math.max(pollHead + 1, pollTimestamps.length - 60);
      for (let i = startIdx; i < pollTimestamps.length; i++) {
        const dt = pollTimestamps[i] - pollTimestamps[i - 1];
        if (dt > 0 && dt < 40) deltas.push(dt);
      }
      let stabilityPct = 100;
      if (deltas.length >= 5) {
        const mean = deltas.reduce((a, b) => a + b, 0) / deltas.length;
        const variance = deltas.reduce((a, b) => a + (b - mean) ** 2, 0) / deltas.length;
        const cv = mean > 0 ? Math.sqrt(variance) / mean : 0;
        stabilityPct = Math.max(0, Math.min(100, Math.round((1 - cv * 0.65) * 100)));
      }

      hzNowEl.textContent = `${hz} Hz`;
      hzTierEl.textContent = `Определённый режим: ${nearestPollingTier(pollPeakHz)}`;
      hzAvgEl.textContent = `${avgHz} Hz`;
      hzSamplesEl.textContent = `${count} событий / сек`;
      hzPeakEl.textContent = `${pollPeakHz} Hz`;
      hzIntervalEl.textContent = `Интервал: ${intervalMs} мс`;
      hzStabilityEl.textContent = `${stabilityPct}%`;
      hzVerdictEl.textContent =
        stabilityPct >= 82 ? "Отличная стабильность" : stabilityPct >= 62 ? "Норма (есть небольшой джиттер)" : "Высокий джиттер USB";

      drawPollingChart();
    });

    root.querySelector("#btn-poll-reset").addEventListener("click", resetPolling);
    drawPollingChart();

    // =========================================================================
    // 1B. 15-SECOND 3D FPS AIM MINI-TEST (RAW POINTER LOCK + IN-GAME SENS)
    // =========================================================================
    const aimCanvas = root.querySelector("#aim-canvas");
    const aimCtx = aimCanvas.getContext("2d");
    const aimOverlay = root.querySelector("#aim-overlay");
    const aimOvTitle = root.querySelector("#aim-ov-title");
    const aimOvSub = root.querySelector("#aim-ov-sub");
    const aimLockChip = root.querySelector("#aim-lock-chip");
    const aimGameSel = root.querySelector("#aim-game");
    const aimSensInput = root.querySelector("#aim-sens");
    const aimDpiInput = root.querySelector("#aim-dpi");
    const aimFovInput = root.querySelector("#aim-fov");
    const aimSensReadout = root.querySelector("#aim-sens-readout");
    const aimDurationSel = root.querySelector("#aim-duration");
    const aimBallSizeInput = root.querySelector("#aim-ball-size");
    const aimBallSizeVal = root.querySelector("#aim-ball-size-val");
    const aimSpreadSel = root.querySelector("#aim-spread");
    const aimSoundToggle = root.querySelector("#aim-sound-toggle");
    const aimInvertYToggle = root.querySelector("#aim-invert-y");
    const aimStartBtn = root.querySelector("#btn-aim-start");
    const aimTimerLabel = root.querySelector("#aim-timer-label");
    const SWATCH_HEX = ["#22ff55", "#00f0ff", "#ffffff", "#ffe600", "#ff33aa", "#ff3333"];
    const DEG2RAD = Math.PI / 180;
    const accScope = String(store.activeAccount?.id || "guest");
    const AIM_SETTINGS_KEY = `gameedit_aim3d_settings_v1_${accScope}`;
    const AIM_RESULTS_KEY = `gameedit_aim3d_results_v1_${accScope}`;
    const AIM_RECORDS_KEY = `gameedit_aim3d_records_v1_${accScope}`;
    const AIM_MAX_RESULTS = 40;
    const AIM_SPREAD_PRESETS = {
      narrow: { maxYaw: 14, maxPitch: 7, frameYaw: 17, framePitch: 9.5, trackSpeed: 0.7, label: "Узкая" },
      normal: { maxYaw: 22, maxPitch: 10.5, frameYaw: 26, framePitch: 14, trackSpeed: 1.0, label: "Стандарт" },
      wide: { maxYaw: 32, maxPitch: 14.5, frameYaw: 36, framePitch: 18, trackSpeed: 1.35, label: "Широкая" },
    };
    const AIM_TARGET_PALETTES = {
      accent: { hi: "#f8fafc", mid: null, lo: "#0369a1", ring: "rgba(255,255,255,0.55)" },
      red: { hi: "#fecaca", mid: "#ef4444", lo: "#991b1b", ring: "rgba(254,202,202,0.68)" },
      green: { hi: "#dcfce7", mid: "#22c55e", lo: "#15803d", ring: "rgba(187,247,208,0.68)" },
      yellow: { hi: "#fef9c3", mid: "#facc15", lo: "#a16207", ring: "rgba(254,240,138,0.72)" },
      purple: { hi: "#f3e8ff", mid: "#a855f7", lo: "#6b21a8", ring: "rgba(233,213,255,0.68)" },
    };

    function persistAimPreferences(patch) {
      store.preferences = { ...(store.preferences || {}), ...patch };
      api.updatePreferences(patch).catch(() => {});
    }

    function loadAimSettings() {
      const defaults = { durationSec: 15, ballSizePct: 100, spread: "normal", color: "accent", sound: true, invertY: false };
      let raw = store.preferences?.aim3d_settings;
      if (!raw || typeof raw !== "object") {
        try {
          raw = JSON.parse(localStorage.getItem(AIM_SETTINGS_KEY) || "null");
        } catch {
          raw = null;
        }
      }
      if (!raw || typeof raw !== "object") return defaults;
      return {
        durationSec: [0, 15, 30, 45, 60].includes(Number(raw.durationSec)) ? Number(raw.durationSec) : 15,
        ballSizePct: Math.max(45, Math.min(150, Math.round((Number(raw.ballSizePct) || 100) / 5) * 5)),
        spread: AIM_SPREAD_PRESETS[raw.spread] ? raw.spread : "normal",
        color: AIM_TARGET_PALETTES[raw.color] ? raw.color : "accent",
        sound: raw.sound !== false,
        invertY: Boolean(raw.invertY),
      };
    }

    function saveAimSettings() {
      const snap = { ...aimSettings };
      try {
        localStorage.setItem(AIM_SETTINGS_KEY, JSON.stringify(snap));
      } catch {}
      persistAimPreferences({ aim3d_settings: snap });
    }

    function loadAimRecords() {
      let raw = store.preferences?.aim3d_records;
      if (!raw || typeof raw !== "object") {
        try {
          raw = JSON.parse(localStorage.getItem(AIM_RECORDS_KEY) || "null");
        } catch {
          raw = null;
        }
      }
      return raw && typeof raw === "object" ? { ...raw } : {};
    }

    function loadAimResults() {
      let raw = store.preferences?.aim3d_results;
      if (!Array.isArray(raw)) {
        try {
          raw = JSON.parse(localStorage.getItem(AIM_RESULTS_KEY) || "[]");
        } catch {
          raw = [];
        }
      }
      return Array.isArray(raw) ? raw.slice(0, AIM_MAX_RESULTS) : [];
    }

    const aimSettings = loadAimSettings();
    const aimRecords = loadAimRecords();
    let aimResults = loadAimResults();
    let aimHistoryFilter = "all";
    let aimLastRun = null;
    let aimAudioCtx = null;

    function persistAimResultsAndRecords() {
      try {
        localStorage.setItem(AIM_RESULTS_KEY, JSON.stringify(aimResults));
        localStorage.setItem(AIM_RECORDS_KEY, JSON.stringify(aimRecords));
      } catch {}
      persistAimPreferences({
        aim3d_results: aimResults.slice(0, AIM_MAX_RESULTS),
        aim3d_records: { ...aimRecords },
      });
    }

    function playAimSound(isHit) {
      if (!aimSettings.sound) return;
      try {
        const AudioCtx = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtx) return;
        if (!aimAudioCtx) aimAudioCtx = new AudioCtx();
        if (aimAudioCtx.state === "suspended") aimAudioCtx.resume();
        const t0 = aimAudioCtx.currentTime;
        const osc = aimAudioCtx.createOscillator();
        const gain = aimAudioCtx.createGain();
        osc.connect(gain);
        gain.connect(aimAudioCtx.destination);
        if (isHit) {
          osc.type = "triangle";
          osc.frequency.setValueAtTime(920, t0);
          osc.frequency.exponentialRampToValueAtTime(520, t0 + 0.055);
          gain.gain.setValueAtTime(0.14, t0);
          gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.06);
          osc.start(t0);
          osc.stop(t0 + 0.065);
        } else {
          osc.type = "sine";
          osc.frequency.setValueAtTime(190, t0);
          osc.frequency.exponentialRampToValueAtTime(120, t0 + 0.05);
          gain.gain.setValueAtTime(0.08, t0);
          gain.gain.exponentialRampToValueAtTime(0.001, t0 + 0.055);
          osc.start(t0);
          osc.stop(t0 + 0.06);
        }
      } catch {}
    }

    function aimDurationMs() {
      return aimSettings.durationSec > 0 ? aimSettings.durationSec * 1000 : 0;
    }

    function aimDurationLabel() {
      return aimSettings.durationSec > 0 ? `${aimSettings.durationSec} с` : "∞";
    }

    function aimBallSizeLabel(pct) {
      if (pct <= 60) return `${pct}% · Микро`;
      if (pct <= 85) return `${pct}% · Малые`;
      if (pct <= 115) return `${pct}% · Стандарт`;
      return `${pct}% · Крупные`;
    }

    function getAimSpreadPreset() {
      return AIM_SPREAD_PRESETS[aimSettings.spread] || AIM_SPREAD_PRESETS.normal;
    }

    function getAimBaseAngR(mode = aimMode) {
      const base = mode === "flick1" ? 2.5 : mode === "track" ? 3.3 : 3.2;
      return Math.max(0.85, base * (aimSettings.ballSizePct / 100));
    }

    function aimHitToleranceDeg(angR) {
      return Math.min(0.25, Math.max(0.08, angR * 0.1));
    }

    let aimMode = "flick3"; // flick3 | flick1 | track
    let aimRunning = false;
    let aimRaf = null;
    let aimStartAt = 0;
    let aimLastFrameAt = 0;
    let aimTargets = []; // 3D spherical targets: { yaw, pitch, angR }
    let aimRipples = []; // { yaw, pitch, angR, hit, at }
    let aimHits = 0;
    let aimMisses = 0;
    let aimLastHitAt = 0;
    let aimTtkSum = 0;
    let aimTrackOnMs = 0;
    let aimTrackTotalMs = 0;
    let aimTrackStreakMs = 0;
    let aimTrackBestStreakMs = 0;
    let aimTrackObj = null; // { yaw, pitch, angR, vyaw, vpitch, nextChangeAt, onTarget }
    let aimFlashAt = 0;
    let aimFlashHit = true;

    // 3D FPS Camera state (degrees)
    let camYaw = 0;
    let camPitch = 0;
    let aimDegPerCount = 0.022 * 1.25;
    let aimCm360 = 41.56;
    let aimHfov = 106;
    let aimSensSeq = 0;
    let aimBaseGameId = aimGameSel.value || "cs2";
    let aimBaseSens = parseFloat(String(aimSensInput.value || "1.25").replace(",", ".")) || 1.25;

    function parseAimSens(gid, rawVal) {
      const g = gamesById[gid];
      const allowZero = Boolean(g && (g.min_sens === 0 || g.formula === "pubg_exp"));
      const parsed = parseFloat(String(rawVal ?? "").replace(",", "."));
      if (!Number.isFinite(parsed)) return allowZero ? 50 : 1.25;
      if (allowZero) return Math.max(0, parsed);
      return Math.max(0.0001, parsed);
    }

    function updateAimSensUi(gid, sensDisplay, dpi) {
      const g = gamesById[gid];
      const sensNum = parseFloat(String(sensDisplay).replace(",", ".")) || 0;
      const edpi = Math.round(sensNum * dpi * 10) / 10;
      const locked = document.pointerLockElement === aimCanvas;
      aimSensReadout.textContent =
        `${g?.short_name || gid} · Sens ${sensDisplay} @ ${dpi} DPI · cm/360°: ${aimCm360.toFixed(2)} см · eDPI: ${edpi} · ${aimDegPerCount.toFixed(4)}°/отсчёт · hFOV ${aimHfov}°`;
      aimLockChip.textContent = locked
        ? `● RAW POINTER LOCK (${aimCm360.toFixed(1)} см/360°) · ESC — выход`
        : `3D Raw Input (${aimCm360.toFixed(1)} см/360°) · Клик по арене`;
      aimLockChip.classList.toggle("is-locked", locked);
      if (!aimRunning) drawAimFrame(performance.now());
    }

    function defaultFovForGame(gid) {
      const map = {
        cs2: 106,
        valorant: 103,
        apex: 110,
        overwatch2: 103,
        fortnite: 80,
        pubg: 103,
        r6s: 90,
        warzone: 120,
        rust: 90,
        tarkov: 75,
        the_finals: 100,
        marvel_rivals: 103,
        deadlock: 100,
      };
      return map[gid] || 103;
    }

    async function recalcAimSensitivity() {
      const gid = aimGameSel.value || "cs2";
      const g = gamesById[gid];
      const sens = parseAimSens(gid, aimSensInput.value);
      const dpi = Math.max(50, Math.min(32000, parseInt(aimDpiInput.value, 10) || 800));
      aimHfov = Math.max(65, Math.min(135, parseFloat(aimFovInput.value) || 106));

      // Immediate local estimate before async bridge reply
      if (g?.yaw && Number(g.yaw) > 0 && sens > 0 && g?.formula !== "pubg_exp") {
        aimDegPerCount = Number(g.yaw) * sens;
        aimCm360 = ((360 / aimDegPerCount) / dpi) * 2.54;
      }

      const seq = ++aimSensSeq;
      try {
        const res = await api.convert({
          source_game_id: gid,
          target_game_id: gid,
          sensitivity: sens,
          source_dpi: dpi,
          target_dpi: dpi,
          source_fov: g?.fov_dependent ? aimHfov : undefined,
          target_fov: g?.fov_dependent ? aimHfov : undefined,
          record_history: false,
          persist_preferences: false,
        });
        if (disposed || seq !== aimSensSeq) return;
        if (res?.counts_per_360 > 0) {
          aimDegPerCount = 360 / Number(res.counts_per_360);
          aimCm360 = Number(res.cm_per_360);
        }
      } catch {
        // Keep local fallback
      }

      updateAimSensUi(gid, sens, dpi);
    }

    async function convertAimOnGameChange(nextGameId) {
      const fromGameId = aimBaseGameId || nextGameId;
      const fromSens = parseAimSens(fromGameId, aimBaseSens);
      const dpi = Math.max(50, Math.min(32000, parseInt(aimDpiInput.value, 10) || 800));
      aimFovInput.value = defaultFovForGame(nextGameId);
      aimHfov = Math.max(65, Math.min(135, parseFloat(aimFovInput.value) || 106));

      if (fromGameId === nextGameId) {
        aimSensInput.value = String(fromSens);
        await recalcAimSensitivity();
        return;
      }

      const seq = ++aimSensSeq;
      try {
        const res = await api.convert({
          source_game_id: fromGameId,
          target_game_id: nextGameId,
          sensitivity: fromSens,
          source_dpi: dpi,
          target_dpi: dpi,
          target_fov: gamesById[nextGameId]?.fov_dependent ? aimHfov : undefined,
          record_history: false,
          persist_preferences: false,
        });
        if (disposed || seq !== aimSensSeq) return;
        const formatted = res?.target_sensitivity_formatted ?? String(res?.target_sensitivity ?? fromSens);
        aimSensInput.value = formatted;
        if (res?.counts_per_360 > 0) {
          aimDegPerCount = 360 / Number(res.counts_per_360);
          aimCm360 = Number(res.cm_per_360);
        }
        updateAimSensUi(nextGameId, formatted, dpi);
        const fromLabel = gamesById[fromGameId]?.short_name || fromGameId;
        const toLabel = gamesById[nextGameId]?.short_name || nextGameId;
        showToast(`Сенса пересчитана: ${fromLabel} ${fromSens} → ${toLabel} ${formatted} (${aimCm360.toFixed(2)} см/360°)`);
      } catch {
        if (disposed || seq !== aimSensSeq) return;
        aimBaseGameId = nextGameId;
        aimBaseSens = parseAimSens(nextGameId, aimSensInput.value);
        await recalcAimSensitivity();
      }
    }

    function project3D(yawDeg, pitchDeg) {
      const w = aimCanvas.width;
      const h = aimCanvas.height;
      const yR = yawDeg * DEG2RAD;
      const pR = pitchDeg * DEG2RAD;
      const wx = Math.sin(yR) * Math.cos(pR);
      const wy = Math.sin(pR);
      const wz = Math.cos(yR) * Math.cos(pR);

      const cy = Math.cos(camYaw * DEG2RAD);
      const sy = Math.sin(camYaw * DEG2RAD);
      const x1 = wx * cy - wz * sy;
      const z1 = wx * sy + wz * cy;

      const cp = Math.cos(camPitch * DEG2RAD);
      const sp = Math.sin(camPitch * DEG2RAD);
      const y2 = wy * cp - z1 * sp;
      const z2 = wy * sp + z1 * cp;

      if (z2 <= 0.08) return null;
      const focal = (w / 2) / Math.tan((aimHfov * DEG2RAD) / 2);
      return {
        x: w / 2 + (x1 / z2) * focal,
        y: h / 2 - (y2 / z2) * focal,
        z: z2,
        focal,
      };
    }

    function angularDistDeg(y1, p1, y2, p2) {
      const a1 = y1 * DEG2RAD;
      const b1 = p1 * DEG2RAD;
      const a2 = y2 * DEG2RAD;
      const b2 = p2 * DEG2RAD;
      const dot =
        Math.sin(a1) * Math.cos(b1) * Math.sin(a2) * Math.cos(b2) +
        Math.sin(b1) * Math.sin(b2) +
        Math.cos(a1) * Math.cos(b1) * Math.cos(a2) * Math.cos(b2);
      return Math.acos(Math.max(-1, Math.min(1, dot))) / DEG2RAD;
    }

    function getAimRecordKey(mode) {
      const dur = aimSettings.durationSec;
      return dur === 15 ? `gameedit_aim3d_best_${mode}` : `gameedit_aim3d_best_${mode}_${dur}s`;
    }

    function readAimRecord(mode) {
      if (aimSettings.durationSec <= 0) return null;
      const key = getAimRecordKey(mode);
      const fromMap = Number(aimRecords[key]);
      if (Number.isFinite(fromMap) && fromMap > 0) return fromMap;
      try {
        const v = Number(localStorage.getItem(key));
        return Number.isFinite(v) && v > 0 ? v : null;
      } catch {
        return null;
      }
    }

    function saveAimRecord(mode, score) {
      if (aimSettings.durationSec <= 0) return false;
      const key = getAimRecordKey(mode);
      const prev = readAimRecord(mode) || 0;
      if (score > prev) {
        aimRecords[key] = score;
        try {
          localStorage.setItem(key, String(score));
        } catch {}
        persistAimResultsAndRecords();
        return true;
      }
      return false;
    }

    function formatAimTimestamp(iso) {
      if (!iso) return "";
      const d = new Date(iso);
      if (Number.isNaN(d.getTime())) return String(iso).slice(0, 16);
      const pad = (n) => String(n).padStart(2, "0");
      return `${pad(d.getDate())}.${pad(d.getMonth() + 1)} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    }

    function saveRunToHistory(run, silent = false) {
      if (!run || run.saved) return false;
      run.saved = true;
      const entry = { ...run };
      delete entry.saved;
      aimResults.unshift(entry);
      if (aimResults.length > AIM_MAX_RESULTS) aimResults = aimResults.slice(0, AIM_MAX_RESULTS);
      persistAimResultsAndRecords();
      renderAimHistory();
      if (!silent) {
        showToast(entry.isRecord ? "★ Новый рекорд! Результат сохранён" : "Результат сохранён в историю");
      }
      return true;
    }

    function renderAimHistory() {
      const listEl = root.querySelector("#aim-history-list");
      const saveLastBtn = root.querySelector("#btn-aim-save-last");
      if (saveLastBtn) {
        saveLastBtn.disabled = !(aimLastRun && !aimLastRun.saved);
      }

      // Summary metrics across all saved runs
      root.querySelector("#aim-hist-count").textContent = String(aimResults.length);
      root.querySelector("#aim-hist-last-at").textContent = aimResults.length
        ? `Последний: ${formatAimTimestamp(aimResults[0].at)}`
        : "Завершите раунд для записи";

      const flickRuns = aimResults.filter((r) => r.mode !== "track");
      const trackRuns = aimResults.filter((r) => r.mode === "track");
      if (flickRuns.length) {
        const bestScore = Math.max(...flickRuns.map((r) => Number(r.score) || 0));
        const ttks = flickRuns.map((r) => Number(r.avgTtkMs) || 0).filter((v) => v > 0);
        const bestTtk = ttks.length ? Math.min(...ttks) : 0;
        root.querySelector("#aim-hist-best-flick").textContent = String(bestScore);
        root.querySelector("#aim-hist-best-ttk").textContent = bestTtk ? `Лучший TTK: ${bestTtk} мс` : "Лучший TTK: —";
      } else {
        root.querySelector("#aim-hist-best-flick").textContent = "—";
        root.querySelector("#aim-hist-best-ttk").textContent = "Лучший TTK: —";
      }

      if (trackRuns.length) {
        const bestPct = Math.max(...trackRuns.map((r) => Number(r.score) || 0));
        const bestStreak = Math.max(...trackRuns.map((r) => Number(r.bestStreakSec) || 0));
        root.querySelector("#aim-hist-best-track").textContent = `${bestPct}%`;
        root.querySelector("#aim-hist-best-streak").textContent = `Лучшая серия: ${bestStreak.toFixed(1)} с`;
      } else {
        root.querySelector("#aim-hist-best-track").textContent = "—";
        root.querySelector("#aim-hist-best-streak").textContent = "Лучшая серия: —";
      }

      const filtered =
        aimHistoryFilter === "all"
          ? aimResults
          : aimResults.filter((r) => r.mode === aimHistoryFilter);

      if (!filtered.length) {
        listEl.innerHTML = `<div class="empty-state">Пока нет сохранённых результатов${aimHistoryFilter !== "all" ? " для этого режима" : ""} — сыграйте раунд на арене выше.</div>`;
        return;
      }

      listEl.innerHTML = filtered
        .map((r) => {
          const modeTxt = r.mode === "flick1" ? "Флики (1)" : r.mode === "track" ? "Трекинг" : "Флики (3)";
          const durTxt = r.durationSec > 0 ? `${r.durationSec}с` : `∞ (${r.elapsedSec}с)`;
          const spreadLabel = AIM_SPREAD_PRESETS[r.spread]?.label || "Стандарт";
          const gameLabel = gamesById[r.gameId]?.short_name || r.gameName || r.gameId || "CS2";
          const metricsHtml =
            r.mode === "track"
              ? `
                <span class="aim-history-score tabular">${escapeHtml(r.score)}%</span>
                <span class="tabular">На цели: <strong>${escapeHtml(r.trackOnSec)} с</strong></span>
                <span class="tabular">Серия: <strong>${escapeHtml(r.bestStreakSec)} с</strong></span>
              `
              : `
                <span class="aim-history-score tabular">${escapeHtml(r.score)}</span>
                <span class="tabular">Попаданий: <strong>${escapeHtml(r.hits)}</strong>/${escapeHtml(r.hits + r.misses)} (${escapeHtml(r.accuracy)}%)</span>
                <span class="tabular">TTK: <strong>${r.avgTtkMs ? `${escapeHtml(r.avgTtkMs)} мс` : "—"}</strong></span>
                <span class="tabular">${escapeHtml(r.cps)}/с</span>
              `;
          return `
            <div class="aim-history-row ${r.isRecord ? "is-record" : ""}">
              <div>
                <div class="aim-history-top">
                  <span>${escapeHtml(modeTxt)} · ${escapeHtml(durTxt)} · Шары ${escapeHtml(r.ballSizePct)}% · ${escapeHtml(spreadLabel)}</span>
                  ${r.isRecord ? `<span class="aim-badge-record">★ РЕКОРД</span>` : ""}
                </div>
                <div class="aim-history-sub tabular">
                  ${escapeHtml(gameLabel)} · Sens ${escapeHtml(r.sensitivity)} @ ${escapeHtml(r.dpi)} DPI (${escapeHtml(r.cm360)} см/360°) · ${escapeHtml(formatAimTimestamp(r.at))}
                </div>
              </div>
              <div class="aim-history-metrics">${metricsHtml}</div>
              <div class="aim-history-actions">
                <button type="button" class="btn btn-ghost btn-sm" data-aim-apply-run="${escapeHtml(r.id)}" title="Подставить игру, сенсу и DPI из этого раунда">Взять сенсу</button>
                <button type="button" class="btn btn-ghost btn-sm" data-aim-del-run="${escapeHtml(r.id)}" title="Удалить запись">✕</button>
              </div>
            </div>
          `;
        })
        .join("");

      listEl.querySelectorAll("[data-aim-apply-run]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const run = aimResults.find((x) => x.id === btn.dataset.aimApplyRun);
          if (!run) return;
          if (gamesById[run.gameId]) aimGameSel.value = run.gameId;
          aimSensInput.value = String(run.sensitivity);
          aimDpiInput.value = String(run.dpi);
          if (run.fov) aimFovInput.value = String(run.fov);
          aimBaseGameId = aimGameSel.value || "cs2";
          aimBaseSens = parseAimSens(aimBaseGameId, aimSensInput.value);
          recalcAimSensitivity();
          showToast(`Загружена сенса из раунда: ${gamesById[run.gameId]?.short_name || run.gameId} ${run.sensitivity} @ ${run.dpi} DPI`);
        });
      });

      listEl.querySelectorAll("[data-aim-del-run]").forEach((btn) => {
        btn.addEventListener("click", () => {
          aimResults = aimResults.filter((x) => x.id !== btn.dataset.aimDelRun);
          persistAimResultsAndRecords();
          renderAimHistory();
          showToast("Запись удалена");
        });
      });
    }

    function aimModeLabel(mode) {
      if (mode === "flick1") return "Точные флики (1 цель)";
      if (mode === "track") return "Трекинг (AD-стрейф)";
      return "Флики (3 цели)";
    }

    function aimRankLabel(score, mode) {
      if (mode === "track") {
        if (score >= 80) return "Ранг: Киберспорт (PRO)";
        if (score >= 64) return "Ранг: Высокий";
        if (score >= 46) return "Ранг: Уверенный";
        return "Ранг: Разминка";
      }
      const durScale = aimSettings.durationSec > 0 ? aimSettings.durationSec / 15 : 1;
      const norm = score / Math.max(1, durScale);
      if (norm >= 3200) return "Ранг: Global / Radiant";
      if (norm >= 2200) return "Ранг: Высокий";
      if (norm >= 1300) return "Ранг: Хороший";
      return "Ранг: Разминка";
    }

    function spawnFlickTarget(existing) {
      const angR = getAimBaseAngR(aimMode);
      const sp = getAimSpreadPreset();
      for (let attempt = 0; attempt < 50; attempt++) {
        const yaw = (Math.random() * 2 - 1) * sp.maxYaw;
        const pitch = (Math.random() * 2 - 1) * sp.maxPitch;
        const overlaps = existing.some((t) => angularDistDeg(t.yaw, t.pitch, yaw, pitch) < (t.angR + angR) * 1.65);
        if (!overlaps) {
          return { yaw, pitch, angR, spawnedAt: performance.now() };
        }
      }
      return { yaw: 0, pitch: 0, angR, spawnedAt: performance.now() };
    }

    function resetTrackTarget() {
      const sp = getAimSpreadPreset();
      aimTrackObj = {
        yaw: 0,
        pitch: 0,
        angR: getAimBaseAngR("track"),
        vyaw: 16 * sp.trackSpeed,
        vpitch: 4.5 * sp.trackSpeed,
        nextChangeAt: performance.now() + 450 + Math.random() * 600,
        onTarget: false,
      };
    }

    function updateAimRecordBadge() {
      if (aimSettings.durationSec <= 0) {
        root.querySelector("#aim-record").textContent = "Свободная тренировка (ESC — итог)";
        return;
      }
      const rec = readAimRecord(aimMode);
      root.querySelector("#aim-record").textContent = rec
        ? aimMode === "track"
          ? `Рекорд (${aimSettings.durationSec}с): ${rec}%`
          : `Рекорд (${aimSettings.durationSec}с): ${rec}`
        : `Рекорд (${aimSettings.durationSec}с): —`;
    }

    function updateAimHud(displayMs, elapsedMs = 0) {
      const isInf = aimSettings.durationSec <= 0;
      if (aimTimerLabel) {
        aimTimerLabel.textContent = isInf ? "Прошло времени" : "Осталось времени";
      }
      root.querySelector("#aim-timer").textContent = `${(Math.max(0, displayMs) / 1000).toFixed(1)} с`;
      if (aimMode === "track") {
        const pct = aimTrackTotalMs > 0 ? Math.round((aimTrackOnMs / aimTrackTotalMs) * 100) : 0;
        root.querySelector("#aim-m1-label").textContent = "Время на цели";
        root.querySelector("#aim-m1-val").textContent = `${(aimTrackOnMs / 1000).toFixed(1)} с`;
        root.querySelector("#aim-m1-sub").textContent = `Лучшая серия: ${(aimTrackBestStreakMs / 1000).toFixed(1)} с`;
        root.querySelector("#aim-m2-label").textContent = "Точность трекинга";
        root.querySelector("#aim-m2-val").textContent = `${pct}%`;
        root.querySelector("#aim-m2-sub").textContent = aimTrackObj?.onTarget ? "● Прицел на цели" : "○ Вне цели";
        root.querySelector("#aim-score").textContent = `${pct}%`;
        root.querySelector("#aim-rank").textContent = aimRunning ? "Удерживайте прицел на сфере" : aimRankLabel(pct, "track");
      } else {
        const total = aimHits + aimMisses;
        const acc = total > 0 ? Math.round((aimHits / total) * 100) : 100;
        const avgTtk = aimHits > 0 ? Math.round(aimTtkSum / aimHits) : 0;
        const score = Math.max(0, Math.round(aimHits * 100 * (acc / 100) - aimMisses * 25));
        const activeElapsedSec = Math.max(0.5, (isInf ? displayMs : elapsedMs) / 1000);
        root.querySelector("#aim-m1-label").textContent = "Попаданий";
        root.querySelector("#aim-m1-val").textContent = String(aimHits);
        root.querySelector("#aim-m1-sub").textContent = `Промахов: ${aimMisses}`;
        root.querySelector("#aim-m2-label").textContent = "Точность";
        root.querySelector("#aim-m2-val").textContent = total > 0 ? `${acc}%` : "—";
        root.querySelector("#aim-m2-sub").textContent = avgTtk > 0 ? `Средний TTK: ${avgTtk} мс` : "Средний TTK: —";
        root.querySelector("#aim-score").textContent = String(score);
        root.querySelector("#aim-rank").textContent = aimRunning
          ? `${(aimHits / activeElapsedSec).toFixed(2)} целей/с`
          : isInf
            ? `${(aimHits / activeElapsedSec).toFixed(2)} целей/с`
            : aimRankLabel(score, aimMode);
      }
    }

    function drawCenterCrosshair(now) {
      const w = aimCanvas.width;
      const h = aimCanvas.height;
      const cx = w / 2;
      const cy = h / 2;
      const ch = store.crosshairSettings || {};
      const custom = String(ch.customColor || "").trim();
      const baseColor = /^#[0-9a-fA-F]{6}$/.test(custom) ? custom : SWATCH_HEX[ch.colorIdx] || SWATCH_HEX[0];
      const recentlyFlashed = now - aimFlashAt < 110;
      const color = recentlyFlashed ? (aimFlashHit ? "#4ade80" : "#f87171") : baseColor;

      const scale = 1.6;
      const len = Math.max(0, Number(ch.length ?? 4)) * scale;
      const thick = Math.max(1.2, Number(ch.thickness ?? 1) * scale);
      const gap = Math.max(1, (Number(ch.gap ?? -2) + 3.5) * scale);
      const outline = Boolean(ch.outline ?? true);

      aimCtx.save();
      aimCtx.globalAlpha = Math.max(0.3, Math.min(1, Number(ch.alpha ?? 255) / 255));
      const drawArm = (x, y, rw, rh) => {
        if (outline) {
          aimCtx.fillStyle = "rgba(0,0,0,0.9)";
          aimCtx.fillRect(x - 1, y - 1, rw + 2, rh + 2);
        }
        aimCtx.fillStyle = color;
        aimCtx.fillRect(x, y, rw, rh);
      };
      if (len > 0.4) {
        drawArm(cx - gap - len, cy - thick / 2, len, thick);
        drawArm(cx + gap, cy - thick / 2, len, thick);
        drawArm(cx - thick / 2, cy + gap, thick, len);
        if (!ch.tStyle) drawArm(cx - thick / 2, cy - gap - len, thick, len);
      }
      if (ch.dot || len <= 0.4) {
        const ds = Math.max(2.2, (Number(ch.dotSize) || Number(ch.thickness) || 1.2) * scale);
        drawArm(cx - ds / 2, cy - ds / 2, ds, ds);
      }
      aimCtx.restore();
    }

    let cachedAimBgGrad = null;
    let cachedAimBgH = 0;

    function drawAimFrame(now) {
      const w = aimCanvas.width;
      const h = aimCanvas.height;
      const accent = cachedAccentColor;

      // Sky-to-floor subtle 3D room gradient (cached per canvas height)
      if (!cachedAimBgGrad || cachedAimBgH !== h) {
        cachedAimBgGrad = aimCtx.createLinearGradient(0, 0, 0, h);
        cachedAimBgGrad.addColorStop(0, "#090f1d");
        cachedAimBgGrad.addColorStop(0.5, "#0f172a");
        cachedAimBgGrad.addColorStop(1, "#080c16");
        cachedAimBgH = h;
      }
      aimCtx.fillStyle = cachedAimBgGrad;
      aimCtx.fillRect(0, 0, w, h);

      // 3D spherical grid (pans and tilts smoothly with camera yaw/pitch!)
      aimCtx.lineWidth = 1;
      for (let yaw = -90; yaw <= 90; yaw += 10) {
        aimCtx.strokeStyle = yaw === 0 ? "rgba(56, 189, 248, 0.22)" : "rgba(148, 163, 184, 0.11)";
        aimCtx.beginPath();
        let started = false;
        for (let pitch = -40; pitch <= 40; pitch += 5) {
          const p = project3D(yaw, pitch);
          if (!p) {
            started = false;
            continue;
          }
          if (!started) {
            aimCtx.moveTo(p.x, p.y);
            started = true;
          } else {
            aimCtx.lineTo(p.x, p.y);
          }
        }
        aimCtx.stroke();
      }
      for (let pitch = -40; pitch <= 40; pitch += 10) {
        aimCtx.strokeStyle = pitch === 0 ? "rgba(56, 189, 248, 0.22)" : "rgba(148, 163, 184, 0.11)";
        aimCtx.beginPath();
        let started = false;
        for (let yaw = -90; yaw <= 90; yaw += 5) {
          const p = project3D(yaw, pitch);
          if (!p) {
            started = false;
            continue;
          }
          if (!started) {
            aimCtx.moveTo(p.x, p.y);
            started = true;
          } else {
            aimCtx.lineTo(p.x, p.y);
          }
        }
        aimCtx.stroke();
      }

      // Shooting range boundary frame (adapts to selected spread zone)
      const sp = getAimSpreadPreset();
      const corners = [
        project3D(-sp.frameYaw, sp.framePitch),
        project3D(sp.frameYaw, sp.framePitch),
        project3D(sp.frameYaw, -sp.framePitch),
        project3D(-sp.frameYaw, -sp.framePitch),
      ];
      if (corners.every(Boolean)) {
        aimCtx.strokeStyle = "rgba(56, 189, 248, 0.30)";
        aimCtx.lineWidth = 1.5;
        aimCtx.beginPath();
        aimCtx.moveTo(corners[0].x, corners[0].y);
        for (let i = 1; i < 4; i++) aimCtx.lineTo(corners[i].x, corners[i].y);
        aimCtx.closePath();
        aimCtx.stroke();
      }

      // Render 3D targets (or live size/color preview when idle)
      const pal = AIM_TARGET_PALETTES[aimSettings.color] || AIM_TARGET_PALETTES.accent;
      const drawSphere = (t, isTrack = false) => {
        const p = project3D(t.yaw, t.pitch);
        if (!p) return;
        const r = Math.max(3, (Math.tan(t.angR * DEG2RAD) / p.z) * p.focal);
        const grad = aimCtx.createRadialGradient(p.x - r * 0.28, p.y - r * 0.28, r * 0.12, p.x, p.y, r);
        if (isTrack && t.onTarget) {
          if (aimSettings.color === "green") {
            grad.addColorStop(0, "#ecfeff");
            grad.addColorStop(0.55, "#22d3ee");
            grad.addColorStop(1, "#0e7490");
          } else {
            grad.addColorStop(0, "#bbf7d0");
            grad.addColorStop(0.55, "#22c55e");
            grad.addColorStop(1, "#15803d");
          }
        } else {
          grad.addColorStop(0, pal.hi);
          grad.addColorStop(0.45, pal.mid || accent);
          grad.addColorStop(1, pal.lo);
        }
        aimCtx.beginPath();
        aimCtx.arc(p.x, p.y, r, 0, Math.PI * 2);
        aimCtx.fillStyle = grad;
        aimCtx.fill();
        aimCtx.lineWidth = r < 7 ? 1.3 : 2;
        aimCtx.strokeStyle =
          isTrack && t.onTarget
            ? aimSettings.color === "green"
              ? "#67e8f9"
              : "#4ade80"
            : pal.ring;
        aimCtx.stroke();
      };

      if (aimMode === "track" && aimTrackObj) {
        drawSphere(aimTrackObj, true);
      } else if (aimTargets.length) {
        for (const t of aimTargets) {
          drawSphere(t, false);
        }
      } else if (!aimRunning) {
        const previewR = getAimBaseAngR(aimMode);
        const previewCoords =
          aimMode === "flick3"
            ? [
                { yaw: -sp.maxYaw * 0.55, pitch: sp.maxPitch * 0.4, angR: previewR },
                { yaw: 0, pitch: 0, angR: previewR },
                { yaw: sp.maxYaw * 0.55, pitch: -sp.maxPitch * 0.35, angR: previewR },
              ]
            : [{ yaw: 0, pitch: 0, angR: previewR }];
        for (const pt of previewCoords) drawSphere(pt, aimMode === "track");
      }

      // 3D hit / miss ripples
      aimRipples = aimRipples.filter((rp) => now - rp.at < 320);
      for (const rp of aimRipples) {
        const proj = project3D(rp.yaw, rp.pitch);
        if (!proj) continue;
        const frac = (now - rp.at) / 320;
        const baseR = Math.max(8, (Math.tan(rp.angR * DEG2RAD) / proj.z) * proj.focal);
        aimCtx.beginPath();
        aimCtx.arc(proj.x, proj.y, baseR * (0.7 + frac * 1.1), 0, Math.PI * 2);
        aimCtx.strokeStyle = rp.hit
          ? `rgba(74, 222, 128, ${1 - frac})`
          : `rgba(248, 113, 113, ${1 - frac})`;
        aimCtx.lineWidth = 2.4;
        aimCtx.stroke();
      }

      // Draw user's own crosshair dead-center!
      drawCenterCrosshair(now);
    }

    function requestAimPointerLock() {
      if (typeof aimCanvas.requestPointerLock !== "function") return;
      try {
        const res = aimCanvas.requestPointerLock({ unadjustedMovement: true });
        if (res && typeof res.catch === "function") {
          res.catch(() => {
            try {
              aimCanvas.requestPointerLock();
            } catch {}
          });
        }
      } catch {
        try {
          aimCanvas.requestPointerLock();
        } catch {}
      }
    }

    function releaseAimPointerLock() {
      if (document.pointerLockElement === aimCanvas && typeof document.exitPointerLock === "function") {
        try {
          document.exitPointerLock();
        } catch {}
      }
    }

    function stopAimTest(showSummary = true, reason = "") {
      const elapsedMs = aimStartAt > 0 ? Math.max(0, performance.now() - aimStartAt) : 0;
      const isInf = aimSettings.durationSec <= 0;
      aimRunning = false;
      if (aimRaf) {
        cancelAnimationFrame(aimRaf);
        aimRaf = null;
      }
      releaseAimPointerLock();
      updateAimHud(isInf ? elapsedMs : 0, elapsedMs);
      if (showSummary) {
        let finalScore = 0;
        let isNew = false;
        const gid = aimGameSel.value || "cs2";
        const sensDisplay = String(aimSensInput.value || "").trim() || String(parseAimSens(gid, aimSensInput.value));
        const dpiVal = Math.max(50, Math.min(32000, parseInt(aimDpiInput.value, 10) || 800));
        const elapsedSec = Math.round((elapsedMs / 1000) * 10) / 10;
        const hasActivity = aimMode === "track" ? aimTrackTotalMs >= 1500 : aimHits + aimMisses > 0;
        let runRecord = null;

        if (aimMode === "track") {
          finalScore = aimTrackTotalMs > 0 ? Math.round((aimTrackOnMs / aimTrackTotalMs) * 100) : 0;
          isNew = (!reason || isInf) && hasActivity && saveAimRecord(aimMode, finalScore);
          aimOvTitle.textContent = reason && !isInf
            ? `${reason} · Трекинг: ${finalScore}%`
            : `Трекинг: ${finalScore}% на цели${isNew ? " · НОВЫЙ РЕКОРД!" : ""}`;
          aimOvSub.textContent = `${aimRankLabel(finalScore, "track")} · Размер ${aimSettings.ballSizePct}% · ${aimCm360.toFixed(1)} см/360° · Кликните для повтора`;
          if (hasActivity) {
            runRecord = {
              id: `aim_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
              at: new Date().toISOString(),
              mode: "track",
              durationSec: aimSettings.durationSec,
              elapsedSec,
              ballSizePct: aimSettings.ballSizePct,
              spread: aimSettings.spread,
              gameId: gid,
              gameName: gamesById[gid]?.short_name || gid,
              sensitivity: sensDisplay,
              dpi: dpiVal,
              fov: aimHfov,
              cm360: Number(aimCm360.toFixed(2)),
              score: finalScore,
              trackOnSec: Number((aimTrackOnMs / 1000).toFixed(1)),
              bestStreakSec: Number((aimTrackBestStreakMs / 1000).toFixed(1)),
              isRecord: isNew,
              saved: false,
            };
          }
        } else {
          const total = aimHits + aimMisses;
          const acc = total > 0 ? Math.round((aimHits / total) * 100) : 0;
          const avgTtk = aimHits > 0 ? Math.round(aimTtkSum / aimHits) : 0;
          finalScore = Math.max(0, Math.round(aimHits * 100 * (acc / 100) - aimMisses * 25));
          isNew = !reason && hasActivity && saveAimRecord(aimMode, finalScore);
          const cps = (aimHits / Math.max(0.5, elapsedMs / 1000)).toFixed(2);
          aimOvTitle.textContent = isInf
            ? `Тренировка (${(elapsedMs / 1000).toFixed(1)}с) · ${aimHits} попаданий`
            : reason
              ? `${reason} · Счёт: ${finalScore}`
              : `Счёт: ${finalScore}${isNew ? " · НОВЫЙ РЕКОРД!" : ""}`;
          aimOvSub.textContent = `Попаданий: ${aimHits} (${cps}/с) · Точность: ${acc}% · TTK: ${avgTtk || "—"} мс · Размер ${aimSettings.ballSizePct}% · ${aimCm360.toFixed(1)} см/360°`;
          if (hasActivity) {
            runRecord = {
              id: `aim_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
              at: new Date().toISOString(),
              mode: aimMode,
              durationSec: aimSettings.durationSec,
              elapsedSec,
              ballSizePct: aimSettings.ballSizePct,
              spread: aimSettings.spread,
              gameId: gid,
              gameName: gamesById[gid]?.short_name || gid,
              sensitivity: sensDisplay,
              dpi: dpiVal,
              fov: aimHfov,
              cm360: Number(aimCm360.toFixed(2)),
              score: finalScore,
              hits: aimHits,
              misses: aimMisses,
              accuracy: acc,
              avgTtkMs: avgTtk,
              cps: Number(cps),
              isRecord: isNew,
              saved: false,
            };
          }
        }

        aimLastRun = runRecord;
        if (runRecord && (!reason || isInf)) {
          saveRunToHistory(runRecord, false);
        } else {
          renderAimHistory();
        }
        updateAimRecordBadge();
        aimOverlay.classList.remove("hidden");
      }
    }

    function aimLoop(now) {
      if (!aimRunning || disposed) return;
      const dtSec = Math.min(0.05, Math.max(0.001, (now - aimLastFrameAt) / 1000));
      const dtMs = dtSec * 1000;
      aimLastFrameAt = now;
      const elapsed = now - aimStartAt;
      const durMs = aimDurationMs();
      const isInf = durMs <= 0;
      const remaining = isInf ? elapsed : durMs - elapsed;

      if (aimMode === "track" && aimTrackObj) {
        const t = aimTrackObj;
        const sp = getAimSpreadPreset();
        if (now >= t.nextChangeAt) {
          t.vyaw =
            (Math.random() < 0.72 ? -Math.sign(t.vyaw || 1) : Math.sign(t.vyaw || 1)) *
            (13 + Math.random() * 16) *
            sp.trackSpeed;
          t.vpitch = (Math.random() - 0.5) * 10 * sp.trackSpeed;
          t.nextChangeAt = now + (380 + Math.random() * 650) / Math.max(0.7, sp.trackSpeed);
        }
        t.yaw += t.vyaw * dtSec;
        t.pitch += t.vpitch * dtSec;
        if (t.yaw < -sp.maxYaw) {
          t.yaw = -sp.maxYaw;
          t.vyaw = Math.abs(t.vyaw);
        } else if (t.yaw > sp.maxYaw) {
          t.yaw = sp.maxYaw;
          t.vyaw = -Math.abs(t.vyaw);
        }
        if (t.pitch < -sp.maxPitch) {
          t.pitch = -sp.maxPitch;
          t.vpitch = Math.abs(t.vpitch);
        } else if (t.pitch > sp.maxPitch) {
          t.pitch = sp.maxPitch;
          t.vpitch = -Math.abs(t.vpitch);
        }
        t.onTarget = angularDistDeg(camYaw, camPitch, t.yaw, t.pitch) <= t.angR + aimHitToleranceDeg(t.angR) + 0.1;
        aimTrackTotalMs += dtMs;
        if (t.onTarget) {
          aimTrackOnMs += dtMs;
          aimTrackStreakMs += dtMs;
          if (aimTrackStreakMs > aimTrackBestStreakMs) aimTrackBestStreakMs = aimTrackStreakMs;
        } else {
          aimTrackStreakMs = 0;
        }
      }

      drawAimFrame(now);
      updateAimHud(remaining, elapsed);

      if (!isInf && remaining <= 0) {
        stopAimTest(true);
        return;
      }
      aimRaf = requestAnimationFrame(aimLoop);
    }

    function startAimTest() {
      aimRunning = true;
      camYaw = 0;
      camPitch = 0;
      aimStartAt = performance.now();
      aimLastFrameAt = aimStartAt;
      aimLastHitAt = aimStartAt;
      aimHits = 0;
      aimMisses = 0;
      aimTtkSum = 0;
      aimTrackOnMs = 0;
      aimTrackTotalMs = 0;
      aimTrackStreakMs = 0;
      aimTrackBestStreakMs = 0;
      aimRipples = [];
      aimTargets = [];
      if (aimMode === "track") {
        resetTrackTarget();
      } else {
        const count = aimMode === "flick1" ? 1 : 3;
        for (let i = 0; i < count; i++) {
          aimTargets.push(spawnFlickTarget(aimTargets));
        }
      }
      aimOverlay.classList.add("hidden");
      updateAimRecordBadge();
      requestAimPointerLock();
      if (aimRaf) cancelAnimationFrame(aimRaf);
      aimRaf = requestAnimationFrame(aimLoop);
    }

    const onAimDocMouseMove = (ev) => {
      if (!aimRunning || disposed) return;
      if (document.pointerLockElement !== aimCanvas) return;
      const dx = Number(ev.movementX || 0);
      const dy = Number(ev.movementY || 0);
      if (Math.abs(dx) > 2500 || Math.abs(dy) > 2500) return; // guard against pointer-lock warp glitch
      camYaw = Math.max(-85, Math.min(85, camYaw + dx * aimDegPerCount));
      const ySign = aimSettings.invertY ? 1 : -1;
      camPitch = Math.max(-45, Math.min(45, camPitch + ySign * dy * aimDegPerCount));
    };

    const onAimPointerLockChange = () => {
      if (disposed) return;
      const locked = document.pointerLockElement === aimCanvas;
      aimLockChip.textContent = locked
        ? `● RAW POINTER LOCK (${aimCm360.toFixed(1)} см/360°) · ESC — выход`
        : `3D Raw Input (${aimCm360.toFixed(1)} см/360°) · Клик по арене`;
      aimLockChip.classList.toggle("is-locked", locked);
      if (!locked && aimRunning) {
        stopAimTest(true, "Выход по ESC");
      }
    };

    document.addEventListener("mousemove", onAimDocMouseMove);
    document.addEventListener("pointerlockchange", onAimPointerLockChange);

    aimCanvas.addEventListener("contextmenu", (ev) => ev.preventDefault());
    aimCanvas.addEventListener("mousedown", (ev) => {
      if (ev.button !== 0) return;
      ev.preventDefault();
      if (!aimRunning) {
        startAimTest();
        return;
      }
      if (document.pointerLockElement !== aimCanvas) {
        requestAimPointerLock();
        return;
      }
      if (aimMode === "track") return;

      const now = performance.now();
      let hitIdx = -1;
      let bestDist = Infinity;
      for (let i = 0; i < aimTargets.length; i++) {
        const t = aimTargets[i];
        const d = angularDistDeg(camYaw, camPitch, t.yaw, t.pitch);
        if (d <= t.angR + aimHitToleranceDeg(t.angR) && d < bestDist) {
          bestDist = d;
          hitIdx = i;
        }
      }
      if (hitIdx >= 0) {
        const t = aimTargets[hitIdx];
        aimHits += 1;
        aimTtkSum += Math.max(40, now - aimLastHitAt);
        aimLastHitAt = now;
        aimFlashAt = now;
        aimFlashHit = true;
        playAimSound(true);
        aimRipples.push({ yaw: t.yaw, pitch: t.pitch, angR: t.angR, hit: true, at: now });
        aimTargets.splice(hitIdx, 1);
        aimTargets.push(spawnFlickTarget(aimTargets));
      } else {
        aimMisses += 1;
        aimFlashAt = now;
        aimFlashHit = false;
        playAimSound(false);
        aimRipples.push({ yaw: camYaw, pitch: camPitch, angR: Math.max(0.8, getAimBaseAngR() * 0.45), hit: false, at: now });
      }
    });

    aimOverlay.addEventListener("click", startAimTest);
    root.querySelector("#btn-aim-start").addEventListener("click", startAimTest);

    let aimSensTimer = null;
    function scheduleAimSensRecalc() {
      if (aimSensTimer) clearTimeout(aimSensTimer);
      aimSensTimer = setTimeout(() => {
        aimSensTimer = null;
        if (!disposed) recalcAimSensitivity();
      }, 140);
    }

    aimGameSel.addEventListener("change", () => {
      convertAimOnGameChange(aimGameSel.value || "cs2");
    });
    aimSensInput.addEventListener("input", () => {
      aimBaseGameId = aimGameSel.value || "cs2";
      aimBaseSens = parseAimSens(aimBaseGameId, aimSensInput.value);
      scheduleAimSensRecalc();
    });
    [aimDpiInput, aimFovInput].forEach((el) => el.addEventListener("input", scheduleAimSensRecalc));

    root.querySelector("#btn-aim-sync-from-conv").addEventListener("click", () => {
      const gid = store.currentAim?.gameId || store.preferences?.last_source_game || "cs2";
      if (gamesById[gid]) aimGameSel.value = gid;
      aimSensInput.value = store.currentAim?.sensitivity ?? store.preferences?.last_sensitivity ?? 1.25;
      aimDpiInput.value = store.currentAim?.dpi ?? store.preferences?.last_source_dpi ?? 800;
      aimFovInput.value = defaultFovForGame(aimGameSel.value);
      aimBaseGameId = aimGameSel.value || "cs2";
      aimBaseSens = parseAimSens(aimBaseGameId, aimSensInput.value);
      recalcAimSensitivity();
      showToast("Игра, сенса и DPI подтянуты из Конвертера");
    });

    root.querySelector("#btn-aim-apply-to-conv").addEventListener("click", () => {
      const gid = aimGameSel.value || "cs2";
      const g = gamesById[gid];
      const allowZero = Boolean(g && (g.min_sens === 0 || g.formula === "pubg_exp"));
      const sens = parseFloat(String(aimSensInput.value).replace(",", "."));
      const dpi = parseInt(aimDpiInput.value, 10) || 800;
      if (!Number.isFinite(sens) || (allowZero ? sens < 0 : sens <= 0)) return;
      showToast(`Сенса ${sens} (${g?.short_name || gid}) отправлена в Конвертер`);
      navigate("converter", { sourceGameId: gid, sensitivity: sens, dpi });
    });

    function syncAimSettingsUi() {
      aimDurationSel.value = String(aimSettings.durationSec);
      aimBallSizeInput.value = String(aimSettings.ballSizePct);
      aimBallSizeVal.textContent = aimBallSizeLabel(aimSettings.ballSizePct);
      aimSpreadSel.value = aimSettings.spread;
      aimSoundToggle.checked = Boolean(aimSettings.sound);
      aimInvertYToggle.checked = Boolean(aimSettings.invertY);
      root.querySelectorAll("#aim-color-swatches .aim-color-dot").forEach((b) =>
        b.classList.toggle("active", b.dataset.aimColor === aimSettings.color)
      );
      aimStartBtn.textContent = `Старт 3D (${aimDurationLabel()})`;
      if (!aimRunning) {
        aimOvTitle.textContent = "Нажмите на арену, чтобы захватить мышь (3D FPS)";
        aimOvSub.textContent = `Режим: ${aimModeLabel(aimMode)} · ${aimDurationLabel()} · Шары: ${aimSettings.ballSizePct}% · Зона: ${getAimSpreadPreset().label}`;
        updateAimRecordBadge();
        updateAimHud(aimDurationMs(), 0);
        drawAimFrame(performance.now());
      }
    }

    aimDurationSel.addEventListener("change", () => {
      aimSettings.durationSec = Number(aimDurationSel.value);
      saveAimSettings();
      if (aimRunning) stopAimTest(false);
      syncAimSettingsUi();
    });

    aimBallSizeInput.addEventListener("input", () => {
      aimSettings.ballSizePct = Number(aimBallSizeInput.value) || 100;
      if (!aimRunning) {
        camYaw = 0;
        camPitch = 0;
        aimTargets = [];
        aimTrackObj = null;
      }
      syncAimSettingsUi();
    });
    aimBallSizeInput.addEventListener("change", () => {
      aimSettings.ballSizePct = Number(aimBallSizeInput.value) || 100;
      saveAimSettings();
    });

    aimSpreadSel.addEventListener("change", () => {
      aimSettings.spread = aimSpreadSel.value;
      saveAimSettings();
      if (!aimRunning) {
        camYaw = 0;
        camPitch = 0;
        aimTargets = [];
        aimTrackObj = null;
      }
      syncAimSettingsUi();
    });

    root.querySelectorAll("#aim-color-swatches .aim-color-dot").forEach((btn) => {
      btn.addEventListener("click", () => {
        aimSettings.color = btn.dataset.aimColor || "accent";
        saveAimSettings();
        syncAimSettingsUi();
      });
    });

    aimSoundToggle.addEventListener("change", () => {
      aimSettings.sound = Boolean(aimSoundToggle.checked);
      saveAimSettings();
      if (aimSettings.sound) playAimSound(true);
    });

    aimInvertYToggle.addEventListener("change", () => {
      aimSettings.invertY = Boolean(aimInvertYToggle.checked);
      saveAimSettings();
    });

    root.querySelectorAll("#aim-mode-pills .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        aimMode = btn.dataset.aimMode;
        root.querySelectorAll("#aim-mode-pills .pill-btn").forEach((b) =>
          b.classList.toggle("active", b === btn)
        );
        if (aimRunning) stopAimTest(false);
        aimTargets = [];
        aimTrackObj = null;
        aimOverlay.classList.remove("hidden");
        syncAimSettingsUi();
      });
    });
    root.querySelector("#btn-aim-goto-psa")?.addEventListener("click", () => {
      navigate("converter", { tab: "psa" });
    });

    root.querySelectorAll("#aim-history-filter .pill-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        aimHistoryFilter = btn.dataset.aimFilter || "all";
        root.querySelectorAll("#aim-history-filter .pill-btn").forEach((b) =>
          b.classList.toggle("active", b === btn)
        );
        renderAimHistory();
      });
    });

    root.querySelector("#btn-aim-save-last")?.addEventListener("click", () => {
      if (!aimLastRun || aimLastRun.saved) return;
      saveRunToHistory(aimLastRun, false);
    });

    root.querySelector("#btn-aim-export-history")?.addEventListener("click", async () => {
      if (!aimResults.length) {
        showToast("История результатов пока пуста");
        return;
      }
      const payload = JSON.stringify(
        { exported_at: new Date().toISOString(), app: "GameEdit 3D Aim Mini-Test", records: aimRecords, results: aimResults },
        null,
        2
      );
      try {
        const res = await api.saveTextFile("gameedit_aim_results.json", payload);
        if (res?.saved) showToast(`Результаты экспортированы: ${res.path}`);
      } catch (err) {
        showToast(err.message || "Не удалось сохранить файл");
      }
    });

    root.querySelector("#btn-aim-clear-history")?.addEventListener("click", () => {
      if (!aimResults.length) return;
      aimResults = [];
      persistAimResultsAndRecords();
      renderAimHistory();
      showToast("История результатов очищена");
    });

    aimFovInput.value = defaultFovForGame(aimGameSel.value);
    syncAimSettingsUi();
    renderAimHistory();
    recalcAimSensitivity();

    // =========================================================================
    // 2. SWITCH DOUBLE-CLICK TESTER
    // =========================================================================
    const swPad = root.querySelector("#ml-switch-pad");
    const swLog = root.querySelector("#ml-sw-log");
    const swStats = {
      0: { label: "ЛКМ", count: 0, doubles: 0, lastAt: 0, cntEl: "#ml-sw-l-cnt", dblEl: "#ml-sw-l-dbl" },
      2: { label: "ПКМ", count: 0, doubles: 0, lastAt: 0, cntEl: "#ml-sw-r-cnt", dblEl: "#ml-sw-r-dbl" },
      1: { label: "СКМ", count: 0, doubles: 0, lastAt: 0, cntEl: "#ml-sw-m-cnt", dblEl: "#ml-sw-m-dbl" },
    };
    let swLogRows = [];

    function renderSwitchStats() {
      Object.values(swStats).forEach((s) => {
        root.querySelector(s.cntEl).textContent = String(s.count);
        const dblEl = root.querySelector(s.dblEl);
        dblEl.textContent = `Дабл-кликов: ${s.doubles}`;
        dblEl.style.color = s.doubles > 0 ? "#f87171" : "";
      });
      swLog.innerHTML = swLogRows.length
        ? swLogRows
            .slice(0, 8)
            .map(
              (r) => `<div class="ml-log-row ${r.bounce ? "is-bounce" : ""}">
                <span><strong>${escapeHtml(r.label)}</strong> · клик #${r.num}</span>
                <span class="tabular">${r.dt !== null ? `${r.dt} мс` : "первый клик"}${r.bounce ? " · ⚠ ДАБЛ-КЛИК!" : " · OK"}</span>
              </div>`
            )
            .join("")
        : `<div class="empty-state">Лог кликов появится после нажатий в зоне выше</div>`;
    }

    swPad.addEventListener("contextmenu", (e) => e.preventDefault());
    swPad.addEventListener("mousedown", (e) => {
      e.preventDefault();
      const s = swStats[e.button];
      if (!s) return;
      const now = performance.now();
      const threshold = Math.max(20, Math.min(200, Number(root.querySelector("#ml-bounce-ms").value) || 80));
      const dt = s.lastAt > 0 ? Math.round(now - s.lastAt) : null;
      s.lastAt = now;
      s.count += 1;
      const isBounce = dt !== null && dt < threshold;
      if (isBounce) s.doubles += 1;

      swLogRows.unshift({ label: s.label, num: s.count, dt, bounce: isBounce });
      if (swLogRows.length > 20) swLogRows.pop();

      const statusEl = root.querySelector("#ml-switch-status");
      const lastEl = root.querySelector("#ml-switch-last");
      if (isBounce) {
        swPad.classList.add("is-bounce");
        statusEl.textContent = `⚠ Зафиксирован дабл-клик ${s.label} (${dt} мс < ${threshold} мс)!`;
        lastEl.textContent = "Возможен дребезг контакта (износ микропереключателя)";
      } else {
        swPad.classList.remove("is-bounce");
        statusEl.textContent = `✓ ${s.label} — чистый клик #${s.count}`;
        lastEl.textContent = dt !== null ? `Интервал от прошлого клика: ${dt} мс` : "Первый клик зафиксирован";
      }
      renderSwitchStats();
    });

    root.querySelector("#btn-sw-reset").addEventListener("click", () => {
      Object.values(swStats).forEach((s) => {
        s.count = 0;
        s.doubles = 0;
        s.lastAt = 0;
      });
      swLogRows = [];
      swPad.classList.remove("is-bounce");
      root.querySelector("#ml-switch-status").textContent = "Кликайте ЛКМ / ПКМ / СКМ в этой области";
      root.querySelector("#ml-switch-last").textContent = "Одиночные уверенные клики · правый клик не открывает контекстное меню";
      renderSwitchStats();
    });
    renderSwitchStats();

    // =========================================================================
    // 3. REACTION TIME TESTER
    // =========================================================================
    const rxPad = root.querySelector("#ml-reaction-pad");
    const rxTitle = root.querySelector("#ml-rx-title");
    const rxSub = root.querySelector("#ml-rx-sub");
    let rxState = "idle"; // idle | waiting | go | done
    let rxTimer = null;
    let rxGoAt = 0;
    let rxScores = [];

    function rankReaction(avg) {
      if (avg < 180) return "Уровень: Киберспорт (PRO)";
      if (avg < 220) return "Уровень: Очень высокая";
      if (avg < 270) return "Уровень: Хорошая";
      return "Уровень: Обычная";
    }

    function updateRxMetrics() {
      root.querySelector("#ml-rx-round").textContent = `${rxScores.length} / 5`;
      if (!rxScores.length) {
        root.querySelector("#ml-rx-last").textContent = "—";
        root.querySelector("#ml-rx-avg").textContent = "—";
        root.querySelector("#ml-rx-rank").textContent = "—";
        root.querySelector("#ml-rx-best").textContent = "—";
        return;
      }
      const last = rxScores[rxScores.length - 1];
      const avg = Math.round(rxScores.reduce((a, b) => a + b, 0) / rxScores.length);
      const best = Math.min(...rxScores);
      root.querySelector("#ml-rx-last").textContent = `${last} мс`;
      root.querySelector("#ml-rx-avg").textContent = `${avg} мс`;
      root.querySelector("#ml-rx-rank").textContent = rankReaction(avg);
      root.querySelector("#ml-rx-best").textContent = `${best} мс`;
    }

    function setRxPadState(nextState, title, sub) {
      rxState = nextState;
      rxPad.className = `ml-reaction-pad state-${nextState}`;
      rxTitle.textContent = title;
      rxSub.textContent = sub;
    }

    function startNextReactionRound() {
      if (rxTimer) clearTimeout(rxTimer);
      setRxPadState("waiting", "Ждите зелёного цвета...", `Раунд ${rxScores.length + 1} из 5 · не кликайте раньше времени`);
      const delay = 1400 + Math.random() * 2600;
      rxTimer = setTimeout(() => {
        if (disposed) return;
        rxGoAt = performance.now();
        setRxPadState("go", "КЛИК СЕЙЧАС!", "Нажмите максимально быстро!");
      }, delay);
    }

    rxPad.addEventListener("mousedown", () => {
      if (rxState === "idle" || rxState === "done") {
        if (rxState === "done") rxScores = [];
        updateRxMetrics();
        startNextReactionRound();
        return;
      }
      if (rxState === "waiting") {
        if (rxTimer) clearTimeout(rxTimer);
        setRxPadState("idle", "Слишком рано!", "Вы кликнули до зелёного сигнала. Нажмите, чтобы повторить раунд.");
        return;
      }
      if (rxState === "go") {
        const ms = Math.max(50, Math.round(performance.now() - rxGoAt));
        rxScores.push(ms);
        updateRxMetrics();
        if (rxScores.length >= 5) {
          const avg = Math.round(rxScores.reduce((a, b) => a + b, 0) / rxScores.length);
          setRxPadState("done", `Готово! Среднее: ${avg} мс`, `${rankReaction(avg)} · Нажмите, чтобы пройти заново`);
        } else {
          setRxPadState("idle", `${ms} мс`, `Раунд ${rxScores.length}/5 завершён · Нажмите для следующего раунда`);
        }
      }
    });

    root.querySelector("#btn-rx-reset").addEventListener("click", () => {
      if (rxTimer) clearTimeout(rxTimer);
      rxScores = [];
      updateRxMetrics();
      setRxPadState("idle", "Нажмите, чтобы начать", "5 раундов · замер с точностью до 1 мс");
    });

    // =========================================================================
    // 4. REAL DPI ANALYZER
    // =========================================================================
    const dpiPad = root.querySelector("#ml-dpi-pad");
    const dpiNominalInput = root.querySelector("#ml-dpi-nominal");
    const dpiCmSelect = root.querySelector("#ml-dpi-cm");
    const applyDpiBtn = root.querySelector("#btn-apply-real-dpi");
    let dpiDragging = false;
    let dpiLastX = 0;
    let dpiCounts = 0;
    let measuredRealDpi = null;

    function updateDpiDisplay() {
      const cm = parseFloat(dpiCmSelect.value) || 10;
      const inches = cm / 2.54;
      const nominal = parseInt(dpiNominalInput.value, 10) || 800;
      root.querySelector("#ml-dpi-counts").textContent = String(Math.round(dpiCounts));
      root.querySelector("#ml-dpi-pad-sub").textContent = `Пройдено отсчётов: ${Math.round(dpiCounts)} px (цель: ${cm} см)`;

      if (dpiCounts >= 40) {
        measuredRealDpi = Math.round(dpiCounts / inches);
        const diffPct = (((measuredRealDpi - nominal) / nominal) * 100).toFixed(1);
        const sign = Number(diffPct) > 0 ? "+" : "";
        root.querySelector("#ml-dpi-real").textContent = `${measuredRealDpi} DPI`;
        root.querySelector("#ml-dpi-dev").textContent = `Отклонение от ${nominal}: ${sign}${diffPct}%`;
        applyDpiBtn.disabled = false;
      } else {
        measuredRealDpi = null;
        root.querySelector("#ml-dpi-real").textContent = "—";
        root.querySelector("#ml-dpi-dev").textContent = "Отклонение: —";
        applyDpiBtn.disabled = true;
      }
    }

    dpiPad.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      dpiDragging = true;
      dpiCounts = 0;
      dpiLastX = e.screenX;
      dpiPad.classList.add("is-active");
      root.querySelector("#ml-dpi-pad-title").textContent = `Ведите мышь вправо на ${dpiCmSelect.value} см и отпустите ЛКМ...`;
      if (typeof dpiPad.requestPointerLock === "function") {
        try {
          dpiPad.requestPointerLock();
        } catch {}
      }
      updateDpiDisplay();
    });

    const onDpiMove = (e) => {
      if (!dpiDragging) return;
      let dx = 0;
      if (document.pointerLockElement === dpiPad && Number.isFinite(e.movementX)) {
        // Under Pointer Lock in Edge WebView2/Chromium, movementX is raw unscaled mouse counts
        dx = e.movementX;
      } else {
        dx = (e.screenX - dpiLastX) * (window.devicePixelRatio || 1);
        dpiLastX = e.screenX;
      }
      if (dx !== 0) {
        dpiCounts = Math.max(0, dpiCounts + dx);
        updateDpiDisplay();
      }
    };

    const onDpiUp = () => {
      if (!dpiDragging) return;
      dpiDragging = false;
      dpiPad.classList.remove("is-active");
      if (document.pointerLockElement === dpiPad && typeof document.exitPointerLock === "function") {
        try {
          document.exitPointerLock();
        } catch {}
      }
      root.querySelector("#ml-dpi-pad-title").textContent = measuredRealDpi
        ? `Замер завершён: ~${measuredRealDpi} DPI (зажмите снова для повтора)`
        : `Зажмите ЛКМ здесь и проведите мышь вправо на ${dpiCmSelect.value} см`;
      updateDpiDisplay();
    };

    window.addEventListener("mousemove", onDpiMove);
    window.addEventListener("mouseup", onDpiUp);

    root.querySelector("#btn-dpi-reset").addEventListener("click", () => {
      dpiCounts = 0;
      measuredRealDpi = null;
      root.querySelector("#ml-dpi-pad-title").textContent = `Зажмите ЛКМ здесь и проведите мышь вправо на ${dpiCmSelect.value} см`;
      updateDpiDisplay();
    });

    dpiCmSelect.addEventListener("change", () => {
      root.querySelector("#ml-dpi-pad-title").textContent = `Зажмите ЛКМ здесь и проведите мышь вправо на ${dpiCmSelect.value} см`;
      updateDpiDisplay();
    });
    dpiNominalInput.addEventListener("input", updateDpiDisplay);

    applyDpiBtn.addEventListener("click", async () => {
      if (!measuredRealDpi) return;
      store.preferences = {
        ...(store.preferences || {}),
        last_source_dpi: measuredRealDpi,
        last_target_dpi: measuredRealDpi,
      };
      api.updatePreferences({ last_source_dpi: measuredRealDpi, last_target_dpi: measuredRealDpi }).catch(() => {});
      showToast(`Реальный DPI (${measuredRealDpi}) применён в Конвертер`);
      navigate("converter", { dpi: measuredRealDpi });
    });

    // =========================================================================
    // 5. GAME WATCHER AUTOMATION UI
    // =========================================================================
    const gwEnabledToggle = root.querySelector("#gw-enabled-toggle");
    const gwAutoStopToggle = root.querySelector("#gw-auto-stop-overlay");
    const gwIntervalInput = root.querySelector("#gw-interval");
    const gwRuleGameSel = root.querySelector("#gw-rule-game");
    const gwRuleCrossSel = root.querySelector("#gw-rule-crosshair");
    const gwRuleOverlayChk = root.querySelector("#gw-rule-overlay");
    const gwRulesList = root.querySelector("#gw-rules-list");

    function populateWatcherSelectors(watcherStatus) {
      const supported = watcherStatus?.supported_games || [];
      const prevGame = gwRuleGameSel.value;
      gwRuleGameSel.innerHTML = supported
        .map((gid) => {
          const g = gamesById[gid];
          const label = g ? `${g.name} (${g.short_name})` : gid;
          return `<option value="${escapeHtml(gid)}">${escapeHtml(label)}</option>`;
        })
        .join("");
      if (prevGame && supported.includes(prevGame)) gwRuleGameSel.value = prevGame;

      const savedCrosshairs = store.savedCrosshairs || [];
      gwRuleCrossSel.innerHTML = [
        `<option value="">— Не менять прицел —</option>`,
        ...savedCrosshairs.map(
          (c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.name)}</option>`
        ),
      ].join("");
    }

    function renderWatcherStatus(status) {
      if (!status) return;
      store.gameWatcher = status;
      const cfg = status.config || {};
      gwEnabledToggle.checked = Boolean(cfg.enabled);
      gwAutoStopToggle.checked = Boolean(cfg.auto_stop_overlay_on_exit ?? true);
      gwIntervalInput.value = cfg.poll_interval_sec ?? 3;

      const activeId = status.active_game;
      const activeGameObj = activeId ? gamesById[activeId] : null;
      const activeEl = root.querySelector("#gw-active-game");
      activeEl.textContent = activeId ? (activeGameObj?.name || activeId) : "Не запущена";
      activeEl.style.color = activeId ? "#4ade80" : "";
      root.querySelector("#gw-last-scan").textContent = status.last_scan_at
        ? `Проверено: ${status.last_scan_at.replace("T", " ").slice(0, 19)}`
        : "Нажмите «Проверить сейчас»";

      const ev = status.last_event;
      root.querySelector("#gw-last-event").textContent = ev?.message || "Событий пока нет";
      root.querySelector("#gw-last-event-time").textContent = ev?.at ? ev.at.replace("T", " ").slice(0, 19) : "";

      // Update sidebar live status pill if present
      if (typeof store._syncWatcherPill === "function") {
        store._syncWatcherPill(status);
      }

      const rules = cfg.rules || {};
      const entries = Object.entries(rules);
      if (!entries.length) {
        gwRulesList.innerHTML = `<div class="empty-state">Правила пока не добавлены — выберите игру выше, чтобы автоматически включать прицел и оверлей при её запуске.</div>`;
        return;
      }

      const crossById = Object.fromEntries((store.savedCrosshairs || []).map((c) => [c.id, c.name]));
      gwRulesList.innerHTML = entries
        .map(([gid, r]) => {
          const g = gamesById[gid];
          const gName = g ? g.name : gid;
          const exes = (status.process_map?.[gid] || []).join(", ");
          const cName = r.crosshair_id ? (crossById[r.crosshair_id] || "Удалённый прицел") : "Текущий прицел";
          return `
            <div class="watcher-rule-row">
              <div>
                <div style="font-weight:700">${escapeHtml(gName)} <span class="field-hint">(${escapeHtml(exes)})</span></div>
                <div class="field-hint">Прицел: <strong>${escapeHtml(cName)}</strong> · Оверлей: <strong>${r.auto_overlay ? "Авто-вкл" : "Не трогать"}</strong></div>
              </div>
              <button type="button" class="btn btn-ghost btn-sm" data-del-rule="${escapeHtml(gid)}">Удалить</button>
            </div>
          `;
        })
        .join("");

      gwRulesList.querySelectorAll("[data-del-rule]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            const next = await api.deleteWatcherRule(btn.dataset.delRule);
            if (!disposed) {
              renderWatcherStatus(next);
              showToast("Правило удалено");
            }
          } catch (err) {
            if (!disposed) showToast(err.message);
          }
        });
      });
    }

    async function refreshWatcherUi() {
      try {
        const st = await api.getWatcherStatus();
        if (disposed) return;
        populateWatcherSelectors(st);
        renderWatcherStatus(st);
      } catch (err) {
        if (!disposed) showToast(err.message);
      }
    }

    async function saveWatcherToggleConfig() {
      if (store.gameWatcherProOnly && !isPro(store) && gwEnabledToggle.checked) {
        gwEnabledToggle.checked = false;
        openProUpgradeModal(store, { featureId: "game_watcher", onActivated: () => refreshWatcherUi() });
        return;
      }
      try {
        const st = await api.updateWatcherConfig({
          enabled: gwEnabledToggle.checked,
          auto_stop_overlay_on_exit: gwAutoStopToggle.checked,
          poll_interval_sec: parseFloat(gwIntervalInput.value) || 3.0,
        });
        if (!disposed) {
          renderWatcherStatus(st);
          showToast(gwEnabledToggle.checked ? "Game Watcher включён" : "Game Watcher выключен");
        }
      } catch (err) {
        if (!disposed) {
          gwEnabledToggle.checked = Boolean(store.gameWatcher?.config?.enabled);
          handleProError(err, store, () => refreshWatcherUi());
        }
      }
    }

    root.querySelector("#btn-gw-unlock-pro")?.addEventListener("click", () => {
      openProUpgradeModal(store, { featureId: "game_watcher", onActivated: () => refreshWatcherUi() });
    });

    root.querySelector("#gw-minimize-tray")?.addEventListener("change", async (e) => {
      const val = Boolean(e.target.checked);
      try {
        store.preferences = await api.updatePreferences({ minimize_to_tray: val });
        showToast(
          val
            ? "Сворачивание в системный трей включено (крестик скроет окно в трей)"
            : "Сворачивание в системный трей выключено"
        );
      } catch (err) {
        showToast(err.message);
      }
    });

    gwEnabledToggle.addEventListener("change", saveWatcherToggleConfig);
    gwAutoStopToggle.addEventListener("change", saveWatcherToggleConfig);
    gwIntervalInput.addEventListener("change", saveWatcherToggleConfig);

    const runManualScan = async () => {
      try {
        const st = await api.scanRunningGames();
        if (!disposed) {
          populateWatcherSelectors(st);
          renderWatcherStatus(st);
          showToast(
            st.active_game
              ? `Обнаружена запущенная игра: ${gamesById[st.active_game]?.name || st.active_game}`
              : "Поддерживаемых запущенных игр не обнаружено"
          );
        }
      } catch (err) {
        if (!disposed) showToast(err.message);
      }
    };

    root.querySelector("#btn-gw-scan").addEventListener("click", runManualScan);
    actionsEl.querySelector("#btn-ml-scan-games")?.addEventListener("click", () => {
      switchTab("watcher");
      runManualScan();
    });

    root.querySelector("#btn-gw-save-rule").addEventListener("click", async () => {
      const gid = gwRuleGameSel.value;
      if (!gid) return;
      if (store.gameWatcherProOnly && !isPro(store)) {
        openProUpgradeModal(store, { featureId: "game_watcher", onActivated: () => refreshWatcherUi() });
        return;
      }
      try {
        const st = await api.setWatcherRule({
          game_id: gid,
          enabled: true,
          crosshair_id: gwRuleCrossSel.value || "",
          auto_overlay: gwRuleOverlayChk.checked,
        });
        if (!disposed) {
          renderWatcherStatus(st);
          showToast(`Правило для ${gamesById[gid]?.short_name || gid} сохранено`);
        }
      } catch (err) {
        if (!disposed) handleProError(err, store, () => refreshWatcherUi());
      }
    });

    if (store.gameWatcher) {
      populateWatcherSelectors(store.gameWatcher);
      renderWatcherStatus(store.gameWatcher);
    } else {
      refreshWatcherUi();
    }

    return () => {
      disposed = true;
      if (rxTimer) clearTimeout(rxTimer);
      if (aimSensTimer) clearTimeout(aimSensTimer);
      if (aimRaf) cancelAnimationFrame(aimRaf);
      if (aimAudioCtx) {
        try {
          aimAudioCtx.close();
        } catch {}
        aimAudioCtx = null;
      }
      releaseAimPointerLock();
      if (document.pointerLockElement === dpiPad && typeof document.exitPointerLock === "function") {
        try {
          document.exitPointerLock();
        } catch {}
      }
      document.removeEventListener("mousemove", onAimDocMouseMove);
      document.removeEventListener("pointerlockchange", onAimPointerLockChange);
      window.removeEventListener("mousemove", onDpiMove);
      window.removeEventListener("mouseup", onDpiUp);
    };
  };
}
