/** Shared GameEdit PRO UI helpers: Interactive Plan Selector, Checkout Redirect, and Key Activation. */

import { renderSidebarAd } from "./ads.js";
import { api } from "./bridge.js";
import { applyAppearance } from "./theme.js";
import { escapeHtml, openModal, showToast } from "./ui-helpers.js";

export function isPro(store) {
  return Boolean(store?.license?.is_pro);
}

export function proBadgeHtml(extraClass = "") {
  return `<span class="pro-badge ${extraClass}">PRO</span>`;
}

export function syncProBundle(store, bundle) {
  if (!bundle) return;
  if (bundle.active_account) store.activeAccount = bundle.active_account;
  if (Array.isArray(bundle.accounts)) store.accounts = bundle.accounts;
  if (typeof bundle.is_admin === "boolean") store.isAdmin = bundle.is_admin;
  if (bundle.google_auth) store.googleAuth = bundle.google_auth;
  if (bundle.license) store.license = bundle.license;
  if (bundle.ads) store.ads = bundle.ads;
  if (bundle.preferences) store.preferences = bundle.preferences;
  if (bundle.crosshair_settings) store.crosshairSettings = bundle.crosshair_settings;
  if (bundle.crosshair_hotkeys) store.crosshairHotkeys = bundle.crosshair_hotkeys;
  if (Array.isArray(bundle.saved_crosshairs)) store.savedCrosshairs = bundle.saved_crosshairs;
  if (Array.isArray(bundle.presets)) store.presets = bundle.presets;
  if (Array.isArray(bundle.history)) store.history = bundle.history;
  if (bundle.game_watcher) store.gameWatcher = bundle.game_watcher;
  if (typeof bundle.game_watcher_pro_only === "boolean") {
    store.gameWatcherProOnly = bundle.game_watcher_pro_only;
  }

  if (Array.isArray(bundle.modules) && store._router) {
    store._router.updateModules(bundle.modules);
  }
  applyAppearance(store.activeAccount);
  updateSidebarProBadge(store);
  renderSidebarAd(store, () =>
    openProUpgradeModal(store, {
      onActivated: () => store._router?.navigate(store._router.activeId || "converter"),
    })
  );
}

export function updateSidebarProBadge(store) {
  const btn = document.getElementById("sidebar-pro-btn");
  if (!btn) return;
  const lic = store?.license || {};
  const active = Boolean(lic.is_pro);
  btn.classList.toggle("is-pro", active);

  const titleEl = btn.querySelector(".sidebar-pro-title");
  const subEl = btn.querySelector(".sidebar-pro-sub");
  if (titleEl) {
    titleEl.textContent = active ? `GameEdit ${lic.plan_label || "PRO"}` : "Перейти на PRO";
  }
  if (subEl) {
    if (active) {
      subEl.textContent = lic.is_lifetime
        ? "Навсегда · Без рекламы"
        : lic.days_left != null
          ? `Осталось дней: ${lic.days_left}`
          : "Активна · Без рекламы";
    } else {
      subEl.textContent = "Оптимизация · Твики · Без рекламы";
    }
  }
}

export function openProUpgradeModal(store, { featureId = "", onActivated = null } = {}) {
  const lic = store?.license || {};
  const plans = lic.plans || [
    { id: "pro_monthly", name: "PRO Месяц", price: "299 ₽", period: "/ мес", badge: "" },
    { id: "pro_yearly", name: "PRO Год", price: "1 990 ₽", period: "/ год", badge: "Выгода 45%", popular: true },
    { id: "pro_lifetime", name: "PRO Навсегда", price: "3 990 ₽", period: "навсегда", badge: "Разовый платёж" },
  ];
  const featuresMap = lic.features || {};
  const triggerFeature = featureId && featuresMap[featureId] ? featuresMap[featureId] : null;
  const featureList = Object.values(featuresMap);
  let selectedPlanId = (plans.find((p) => p.popular) || plans[0])?.id || "pro_yearly";

  function getSelectedPlan() {
    return plans.find((p) => p.id === selectedPlanId) || plans[0];
  }

  openModal(
    "GameEdit PRO",
    `
      <div class="pro-modal-wrap">
        ${
          triggerFeature
            ? `
            <div class="pro-trigger-banner">
              <span class="pro-badge">PRO</span>
              <div>
                <strong>${escapeHtml(triggerFeature.title)}</strong>
                <div class="card-caption">${escapeHtml(triggerFeature.description)}</div>
              </div>
            </div>
          `
            : ""
        }

        <div class="pro-plans-grid" id="pro-plans-selector">
          ${plans
            .map(
              (p) => `
              <button
                type="button"
                class="pro-plan-card ${p.popular ? "popular" : ""} ${p.id === selectedPlanId ? "selected" : ""}"
                data-select-plan="${escapeHtml(p.id)}"
              >
                ${p.badge ? `<span class="pro-plan-badge">${escapeHtml(p.badge)}</span>` : ""}
                <div class="pro-plan-name">${escapeHtml(p.name)}</div>
                <div class="pro-plan-price">
                  <span>${escapeHtml(p.price)}</span>
                  <small>${escapeHtml(p.period || "")}</small>
                </div>
                <div class="pro-plan-desc">${escapeHtml(p.description || "")}</div>
              </button>
            `
            )
            .join("")}
        </div>

        <div class="pro-features-box">
          <div class="pro-features-title">Что открывает GameEdit PRO</div>
          <ul class="pro-features-list">
            ${featureList
              .map(
                (f) => `
                <li>
                  <span class="pro-check">✓</span>
                  <span><strong>${escapeHtml(f.title)}</strong> — ${escapeHtml(f.description)}</span>
                </li>
              `
              )
              .join("")}
            <li>
              <span class="pro-check">✓</span>
              <span><strong>Полное отключение рекламы</strong> — чистый интерфейс без рекламных баннеров.</span>
            </li>
          </ul>
        </div>

        <div class="pro-checkout-steps">
          <span>1. Выберите тариф</span>
          <span>→</span>
          <span>2. Оплатите в браузере</span>
          <span>→</span>
          <span>3. Вставьте ключ GEPRO-... ниже</span>
        </div>

        <div class="pro-buy-row">
          <button type="button" class="btn btn-pro" id="pro-open-payment">
            ★ Перейти к оплате · ${escapeHtml(getSelectedPlan()?.price || "")} (${escapeHtml(getSelectedPlan()?.name || "PRO")}) ↗
          </button>
        </div>

        <div class="pro-activate-box">
          <label class="field-label" for="pro-modal-key">Активация лицензионного ключа</label>
          <div class="pro-key-row">
            <input
              id="pro-modal-key"
              class="input-box"
              type="text"
              placeholder="GEPRO-..."
              autocomplete="off"
              spellcheck="false"
            />
            <button type="button" class="btn btn-primary" id="pro-modal-activate">Активировать</button>
          </div>
          <div class="card-caption" id="pro-modal-error" style="color:var(--danger);min-height:16px"></div>
        </div>
      </div>
    `,
    (bodyEl, close) => {
      const modalCard = bodyEl.closest(".modal-card");
      if (modalCard) modalCard.classList.add("modal-card-wide");

      const payBtn = bodyEl.querySelector("#pro-open-payment");
      const keyInput = bodyEl.querySelector("#pro-modal-key");
      const activateBtn = bodyEl.querySelector("#pro-modal-activate");
      const errEl = bodyEl.querySelector("#pro-modal-error");

      bodyEl.querySelectorAll("[data-select-plan]").forEach((card) => {
        card.addEventListener("click", () => {
          selectedPlanId = card.dataset.selectPlan;
          bodyEl.querySelectorAll("[data-select-plan]").forEach((c) => {
            c.classList.toggle("selected", c.dataset.selectPlan === selectedPlanId);
          });
          const sp = getSelectedPlan();
          if (payBtn && sp) {
            payBtn.textContent = `★ Перейти к оплате · ${sp.price} (${sp.name}) ↗`;
          }
        });
      });

      payBtn?.addEventListener("click", async () => {
        try {
          const sp = getSelectedPlan();
          await api.openProPayment(sp?.id || "pro_yearly");
          showToast(`Переход к оплате «${sp?.name || "PRO"}» открыт в браузере`);
        } catch (err) {
          showToast(err.message);
        }
      });

      async function doActivate() {
        const key = keyInput.value.trim();
        if (!key) {
          errEl.textContent = "Введите лицензионный ключ GEPRO-...";
          return;
        }
        errEl.textContent = "";
        activateBtn.disabled = true;
        activateBtn.textContent = "Проверка...";
        try {
          const bundle = await api.activateLicense(key);
          syncProBundle(store, bundle);
          if (modalCard) modalCard.classList.remove("modal-card-wide");
          close();
          showToast(`GameEdit ${bundle.license?.plan_label || "PRO"} активирован!`);
          if (typeof onActivated === "function") {
            onActivated(bundle);
          }
        } catch (err) {
          errEl.textContent = err.message;
          activateBtn.disabled = false;
          activateBtn.textContent = "Активировать";
        }
      }

      activateBtn?.addEventListener("click", doActivate);
      keyInput?.addEventListener("keydown", (e) => {
        if (e.key === "Enter") doActivate();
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

export function handleProError(err, store, onActivated = null) {
  if (err && err.code === "PRO_REQUIRED") {
    openProUpgradeModal(store, { featureId: err.feature || "", onActivated });
    return true;
  }
  showToast(err?.message || "Ошибка");
  return false;
}
