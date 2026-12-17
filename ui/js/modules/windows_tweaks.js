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

export function createWindowsTweaksView(store) {
  return function mountWindowsTweaks(root, { actionsEl }) {
    let activeCategory = "all";
    let state = store.windowsTweaks || {
      is_admin: false,
      total_count: 0,
      enabled_count: 0,
      tweaks: [],
    };
    let busy = false;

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

    function render() {
      const tweaks = state.tweaks || [];
      const filtered =
        activeCategory === "all"
          ? tweaks
          : tweaks.filter((t) => t.category === activeCategory);

      const adminBannerHtml = state.is_admin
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
              isPro(store) ? "PRO активен" : "PRO модуль",
            ],
          })}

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
      `;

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
        const extra = res.skipped_admin_count
          ? ` (пропущено без прав админа: ${res.skipped_admin_count})`
          : "";
        showToast(`Применено рекомендуемых твиков: ${res.applied_count}${extra}`);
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
        showToast(`Откачено твиков: ${res.reverted_count}`);
      } catch (err) {
        handleProError(err, store, () => render());
      } finally {
        busy = false;
        render();
      }
    });

    render();
    refreshState();
  };
}
