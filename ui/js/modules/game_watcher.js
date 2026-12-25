/** Standalone Game Watcher automation module view. */

import { api } from "../bridge.js";
import { escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

export function createGameWatcherView(store) {
  return function mountGameWatcher(root, { actionsEl }) {
    let disposed = false;
    const gamesById = Object.fromEntries((store.games || []).map((g) => [g.id, g]));

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="btn-gw-top-scan">Проверить запущенные игры</button>
    `;

    root.innerHTML = `
      <div class="stack-lg">
        ${renderSectionHero({
          banner: "assets/banners/game_watcher.svg",
          eyebrow: "Background Process Automation",
          title: "Game Watcher",
          description:
            "Автоматическое отслеживание запущенных игр в фоне: GameEdit сам переключит прицел, включит оверлей при старте игры и аккуратно выключит его при выходе.",
          chips: ["Авто-детектор игр", "Авто-прицел", "Оверлей прицела", "Системный трей"],
        })}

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
    `;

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
          showToast(err.message);
        }
      }
    }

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

    root.querySelector("#btn-gw-scan")?.addEventListener("click", runManualScan);
    actionsEl.querySelector("#btn-gw-top-scan")?.addEventListener("click", runManualScan);

    root.querySelector("#btn-gw-save-rule")?.addEventListener("click", async () => {
      const gid = gwRuleGameSel.value;
      if (!gid) return;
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
        if (!disposed) showToast(err.message);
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
    };
  };
}
