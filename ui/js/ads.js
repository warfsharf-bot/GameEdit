/** Ad Banner slots renderer for Free tier (automatically hidden for PRO subscribers). */

import { api } from "./bridge.js";
import { escapeHtml, showToast } from "./ui-helpers.js";

export function getVisibleAdSlot(store, slotId) {
  const slots = store?.ads?.slots;
  if (!slots || typeof slots !== "object") return null;
  const slot = slots[slotId];
  if (!slot || !slot.enabled) return null;
  return slot;
}

export function renderAdBannerHtml(store, slotId) {
  const slot = getVisibleAdSlot(store, slotId);
  if (!slot) return "";
  const accent = escapeHtml(slot.accent || "#38bdf8");

  return `
    <aside class="ad-banner-card" data-ad-slot="${escapeHtml(slot.id)}" style="--ad-accent:${accent}">
      <div class="ad-banner-content">
        <div class="ad-banner-top">
          <span class="ad-badge">${escapeHtml(slot.badge || "Реклама")}</span>
          <button type="button" class="ad-remove-pro-link" data-ad-open-pro="1">Убрать рекламу в PRO</button>
        </div>
        <div class="ad-banner-title">${escapeHtml(slot.title || "")}</div>
        ${slot.subtitle ? `<div class="ad-banner-sub">${escapeHtml(slot.subtitle)}</div>` : ""}
      </div>
      <div class="ad-banner-actions">
        <button type="button" class="btn btn-primary btn-sm ad-cta-btn" data-ad-click="${escapeHtml(slot.id)}">
          ${escapeHtml(slot.cta_text || "Подробнее ↗")}
        </button>
      </div>
    </aside>
  `;
}

export function bindAdBanners(container, store, onOpenPro) {
  if (!container) return;
  container.querySelectorAll("[data-ad-click]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      try {
        await api.openAdUrl(btn.dataset.adClick);
      } catch (err) {
        showToast(err.message);
      }
    });
  });

  container.querySelectorAll("[data-ad-open-pro]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (typeof onOpenPro === "function") {
        onOpenPro();
      }
    });
  });
}

export function renderSidebarAd(store, onOpenPro) {
  const host = document.getElementById("sidebar-ad-slot");
  if (!host) return;
  const slot = getVisibleAdSlot(store, "sidebar_compact");
  if (!slot) {
    host.innerHTML = "";
    host.classList.add("hidden");
    return;
  }
  const accent = escapeHtml(slot.accent || "#38bdf8");
  host.classList.remove("hidden");
  host.innerHTML = `
    <div class="sidebar-ad-card" style="--ad-accent:${accent}">
      <div class="sidebar-ad-top">
        <span class="ad-badge">${escapeHtml(slot.badge || "Реклама")}</span>
        <button type="button" class="ad-remove-pro-link" data-ad-open-pro="1" title="Отключить рекламу в PRO">✕ PRO</button>
      </div>
      <div class="sidebar-ad-title">${escapeHtml(slot.title || "")}</div>
      ${slot.subtitle ? `<div class="sidebar-ad-sub">${escapeHtml(slot.subtitle)}</div>` : ""}
      <button type="button" class="btn btn-ghost btn-sm sidebar-ad-btn" data-ad-click="${escapeHtml(slot.id)}">
        ${escapeHtml(slot.cta_text || "Подробнее ↗")}
      </button>
    </div>
  `;
  bindAdBanners(host, store, onOpenPro);
}
