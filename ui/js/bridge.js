/**
 * Unified API bridge over PyWebView (`window.pywebview.api`)
 * with transparent HTTP fallback for `--web` dev mode.
 */

function isPyWebViewReady(method = "get_bootstrap") {
  return Boolean(
    window.pywebview &&
      window.pywebview.api &&
      typeof window.pywebview.api[method] === "function"
  );
}

function waitForPyWebView(timeoutMs = 8000, method = "get_bootstrap") {
  return new Promise((resolve) => {
    if (isPyWebViewReady(method)) {
      resolve(true);
      return;
    }
    let settled = false;
    const finish = (ok) => {
      if (!settled) {
        settled = true;
        clearInterval(poll);
        window.removeEventListener("pywebviewready", onReady);
        resolve(ok);
      }
    };
    const onReady = () => {
      if (isPyWebViewReady(method)) {
        finish(true);
      }
    };
    window.addEventListener("pywebviewready", onReady);
    const poll = setInterval(() => {
      if (isPyWebViewReady(method)) {
        finish(true);
      }
    }, 40);
    setTimeout(() => {
      finish(isPyWebViewReady(method));
    }, timeoutMs);
  });
}

let initialTransportCheck = null;

async function ensureTransport(method = "get_bootstrap") {
  if (isPyWebViewReady(method)) {
    return true;
  }
  if (initialTransportCheck === null) {
    initialTransportCheck = waitForPyWebView(8000, "get_bootstrap");
  }
  await initialTransportCheck;
  if (isPyWebViewReady(method)) {
    return true;
  }
  // If PyWebView object exists (desktop mode), never fall back to HTTP POST (405 on static server)
  if (window.pywebview) {
    return waitForPyWebView(4000, method);
  }
  return false;
}

async function invoke(method, payload = undefined) {
  const desktop = await ensureTransport(method);
  let response;

  if (desktop && isPyWebViewReady(method)) {
    response = payload === undefined
      ? await window.pywebview.api[method]()
      : await window.pywebview.api[method](payload);
  } else if (window.pywebview) {
    throw new Error(`PyWebView API метод "${method}" не инициализирован. Перезапустите GameEdit.`);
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
  calculatePsa: (payload) => invoke("calculate_psa", payload),
  encodeCrosshairCodes: (payload) => invoke("encode_crosshair_codes", payload),
  decodeCrosshairCode: (code) => invoke("decode_crosshair_code", { code }),
  encodeSetupCard: (payload) => invoke("encode_setup_card", payload),
  decodeSetupCard: (code) => invoke("decode_setup_card", { code }),
  savePngFile: (filename, dataUrl) => invoke("save_png_file", { filename, data_url: dataUrl }),
  pingGameServers: (gameId = "cs2") => invoke("ping_game_servers", { game_id: gameId }),
  listBoostableProcesses: () => invoke("list_boostable_processes"),
  runGameBoost: (processes, flushDns = false) =>
    invoke("run_game_boost", { processes, flush_dns: Boolean(flushDns) }),
  hideToTray: () => invoke("hide_to_tray"),
  getConfigSensSupport: () => invoke("get_config_sens_support"),
  readGameSensitivity: (gameId, customFile = null) =>
    invoke("read_game_sensitivity", { game_id: gameId, custom_file: customFile }),
  writeGameSensitivity: (gameId, sensitivity, customFile = null) =>
    invoke("write_game_sensitivity", { game_id: gameId, sensitivity, custom_file: customFile }),
  restoreGameSensitivity: (gameId) => invoke("restore_game_sensitivity", { game_id: gameId }),
  installCs2Autoexec: (content, customDir = null) =>
    invoke("install_cs2_autoexec", { content, custom_dir: customDir }),
  getWatcherStatus: () => invoke("get_watcher_status"),
  scanRunningGames: () => invoke("scan_running_games"),
  updateWatcherConfig: (payload) => invoke("update_watcher_config", payload),
  setWatcherRule: (payload) => invoke("set_watcher_rule", payload),
  deleteWatcherRule: (gameId) => invoke("delete_watcher_rule", { game_id: gameId }),
  saveTextFile: (filename, content) => invoke("save_text_file", { filename, content }),
  getOverlayState: () => invoke("get_overlay_state"),
  startOverlay: (payload) => invoke("start_overlay", payload),
  updateOverlay: (payload) => invoke("update_overlay", payload),
  stopOverlay: () => invoke("stop_overlay"),
  listGameHubs: () => invoke("list_game_hubs"),
  openConfigFolder: (path, gameId = null) =>
    invoke("open_config_folder", gameId ? { path, game_id: gameId } : { path }),
  getGameOptStatus: (gameId) => invoke("get_game_opt_status", { game_id: gameId }),
  pickGameConfigFolder: (gameId) => invoke("pick_game_config_folder", { game_id: gameId }),
  setGameConfigFolder: (gameId, path) => invoke("set_game_config_folder", { game_id: gameId, path }),
  resetGameConfigFolder: (gameId) => invoke("reset_game_config_folder", { game_id: gameId }),
  autoOptimizeGame: (gameId, profile = "esports", customFile = null) =>
    invoke("auto_optimize_game", { game_id: gameId, profile, custom_file: customFile }),
  restoreGameOptimization: (gameId) => invoke("restore_game_optimization", { game_id: gameId }),
  pickAndOptimizeGame: (gameId, profile = "esports") =>
    invoke("pick_and_optimize_game", { game_id: gameId, profile }),
  getConfigBuilderSchema: (gameId) => invoke("get_config_builder_schema", { game_id: gameId }),
  buildGameConfig: (payload) => invoke("build_game_config", payload),
  installGameConfig: (payload) => invoke("install_game_config", payload),
  restoreGameConfig: (gameId) => invoke("restore_game_config", { game_id: gameId }),
  listProPlayers: () => invoke("list_pro_players"),
  getCrosshairSettings: () => invoke("get_crosshair_settings"),
  updateCrosshairSettings: (updates) => invoke("update_crosshair_settings", updates),
  getCrosshairHotkeys: () => invoke("get_crosshair_hotkeys"),
  updateCrosshairHotkeys: (payload) => invoke("update_crosshair_hotkeys", payload),
  setHotkeysPaused: (paused) => invoke("set_hotkeys_paused", { paused: Boolean(paused) }),
  startHotkeyCapture: () => invoke("start_hotkey_capture"),
  pollHotkeyCapture: () => invoke("poll_hotkey_capture"),
  stopHotkeyCapture: () => invoke("stop_hotkey_capture"),
  getHotkeysStatus: () => invoke("get_hotkeys_status"),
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
  adminDeleteIssuedKey: (key) => invoke("admin_delete_issued_key", { key }),
  adminClearIssuedKeys: () => invoke("admin_clear_issued_keys"),
  adminGrantSelfPro: () => invoke("admin_grant_self_pro"),
  syncRemoteConfig: () => invoke("sync_remote_config"),
  getUpdateStatus: () => invoke("get_update_status"),
  checkForUpdates: () => invoke("check_for_updates"),
  installAppUpdate: () => invoke("install_app_update"),
  adminExportSignedConfig: () => invoke("admin_export_signed_config"),
  adminPublishGist: (payload = {}) => invoke("admin_publish_gist", payload),
};
