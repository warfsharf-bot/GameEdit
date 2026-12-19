/** Windows tweaks module view (Gaming + Basic System tweaks). */

import { api } from "../bridge.js";
import { handleProError, isPro, openProUpgradeModal, proBadgeHtml } from "../pro-ui.js";
import { escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

const CATEGORIES = [
  { id: "all", label: "Все твики" },
  { id: "mouse", label: "Мышь и ввод" },
  { id: "gaming", label: "Игровая производительность" },
  { id: "system", label: "Базовые системные" },
];

const PING_GAMES = [
  { id: "cs2", label: "CS2 (Valve)" },
  { id: "faceit", label: "FACEIT" },
  { id: "valorant", label: "VALORANT" },
  { id: "apex", label: "Apex Legends" },
  { id: "fortnite", label: "Fortnite" },
  { id: "pubg", label: "PUBG" },
  { id: "overwatch2", label: "Overwatch 2" },
  { id: "r6s", label: "R6 Siege" },
  { id: "warzone", label: "Warzone" },
  { id: "tarkov", label: "Tarkov" },
  { id: "rust", label: "Rust" },
  { id: "marvel_rivals", label: "Marvel Rivals" },
];

export function createWindowsTweaksView(store) {
  return function mountWindowsTweaks(root, { actionsEl, params }) {
    let disposed = false;
    let activeTab = params?.tab || "tweaks"; // tweaks | ping | boost
    let activeCategory = "all";
    let state = store.windowsTweaks || {
      is_admin: false,
      total_count: 0,
      enabled_count: 0,
      tweaks: [],
    };
    let busy = false;

    // Ping Checker state
    let pingGameId = "cs2";
    let pingLoading = false;
    let pingResult = null;

    // Game Boost state
    let boostScan = null;
    let boostSelected = new Set();
    let boostFlushDns = true;
    let boostRunning = false;
    let boostLastResult = null;

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="btn-tweaks-refresh">Обновить</button>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-tweaks-revert">Откатить всё</button>
      <button type="button" class="btn btn-primary btn-sm" id="btn-tweaks-preset">Применить игровой пресет</button>
    `;

    async function refreshState() {
      try {
        state = await api.getTweaksState();
        store.windowsTweaks = state;
        render();
      } catch (err) {
        showToast(err.message);
      }
    }

    async function runPingCheck(gid = pingGameId) {
      pingGameId = gid;
      pingLoading = true;
      render();
      try {
        pingResult = await api.pingGameServers(pingGameId);
      } catch (err) {
        showToast(err.message);
      } finally {
        pingLoading = false;
        render();
      }
    }

    async function scanBoostProcesses() {
      try {
        const res = await api.listBoostableProcesses();
        boostScan = res;
        boostSelected = new Set(
          (res.running || []).filter((p) => p.default_selected).map((p) => p.exe)
        );
        render();
      } catch (err) {
        showToast(err.message);
      }
    }

    async function executeGameBoost() {
      const list = [...boostSelected];
      if (!list.length && !boostFlushDns) {
        showToast("Выберите хотя бы одно приложение или опцию очистки DNS");
        return;
      }
      boostRunning = true;
      render();
      try {
        const res = await api.runGameBoost(list, boostFlushDns);
        boostLastResult = res;
        boostScan = res.remaining;
        boostSelected = new Set(
          (res.remaining?.running || []).filter((p) => p.default_selected).map((p) => p.exe)
        );
        const parts = [];
        if (res.closed_count > 0) {
          parts.push(`закрыто приложений: ${res.closed_count} (освобождено ~${res.freed_ram_mb} МБ RAM)`);
        }
        if (res.dns_flushed) {
          parts.push("DNS-кэш сброшен");
        }
        showToast(parts.length ? `Игровой буст: ${parts.join(" · ")}` : "Фоновых процессов из списка не найдено");
      } catch (err) {
        showToast(err.message);
      } finally {
        boostRunning = false;
        render();
      }
    }

    function render() {
      if (disposed) return;
      const tweaks = state.tweaks || [];
      const filtered =
        activeCategory === "all"
          ? tweaks
          : tweaks.filter((t) => t.category === activeCategory);

      const adminBannerHtml = state.is_low_integrity
        ? `
          <div class="tweaks-banner admin-warn">
            <div class="tweaks-banner-left">
              <span class="status-dot warn"></span>
              <div>
                <div style="font-weight:600">Обнаружен ограниченный режим Windows (Low Integrity)</div>
                <div class="card-caption">GameEdit запущен из защищённой папки, поэтому Windows блокирует запись в реестр, конфиги игр и глобальные хоткеи. Установите GameEdit через установщик (в C:\\Program Files\\GameEdit) или скопируйте dist\\GameEdit в обычную папку.</div>
              </div>
            </div>
            <div class="tabular" style="font-weight:700;color:#fbbf24">
              Low Integrity
            </div>
          </div>
        `
        : state.is_admin
          ? `
          <div class="tweaks-banner admin-ok">
            <div class="tweaks-banner-left">
              <span class="status-dot ok"></span>
              <div>
                <div style="font-weight:600">Права администратора активны</div>
                <div class="card-caption">Доступны все ${state.total_count} твиков и создание точки восстановления Windows</div>
              </div>
            </div>
            <div class="tabular" style="font-weight:700;color:var(--accent)">
              Активно: ${state.enabled_count} / ${state.total_count}
            </div>
          </div>
        `
          : `
          <div class="tweaks-banner admin-warn">
            <div class="tweaks-banner-left">
              <span class="status-dot warn"></span>
              <div>
                <div style="font-weight:600">Обычный режим · часть системных твиков заблокирована</div>
                <div class="card-caption">Твики мыши, Game Mode, Game DVR и Проводника работают сразу. Для HKLM-твиков и точки восстановления нужны права администратора.</div>
              </div>
            </div>
            <button type="button" class="btn btn-primary btn-sm" id="btn-elevate-admin">
              Запустить от администратора
            </button>
          </div>
        `;

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/tweaks.svg",
            eyebrow: "System Overdrive · Windows",
            title: "Windows Tweaks",
            description:
              "Безопасная оптимизация ввода мыши, игровых служб и системы с реальным чтением реестра и мгновенным откатом.",
            chips: [
              `Активно: ${state.enabled_count} / ${state.total_count}`,
              state.is_admin ? "Администратор" : "Обычный режим",
              "Ping Checker",
              "Игровой буст",
            ],
          })}

          <div class="subtabs" id="wt-subtabs">
            <button type="button" class="subtab-btn ${activeTab === "tweaks" ? "active" : ""}" data-wt-tab="tweaks">Твики Windows</button>
            <button type="button" class="subtab-btn ${activeTab === "ping" ? "active" : ""}" data-wt-tab="ping">Ping Checker (Серверы)</button>
            <button type="button" class="subtab-btn ${activeTab === "boost" ? "active" : ""}" data-wt-tab="boost">Игровой буст</button>
          </div>

          <!-- TAB 1: WINDOWS TWEAKS -->
          <div class="stack-lg ${activeTab === "tweaks" ? "" : "hidden"}">
          ${
            !isPro(store)
              ? `
              <div class="pro-lock-banner">
                <div style="display:flex;align-items:center;gap:10px">
                  ${proBadgeHtml()}
                  <div>
                    <strong>Применение Windows Tweaks доступно в GameEdit PRO</strong>
                    <div class="card-caption">Вы можете видеть текущее состояние системы, а переключение твиков и игровой пресет открываются по PRO-ключу.</div>
                  </div>
                </div>
                <button type="button" class="btn btn-pro btn-sm" id="btn-tweaks-unlock-pro">★ Открыть PRO</button>
              </div>
              `
              : ""
          }

          ${adminBannerHtml}

          <section class="card">
            <div class="tweaks-filter-bar" style="margin-bottom:16px">
              <div class="pill-group">
                ${CATEGORIES.map(
                  (cat) => `
                    <button
                      type="button"
                      class="pill-btn ${activeCategory === cat.id ? "active" : ""}"
                      data-cat="${escapeHtml(cat.id)}"
                    >
                      ${escapeHtml(cat.label)}
                    </button>
                  `
                ).join("")}
              </div>
              <span class="card-caption">Каждый переключатель читает реальное состояние из Windows и безопасен для отката</span>
            </div>

            <div class="tweaks-list">
              ${filtered
                .map((t) => {
                  const pills = [];
                  if (t.recommended) pills.push(`<span class="tweak-pill rec">Рекомендуется</span>`);
                  if (t.locked) pills.push(`<span class="tweak-pill admin">Нужны права админа</span>`);
                  if (t.requires_reboot) pills.push(`<span class="tweak-pill reboot">После перезагрузки</span>`);
                  if (t.requires_explorer_restart) {
                    pills.push(`<span class="tweak-pill reboot">Перезапуск Проводника</span>`);
                  }

                  return `
                    <div class="tweak-card ${t.enabled ? "enabled" : ""} ${t.locked ? "locked" : ""}">
                      <div class="tweak-info">
                        <div class="tweak-title-row">
                          <span class="tweak-title">${escapeHtml(t.title)}</span>
                          ${pills.join("")}
                        </div>
                        <div class="tweak-desc">${escapeHtml(t.description)}</div>
                      </div>
                      <label class="switch" title="${t.locked ? "Требуются права администратора" : "Переключить твик"}">
                        <input
                          type="checkbox"
                          data-tweak-id="${escapeHtml(t.id)}"
                          ${t.enabled ? "checked" : ""}
                          ${t.locked || busy ? "disabled" : ""}
                        />
                        <span class="switch-slider"></span>
                      </label>
                    </div>
                  `;
                })
                .join("")}
            </div>
          </section>

          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Быстрое обслуживание Windows</h2>
                <div class="card-caption">Разовые действия для очистки кэша, применения изменений Проводника и резервного отката</div>
              </div>
            </div>
            <div class="actions-grid">
              <button type="button" class="action-tile" data-action="clean_temp">
                <span class="action-tile-title">Очистить TEMP</span>
                <span class="action-tile-sub">Удаляет свободные временные файлы пользователя</span>
              </button>
              <button type="button" class="action-tile" data-action="flush_dns">
                <span class="action-tile-title">Сбросить DNS-кэш</span>
                <span class="action-tile-sub">Выполняет ipconfig /flushdns</span>
              </button>
              <button type="button" class="action-tile" data-action="restart_explorer">
                <span class="action-tile-title">Перезапустить Проводник</span>
                <span class="action-tile-sub">Применяет изменения меню и расширений файлов</span>
              </button>
              <button type="button" class="action-tile" data-action="restore_point" ${state.is_admin ? "" : "disabled"}>
                <span class="action-tile-title">Точка восстановления</span>
                <span class="action-tile-sub">${state.is_admin ? "Создать бэкап настроек Windows" : "Доступно от имени администратора"}</span>
              </button>
            </div>
          </section>
          </div>

          <!-- TAB 2: PING / SERVER LATENCY CHECKER -->
          <div class="stack-lg ${activeTab === "ping" ? "" : "hidden"}">
            <section class="card">
              <div class="card-header">
                <div>
                  <h2 class="card-title">Ping Checker — реальная задержка до серверов (12 игр)</h2>
                  <div class="card-caption">Реальный end-to-end TLS Keep-Alive RTT (4 пробы: медиана / мин. / джиттер) — защищён от подмены прокси, VPN и DPI-обхода</div>
                </div>
                <button type="button" class="btn btn-primary btn-sm" id="btn-ping-run" ${pingLoading ? "disabled" : ""}>
                  ${pingLoading ? "Замеряем..." : "Проверить пинг"}
                </button>
              </div>

              <div class="pill-group" id="ping-game-pills" style="margin-bottom:16px">
                ${PING_GAMES.map(
                  (g) => `
                  <button type="button" class="pill-btn ${pingGameId === g.id ? "active" : ""}" data-ping-game="${g.id}">
                    ${escapeHtml(g.label)}
                  </button>`
                ).join("")}
              </div>

              ${
                pingResult?.best_server
                  ? `
                  <div class="ping-best-banner" style="margin-bottom:16px">
                    <div>
                      <div class="field-hint">Лучший сервер для ${escapeHtml(pingResult.game_name)}</div>
                      <div style="font-size:18px;font-weight:800;color:var(--text-primary)">
                        ${escapeHtml(pingResult.best_server.city)} <span class="field-hint">(${escapeHtml(pingResult.best_server.region)})</span>
                      </div>
                    </div>
                    <div class="ping-best-ms tabular">${pingResult.best_server.avg_ms} мс</div>
                  </div>
                  `
                  : ""
              }

              ${
                pingLoading
                  ? `<div class="empty-state">Выполняется параллельный замер серверов ${escapeHtml(PING_GAMES.find((x) => x.id === pingGameId)?.label || pingGameId)}...</div>`
                  : pingResult?.servers?.length
                    ? `
                    <table class="data-table">
                      <thead>
                        <tr>
                          <th>Регион</th>
                          <th>Город / Узел</th>
                          <th>Средний</th>
                          <th>Мин.</th>
                          <th>Джиттер</th>
                          <th>Качество</th>
                        </tr>
                      </thead>
                      <tbody>
                        ${pingResult.servers
                          .map(
                            (s) => `
                          <tr>
                            <td style="color:var(--text-secondary)">${escapeHtml(s.region)}</td>
                            <td><strong>${escapeHtml(s.city)}</strong></td>
                            <td class="tabular" style="font-weight:700">${s.avg_ms != null ? `${s.avg_ms} мс` : "—"}</td>
                            <td class="tabular">${s.min_ms != null ? `${s.min_ms} мс` : "—"}</td>
                            <td class="tabular">${s.jitter_ms != null ? `±${s.jitter_ms} мс` : "—"}</td>
                            <td><span class="ping-badge status-${escapeHtml(s.status)}">${escapeHtml(s.status_label)}</span></td>
                          </tr>`
                          )
                          .join("")}
                      </tbody>
                    </table>
                    `
                    : `<div class="empty-state">Выберите игру выше и нажмите «Проверить пинг», чтобы найти регион с минимальной задержкой.</div>`
              }
            </section>
          </div>

          <!-- TAB 3: PRE-MATCH GAME BOOST -->
          <div class="stack-lg ${activeTab === "boost" ? "" : "hidden"}">
            <section class="card">
              <div class="card-header">
                <div>
                  <h2 class="card-title">Игровой буст перед матчем</h2>
                  <div class="card-caption">Безопасно закрывает только выбранные фоновые приложения (браузеры, лишние лаунчеры, OneDrive) и освобождает RAM и ЦП. Системные процессы Windows никогда не затрагиваются.</div>
                </div>
                <div class="btn-row">
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-boost-rescan">Сканировать</button>
                  <button type="button" class="btn btn-primary btn-sm" id="btn-boost-run" ${boostRunning ? "disabled" : ""}>
                    ${boostRunning ? "Очищаем..." : "⚡ Запустить Игровой буст"}
                  </button>
                </div>
              </div>

              ${
                boostLastResult
                  ? `
                  <div class="tweaks-banner admin-ok" style="margin-bottom:16px">
                    <div class="tweaks-banner-left">
                      <span class="status-dot ok"></span>
                      <div>
                        <div style="font-weight:700">Игровой буст выполнен!</div>
                        <div class="card-caption">
                          Закрыто приложений: ${boostLastResult.closed_count} (процессов: ${boostLastResult.closed_processes}) · Освобождено ~${boostLastResult.freed_ram_mb} МБ RAM${boostLastResult.dns_flushed ? " · DNS-кэш сброшен" : ""}
                        </div>
                      </div>
                    </div>
                  </div>
                  `
                  : ""
              }

              <div class="grid-3" style="margin-bottom:16px">
                <div class="metric-card">
                  <div class="metric-label">Найдено фоновых программ</div>
                  <div class="metric-value tabular">${boostScan ? boostScan.running.length : "—"}</div>
                  <div class="metric-sub tabular">${boostScan ? `${boostScan.total_processes} процессов` : "Нажмите Сканировать"}</div>
                </div>
                <div class="metric-card">
                  <div class="metric-label">Занято памяти (RAM)</div>
                  <div class="metric-value tabular">${boostScan ? `${boostScan.total_ram_mb} МБ` : "—"}</div>
                  <div class="metric-sub">Выбранные можно освободить</div>
                </div>
                <div class="metric-card" style="display:flex;align-items:center">
                  <label class="toggle-label">
                    <input type="checkbox" id="boost-flush-dns" ${boostFlushDns ? "checked" : ""} />
                    Также сбросить DNS-кэш (ipconfig /flushdns)
                  </label>
                </div>
              </div>

              ${
                !boostScan
                  ? `<div class="empty-state">Нажмите «Сканировать», чтобы увидеть фоновые браузеры и лаунчеры, потребляющие RAM.</div>`
                  : !boostScan.running.length
                    ? `<div class="empty-state">Система чиста! Лишних фоновых браузеров и лаунчеров из списка не запущено.</div>`
                    : `
                    <div class="stack-sm">
                      ${boostScan.running
                        .map(
                          (p) => `
                        <label class="boost-proc-row">
                          <div style="display:flex;align-items:center;gap:12px">
                            <input type="checkbox" data-boost-exe="${escapeHtml(p.exe)}" ${boostSelected.has(p.exe) ? "checked" : ""} />
                            <div>
                              <div style="font-weight:700">${escapeHtml(p.name)} <span class="tag-chip muted">${escapeHtml(p.category)}</span></div>
                              <div class="field-hint">${escapeHtml(p.exe)} · процессов: ${p.count}</div>
                            </div>
                          </div>
                          <div class="tabular" style="font-weight:700;color:var(--accent)">${p.ram_mb} МБ</div>
                        </label>`
                        )
                        .join("")}
                    </div>
                    `
              }
            </section>
          </div>
        </div>
      `;

      // Bind subtabs
      root.querySelectorAll("#wt-subtabs [data-wt-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTab = btn.dataset.wtTab;
          render();
          if (activeTab === "boost" && !boostScan) {
            scanBoostProcesses();
          }
        });
      });

      // Bind Ping Checker events
      root.querySelectorAll("#ping-game-pills [data-ping-game]").forEach((btn) => {
        btn.addEventListener("click", () => {
          pingGameId = btn.dataset.pingGame;
          pingResult = null;
          runPingCheck(pingGameId);
        });
      });
      root.querySelector("#btn-ping-run")?.addEventListener("click", () => runPingCheck(pingGameId));

      // Bind Game Boost events
      root.querySelector("#btn-boost-rescan")?.addEventListener("click", scanBoostProcesses);
      root.querySelector("#btn-boost-run")?.addEventListener("click", executeGameBoost);
      root.querySelector("#boost-flush-dns")?.addEventListener("change", (e) => {
        boostFlushDns = Boolean(e.target.checked);
      });
      root.querySelectorAll("[data-boost-exe]").forEach((chk) => {
        chk.addEventListener("change", () => {
          const exe = chk.dataset.boostExe;
          if (chk.checked) boostSelected.add(exe);
          else boostSelected.delete(exe);
        });
      });

      // Bind category filters
      root.querySelectorAll("[data-cat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeCategory = btn.dataset.cat;
          render();
        });
      });

      root.querySelector("#btn-tweaks-unlock-pro")?.addEventListener("click", () => {
        openProUpgradeModal(store, { featureId: "windows_tweaks", onActivated: () => render() });
      });

      // Bind admin elevation button
      const elevateBtn = root.querySelector("#btn-elevate-admin");
      if (elevateBtn) {
        elevateBtn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "windows_tweaks", onActivated: () => render() });
            return;
          }
          try {
            const res = await api.runTweakAction("elevate_admin");
            showToast(res.message || "Перезапуск от имени администратора...");
          } catch (err) {
            handleProError(err, store, () => render());
          }
        });
      }

      // Bind individual tweak switches
      root.querySelectorAll("[data-tweak-id]").forEach((checkbox) => {
        checkbox.addEventListener("change", async () => {
          const tweakId = checkbox.dataset.tweakId;
          const desired = checkbox.checked;
          if (!isPro(store)) {
            checkbox.checked = !desired;
            openProUpgradeModal(store, { featureId: "windows_tweaks", onActivated: () => render() });
            return;
          }
          if (tweakId === "mouse_sensitivity_1_1" && !desired) {
            checkbox.checked = true;
            showToast("Скорость 6/11 (10) уже является стандартным значением Windows");
            return;
          }
          try {
            busy = true;
            const res = await api.setTweak(tweakId, desired);
            state = res.state;
            store.windowsTweaks = state;
            const label = res.tweak.enabled ? "Включено" : "Возвращено по умолчанию";
            showToast(`${res.tweak.title}: ${label}`);
          } catch (err) {
            handleProError(err, store, () => render());
          } finally {
            busy = false;
            render();
          }
        });
      });

      // Bind quick maintenance actions
      root.querySelectorAll("[data-action]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "windows_tweaks", onActivated: () => render() });
            return;
          }
          const action = btn.dataset.action;
          btn.disabled = true;
          try {
            const res = await api.runTweakAction(action);
            if (action === "clean_temp") {
              showToast(`Очищено ${res.freed_mb} МБ (удалено объектов: ${res.removed_items})`);
            } else {
              showToast(res.message || "Готово");
            }
          } catch (err) {
            handleProError(err, store, () => render());
          } finally {
            btn.disabled = action === "restore_point" && !state.is_admin;
          }
        });
      });
    }

    // Bind topbar actions
    actionsEl.querySelector("#btn-tweaks-refresh").addEventListener("click", async () => {
      await refreshState();
      showToast("Статусы твиков обновлены");
    });

    actionsEl.querySelector("#btn-tweaks-preset").addEventListener("click", async () => {
      if (!isPro(store)) {
        openProUpgradeModal(store, { featureId: "windows_tweaks", onActivated: () => render() });
        return;
      }
      try {
        busy = true;
        render();
        const res = await api.applyGamingTweaks();
        state = res.state;
        store.windowsTweaks = state;
        if (res.errors?.length && res.applied_count === 0) {
          showToast(res.errors[0]);
        } else {
          const extra = res.skipped_admin_count
            ? ` (пропущено без прав админа: ${res.skipped_admin_count})`
            : "";
          const errExtra = res.errors?.length ? ` · ошибок: ${res.errors.length}` : "";
          showToast(`Применено рекомендуемых твиков: ${res.applied_count}${extra}${errExtra}`);
        }
      } catch (err) {
        handleProError(err, store, () => render());
      } finally {
        busy = false;
        render();
      }
    });

    actionsEl.querySelector("#btn-tweaks-revert").addEventListener("click", async () => {
      if (!isPro(store)) {
        openProUpgradeModal(store, { featureId: "windows_tweaks", onActivated: () => render() });
        return;
      }
      try {
        busy = true;
        render();
        const res = await api.revertAllTweaks();
        state = res.state;
        store.windowsTweaks = state;
        if (res.errors?.length && res.reverted_count === 0) {
          showToast(res.errors[0]);
        } else {
          showToast(`Откачено твиков: ${res.reverted_count}`);
        }
      } catch (err) {
        handleProError(err, store, () => render());
      } finally {
        busy = false;
        render();
      }
    });

    render();
    refreshState();

    return () => {
      disposed = true;
    };
  };
}
