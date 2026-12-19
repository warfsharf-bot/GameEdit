/** GameEdit frontend bootstrapper. */

import { renderSidebarAd } from "./ads.js";
import { api } from "./bridge.js";
import { ModuleRouter } from "./router.js";
import { createAdminView } from "./modules/admin.js";
import { createConverterView } from "./modules/converter.js";
import { createGamesHubView } from "./modules/games_hub.js";
import { createCrosshairView } from "./modules/crosshair.js";
import { createMouseLabView } from "./modules/mouse_lab.js";
import { createWindowsTweaksView } from "./modules/windows_tweaks.js";
import { createProfilesView } from "./modules/profiles.js";
import { createSettingsView } from "./modules/settings.js";
import { openProUpgradeModal, syncProBundle, updateSidebarProBadge } from "./pro-ui.js";
import { applyAppearance } from "./theme.js";
import { escapeHtml, showToast } from "./ui-helpers.js";
import {
  openAppUpdateModal,
  syncUpdateState,
  triggerUpdateCheck,
  updateSidebarUpdateButton,
} from "./updater-ui.js";

const store = {
  app: { name: "GameEdit", version: "1.1.0" },
  update: {
    status: "idle",
    current_version: "1.1.0",
    latest_version: "1.1.0",
    update_available: false,
    can_self_update: false,
    progress_pct: 0,
  },
  games: [],
  accounts: [],
  activeAccount: null,
  isAdmin: false,
  googleAuth: { configured: false, source: "none", client_id_masked: "", has_client_secret: false, console_url: "" },
  license: { is_pro: false, plan: "free", plan_label: "Free", limits: { free_max_presets: 3, free_max_crosshairs: 3 } },
  ads: { hide_ads_for_pro: true, slots: {} },
  preferences: {},
  crosshairSettings: {},
  crosshairHotkeys: null,
  savedCrosshairs: [],
  crosshairCatalog: [],
  presets: [],
  history: [],
  windowsTweaks: null,
  scopeProfiles: [],
  overlay: { active: false, monitors: [] },
  gameHubs: [],
  proPlayers: [],
  configSensSupport: {},
  gameWatcher: null,
  gameWatcherProOnly: false,
  trayAvailable: false,
  currentAim: {
    gameId: "cs2",
    sensitivity: 1.25,
    dpi: 800,
    cmPer360: 41.56,
  },
};

async function boot() {
  try {
    const data = await api.getBootstrap();
    store.app = data.app;
    if (data.update) {
      store.update = { ...store.update, ...data.update };
    } else {
      store.update.current_version = data.app?.version || store.update.current_version;
    }
    store.games = data.games;
    store.accounts = data.accounts || [];
    store.activeAccount = data.active_account || null;
    store.isAdmin = Boolean(data.is_admin);
    store.googleAuth = data.google_auth || store.googleAuth;
    store.license = data.license || store.license;
    store.ads = data.ads || store.ads;
    store.preferences = data.preferences || {};
    store.crosshairSettings = data.crosshair_settings || {};
    store.crosshairHotkeys = data.crosshair_hotkeys || null;
    store.savedCrosshairs = data.saved_crosshairs || [];
    store.crosshairCatalog = data.crosshair_catalog || [];
    store.presets = data.presets || [];
    store.history = data.history || [];
    store.windowsTweaks = data.windows_tweaks;
    store.scopeProfiles = data.scope_profiles || [];
    store.overlay = data.overlay || { active: false, monitors: [] };
    store.gameHubs = data.game_hubs || [];
    store.proPlayers = data.pro_players || [];
    store.configSensSupport = data.config_sens_support || {};
    store.gameWatcher = data.game_watcher || null;
    store.gameWatcherProOnly = Boolean(data.game_watcher_pro_only);
    store.trayAvailable = Boolean(data.tray_available);

    applyAppearance(store.activeAccount);
    updateSidebarProBadge(store);
    updateSidebarUpdateButton(store);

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
        profiles: createProfilesView(store),
        mouse_lab: createMouseLabView(store),
        settings: createSettingsView(store),
        admin: createAdminView(store),
      },
    });
    store._router = router;

    renderSidebarAd(store, () =>
      openProUpgradeModal(store, {
        onActivated: () => router.navigate(router.activeId || "converter"),
      })
    );

    const proBtn = document.getElementById("sidebar-pro-btn");
    if (proBtn) {
      proBtn.addEventListener("click", () => {
        if (store.license?.is_pro) {
          router.navigate("settings");
        } else {
          openProUpgradeModal(store, {
            onActivated: () => router.navigate(router.activeId || "converter"),
          });
        }
      });
    }

    const accountBtn = document.getElementById("sidebar-account-btn");
    if (accountBtn) {
      accountBtn.addEventListener("click", () => {
        const isGuest = !store.activeAccount?.is_google;
        router.navigate("settings", isGuest ? { autoSignIn: true } : null);
      });
    }

    router.init(data.modules, "converter");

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
      watcherPillEl.addEventListener("click", () => router.navigate("mouse_lab", { tab: "watcher" }));
    }
    store._syncWatcherPill(store.gameWatcher);
    const pollWatcher = () => {
      if (document.hidden || !store.gameWatcher?.config?.enabled) return;
      api
        .getWatcherStatus()
        .then((st) => {
          store.gameWatcher = st;
          store._syncWatcherPill(st);
        })
        .catch(() => {});
    };
    setInterval(pollWatcher, 5000);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) pollWatcher();
    });

    // Silent background Remote Config sync (Ed25519 verified, 0ms boot delay)
    api
      .syncRemoteConfig()
      .then((syncRes) => {
        if (syncRes?.updated && syncRes.bundle) {
          syncProBundle(store, syncRes.bundle);
          if (router.activeId && router.activeId !== "admin") {
            router.navigate(router.activeId);
          }
        }
      })
      .catch(() => {});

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
