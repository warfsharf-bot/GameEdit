/** Shared UI helpers: icons, escaping, toasts, modals, searchable game picker. */

import { renderBannerSvg } from "./banners.js";
import { translateText } from "./i18n.js";

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

const ICONS = {
  crosshair: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="7"/><line x1="12" y1="2" x2="12" y2="6"/><line x1="12" y1="18" x2="12" y2="22"/><line x1="2" y1="12" x2="6" y2="12"/><line x1="18" y1="12" x2="22" y2="12"/></svg>`,
  bookmark: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/></svg>`,
  sliders: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>`,
  trophy: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6"/><path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18"/><path d="M4 22h16"/><path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22"/><path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22"/><path d="M18 2H6v7a6 6 0 0 0 12 0V2Z"/></svg>`,
  swap: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M7 16V4m0 0L3 8m4-4l4 4"/><path d="M17 8v12m0 0l4-4m-4 4l-4-4"/></svg>`,
  copy: `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
  chevron: `<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2"><polyline points="6 9 12 15 18 9"/></svg>`,
  zap: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`,
  gamepad: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><line x1="6" y1="12" x2="10" y2="12"/><line x1="8" y1="10" x2="8" y2="14"/><line x1="15" y1="13" x2="15.01" y2="13"/><line x1="18" y1="11" x2="18.01" y2="11"/><rect x="2" y="6" width="20" height="12" rx="4"/></svg>`,
  target: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><line x1="12" y1="2" x2="12" y2="5"/><line x1="12" y1="19" x2="12" y2="22"/><line x1="2" y1="12" x2="5" y2="12"/><line x1="19" y1="12" x2="22" y2="12"/></svg>`,
  shield: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/><path d="M9 12l2 2 4-4"/></svg>`,
  mouse: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><rect x="6" y="2" width="12" height="20" rx="6"/><line x1="12" y1="6" x2="12" y2="10"/></svg>`,
  radar: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5" fill="currentColor"/><line x1="12" y1="12" x2="18.5" y2="5.5"/></svg>`,
  activity: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>`,
  settings: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`,
};

export function renderSectionHero({ banner, eyebrow = "", title, description, chips = [] }) {
  const eyebrowHtml = eyebrow
    ? `<span class="section-hero-eyebrow">${escapeHtml(eyebrow)}</span>`
    : "";
  const chipsHtml = chips.length
    ? `<div class="section-hero-chips">${chips
        .map((c) => `<span class="hero-chip">${escapeHtml(c)}</span>`)
        .join("")}</div>`
    : "";
  return `
    <section class="section-hero">
      ${renderBannerSvg(banner, "section-hero-bg")}
      <div class="section-hero-scrim"></div>
      <div class="section-hero-content">
        ${eyebrowHtml}
        <h2 class="section-hero-title">${escapeHtml(title)}</h2>
        <p class="section-hero-desc">${escapeHtml(description)}</p>
      </div>
      ${chipsHtml}
    </section>
  `;
}

export function iconSvg(name) {
  return ICONS[name] || ICONS.crosshair;
}

export function showToast(message) {
  const container = document.getElementById("toast-container");
  if (!container) return;
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = translateText(message);
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = "0";
    el.style.transition = "opacity 0.18s ease";
    setTimeout(() => el.remove(), 200);
  }, 2400);
}

export async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    return ok;
  }
}

export function openModal(title, bodyHtml, onBind) {
  const backdrop = document.getElementById("modal-backdrop");
  const titleEl = document.getElementById("modal-title");
  const bodyEl = document.getElementById("modal-body");
  const closeBtn = document.getElementById("modal-close");

  titleEl.textContent = translateText(title);
  bodyEl.innerHTML = bodyHtml;
  backdrop.classList.remove("hidden");

  const close = () => {
    backdrop.classList.add("hidden");
    bodyEl.innerHTML = "";
    backdrop.removeEventListener("click", onBackdrop);
    closeBtn.removeEventListener("click", close);
  };

  const onBackdrop = (ev) => {
    if (ev.target === backdrop) close();
  };

  backdrop.addEventListener("click", onBackdrop);
  closeBtn.addEventListener("click", close);
  if (typeof onBind === "function") {
    onBind(bodyEl, close);
  }
}

const GAME_ICON_IDS = new Set([
  "cs2",
  "valorant",
  "apex",
  "overwatch2",
  "warzone",
  "fortnite",
  "r6s",
  "pubg",
  "marvel_rivals",
  "the_finals",
  "deadlock",
  "rust",
  "tarkov",
  "minecraft",
  "tf2",
  "quake",
  "destiny2",
  "halo_infinite",
  "kovaaks",
  "aimlabs",
  "dbd",
]);

const FULL_BLEED_ICONS = new Set([
  "cs2",
  "apex",
  "warzone",
  "fortnite",
  "marvel_rivals",
  "the_finals",
  "rust",
  "halo_infinite",
  "dbd",
]);

export function renderGameThumb(game, size = "md") {
  const id = game.id || game.game_id;
  const name = game.name || game.game_name || id;
  const shortName = game.short_name || String(id || "").toUpperCase().slice(0, 4);
  const color = game.color || "#38bdf8";
  const sizeClass = size === "sm" ? "game-thumb-sm" : size === "lg" ? "game-thumb-lg" : "";

  if (!GAME_ICON_IDS.has(id)) {
    return `<span class="game-badge" style="background:${escapeHtml(color)}">${escapeHtml(shortName)}</span>`;
  }

  const bleedClass = FULL_BLEED_ICONS.has(id) ? "full-bleed" : "";
  return `
    <span class="game-thumb ${sizeClass} ${bleedClass}">
      <img
        src="assets/game_icons/${escapeHtml(id)}.png"
        alt="${escapeHtml(name)}"
        loading="lazy"
      />
    </span>
  `;
}

/**
 * Mounts an accessible, searchable game dropdown inside `container`.
 */
export function mountGamePicker(container, { games, selectedId, onChange }) {
  let currentId = selectedId;
  let isOpen = false;

  const findGame = (id) => games.find((g) => g.id === id) || games[0];

  function renderOptions(listEl, query = "") {
    const q = query.trim().toLowerCase();
    const filtered = games.filter((g) => {
      if (!q) return true;
      const hay = [g.name, g.short_name, g.category, g.engine, ...(g.aliases || [])]
        .join(" ")
        .toLowerCase();
      return hay.includes(q);
    });

    if (!filtered.length) {
      listEl.innerHTML = `<div class="empty-state">Игра не найдена</div>`;
      return;
    }

    listEl.innerHTML = filtered
      .map(
        (g) => `
      <button type="button" class="game-option ${g.id === currentId ? "selected" : ""}" data-id="${escapeHtml(g.id)}">
        ${renderGameThumb(g, "md")}
        <span class="game-meta">
          <div class="game-meta-name">${escapeHtml(g.name)}</div>
          <div class="game-meta-sub">${escapeHtml(g.category)} · ${escapeHtml(g.engine)}</div>
        </span>
      </button>`
      )
      .join("");
  }

  function render() {
    const game = findGame(currentId);
    container.innerHTML = `
      <div class="game-picker ${isOpen ? "open" : ""}">
        <button type="button" class="game-picker-trigger">
          ${renderGameThumb(game, "lg")}
          <span class="game-meta">
            <div class="game-meta-name">${escapeHtml(game.name)}</div>
            <div class="game-meta-sub">${escapeHtml(game.category)} · ${escapeHtml(game.engine)}</div>
          </span>
          <span class="game-picker-chevron">${iconSvg("chevron")}</span>
        </button>
        <div class="game-picker-dropdown ${isOpen ? "" : "hidden"}">
          <div class="game-picker-search-wrap">
            <input type="text" class="game-picker-search" placeholder="Поиск игры (CS2, Валорант, PUBG...)" />
          </div>
          <div class="game-picker-list"></div>
        </div>
      </div>
    `;

    const picker = container.querySelector(".game-picker");
    const trigger = container.querySelector(".game-picker-trigger");
    const dropdown = container.querySelector(".game-picker-dropdown");
    const searchInput = container.querySelector(".game-picker-search");
    const listEl = container.querySelector(".game-picker-list");

    renderOptions(listEl);

    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      isOpen = !isOpen;
      picker.classList.toggle("open", isOpen);
      dropdown.classList.toggle("hidden", !isOpen);
      if (isOpen) {
        searchInput.value = "";
        renderOptions(listEl);
        setTimeout(() => searchInput.focus(), 10);
      }
    });

    searchInput.addEventListener("input", () => {
      renderOptions(listEl, searchInput.value);
    });

    searchInput.addEventListener("click", (e) => e.stopPropagation());

    listEl.addEventListener("click", (e) => {
      const btn = e.target.closest(".game-option");
      if (!btn) return;
      const nextId = btn.dataset.id;
      currentId = nextId;
      isOpen = false;
      render();
      onChange(nextId);
    });
  }

  const onOutsideClick = (e) => {
    if (isOpen && !container.contains(e.target)) {
      isOpen = false;
      const picker = container.querySelector(".game-picker");
      const dropdown = container.querySelector(".game-picker-dropdown");
      if (picker) picker.classList.remove("open");
      if (dropdown) dropdown.classList.add("hidden");
    }
  };
  document.addEventListener("click", onOutsideClick);

  render();

  return {
    setValue(nextId) {
      currentId = nextId;
      isOpen = false;
      render();
    },
    destroy() {
      document.removeEventListener("click", onOutsideClick);
    },
  };
}
