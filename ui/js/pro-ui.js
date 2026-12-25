/** Support the Project modal & workspace bundle sync helpers. */

import { api } from "./bridge.js";
import { applyAppearance } from "./theme.js";
import { escapeHtml, openModal, showToast } from "./ui-helpers.js";

const SUPPORT_TIERS = [
  {
    id: "coffee",
    price: "99 ₽",
    period: "разово",
    description: "Поддержать развитие GameEdit",
  },
  {
    id: "boost",
    price: "299 ₽",
    period: "разово",
    popular: true,
    description: "Поддержать развитие GameEdit",
  },
  {
    id: "legend",
    price: "599 ₽",
    period: "разово",
    description: "Поддержать развитие GameEdit",
  },
];

export function syncWorkspaceBundle(store, bundle) {
  if (!bundle) return;
  if (bundle.active_account) store.activeAccount = bundle.active_account;
  if (bundle.preferences) {
    store.preferences = bundle.preferences;
    if (typeof store._setLanguage === "function" && bundle.preferences.language) {
      store._setLanguage(bundle.preferences.language).catch(() => {});
    }
  }
  if (bundle.crosshair_settings) store.crosshairSettings = bundle.crosshair_settings;
  if (bundle.crosshair_hotkeys) store.crosshairHotkeys = bundle.crosshair_hotkeys;
  if (Array.isArray(bundle.saved_crosshairs)) store.savedCrosshairs = bundle.saved_crosshairs;
  if (Array.isArray(bundle.presets)) store.presets = bundle.presets;
  if (Array.isArray(bundle.history)) store.history = bundle.history;
  if (bundle.game_watcher) store.gameWatcher = bundle.game_watcher;

  if (Array.isArray(bundle.modules) && store._router) {
    store._router.updateModules(bundle.modules);
  }
  applyAppearance(store.activeAccount);
}

export const syncProBundle = syncWorkspaceBundle;

export function openSupportAuthorModal(store) {
  const donationAlertsUrl = String(store?.support?.donation_alerts_url || "").trim();
  let selectedId = "boost";
  const getSelected = () => SUPPORT_TIERS.find((t) => t.id === selectedId) || SUPPORT_TIERS[1];

  openModal(
    "Поддержать проект GameEdit",
    `
      <div class="pro-modal-wrap">
        <div class="pro-plans-grid" id="support-tiers-selector">
          ${SUPPORT_TIERS.map(
            (t) => `
              <button
                type="button"
                class="pro-plan-card ${t.popular ? "popular" : ""} ${t.id === selectedId ? "selected" : ""}"
                data-select-tier="${escapeHtml(t.id)}"
              >
                <div class="pro-plan-price">
                  <span>${escapeHtml(t.price)}</span>
                  <small>${escapeHtml(t.period)}</small>
                </div>
                <div class="pro-plan-desc">${escapeHtml(t.description)}</div>
              </button>
            `
          ).join("")}
        </div>

        <div class="pro-buy-row" style="display:flex;gap:10px;flex-wrap:wrap;justify-content:center">
          <button type="button" class="btn btn-pro" id="support-open-telegram">
            ♥ Поддержать в Telegram · ${escapeHtml(getSelected().price)} ↗
          </button>
          <button type="button" class="btn btn-ghost" id="support-open-github">
            ★ Страница на GitHub ↗
          </button>
          ${
            donationAlertsUrl
              ? `<button type="button" class="btn btn-ghost" id="support-open-da">🧡 DonationAlerts ↗</button>`
              : ""
          }
        </div>

        <div class="pro-features-box">
          <div class="pro-features-title">Развитие проекта</div>
          <ul class="pro-features-list">
            <li>
              <span class="pro-check">★</span>
              <span><strong>Обратная связь и идеи</strong> — вы можете предложить новую игру, сообщить о баге или поучаствовать в развитии на GitHub.</span>
            </li>
            <li>
              <span class="pro-check">♥</span>
              <span><strong>Новые игры и калибровки</strong> — поддержка свежих шутеров, патчей конфигов и формул чувствительности.</span>
            </li>
            <li>
              <span class="pro-check">♥</span>
              <span><strong>Стабильность и диагностика</strong> — улучшения интерфейса, честный расчёт под железо и безопасные системные проверки.</span>
            </li>
          </ul>
        </div>
      </div>
    `,
    (bodyEl) => {
      const modalCard = bodyEl.closest(".modal-card");
      if (modalCard) modalCard.classList.add("modal-card-wide");

      const tgBtn = bodyEl.querySelector("#support-open-telegram");
      bodyEl.querySelectorAll("[data-select-tier]").forEach((card) => {
        card.addEventListener("click", () => {
          selectedId = card.dataset.selectTier;
          bodyEl.querySelectorAll("[data-select-tier]").forEach((c) => {
            c.classList.toggle("selected", c.dataset.selectTier === selectedId);
          });
          if (tgBtn) {
            tgBtn.textContent = `♥ Поддержать в Telegram · ${getSelected().price} ↗`;
          }
        });
      });

      tgBtn?.addEventListener("click", async () => {
        try {
          await api.openSupportUrl("telegram", selectedId);
          showToast("Открыта страница поддержки в Telegram");
        } catch (err) {
          showToast(err.message);
        }
      });

      bodyEl.querySelector("#support-open-github")?.addEventListener("click", async () => {
        try {
          await api.openSupportUrl("github");
          showToast("Открыт репозиторий GameEdit на GitHub");
        } catch (err) {
          showToast(err.message);
        }
      });

      bodyEl.querySelector("#support-open-da")?.addEventListener("click", async () => {
        try {
          await api.openSupportUrl("donationalerts");
          showToast("Открыта страница DonationAlerts");
        } catch (err) {
          showToast(err.message);
        }
      });

      const observer = new MutationObserver(() => {
        if (modalCard && modalCard.closest(".modal-backdrop")?.classList.contains("hidden")) {
          modalCard.classList.remove("modal-card-wide");
          observer.disconnect();
        }
      });
      const backdrop = modalCard?.closest(".modal-backdrop");
      if (backdrop) {
        observer.observe(backdrop, { attributes: true, attributeFilter: ["class"] });
      }
    }
  );
}
