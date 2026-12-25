/** Client-side modular router with main + bottom-pinned sidebar navigation. */

import { translateDom } from "./i18n.js";
import { escapeHtml, iconSvg } from "./ui-helpers.js";

export class ModuleRouter {
  constructor({ navEl, bottomNavEl, titleEl, subtitleEl, actionsEl, viewRootEl, views }) {
    this.navEl = navEl;
    this.bottomNavEl = bottomNavEl;
    this.titleEl = titleEl;
    this.subtitleEl = subtitleEl;
    this.actionsEl = actionsEl;
    this.viewRootEl = viewRootEl;
    this.views = views;
    this.modules = [];
    this.activeId = null;
    this.activeCleanup = null;
  }

  init(modules, initialId = "converter") {
    this.modules = modules;
    this.renderNav();
    this.navigate(initialId);
  }

  updateModules(modules) {
    this.modules = modules;
    this.renderNav();
    if (this.activeId && !modules.some((m) => m.id === this.activeId)) {
      this.navigate(modules[0]?.id || "converter");
    }
  }

  _buildNavButtons(list) {
    return list
      .map((mod) => {
        const badgeHtml = mod.badge
          ? `<span class="nav-badge ${escapeHtml(mod.status)}">${escapeHtml(mod.badge)}</span>`
          : "";
        return `
          <button type="button" class="nav-item ${mod.id === this.activeId ? "active" : ""}" data-module="${escapeHtml(mod.id)}">
            <span class="nav-icon">${iconSvg(mod.icon)}</span>
            <span class="nav-title">${escapeHtml(mod.short_title)}</span>
            ${badgeHtml}
          </button>
        `;
      })
      .join("");
  }

  renderNav() {
    const mainMods = this.modules
      .filter((m) => m.position !== "bottom")
      .sort((a, b) => {
        if (a.id === "profiles" && b.id !== "profiles") return 1;
        if (b.id === "profiles" && a.id !== "profiles") return -1;
        return (a.order ?? 0) - (b.order ?? 0);
      });
    const bottomMods = this.modules.filter((m) => m.position === "bottom");

    this.navEl.innerHTML = this._buildNavButtons(mainMods);
    if (this.bottomNavEl) {
      this.bottomNavEl.innerHTML = this._buildNavButtons(bottomMods);
    }

    const bindClicks = (container) => {
      if (!container) return;
      container.querySelectorAll(".nav-item").forEach((btn) => {
        btn.addEventListener("click", () => this.navigate(btn.dataset.module));
      });
    };
    bindClicks(this.navEl);
    bindClicks(this.bottomNavEl);
  }

  navigate(moduleId, params = null) {
    const mod = this.modules.find((m) => m.id === moduleId) || this.modules[0];
    if (!mod) return;

    if (typeof this.activeCleanup === "function") {
      this.activeCleanup();
      this.activeCleanup = null;
    }

    // Clear game-themed backdrop when leaving games hub
    const workspaceEl = document.querySelector(".workspace");
    if (workspaceEl && mod.id !== "games") {
      workspaceEl.classList.remove("game-themed");
      workspaceEl.style.backgroundImage = "";
    }

    this.activeId = mod.id;
    [this.navEl, this.bottomNavEl].forEach((container) => {
      if (!container) return;
      container.querySelectorAll(".nav-item").forEach((btn) => {
        btn.classList.toggle("active", btn.dataset.module === mod.id);
      });
    });

    this.titleEl.textContent = mod.title;
    this.subtitleEl.textContent = mod.description;
    this.actionsEl.innerHTML = "";
    this.viewRootEl.innerHTML = "";

    const mountFn = this.views[mod.id];
    if (typeof mountFn === "function") {
      this.activeCleanup = mountFn(this.viewRootEl, {
        module: mod,
        actionsEl: this.actionsEl,
        params,
        navigate: (id, nextParams) => this.navigate(id, nextParams),
      });
    }
    translateDom(document.body);
  }
}
