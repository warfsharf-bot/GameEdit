/**
 * Unified API bridge over PyWebView (`window.pywebview.api`)
 * with transparent HTTP fallback for `--web` dev mode.
 */

function waitForPyWebView(timeoutMs = 1500) {
  return new Promise((resolve) => {
    if (window.pywebview && window.pywebview.api) {
      resolve(true);
      return;
    }
    let settled = false;
    const onReady = () => {
      if (!settled) {
        settled = true;
        resolve(true);
      }
    };
    window.addEventListener("pywebviewready", onReady, { once: true });
    setTimeout(() => {
      if (!settled) {
        settled = true;
        resolve(Boolean(window.pywebview && window.pywebview.api));
      }
    }, timeoutMs);
  });
}

let isDesktopReady = null;

async function ensureTransport() {
  if (isDesktopReady === null) {
    isDesktopReady = await waitForPyWebView();
  }
  return isDesktopReady;
}

async function invoke(method, payload = undefined) {
  const desktop = await ensureTransport();
  let response;

  if (desktop && window.pywebview && window.pywebview.api && typeof window.pywebview.api[method] === "function") {
    response = payload === undefined
      ? await window.pywebview.api[method]()
      : await window.pywebview.api[method](payload);
  } else {
    const res = await fetch(`/api/${method}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload === undefined ? {} : payload),
    });
    if (!res.ok) {
      throw new Error(`HTTP ${res.status}`);
    }
    response = await res.json();
  }

  if (!response || !response.ok) {
    const err = new Error(response?.error || "Неизвестная ошибка API");
    if (response?.code) err.code = response.code;
    if (response?.feature) err.feature = response.feature;
    throw err;
  }
  return response.data;
}

export const api = {
  getBootstrap: () => invoke("get_bootstrap"),
  convert: (payload) => invoke("convert", payload),
  convertToAll: (payload) => invoke("convert_to_all", payload),
  savePreset: (payload) => invoke("save_preset", payload),
  listPresets: () => invoke("list_presets"),
  deletePreset: (id) => invoke("delete_preset", window.pywebview?.api ? id : { id }),
  listHistory: () => invoke("list_history"),
  clearHistory: () => invoke("clear_history"),
  updatePreferences: (updates) => invoke("update_preferences", updates),
  getTweaksState: () => invoke("get_tweaks_state"),
  setTweak: (id, enabled) => invoke("set_tweak", { id, enabled }),
  applyGamingTweaks: () => invoke("apply_gaming_tweaks"),
  revertAllTweaks: () => invoke("revert_all_tweaks"),
  runTweakAction: (action) => invoke("run_tweak_action", { action }),
  exportPresets: () => invoke("export_presets"),
  importPresets: (content) => invoke("import_presets", { content }),
  calculateAds: (payload) => invoke("calculate_ads", payload),
  calculateStretch: (payload) => invoke("calculate_stretch", payload),
  generateAutoexec: (payload) => invoke("generate_autoexec", payload),
  saveTextFile: (filename, content) => invoke("save_text_file", { filename, content }),
  getOverlayState: () => invoke("get_overlay_state"),
  startOverlay: (payload) => invoke("start_overlay", payload),
  updateOverlay: (payload) => invoke("update_overlay", payload),
  stopOverlay: () => invoke("stop_overlay"),
  listGameHubs: () => invoke("list_game_hubs"),
  openConfigFolder: (path) => invoke("open_config_folder", { path }),
  getGameOptStatus: (gameId) => invoke("get_game_opt_status", { game_id: gameId }),
  autoOptimizeGame: (gameId, profile = "esports", customFile = null) =>
    invoke("auto_optimize_game", { game_id: gameId, profile, custom_file: customFile }),
  restoreGameOptimization: (gameId) => invoke("restore_game_optimization", { game_id: gameId }),
  pickAndOptimizeGame: (gameId, profile = "esports") =>
    invoke("pick_and_optimize_game", { game_id: gameId, profile }),
  listProPlayers: () => invoke("list_pro_players"),
  getCrosshairSettings: () => invoke("get_crosshair_settings"),
  updateCrosshairSettings: (updates) => invoke("update_crosshair_settings", updates),
  listSavedCrosshairs: () => invoke("list_saved_crosshairs"),
  saveCrosshair: (payload) => invoke("save_crosshair", payload),
  deleteSavedCrosshair: (id) => invoke("delete_saved_crosshair", { id }),
  exportCrosshairs: () => invoke("export_crosshairs"),
  importCrosshairs: (content) => invoke("import_crosshairs", { content }),
  listCrosshairCatalog: () => invoke("list_crosshair_catalog"),
  listAccounts: () => invoke("list_accounts"),
  getGoogleAuthConfig: () => invoke("get_google_auth_config"),
  saveGoogleOAuthConfig: (payload) => invoke("save_google_oauth_config", payload),
  clearGoogleOAuthConfig: () => invoke("clear_google_oauth_config"),
  startGoogleAuth: (payload = {}) => invoke("start_google_auth", payload),
  getGoogleAuthStatus: () => invoke("get_google_auth_status"),
  cancelGoogleAuth: () => invoke("cancel_google_auth"),
  refreshGoogleAccount: (accountId = null) =>
    invoke("refresh_google_account", accountId ? { account_id: accountId } : {}),
  signOutGoogleAccount: (accountId = null) =>
    invoke("sign_out_google_account", accountId ? { account_id: accountId } : {}),
  openGoogleUrl: (url) => invoke("open_google_url", { url }),
  switchAccount: (accountId) => invoke("switch_account", { account_id: accountId }),
  updateAccount: (payload) => invoke("update_account", payload),
  getLicenseStatus: () => invoke("get_license_status"),
  activateLicense: (key) => invoke("activate_license", { key }),
  deactivateLicense: () => invoke("deactivate_license"),
  openProPayment: (planId = "pro_yearly") => invoke("open_pro_payment", { plan_id: planId }),
  openAdUrl: (slotId) => invoke("open_ad_url", { slot_id: slotId }),
  getAdminDashboard: () => invoke("get_admin_dashboard"),
  adminImportOwnerKey: (hexSeed) => invoke("admin_import_owner_key", { hex_seed: hexSeed }),
  adminClearOwnerKey: () => invoke("admin_clear_owner_key"),
  adminSaveConfig: (payload) => invoke("admin_save_config", payload),
  adminMintKeys: (payload) => invoke("admin_mint_keys", payload),
  adminGrantSelfPro: () => invoke("admin_grant_self_pro"),
  syncRemoteConfig: () => invoke("sync_remote_config"),
  adminExportSignedConfig: () => invoke("admin_export_signed_config"),
  adminPublishGist: (payload = {}) => invoke("admin_publish_gist", payload),
};
