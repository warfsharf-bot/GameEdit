/** GameEdit frontend bootstrapper. */

import { renderSidebarAd } from "./ads.js";
import { api } from "./bridge.js";
import { getLanguage, initI18n, setLanguage, translateDom } from "./i18n.js";
import { ModuleRouter } from "./router.js";
import { createConverterView } from "./modules/converter.js";
import { createGamesHubView } from "./modules/games_hub.js";
import { createCrosshairView } from "./modules/crosshair.js";
import { createFpsOverlayView } from "./modules/fps_overlay.js";
import { createGameWatcherView } from "./modules/game_watcher.js";
import { createMouseLabView } from "./modules/mouse_lab.js";
import { createWindowsTweaksView } from "./modules/windows_tweaks.js";
import { createProfilesView } from "./modules/profiles.js";
import { createSettingsView } from "./modules/settings.js";
import { openSupportAuthorModal } from "./pro-ui.js";
import { applyAppearance } from "./theme.js";
import { escapeHtml, showToast } from "./ui-helpers.js";
import {
  openAppUpdateModal,
  syncUpdateState,
  triggerUpdateCheck,
  updateSidebarUpdateButton,
} from "./updater-ui.js";

const store = {
  app: { name: "GameEdit", version: "1.2.0", license: "MIT" },
  support: { github_url: "", telegram_url: "", donation_alerts_url: "", license: "MIT" },
  ads: { enabled: false, slots: {} },
  update: {
    status: "idle",
    current_version: "1.2.0",
    latest_version: "1.2.0",
    update_available: false,
    can_self_update: false,
    progress_pct: 0,
  },
  games: [],
  activeAccount: null,
  preferences: {},
  crosshairSettings: {},
  crosshairHotkeys: null,
  savedCrosshairs: [],
  crosshairCatalog: [],
  presets: [],
  history: [],
  windowsTweaks: null,
  hardware: null,
  scopeProfiles: [],
  overlay: { active: false, monitors: [] },
  fpsOverlay: { active: false, config: null, monitors: [], fullscreen_compat: null, telemetry: null, osd_lines: [] },
  gameHubs: [],
  proPlayers: [],
  configSensSupport: {},
  gameWatcher: null,
  trayAvailable: false,
  currentAim: {
    gameId: "cs2",
    sensitivity: 1.25,
    dpi: 800,
    cmPer360: 41.56,
  },
};

const MAX_ICON_SVG = `<svg viewBox="0 0 12 12" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.25"><rect x="2.2" y="2.2" width="7.6" height="7.6" rx="1"/></svg>`;
const RESTORE_ICON_SVG = `<svg viewBox="0 0 12 12" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.2"><rect x="2" y="3.5" width="6.5" height="6.5" rx="0.9"/><path d="M4.2 3.5V2.4c0-.5.4-.9.9-.9h4.5c.5 0 .9.4.9.9v4.5c0 .5-.4.9-.9.9H8.5"/></svg>`;

let titlebarBound = false;

async function initCustomTitlebar() {
  if (titlebarBound) return;
  const controls = document.getElementById("window-controls");
  const dragEl = document.getElementById("titlebar-drag");
  const minBtn = document.getElementById("win-btn-min");
  const maxBtn = document.getElementById("win-btn-max");
  const closeBtn = document.getElementById("win-btn-close");

  let st = null;
  try {
    st = await api.windowGetState();
  } catch {
    st = null;
  }

  const isDesktop = Boolean(window.pywebview?.api || st?.frameless);
  if (!isDesktop) {
    controls?.classList.add("hidden");
    return;
  }

  titlebarBound = true;
  controls?.classList.remove("hidden");
  document.body.classList.add("is-frameless");

  const syncMaxUi = (maximized) => {
    document.body.classList.toggle("is-maximized", Boolean(maximized));
    if (maxBtn) {
      maxBtn.innerHTML = maximized ? RESTORE_ICON_SVG : MAX_ICON_SVG;
      maxBtn.title = maximized ? "Восстановить" : "Развернуть";
      maxBtn.setAttribute("aria-label", maximized ? "Восстановить" : "Развернуть");
    }
  };

  if (st) {
    syncMaxUi(Boolean(st.maximized));
  }

  minBtn?.addEventListener("click", () => {
    api.windowMinimize().catch(() => {});
  });

  const toggleMaximize = () => {
    api.windowToggleMaximize()
      .then((res) => {
        if (res) syncMaxUi(Boolean(res.maximized));
      })
      .catch(() => {});
  };

  maxBtn?.addEventListener("click", toggleMaximize);
  dragEl?.addEventListener("dblclick", toggleMaximize);

  closeBtn?.addEventListener("click", () => {
    api.windowClose().catch(() => {});
  });

  // 8-direction frameless border resize
  document.querySelectorAll(".win-resize-edge").forEach((edgeEl) => {
    edgeEl.addEventListener("mousedown", async (ev) => {
      if (ev.button !== 0 || document.body.classList.contains("is-maximized")) return;
      ev.preventDefault();
      const dir = edgeEl.dataset.resize || "";
      let st;
      try {
        st = await api.windowGetState();
      } catch {
        return;
      }
      if (!st?.rect || st.maximized) return;
      const dpr = window.devicePixelRatio || 1;
      const [startX, startY, startW, startH] = st.rect;
      const mouseStartX = ev.screenX * dpr;
      const mouseStartY = ev.screenY * dpr;
      const minW = Math.round(980 * dpr);
      const minH = Math.round(640 * dpr);
      let rafPending = false;
      let nextBounds = null;

      const flushBounds = () => {
        rafPending = false;
        if (!nextBounds) return;
        const b = nextBounds;
        nextBounds = null;
        api.windowSetBounds(b[0], b[1], b[2], b[3]).catch(() => {});
      };

      const onMove = (moveEv) => {
        const dx = Math.round(moveEv.screenX * dpr - mouseStartX);
        const dy = Math.round(moveEv.screenY * dpr - mouseStartY);
        let x = startX;
        let y = startY;
        let w = startW;
        let h = startH;

        if (dir.includes("e")) w = Math.max(minW, startW + dx);
        if (dir.includes("s")) h = Math.max(minH, startH + dy);
        if (dir.includes("w")) {
          const nw = Math.max(minW, startW - dx);
          x = startX + (startW - nw);
          w = nw;
        }
        if (dir.includes("n")) {
          const nh = Math.max(minH, startH - dy);
          y = startY + (startH - nh);
          h = nh;
        }
        nextBounds = [x, y, w, h];
        if (!rafPending) {
          rafPending = true;
          requestAnimationFrame(flushBounds);
        }
      };

      const onUp = () => {
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
      };

      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
  });
}

async function boot() {
  initCustomTitlebar();
  try {
    const data = await api.getBootstrap();
    store.app = data.app;
    if (data.support) {
      store.support = { ...store.support, ...data.support };
    }
    if (data.ads) {
      store.ads = data.ads;
    }
    if (data.update) {
      store.update = { ...store.update, ...data.update };
    } else {
      store.update.current_version = data.app?.version || store.update.current_version;
    }
    store.games = data.games;
    store.activeAccount = data.active_account || null;
    store.preferences = data.preferences || {};
    store.crosshairSettings = data.crosshair_settings || {};
    store.crosshairHotkeys = data.crosshair_hotkeys || null;
    store.savedCrosshairs = data.saved_crosshairs || [];
    store.crosshairCatalog = data.crosshair_catalog || [];
    store.presets = data.presets || [];
    store.history = data.history || [];
    store.windowsTweaks = data.windows_tweaks;
    store.hardware = data.hardware || null;
    store.scopeProfiles = data.scope_profiles || [];
    store.overlay = data.overlay || { active: false, monitors: [] };
    store.fpsOverlay = data.fps_overlay || store.fpsOverlay;
    store.gameHubs = data.game_hubs || [];
    store.proPlayers = data.pro_players || [];
    store.configSensSupport = data.config_sens_support || {};
    store.gameWatcher = data.game_watcher || null;
    store.trayAvailable = Boolean(data.tray_available);

    applyAppearance(store.activeAccount);
    await initI18n(store.preferences?.language || "ru");
    store._setLanguage = async (langCode) => {
      const clean = String(langCode || "ru").trim().toLowerCase();
      if (clean === getLanguage()) return;
      const applied = await setLanguage(clean);
      if (store.preferences) store.preferences.language = applied;
    };
    updateSidebarUpdateButton(store);
    renderSidebarAd(store);

    const updateBtn = document.getElementById("sidebar-update-btn");
    if (updateBtn) {
      updateBtn.addEventListener("click", () => {
        openAppUpdateModal(store, { autoCheck: true });
      });
    }

    const router = new ModuleRouter({
      navEl: document.getElementById("sidebar-nav"),
      bottomNavEl: document.getElementById("sidebar-bottom-nav"),
      titleEl: document.getElementById("page-title"),
      subtitleEl: document.getElementById("page-subtitle"),
      actionsEl: document.getElementById("topbar-actions"),
      viewRootEl: document.getElementById("view-root"),
      views: {
        converter: createConverterView(store),
        games: createGamesHubView(store),
        crosshair: createCrosshairView(store),
        windows_tweaks: createWindowsTweaksView(store),
        fps_overlay: createFpsOverlayView(store),
        mouse_lab: createMouseLabView(store),
        game_watcher: createGameWatcherView(store),
        profiles: createProfilesView(store),
        settings: createSettingsView(store),
      },
    });
    store._router = router;

    const proBtn = document.getElementById("sidebar-pro-btn");
    if (proBtn) {
      proBtn.addEventListener("click", () => {
        openSupportAuthorModal(store);
      });
    }

    router.init(data.modules, "converter");
    translateDom(document.body);

    // Live Game Watcher sidebar pill (shown when a supported game is running)
    const watcherPillEl = document.getElementById("sidebar-watcher-pill");
    const gamesByIdMap = Object.fromEntries((store.games || []).map((g) => [g.id, g]));
    store._syncWatcherPill = (st) => {
      if (!watcherPillEl) return;
      const activeId = st?.active_game;
      if (activeId) {
        const g = gamesByIdMap[activeId];
        watcherPillEl.textContent = `● В игре: ${g?.short_name || activeId}`;
        watcherPillEl.classList.remove("hidden");
      } else {
        watcherPillEl.classList.add("hidden");
      }
    };
    if (watcherPillEl) {
      watcherPillEl.addEventListener("click", () => router.navigate("game_watcher"));
    }
    store._syncWatcherPill(store.gameWatcher);
    let watcherPollTick = 0;
    const pollWatcher = (force = false) => {
      if (document.hidden) return;
      watcherPollTick += 1;
      if (!force && !store.gameWatcher?.config?.enabled && watcherPollTick % 3 !== 0) {
        return;
      }
      api
        .getWatcherStatus()
        .then((st) => {
          store.gameWatcher = st;
          store._syncWatcherPill(st);
        })
        .catch(() => {});
    };
    setInterval(() => pollWatcher(false), 5000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) pollWatcher(true);
    });

    // Silent background app update check (0ms boot delay)
    setTimeout(() => {
      triggerUpdateCheck(store, { silent: true })
        .then((st) => {
          if (st) syncUpdateState(store, st);
        })
        .catch(() => {});
    }, 1200);
  } catch (err) {
    document.getElementById("view-root").innerHTML = `
      <div class="card">
        <h3>Ошибка инициализации</h3>
        <p>${escapeHtml(err.message)}</p>
      </div>
    `;
    showToast(`Ошибка запуска: ${err.message}`);
  }
}

document.addEventListener("DOMContentLoaded", boot);
