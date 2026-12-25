/** Windows tweaks module view (Gaming + Network/Audio + System tweaks, Pre-Flight Check, Ping & DNS, Startup Manager, Game Boost). */

import { api } from "../bridge.js";
import { renderHardwareRecsList, renderHardwareSpecsGrid, renderUpgradeAdvisorHtml } from "../hardware-ui.js";
import { escapeHtml, openModal, renderSectionHero, showToast } from "../ui-helpers.js";

const CATEGORIES = [
  { id: "all", label: "Все твики" },
  { id: "mouse", label: "Мышь и ввод" },
  { id: "gaming", label: "Игровая производительность" },
  { id: "network_audio", label: "Сеть и звук" },
  { id: "system", label: "Базовые системные" },
];

const STARTUP_FILTERS = [
  { id: "all", label: "Все" },
  { id: "recommended", label: "Можно отключить" },
  { id: "enabled", label: "Активные" },
  { id: "disabled", label: "Отключённые" },
];

const UWP_MODES = [
  { id: "bloatware", label: "Только Bloatware" },
  { id: "standard", label: "Bloatware + стандартные" },
  { id: "all", label: "Все установленные UWP" },
];

const PING_GAMES = [
  { id: "cs2", label: "CS2 (Valve)" },
  { id: "faceit", label: "FACEIT" },
  { id: "valorant", label: "VALORANT" },
  { id: "apex", label: "Apex Legends" },
  { id: "fortnite", label: "Fortnite" },
  { id: "pubg", label: "PUBG" },
  { id: "overwatch2", label: "Overwatch 2" },
  { id: "r6s", label: "R6 Siege" },
  { id: "warzone", label: "Warzone" },
  { id: "tarkov", label: "Tarkov" },
  { id: "rust", label: "Rust" },
  { id: "marvel_rivals", label: "Marvel Rivals" },
  { id: "dbd", label: "Dead by Daylight" },
];

export function createWindowsTweaksView(store) {
  return function mountWindowsTweaks(root, { actionsEl, params }) {
    let disposed = false;
    let activeTab = params?.tab || "tweaks"; // tweaks | upgrade | ping | startup | uwp | boost
    let activeCategory = "all";
    let state = store.windowsTweaks || {
      is_admin: false,
      total_count: 0,
      enabled_count: 0,
      tweaks: [],
    };
    let busy = false;

    // Pre-Flight PC readiness & hardware telemetry state
    let preflight = null;
    let preflightLoading = false;
    let hardwareProfile = store.hardware || null;
    let hardwareLoading = false;
    const UPGRADE_GAMES = [
      ["cs2", "Counter-Strike 2"],
      ["valorant", "VALORANT"],
      ["pubg", "PUBG: BATTLEGROUNDS"],
      ["apex", "Apex Legends"],
      ["fortnite", "Fortnite"],
      ["overwatch2", "Overwatch 2"],
      ["r6s", "Rainbow Six Siege"],
      ["warzone", "Call of Duty: Warzone / BO6"],
      ["tarkov", "Escape from Tarkov"],
      ["rust", "Rust"],
      ["marvel_rivals", "Marvel Rivals"],
      ["the_finals", "THE FINALS"],
      ["deadlock", "Deadlock"],
      ["minecraft", "Minecraft (Java)"],
      ["dbd", "Dead by Daylight"],
    ];
    let upgradeGameId =
      (store.gameWatcher?.active_game && UPGRADE_GAMES.some(([id]) => id === store.gameWatcher.active_game))
        ? store.gameWatcher.active_game
        : "cs2";
    let upgradePlan = null;
    let upgradeLoading = false;
    let upgradeError = "";

    // Ping Checker state
    let pingGameId = "cs2";
    let pingLoading = false;
    let pingResult = null;

    // Gaming DNS Benchmark state
    let dnsLoading = false;
    let dnsApplying = null;
    let dnsResult = null;

    // Startup Manager state
    let startupState = null;
    let startupLoading = false;
    let startupBusy = false;
    let startupFilter = "all";

    // UWP Apps Remover state
    let uwpState = null;
    let uwpLoading = false;
    let uwpRemoving = false;
    let uwpMode = "bloatware"; // bloatware | standard | all
    let uwpSelected = new Set();
    let uwpDeprovision = false;
    let uwpLastResult = null;

    // Game Boost state
    let boostScan = null;
    let boostSelected = new Set();
    let boostFlushDns = true;
    let boostTrimRam = true;
    let boostRunning = false;
    let boostLastResult = null;

    // System Checklist state
    let checklist = null;
    let checklistLoading = false;

    // Unified Rollback Center & Shader Cache state
    let rollbackOverview = null;
    let rollbackLoading = false;
    let rollbackBusy = false;
    let shaderScan = null;
    let shaderLoading = false;
    let shaderCleaning = false;

    // Real FPS Log Comparator + Built-in Transparent FPS OSD state
    let fpsBeforeName = "";
    let fpsBeforeContent = "";
    let fpsAfterName = "";
    let fpsAfterContent = "";
    let fpsCompareResult = null;
    let fpsCompareLoading = false;
    let fpsCompareError = "";

    let fpsOsdState = store.fpsOverlay || {
      active: false,
      visible_now: false,
      attached_process: "",
      telemetry_running: false,
      windows_autostart: false,
      config: {
        preset: "default",
        attach_mode: "games",
        target_process: "",
        auto_start: false,
        layout: "vertical",
        position: "top_left",
        monitor_index: 0,
        offset_x: 16,
        offset_y: 16,
        scale: 1.0,
        opacity: 230,
        show_bg: false,
        show_fps: true,
        show_frametime: true,
        show_lows: true,
        show_graph: false,
        show_gpu: true,
        show_gpu_extra: true,
        show_vram: true,
        show_cpu: true,
        show_ram: true,
        show_disk: false,
        show_process: false,
        show_clock: false,
        refresh_ms: 500,
        hotkeys_enabled: true,
        hotkey_toggle: "Shift+Alt+F",
        hotkey_record: "Shift+Alt+B",
      },
      monitors: [],
      running_apps: [],
      fullscreen_compat: null,
      telemetry: null,
      osd_lines: [],
    };
    let fpsOsdBusy = false;
    let fpsRecBusy = false;
    let fpsFsoBusy = false;
    let fpsWinAutostartBusy = false;
    let fpsLastCapture = null;
    let fpsLivePollTimer = null;
    let fpsPollInFlight = false;
    let fpsPatchDebounce = null;

    const OSD_PALETTE = {
      accent: "#f59e0b",
      fps: "#fef08a",
      frametime: "#fed7aa",
      gpu: "#38bdf8",
      cpu: "#4ade80",
      ram: "#c084fc",
      muted: "#e2e8f0",
      graph: "#38bdf8",
      spike: "#fb7185",
    };

    function renderOsdLiveBoxHtml(cfg, lines, telemetry) {
      const pal = OSD_PALETTE;
      const toneColor = (tone) => pal[tone] || pal.fps;
      const safeLines = lines && lines.length ? lines : [{ label: "FPS", value: "-- FPS", tone: "fps" }];
      const bodyHtml =
        cfg.layout === "horizontal"
          ? `<div class="fps-osd-horizontal">${safeLines
              .map(
                (ln, idx) => `
                  ${idx > 0 ? `<span style="color:${pal.muted};opacity:0.5">|</span>` : ""}
                  <span class="fps-osd-hitem">
                    <span style="color:${ln.tone === "gpu" || ln.tone === "cpu" || ln.tone === "ram" || ln.tone === "spike" ? toneColor(ln.tone) : pal.accent}">${escapeHtml(ln.label)}</span>
                    <span style="color:${toneColor(ln.tone)}">${escapeHtml(ln.value)}</span>
                  </span>`
              )
              .join("")}</div>`
          : safeLines
              .map(
                (ln) => `
                  <div class="fps-osd-row">
                    <span style="color:${ln.tone === "gpu" || ln.tone === "cpu" || ln.tone === "ram" || ln.tone === "spike" ? toneColor(ln.tone) : pal.accent}">${escapeHtml(ln.label)}</span>
                    <span style="color:${toneColor(ln.tone)}">${escapeHtml(ln.value)}</span>
                  </div>`
              )
              .join("");

      let graphHtml = "";
      if (cfg.show_graph && cfg.layout !== "compact") {
        const samples = telemetry?.frametime_graph || [];
        const gw = 220;
        const gh = 38;
        const maxMs = Math.max(35, Math.min(100, samples.length ? Math.max(...samples) * 1.15 : 35));
        const refY = (gh - 3 - (16.67 / maxMs) * (gh - 6)).toFixed(1);
        const pts =
          samples.length >= 2
            ? samples
                .map((v, i) => {
                  const x = (2 + (i / (samples.length - 1)) * (gw - 4)).toFixed(1);
                  const y = (gh - 2 - (Math.min(v, maxMs) / maxMs) * (gh - 4)).toFixed(1);
                  return `${x},${y}`;
                })
                .join(" ")
            : "";
        graphHtml = `
          <div class="fps-osd-graph-box ${cfg.show_bg ? "has-bg" : "no-bg"}">
            <svg viewBox="0 0 ${gw} ${gh}" style="width:100%;height:38px;display:block" aria-label="Живой график Frametime">
              <line x1="0" y1="${refY}" x2="${gw}" y2="${refY}" stroke="rgba(74,222,128,0.3)" stroke-dasharray="3 3" stroke-width="1" />
              ${
                pts
                  ? `<polyline fill="none" stroke="${pal.graph}" stroke-width="1.8" points="${pts}" />`
                  : `<text x="${gw / 2}" y="${gh / 2 + 4}" text-anchor="middle" fill="#94a3b8" font-size="10">Ожидание кадров 3D...</text>`
              }
            </svg>
          </div>
        `;
      }

      const opacityRatio = Math.max(0.32, Math.min(1, (cfg.opacity || 230) / 255));
      const fontPx = Math.round(13 * Math.max(0.8, Math.min(1.35, cfg.scale || 1.0)));
      return `
        <div class="fps-osd-box ${cfg.show_bg ? "has-bg" : "no-bg"}" style="opacity:${opacityRatio.toFixed(2)};font-size:${fontPx}px">
          ${bodyHtml}
          ${graphHtml}
        </div>
      `;
    }

    function formatOsdMetaText(tel) {
      if (!tel) return "Готов к запуску (ETW без инъекций)";
      const modeLabel =
        tel.source_mode === "etw"
          ? "ETW Kernel"
          : tel.source_mode === "dwm"
            ? "DWM (от админа — ETW)"
            : "Готов к запуску";
      const hwBits = [tel.cpu_name, tel.gpu_name].filter(Boolean).join(" · ");
      const procLabel = tel.process_name ? ` · ${tel.process_name}` : "";
      return `${modeLabel}${hwBits ? ` · ${hwBits}` : ""}${procLabel}`;
    }

    function formatOsdStatusBadge(st) {
      if (!st?.active) return { text: "Только превью", cls: "impact" };
      const mode = st.config?.attach_mode || "games";
      if (st.visible_now) {
        if (st.attached_process) return { text: `● Поверх ${st.attached_process}`, cls: "rec" };
        return { text: "● Поверх экрана", cls: "rec" };
      }
      if (mode === "app") {
        const tgt = st.config?.target_process;
        return { text: tgt ? `◷ Ждёт ${tgt}` : "◷ Выберите приложение", cls: "impact" };
      }
      return { text: "◷ Скрыт (ждёт игру)", cls: "impact" };
    }

    function updateFpsLivePreviewDom() {
      const stageBox = root.querySelector("#fps-osd-live-preview");
      const metaEl = root.querySelector("#fps-osd-live-meta");
      const pillEl = root.querySelector("#fps-osd-status-pill");
      const recBtn = root.querySelector("#btn-fps-rec-toggle");
      const cfg = fpsOsdState?.config;
      const tel = fpsOsdState?.telemetry;
      if (stageBox && cfg) {
        stageBox.innerHTML = renderOsdLiveBoxHtml(cfg, fpsOsdState.osd_lines, tel);
      }
      if (metaEl && tel) {
        metaEl.textContent = formatOsdMetaText(tel);
      }
      if (pillEl) {
        const badge = formatOsdStatusBadge(fpsOsdState);
        pillEl.textContent = badge.text;
        pillEl.className = `tweak-pill ${badge.cls}`;
      }
      if (recBtn && tel) {
        if (tel.recording) {
          recBtn.textContent = `■ Стоп (${tel.record_duration_sec}с · ${tel.record_samples} к.)`;
          recBtn.classList.add("btn-danger");
        } else {
          recBtn.textContent = "● Записать замер FPS";
          recBtn.classList.remove("btn-danger");
        }
      }
    }

    function stopFpsLivePolling({ stopIdleTelemetry = false } = {}) {
      if (fpsLivePollTimer) {
        clearInterval(fpsLivePollTimer);
        fpsLivePollTimer = null;
      }
      if (fpsPatchDebounce) {
        clearTimeout(fpsPatchDebounce);
        fpsPatchDebounce = null;
      }
      if (stopIdleTelemetry && !fpsOsdState.active && !fpsOsdState.telemetry?.recording) {
        api.stopFpsOverlay().catch(() => {});
      }
    }

    async function refreshFpsOsdState({ ensureTelemetry = false } = {}) {
      try {
        const st = await api.getFpsOverlayState();
        if (disposed) return;
        fpsOsdState = st;
        store.fpsOverlay = st;
        if (ensureTelemetry && !st.telemetry_running) {
          const live = await api.getFpsTelemetry(true);
          if (disposed) return;
          fpsOsdState.telemetry = live.telemetry;
          fpsOsdState.osd_lines = live.osd_lines;
          fpsOsdState.telemetry_running = Boolean(live.telemetry?.running);
        }
        render();
      } catch {
        // Ignore transient poll errors
      }
    }

    function startFpsLivePolling() {
      stopFpsLivePolling();
      fpsLivePollTimer = setInterval(async () => {
        if (disposed || document.hidden || activeTab !== "fps_bench" || fpsPollInFlight) return;
        fpsPollInFlight = true;
        try {
          const live = await api.getFpsTelemetry(true);
          if (disposed) return;
          const prevActive = fpsOsdState.active;
          const prevRec = Boolean(fpsOsdState.telemetry?.recording);
          fpsOsdState.active = Boolean(live.active);
          fpsOsdState.visible_now = Boolean(live.visible_now);
          fpsOsdState.attached_process = live.attached_process || "";
          fpsOsdState.telemetry = live.telemetry;
          fpsOsdState.osd_lines = live.osd_lines;
          store.fpsOverlay = fpsOsdState;
          if (prevActive !== fpsOsdState.active || prevRec !== Boolean(live.telemetry?.recording)) {
            render();
          } else {
            updateFpsLivePreviewDom();
          }
        } catch {
          // Ignore
        } finally {
          fpsPollInFlight = false;
        }
      }, 750);
    }

    async function enableFpsFullscreenCompat() {
      if (fpsFsoBusy) return;
      fpsFsoBusy = true;
      render();
      try {
        const res = await api.enableFpsFullscreenCompat();
        if (res?.state) {
          fpsOsdState = res.state;
          store.fpsOverlay = res.state;
        }
        const stillBlocked = Boolean(res?.compatibility?.fso_disabled_globally);
        if (stillBlocked) {
          showToast("Не все системные ключи удалось изменить — запустите GameEdit от имени администратора и нажмите кнопку ещё раз.");
        } else {
          showToast(
            res?.reboot_recommended
              ? "FSO и MPO включены! Перезагрузите ПК, чтобы Windows применила системные параметры DWM/MPO для Fullscreen."
              : "Совместимость с полноэкранными играми (FSO) включена. Перезапустите игру для эффекта."
          );
        }
      } catch (err) {
        showToast(err.message);
      } finally {
        fpsFsoBusy = false;
        render();
      }
    }

    async function refreshAttachableAppsList() {
      try {
        const apps = await api.listFpsAttachableApps();
        if (disposed) return;
        fpsOsdState.running_apps = Array.isArray(apps) ? apps : [];
        store.fpsOverlay = fpsOsdState;
        render();
      } catch {
        // Ignore transient enum error
      }
    }

    async function toggleWindowsAutostart(enabled) {
      if (fpsWinAutostartBusy) return;
      fpsWinAutostartBusy = true;
      render();
      try {
        const res = await api.setWindowsAutostart(enabled);
        if (res?.state) {
          fpsOsdState = res.state;
          store.fpsOverlay = res.state;
        } else {
          fpsOsdState.windows_autostart = Boolean(res?.enabled);
        }
        showToast(
          fpsOsdState.windows_autostart
            ? "Автозапуск GameEdit с Windows (в трей) включён"
            : "Автозапуск GameEdit с Windows отключён"
        );
      } catch (err) {
        showToast(err.message);
      } finally {
        fpsWinAutostartBusy = false;
        render();
      }
    }

    async function toggleFpsOverlay() {
      if (fpsOsdBusy) return;
      fpsOsdBusy = true;
      render();
      try {
        const st = fpsOsdState.active
          ? await api.stopFpsOverlay()
          : await api.startFpsOverlay(fpsOsdState.config || {});
        fpsOsdState = st;
        store.fpsOverlay = st;
        showToast(st.active ? "FPS оверлей включён поверх игр" : "FPS оверлей выключен");
      } catch (err) {
        showToast(err.message);
      } finally {
        fpsOsdBusy = false;
        render();
      }
    }

    async function patchFpsOsdConfig(patch, { rerender = true, debounceMs = 0 } = {}) {
      const nextCfg = { ...(fpsOsdState.config || {}), ...patch };
      fpsOsdState.config = nextCfg;
      store.fpsOverlay = fpsOsdState;
      if (rerender) render();
      else updateFpsLivePreviewDom();

      const commit = async () => {
        try {
          const st = await api.updateFpsOverlay(fpsOsdState.config || nextCfg);
          if (disposed) return;
          fpsOsdState = st;
          store.fpsOverlay = st;
          updateFpsLivePreviewDom();
        } catch (err) {
          showToast(err.message);
        }
      };

      if (debounceMs > 0) {
        if (fpsPatchDebounce) clearTimeout(fpsPatchDebounce);
        fpsPatchDebounce = setTimeout(commit, debounceMs);
      } else {
        await commit();
      }
    }

    async function toggleFpsRecording() {
      if (fpsRecBusy) return;
      fpsRecBusy = true;
      try {
        if (fpsOsdState.telemetry?.recording) {
          const res = await api.stopFpsRecording();
          if (res.captured) {
            fpsLastCapture = res;
            showToast(`Замер записан: ${res.summary.avg_fps} FPS (1% Low ${res.summary.p1_low_fps})`);
          } else {
            showToast(res.error || "Записано слишком мало кадров — откройте игру во время записи.");
          }
        } else {
          await api.startFpsRecording();
          showToast("Запись FPS запущена! Поиграйте 20–60 сек и нажмите «Стоп» (или Shift+Alt+B).");
        }
        const live = await api.getFpsTelemetry(true);
        fpsOsdState.telemetry = live.telemetry;
        fpsOsdState.osd_lines = live.osd_lines;
      } catch (err) {
        showToast(err.message);
      } finally {
        fpsRecBusy = false;
        render();
      }
    }

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="btn-tweaks-refresh">Обновить</button>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-tweaks-revert">Откатить всё</button>
      <button type="button" class="btn btn-primary btn-sm" id="btn-tweaks-preset">Применить игровой пресет</button>
    `;

    async function refreshPreflight() {
      preflightLoading = true;
      render();
      try {
        preflight = await api.getPreflightDiagnostics();
      } catch {
        // Non-fatal; keep existing preflight data
      } finally {
        preflightLoading = false;
        render();
      }
    }

    async function loadUpgradePlan(gid = upgradeGameId, force = false) {
      upgradeGameId = gid;
      upgradeLoading = true;
      upgradeError = "";
      render();
      try {
        upgradePlan = await api.getUpgradeAdvisor(upgradeGameId, force);
      } catch (err) {
        upgradeError = err.message || "Не удалось рассчитать план апгрейда.";
        showToast(upgradeError);
      } finally {
        upgradeLoading = false;
        render();
      }
    }

    async function refreshChecklist(force = false) {
      checklistLoading = true;
      render();
      try {
        checklist = await api.getSystemChecklist(force);
      } catch (err) {
        showToast(err.message);
      } finally {
        checklistLoading = false;
        render();
      }
    }

    async function refreshRollbackAndShaders() {
      rollbackLoading = true;
      shaderLoading = true;
      render();
      try {
        const [rb, sh] = await Promise.all([
          api.getRollbackOverview().catch(() => rollbackOverview),
          api.scanShaderCaches().catch(() => shaderScan),
        ]);
        if (rb) rollbackOverview = rb;
        if (sh) shaderScan = sh;
      } finally {
        rollbackLoading = false;
        shaderLoading = false;
        render();
      }
    }

    async function runShaderCacheClean(groupIds = null) {
      shaderCleaning = true;
      render();
      try {
        const res = await api.cleanShaderCaches(groupIds);
        if (res?.scan) shaderScan = res.scan;
        showToast(res?.message || "Shader Cache очищен");
      } catch (err) {
        showToast(err.message);
      } finally {
        shaderCleaning = false;
        render();
      }
    }

    async function executeRollbackItem(kind, id) {
      rollbackBusy = true;
      render();
      try {
        const res = await api.rollbackItem(kind, id);
        if (res?.overview) rollbackOverview = res.overview;
        state = await api.getTweaksState().catch(() => state);
        store.windowsTweaks = state;
        showToast(res?.message || "Изменение откачено");
      } catch (err) {
        showToast(err.message);
      } finally {
        rollbackBusy = false;
        render();
      }
    }

    async function executeRollbackAll() {
      rollbackBusy = true;
      render();
      try {
        const res = await api.rollbackAll();
        if (res?.overview) rollbackOverview = res.overview;
        state = await api.getTweaksState().catch(() => state);
        store.windowsTweaks = state;
        showToast(res?.message || "Все изменения откачены");
      } catch (err) {
        showToast(err.message);
      } finally {
        rollbackBusy = false;
        render();
      }
    }

    async function runFpsLogComparison() {
      if (!fpsBeforeContent.trim() || !fpsAfterContent.trim()) {
        fpsCompareError = "Загрузите оба файла (До и После настройки), чтобы сравнить реальный FPS.";
        render();
        return;
      }
      fpsCompareLoading = true;
      fpsCompareError = "";
      render();
      try {
        fpsCompareResult = await api.compareFpsLogs(
          fpsBeforeContent,
          fpsAfterContent,
          fpsBeforeName || "До настройки",
          fpsAfterName || "После настройки"
        );
      } catch (err) {
        fpsCompareResult = null;
        fpsCompareError = err.message || "Не удалось разобрать файлы логов.";
      } finally {
        fpsCompareLoading = false;
        render();
      }
    }

    function renderSystemChecklistCard() {
      const checks = checklist?.checks || [];
      return `
        <section class="card" id="wt-system-checklist-card">
          <div class="card-header" style="flex-wrap:wrap;gap:10px">
            <div>
              <h2 class="card-title">Чек-лист настройки ПК (BIOS · Windows · Мышь · Оверлеи)</h2>
              <div class="card-caption">
                Безопасная проверка 7 критичных параметров без драйверов ядра — XMP/Dual Channel, герцовка монитора, акселерация мыши 6/11, Game Mode/DVR, HAGS, VBS и фоновые оверлеи.
              </div>
            </div>
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
              ${checklist ? `<span class="tag-chip">Готовность: ${checklist.score}%</span>` : ""}
              <button type="button" class="btn btn-ghost btn-sm" id="btn-checklist-refresh" ${checklistLoading ? "disabled" : ""}>
                ${checklistLoading ? "Проверяем..." : "Проверить ПК"}
              </button>
            </div>
          </div>

          ${
            checklistLoading && !checks.length
              ? `<div class="empty-state">Проверяем BIOS/ОЗУ, монитор, мышь и фоновые оверлеи...</div>`
              : checks.length
                ? `
                <div class="preflight-grid">
                  ${checks
                    .map((c) => {
                      const stClass = c.status === "ok" ? "ok" : c.status === "warn" ? "warn" : "";
                      const fixLabel =
                        c.fix_action === "apply_mouse_tweak"
                          ? "Выключить акселерацию"
                          : c.fix_action === "apply_preset"
                            ? "Применить базовые твики"
                            : c.fix_action === "open_boost"
                              ? "Открыть Игровой буст"
                              : "";
                      return `
                        <div class="preflight-item ${stClass}">
                          <div class="preflight-item-head">
                            <span class="preflight-item-title">${escapeHtml(c.title)}</span>
                            <span class="status-dot ${stClass || "ok"}"></span>
                          </div>
                          <div class="preflight-item-val">${escapeHtml(c.value)}</div>
                          <div class="preflight-item-desc">${escapeHtml(c.detail)}</div>
                          ${c.fix_hint ? `<div class="card-caption" style="margin-top:4px;color:var(--text-secondary)">${escapeHtml(c.fix_hint)}</div>` : ""}
                          ${
                            fixLabel
                              ? `<button type="button" class="btn btn-ghost btn-sm" style="margin-top:8px" data-checklist-fix="${escapeHtml(c.fix_action)}">${fixLabel}</button>`
                              : ""
                          }
                        </div>
                      `;
                    })
                    .join("")}
                </div>
                `
                : `<div class="empty-state">Нажмите «Проверить ПК», чтобы запустить полный чек-лист настройки.</div>`
          }
        </section>
      `;
    }

    function renderRollbackAndShadersTab() {
      const ov = rollbackOverview;
      const gameBackups = [
        ...(ov?.game_opt_backups || []).map((b) => ({ ...b, badge: `Оптимизация · ${b.profile}` })),
        ...(ov?.config_builder_backups || []).map((b) => ({ ...b, badge: "Конструктор конфигов" })),
        ...(ov?.sens_backups || []).map((b) => ({ ...b, badge: "Запись сенсы" })),
      ];
      const activeTweaks = ov?.active_tweaks || [];
      const groups = shaderScan?.groups || [];

      return `
        <section class="card" id="wt-rollback-center-card">
          <div class="card-header" style="flex-wrap:wrap;gap:10px">
            <div>
              <h2 class="card-title">Центр откатов (Unified Rollback Center)</h2>
              <div class="card-caption">
                Прозрачный список всех изменений Windows и бэкапов конфигов игр, внесённых GameEdit. Любой пункт можно откатить по отдельности или сбросить всё разом.
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-rollback-refresh" ${rollbackLoading ? "disabled" : ""}>
                ${rollbackLoading ? "Сканируем..." : "Обновить"}
              </button>
              <button
                type="button"
                class="btn btn-danger-ghost btn-sm"
                id="btn-rollback-all-unified"
                ${rollbackBusy || !ov || ov.total_changes === 0 ? "disabled" : ""}
              >
                ${rollbackBusy ? "Откатываем..." : `Откатить всё (${ov ? ov.total_changes : 0})`}
              </button>
            </div>
          </div>

          <div class="grid-3" style="margin-bottom:16px">
            <div class="metric-card">
              <div class="metric-label">Всего обратимых изменений</div>
              <div class="metric-value tabular">${ov ? ov.total_changes : "—"}</div>
              <div class="metric-sub">Твики Windows + бэкапы игр</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Активных твиков Windows</div>
              <div class="metric-value tabular">${ov ? ov.total_active_tweaks : "—"}</div>
              <div class="metric-sub">Возврат к значениям по умолчанию</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Сохранённых бэкапов игр</div>
              <div class="metric-value tabular">${ov ? ov.total_game_backups : "—"}</div>
              <div class="metric-sub">Оптимизация, конструктор и сенса</div>
            </div>
          </div>

          ${
            rollbackLoading && !ov
              ? `<div class="empty-state">Загружаем список активных твиков и резервных копий игр...</div>`
              : !ov || ov.total_changes === 0
                ? `<div class="empty-state">Активных изменений GameEdit не обнаружено — система и конфиги игр в исходном состоянии.</div>`
                : `
                ${
                  gameBackups.length
                    ? `
                    <div style="margin-bottom:16px">
                      <div class="field-label" style="margin-bottom:8px">Бэкапы конфигов игр (${gameBackups.length})</div>
                      <div class="stack-sm">
                        ${gameBackups
                          .map(
                            (b) => `
                            <div class="tweak-card enabled">
                              <div class="tweak-info">
                                <div class="tweak-title-row">
                                  <span class="tweak-title">${escapeHtml(b.game_name)}</span>
                                  <span class="tag-chip">${escapeHtml(b.badge)}</span>
                                  ${b.files_count ? `<span class="tag-chip muted">Файлов: ${b.files_count}</span>` : ""}
                                </div>
                                <div class="tweak-desc">${escapeHtml(b.original_path || (b.files || []).slice(0, 2).join(" · ") || "Резервная копия готова к восстановлению")}</div>
                              </div>
                              <button
                                type="button"
                                class="btn btn-ghost btn-sm"
                                data-rollback-kind="${escapeHtml(b.kind)}"
                                data-rollback-id="${escapeHtml(b.id)}"
                                ${rollbackBusy ? "disabled" : ""}
                              >Откатить</button>
                            </div>
                          `
                          )
                          .join("")}
                      </div>
                    </div>
                    `
                    : ""
                }
                ${
                  activeTweaks.length
                    ? `
                    <div>
                      <div class="field-label" style="margin-bottom:8px">Активные твики Windows (${activeTweaks.length})</div>
                      <div class="stack-sm">
                        ${activeTweaks
                          .map(
                            (t) => `
                            <div class="tweak-card enabled ${t.locked ? "locked" : ""}">
                              <div class="tweak-info">
                                <div class="tweak-title-row">
                                  <span class="tweak-title">${escapeHtml(t.title)}</span>
                                  <span class="tag-chip muted">${escapeHtml(t.category)}</span>
                                  ${t.locked ? `<span class="tweak-pill admin">Нужны права админа</span>` : ""}
                                </div>
                                <div class="tweak-desc">${escapeHtml(t.description)}</div>
                              </div>
                              <button
                                type="button"
                                class="btn btn-ghost btn-sm"
                                data-rollback-kind="tweak"
                                data-rollback-id="${escapeHtml(t.id)}"
                                ${rollbackBusy || t.locked ? "disabled" : ""}
                              >Сбросить</button>
                            </div>
                          `
                          )
                          .join("")}
                      </div>
                    </div>
                    `
                    : ""
                }
                `
          }
        </section>

        <section class="card" id="wt-shader-cache-card">
          <div class="card-header" style="flex-wrap:wrap;gap:10px">
            <div>
              <h2 class="card-title">Очистка кэша шейдеров (Shader Cache)</h2>
              <div class="card-caption">
                ${escapeHtml(shaderScan?.note || "Безопасно очищает пересобираемые кэши шейдеров NVIDIA, AMD, Intel, DirectX и Steam для устранения статтеров после патчей и обновлений драйверов.")}
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <span class="tag-chip tabular">${shaderScan ? `${shaderScan.total_mb} МБ · ${shaderScan.total_files} файлов` : "—"}</span>
              <button type="button" class="btn btn-primary btn-sm" id="btn-shader-clean-all" ${shaderCleaning || !shaderScan || shaderScan.total_files === 0 ? "disabled" : ""}>
                ${shaderCleaning ? "Очищаем..." : "Очистить весь Shader Cache"}
              </button>
            </div>
          </div>

          ${
            shaderLoading && !shaderScan
              ? `<div class="empty-state">Сканируем папки кэша шейдеров GPU и Steam...</div>`
              : `
              <div class="stack-sm">
                ${groups
                  .map(
                    (g) => `
                    <div class="tweak-card ${g.file_count > 0 ? "enabled" : ""}">
                      <div class="tweak-info">
                        <div class="tweak-title-row">
                          <span class="tweak-title">${escapeHtml(g.name)}</span>
                          <span class="tag-chip ${g.file_count > 0 ? "" : "muted"} tabular">
                            ${g.present ? `${g.size_mb} МБ (${g.file_count} файлов)` : "Не найден"}
                          </span>
                        </div>
                        <div class="tweak-desc">${escapeHtml(g.description)}</div>
                      </div>
                      <button
                        type="button"
                        class="btn btn-ghost btn-sm"
                        data-clean-shader-group="${escapeHtml(g.id)}"
                        ${shaderCleaning || g.file_count === 0 ? "disabled" : ""}
                      >Очистить</button>
                    </div>
                  `
                  )
                  .join("")}
              </div>
              `
          }
        </section>
      `;
    }

    function renderFpsSparklineSvg(beforeArr, afterArr) {
      if (!Array.isArray(beforeArr) || !beforeArr.length || !Array.isArray(afterArr) || !afterArr.length) {
        return "";
      }
      const w = 640;
      const h = 120;
      const pad = 10;
      const all = [...beforeArr, ...afterArr];
      const minV = Math.max(0, Math.min(...all) * 0.9);
      const maxV = Math.max(minV + 10, Math.max(...all) * 1.05);
      const toPts = (arr) =>
        arr
          .map((v, i) => {
            const x = pad + (i / Math.max(arr.length - 1, 1)) * (w - pad * 2);
            const y = h - pad - ((v - minV) / (maxV - minV)) * (h - pad * 2);
            return `${x.toFixed(1)},${y.toFixed(1)}`;
          })
          .join(" ");
      return `
        <div style="margin-top:14px">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px;font-size:12px;color:var(--text-secondary)">
            <span>Динамика FPS по ходу замера</span>
            <span><span style="color:#94a3b8">━━ До</span> &nbsp;&nbsp; <span style="color:var(--accent)">━━ После</span></span>
          </div>
          <svg viewBox="0 0 ${w} ${h}" style="width:100%;height:120px;background:var(--bg-input);border:1px solid var(--border);border-radius:10px" role="img" aria-label="Сравнение FPS До и После">
            <polyline fill="none" stroke="#94a3b8" stroke-width="2" stroke-dasharray="4 3" points="${toPts(beforeArr)}" />
            <polyline fill="none" stroke="var(--accent)" stroke-width="2.4" points="${toPts(afterArr)}" />
          </svg>
        </div>
      `;
    }

    function renderFpsBenchmarkTab() {
      const cfg = fpsOsdState?.config || {};
      const tel = fpsOsdState?.telemetry || {};
      const monitors = fpsOsdState?.monitors || [];
      const runningApps = fpsOsdState?.running_apps || [];
      const attachMode = cfg.attach_mode || "games";
      const targetProc = cfg.target_process || "";
      const fsoDisabled = Boolean(fpsOsdState?.fullscreen_compat?.fso_disabled_globally);
      const fsoBlockers = Array.isArray(fpsOsdState?.fullscreen_compat?.blockers)
        ? fpsOsdState.fullscreen_compat.blockers
        : [];
      const statusBadge = formatOsdStatusBadge(fpsOsdState);
      const pos = cfg.position || "top_left";
      const alignJustify = pos.endsWith("_right") ? "flex-end" : pos.endsWith("_center") ? "center" : "flex-start";
      const alignItems = pos.startsWith("bottom_") ? "flex-end" : "flex-start";

      const res = fpsCompareResult;
      const d = res?.delta;
      const fmtSign = (n, suffix = "") => `${n > 0 ? "+" : ""}${n}${suffix}`;

      const METRIC_TOGGLES = [
        ["show_fps", "FPS + API"],
        ["show_frametime", "Frametime (мс)"],
        ["show_lows", "1% / 0.1% Low"],
        ["show_graph", "График Frametime"],
        ["show_gpu", "GPU (°C / % / МГц / Вт)"],
        ["show_gpu_extra", "GPU+ (Кулер / RPM / В)"],
        ["show_vram", "VRAM (МБ / МГц)"],
        ["show_cpu", "CPU (% / max ядро / ГГц)"],
        ["show_ram", "RAM (ГБ / %)"],
        ["show_disk", "Диск (%)"],
        ["show_process", "Имя процесса"],
        ["show_clock", "Часы"],
      ];

      const POS_BUTTONS = [
        ["top_left", "↖ Верх-Лево"],
        ["top_center", "↑ Верх-Центр"],
        ["top_right", "↗ Верх-Право"],
        ["bottom_left", "↙ Низ-Лево"],
        ["bottom_center", "↓ Низ-Центр"],
        ["bottom_right", "↘ Низ-Право"],
      ];

      return `
        <section class="card" id="wt-fps-osd-card">
          <div class="card-header" style="flex-wrap:wrap;gap:12px">
            <div>
              <h2 class="card-title">Счётчик FPS и мониторинг комплектующих</h2>
              <div class="card-caption">
                Прозрачный оверлей без DLL-инъекций и Ring-0 драйверов: реальные кадры через Windows Kernel ETW + сенсоры GPU/CPU/RAM/Диск (нагрузка &lt;0.1% CPU, безопасно для античитов).
              </div>
            </div>
            <div class="btn-row" style="flex-wrap:wrap">
              <button
                type="button"
                class="btn ${tel.recording ? "btn-danger" : "btn-ghost"} btn-sm"
                id="btn-fps-rec-toggle"
                ${fpsRecBusy ? "disabled" : ""}
                title="Записать реальные frametime прямо из счётчика (хоткей ${escapeHtml(cfg.hotkey_record || "Shift+Alt+B")})"
              >
                ${tel.recording ? `■ Стоп (${tel.record_duration_sec || 0}с · ${tel.record_samples || 0} к.)` : "● Записать замер FPS"}
              </button>
              <button
                type="button"
                class="btn ${fpsOsdState.active ? "btn-danger" : "btn-primary"}"
                id="btn-fps-osd-toggle"
                ${fpsOsdBusy ? "disabled" : ""}
              >
                ${fpsOsdBusy ? "Обновляем..." : fpsOsdState.active ? "■ Выключить FPS оверлей" : "▶ Включить FPS оверлей"}
              </button>
            </div>
          </div>

          ${
            fsoDisabled
              ? `
              <div class="tweaks-banner admin-warn" style="margin-bottom:14px;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
                <div class="tweaks-banner-left">
                  <span class="status-dot warn"></span>
                  <div>
                    <div style="font-weight:700">В Windows заблокирован показ оверлея поверх полноэкранных игр (FSO / MPO)</div>
                    <div class="card-caption">
                      Найдено: ${escapeHtml(fsoBlockers.join(", ") || "FSO отключён")}. Включите совместимость Fullscreen (стандарт Win 10/11 без потери FPS и задержки) — оверлей появится даже в режиме «Полноэкранный».
                    </div>
                  </div>
                </div>
                <button type="button" class="btn btn-primary btn-sm" id="btn-fps-enable-fso" ${fpsFsoBusy ? "disabled" : ""}>
                  ${fpsFsoBusy ? "Применяем..." : "Включить показ в Fullscreen (FSO)"}
                </button>
              </div>
              `
              : ""
          }

          <div class="fps-osd-studio">
            <div class="stack-sm">
              <div class="fps-osd-stage">
                <div class="fps-osd-stage-bar">
                  <span>Живое превью OSD</span>
                  <span class="tweak-pill ${statusBadge.cls}" id="fps-osd-status-pill">${escapeHtml(statusBadge.text)}</span>
                </div>
                <div
                  class="fps-osd-preview-wrap"
                  id="fps-osd-live-preview"
                  style="justify-content:${alignJustify};align-items:${alignItems}"
                >
                  ${renderOsdLiveBoxHtml(cfg, fpsOsdState.osd_lines, tel)}
                </div>
                <div class="fps-osd-stage-bar">
                  <span id="fps-osd-live-meta">${escapeHtml(formatOsdMetaText(tel))}</span>
                  <span class="no-i18n">${escapeHtml(cfg.hotkey_toggle || "Shift+Alt+F")}</span>
                </div>
              </div>

              <div class="card-caption">
                Хоткеи работают глобально: <strong>${escapeHtml(cfg.hotkey_toggle || "Shift+Alt+F")}</strong> (оверлей) и <strong>${escapeHtml(cfg.hotkey_record || "Shift+Alt+B")}</strong> (запись замера).
                В старых DX9/эксклюзивных играх переключите режим экрана на <strong>«Окно без рамки» (Borderless)</strong>.
              </div>

              ${
                fpsLastCapture?.captured
                  ? `
                  <div class="fps-rec-banner">
                    <div>
                      <div style="font-weight:700">Последний замер: ${escapeHtml(fpsLastCapture.app_name)}</div>
                      <div class="card-caption tabular">
                        Avg ${fpsLastCapture.summary.avg_fps} FPS · 1% Low ${fpsLastCapture.summary.p1_low_fps} · 0.1% Low ${fpsLastCapture.summary.p01_low_fps} · ${fpsLastCapture.summary.sample_count} кадров (${fpsLastCapture.summary.duration_sec} с)
                      </div>
                    </div>
                    <div class="btn-row" style="flex-wrap:wrap">
                      <button type="button" class="btn btn-ghost btn-sm" id="btn-fps-use-before">В слот «ДО»</button>
                      <button type="button" class="btn btn-primary btn-sm" id="btn-fps-use-after">В слот «ПОСЛЕ»</button>
                      <button type="button" class="btn btn-ghost btn-sm" id="btn-fps-save-csv">Сохранить CSV</button>
                    </div>
                  </div>
                  `
                  : ""
              }
            </div>

            <div class="stack-sm">
              <div>
                <div class="field-label" style="margin-bottom:6px">Привязка оверлея (не висит на рабочем столе)</div>
                <div class="pill-group">
                  <button type="button" class="pill-btn ${attachMode === "games" ? "active" : ""}" data-fps-attach="games">Только в играх</button>
                  <button type="button" class="pill-btn ${attachMode === "app" ? "active" : ""}" data-fps-attach="app">К приложению</button>
                  <button type="button" class="pill-btn ${attachMode === "monitor" ? "active" : ""}" data-fps-attach="monitor">Поверх монитора</button>
                </div>
                <div class="field-hint" style="margin-top:5px">
                  ${
                    attachMode === "games"
                      ? "Появляется автоматически внутри окна активной игры и мгновенно скрывается при Alt-Tab на рабочий стол или браузер."
                      : attachMode === "app"
                        ? "Привязан к окну выбранного .exe — следует за его границами и скрывается при сворачивании или переключении."
                        : "Всегда отображается поверх выбранного монитора, в том числе на рабочем столе."
                  }
                </div>
              </div>

              ${
                attachMode === "app"
                  ? `
                  <div class="stack-xs">
                    <div style="display:flex;gap:6px;align-items:center">
                      <select id="fps-target-app-select" class="input" style="flex:1">
                        <option value="">— Выбрать открытое приложение —</option>
                        ${runningApps
                          .map(
                            (a) =>
                              `<option value="${escapeHtml(a.exe)}" ${targetProc.toLowerCase() === String(a.exe || "").toLowerCase() ? "selected" : ""}>${a.is_game ? "🎮 " : ""}${escapeHtml(a.exe)} — ${escapeHtml(a.title)}</option>`
                          )
                          .join("")}
                      </select>
                      <button type="button" class="btn btn-ghost btn-sm" id="btn-fps-refresh-apps" title="Обновить список открытых окон">↻</button>
                    </div>
                    <input
                      type="text"
                      id="fps-target-app-input"
                      class="input"
                      placeholder="Или введите процесс вручную, напр. cs2.exe"
                      value="${escapeHtml(targetProc)}"
                    />
                  </div>
                  `
                  : ""
              }

              <div class="grid-2">
                <div>
                  <div class="field-label" style="margin-bottom:6px">Формат</div>
                  <div class="pill-group">
                    <button type="button" class="pill-btn ${cfg.layout === "vertical" ? "active" : ""}" data-fps-layout="vertical">Столбик</button>
                    <button type="button" class="pill-btn ${cfg.layout === "horizontal" ? "active" : ""}" data-fps-layout="horizontal">Полоса</button>
                    <button type="button" class="pill-btn ${cfg.layout === "compact" ? "active" : ""}" data-fps-layout="compact">Компакт</button>
                  </div>
                </div>
                <div>
                  <div class="field-label" style="margin-bottom:6px">Обновление</div>
                  <div class="pill-group">
                    <button type="button" class="pill-btn ${cfg.refresh_ms <= 300 ? "active" : ""}" data-fps-refresh="250">250 мс</button>
                    <button type="button" class="pill-btn ${cfg.refresh_ms > 300 && cfg.refresh_ms <= 700 ? "active" : ""}" data-fps-refresh="500">500 мс</button>
                    <button type="button" class="pill-btn ${cfg.refresh_ms > 700 ? "active" : ""}" data-fps-refresh="1000">1000 мс</button>
                  </div>
                </div>
              </div>

              <div>
                <div class="field-label" style="margin-bottom:6px">Позиция на экране</div>
                <div class="fps-osd-pos-grid">
                  ${POS_BUTTONS.map(
                    ([id, lbl]) => `
                      <button type="button" class="fps-osd-pos-btn ${pos === id ? "active" : ""}" data-fps-pos="${id}">${lbl}</button>
                    `
                  ).join("")}
                </div>
              </div>

              <div>
                <div class="field-label" style="margin-bottom:6px">Отображаемые показатели</div>
                <div class="fps-osd-checks">
                  ${METRIC_TOGGLES.map(
                    ([key, lbl]) => `
                      <label class="toggle-label">
                        <input type="checkbox" data-fps-flag="${key}" ${cfg[key] ? "checked" : ""} />
                        <span>${lbl}</span>
                      </label>
                    `
                  ).join("")}
                </div>
              </div>

              <div class="grid-2">
                <label class="field-row">
                  <span class="field-label">Масштаб текста: <strong id="fps-scale-val">${Number(cfg.scale || 1).toFixed(2)}×</strong></span>
                  <input type="range" id="fps-scale-range" min="0.75" max="1.8" step="0.05" value="${cfg.scale || 1.0}" />
                </label>
                <label class="field-row">
                  <span class="field-label">Яркость текста: <strong id="fps-opacity-val">${Math.round(((cfg.opacity || 230) / 255) * 100)}%</strong></span>
                  <input type="range" id="fps-opacity-range" min="90" max="255" step="5" value="${cfg.opacity || 230}" />
                </label>
              </div>

              <div class="grid-2" style="align-items:start">
                <div class="stack-xs">
                  <label class="toggle-label">
                    <input type="checkbox" id="fps-auto-start" ${cfg.auto_start ? "checked" : ""} />
                    <span>Автозапуск оверлея при старте GameEdit</span>
                  </label>
                  <label class="toggle-label">
                    <input type="checkbox" id="fps-win-autostart" ${fpsOsdState.windows_autostart ? "checked" : ""} ${fpsWinAutostartBusy ? "disabled" : ""} />
                    <span>Автозапуск GameEdit с Windows (в трей)</span>
                  </label>
                  <label class="toggle-label">
                    <input type="checkbox" id="fps-show-bg" ${cfg.show_bg ? "checked" : ""} />
                    <span>Лёгкая подложка (по умолч. выкл)</span>
                  </label>
                  <label class="toggle-label">
                    <input type="checkbox" id="fps-hotkeys-enabled" ${cfg.hotkeys_enabled !== false ? "checked" : ""} />
                    <span>Глобальные хоткеи (Shift+Alt+F / B)</span>
                  </label>
                </div>
                ${
                  attachMode === "monitor" && monitors.length > 1
                    ? `
                    <label class="field-row">
                      <span class="field-label">Монитор</span>
                      <select id="fps-monitor-select" class="input">
                        ${monitors
                          .map(
                            (m) => `<option value="${m.index}" ${Number(cfg.monitor_index || 0) === m.index ? "selected" : ""}>${escapeHtml(m.label)}</option>`
                          )
                          .join("")}
                      </select>
                    </label>
                    `
                    : `<div class="field-hint">${attachMode === "monitor" ? `Монитор: ${escapeHtml(monitors[0]?.label || "Основной")}` : "Привязка к координатам окна игры/приложения"}</div>`
                }
              </div>
            </div>
          </div>
        </section>

        <section class="card" id="wt-fps-bench-card">
          <div class="card-header" style="flex-wrap:wrap;gap:10px">
            <div>
              <h2 class="card-title">Сравнение реального FPS «До / После» по логам</h2>
              <div class="card-caption">
                Запишите два замера прямо счётчиком выше (или загрузите CSV/JSON лог frametime) — один до настройки, второй после.
              </div>
            </div>
            <button
              type="button"
              class="btn btn-primary btn-sm"
              id="btn-fps-compare-run"
              ${fpsCompareLoading || !fpsBeforeContent || !fpsAfterContent ? "disabled" : ""}
            >
              ${fpsCompareLoading ? "Считаем..." : "Сравнить логи"}
            </button>
          </div>

          <div class="grid-2" style="margin-bottom:14px">
            <div class="metric-card" style="display:flex;flex-direction:column;gap:8px">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
                <strong>1. Лог ДО настройки</strong>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-fps-pick-before">Выбрать файл</button>
                <input type="file" id="input-fps-before" accept=".csv,.json,.hml,.txt" class="hidden" />
              </div>
              <div class="card-caption">${fpsBeforeName ? `Выбран: ${escapeHtml(fpsBeforeName)}` : "Запись GameEdit или CSV/JSON лог"}</div>
            </div>

            <div class="metric-card" style="display:flex;flex-direction:column;gap:8px">
              <div style="display:flex;justify-content:space-between;align-items:center;gap:8px">
                <strong>2. Лог ПОСЛЕ настройки</strong>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-fps-pick-after">Выбрать файл</button>
                <input type="file" id="input-fps-after" accept=".csv,.json,.hml,.txt" class="hidden" />
              </div>
              <div class="card-caption">${fpsAfterName ? `Выбран: ${escapeHtml(fpsAfterName)}` : "Запись GameEdit или CSV/JSON лог"}</div>
            </div>
          </div>

          ${fpsCompareError ? `<div class="tweaks-banner admin-warn" style="margin-bottom:14px">${escapeHtml(fpsCompareError)}</div>` : ""}

          ${
            res
              ? `
              <div class="fps-report-box">
                <div class="tweaks-banner ${d.verdict === "improved" ? "admin-ok" : d.verdict === "regressed" ? "admin-warn" : ""}" style="margin-bottom:14px">
                  <div class="tweaks-banner-left">
                    <span class="status-dot ${d.verdict === "improved" ? "ok" : "warn"}"></span>
                    <div>
                      <div style="font-weight:700">${escapeHtml(d.summary)}</div>
                      <div class="card-caption">
                        До: ${escapeHtml(res.before.format)} (${res.before.sample_count} кадров, ${res.before.duration_sec} с) ·
                        После: ${escapeHtml(res.after.format)} (${res.after.sample_count} кадров, ${res.after.duration_sec} с)
                      </div>
                    </div>
                  </div>
                </div>

                <div class="fps-report-grid">
                  <div class="fps-kpi-tile">
                    <div class="metric-label">Средний FPS</div>
                    <div class="metric-value tabular">${res.before.avg_fps} → ${res.after.avg_fps}</div>
                    <span class="fps-delta-badge ${d.avg_fps_diff > 0 ? "pos" : d.avg_fps_diff < 0 ? "neg" : ""}">
                      ${fmtSign(d.avg_fps_diff, " FPS")} (${fmtSign(d.avg_fps_pct, "%")})
                    </span>
                  </div>
                  <div class="fps-kpi-tile">
                    <div class="metric-label">1% Low (плавность)</div>
                    <div class="metric-value tabular">${res.before.p1_low_fps} → ${res.after.p1_low_fps}</div>
                    <span class="fps-delta-badge ${d.p1_low_diff > 0 ? "pos" : d.p1_low_diff < 0 ? "neg" : ""}">
                      ${fmtSign(d.p1_low_diff, " FPS")} (${fmtSign(d.p1_low_pct, "%")})
                    </span>
                  </div>
                  <div class="fps-kpi-tile">
                    <div class="metric-label">0.1% Low (просадки)</div>
                    <div class="metric-value tabular">${res.before.p01_low_fps} → ${res.after.p01_low_fps}</div>
                    <span class="fps-delta-badge ${d.p01_low_diff > 0 ? "pos" : d.p01_low_diff < 0 ? "neg" : ""}">
                      ${fmtSign(d.p01_low_diff, " FPS")}
                    </span>
                  </div>
                  <div class="fps-kpi-tile">
                    <div class="metric-label">Фризы / P99 Frametime</div>
                    <div class="metric-value tabular">${res.before.stutter_count} → ${res.after.stutter_count}</div>
                    <span class="fps-delta-badge ${d.stutter_diff < 0 ? "pos" : d.stutter_diff > 0 ? "neg" : ""}">
                      P99: ${res.before.p99_ms} → ${res.after.p99_ms} мс
                    </span>
                  </div>
                </div>

                ${renderFpsSparklineSvg(res.before.sparkline, res.after.sparkline)}
              </div>
              `
              : `<div class="empty-state">Нажмите «● Записать замер FPS» выше или выберите CSV/JSON логи, чтобы честно сравнить FPS До и После настройки.</div>`
          }
        </section>
      `;
    }

    async function refreshHardware(force = true) {
      hardwareLoading = true;
      render();
      try {
        const [hwRes, upgRes] = await Promise.all([
          api.getHardwareProfile(force),
          api.getUpgradeAdvisor(upgradeGameId, force).catch(() => upgradePlan),
        ]);
        hardwareProfile = hwRes;
        store.hardware = hardwareProfile;
        if (upgRes) upgradePlan = upgRes;
      } catch (err) {
        showToast(err.message);
      } finally {
        hardwareLoading = false;
        render();
      }
    }

    async function refreshState() {
      try {
        const [tweaksRes, preRes, hwRes, upgRes] = await Promise.all([
          api.getTweaksState(),
          api.getPreflightDiagnostics().catch(() => null),
          hardwareProfile ? Promise.resolve(hardwareProfile) : api.getHardwareProfile(false).catch(() => null),
          api.getUpgradeAdvisor(upgradeGameId, false).catch(() => null),
        ]);
        state = tweaksRes;
        store.windowsTweaks = state;
        if (preRes) preflight = preRes;
        if (hwRes) {
          hardwareProfile = hwRes;
          store.hardware = hwRes;
        }
        if (upgRes) upgradePlan = upgRes;
        render();
      } catch (err) {
        showToast(err.message);
      }
    }

    async function runPingCheck(gid = pingGameId) {
      pingGameId = gid;
      pingLoading = true;
      render();
      try {
        pingResult = await api.pingGameServers(pingGameId);
      } catch (err) {
        showToast(err.message);
      } finally {
        pingLoading = false;
        render();
      }
    }

    async function runDnsBenchmark() {
      dnsLoading = true;
      render();
      try {
        dnsResult = await api.benchmarkDns();
      } catch (err) {
        showToast(err.message);
      } finally {
        dnsLoading = false;
        render();
      }
    }

    async function applyDns(providerId) {
      dnsApplying = providerId;
      render();
      try {
        const res = await api.applyDnsProvider(providerId);
        showToast(res.message || "DNS обновлён");
        await runDnsBenchmark();
      } catch (err) {
        showToast(err.message);
      } finally {
        dnsApplying = null;
        render();
      }
    }

    async function refreshStartup() {
      startupLoading = true;
      render();
      try {
        startupState = await api.listStartupItems();
      } catch (err) {
        showToast(err.message);
      } finally {
        startupLoading = false;
        render();
      }
    }

    function getVisibleUwpItems() {
      const items = uwpState?.items || [];
      if (uwpMode === "bloatware") {
        return items.filter((it) => it.tier === "bloatware");
      }
      if (uwpMode === "standard") {
        return items.filter((it) => it.tier === "bloatware" || it.tier === "standard");
      }
      return items.filter((it) => it.installed);
    }

    async function refreshUwpApps() {
      uwpLoading = true;
      render();
      try {
        uwpState = await api.listUwpApps();
        const installedIds = new Set(
          (uwpState?.items || []).filter((it) => it.installed).map((it) => it.id)
        );
        uwpSelected = new Set([...uwpSelected].filter((id) => installedIds.has(id)));
      } catch (err) {
        showToast(err.message);
      } finally {
        uwpLoading = false;
        render();
      }
    }

    async function executeUwpRemoval() {
      const visibleInstalledIds = new Set(
        getVisibleUwpItems()
          .filter((it) => it.installed)
          .map((it) => it.id)
      );
      const idsToRemove = [...uwpSelected].filter((id) => visibleInstalledIds.has(id));
      if (!idsToRemove.length) {
        showToast("Выберите хотя бы одно установленное UWP-приложение");
        return;
      }
      uwpRemoving = true;
      render();
      try {
        const res = await api.removeUwpApps(idsToRemove, uwpDeprovision && state.is_admin);
        uwpLastResult = res;
        if (res.state) {
          uwpState = res.state;
        }
        const stillInstalled = new Set(
          (uwpState?.items || []).filter((it) => it.installed).map((it) => it.id)
        );
        uwpSelected = new Set([...uwpSelected].filter((id) => stillInstalled.has(id)));
        showToast(res.message || `Удалено UWP-приложений: ${res.removed_count || 0}`);
      } catch (err) {
        showToast(err.message);
      } finally {
        uwpRemoving = false;
        render();
      }
    }

    async function scanBoostProcesses() {
      try {
        const res = await api.listBoostableProcesses();
        boostScan = res;
        boostSelected = new Set(
          (res.running || []).filter((p) => p.default_selected).map((p) => p.exe)
        );
        render();
      } catch (err) {
        showToast(err.message);
      }
    }

    async function executeGameBoost() {
      const list = [...boostSelected];
      if (!list.length && !boostFlushDns && !boostTrimRam) {
        showToast("Выберите приложения, сжатие RAM или сброс DNS-кэша");
        return;
      }
      boostRunning = true;
      render();
      try {
        const res = await api.runGameBoost(list, boostFlushDns, boostTrimRam);
        boostLastResult = res;
        boostScan = res.remaining;
        boostSelected = new Set(
          (res.remaining?.running || []).filter((p) => p.default_selected).map((p) => p.exe)
        );
        const parts = [];
        if (res.closed_count > 0) {
          parts.push(`закрыто приложений: ${res.closed_count}`);
        }
        if (res.freed_ram_mb > 0) {
          parts.push(`освобождено ~${res.freed_ram_mb} МБ RAM`);
        }
        if (res.dns_flushed) {
          parts.push("DNS-кэш сброшен");
        }
        showToast(parts.length ? `Игровой буст: ${parts.join(" · ")}` : "Фоновых процессов из списка не найдено");
      } catch (err) {
        showToast(err.message);
      } finally {
        boostRunning = false;
        render();
      }
    }

    async function applyPreset() {
      try {
        busy = true;
        render();
        const res = await api.applyGamingTweaks();
        state = res.state;
        store.windowsTweaks = state;
        preflight = await api.getPreflightDiagnostics().catch(() => preflight);
        if (res.errors?.length && res.applied_count === 0) {
          showToast(res.errors[0]);
        } else {
          const extra = res.skipped_admin_count
            ? ` (пропущено без прав админа: ${res.skipped_admin_count})`
            : "";
          const errExtra = res.errors?.length ? ` · ошибок: ${res.errors.length}` : "";
          showToast(`Применено рекомендуемых твиков: ${res.applied_count}${extra}${errExtra}`);
        }
      } catch (err) {
        showToast(err.message);
      } finally {
        busy = false;
        render();
      }
    }

    function formatDiskSize(bytes) {
      const n = Number(bytes || 0);
      if (!Number.isFinite(n) || n <= 0) return "0 МБ";
      if (n < 1024 * 1024) return `${Math.max(1, Math.round(n / 1024))} КБ`;
      if (n < 1024 * 1024 * 1024) {
        const mb = n / (1024 * 1024);
        return `${mb >= 100 ? Math.round(mb) : mb.toFixed(1)} МБ`;
      }
      const gb = n / (1024 * 1024 * 1024);
      return `${gb >= 10 ? gb.toFixed(1) : gb.toFixed(2)} ГБ`;
    }

    function openDiskAnalyzerModal(initialDrive = null) {
      let selectedDrive = initialDrive;
      let cachedDrives = [];
      let diskTab = "categories"; // categories | folders | files
      let loading = true;
      let cleanupBusy = false;
      let pendingDeletePath = "";
      let scanSeq = 0;
      let errorMsg = "";
      let data = null;
      let modalClosed = false;

      openModal("Что занимает место на диске", "", (bodyEl) => {
        const modalCard = bodyEl.closest(".modal-card");
        if (modalCard) modalCard.classList.add("modal-card-wide");

        const backdrop = modalCard?.closest(".modal-backdrop");
        if (backdrop) {
          const obs = new MutationObserver(() => {
            if (backdrop.classList.contains("hidden")) {
              modalClosed = true;
              if (modalCard) modalCard.classList.remove("modal-card-wide");
              obs.disconnect();
            }
          });
          obs.observe(backdrop, { attributes: true, attributeFilter: ["class"] });
        }

        const renderModal = () => {
          if (modalClosed) return;
          const drives = data?.drives?.length ? data.drives : cachedDrives;
          const driveLabel = selectedDrive || data?.drive || "C:";
          const warnSpace = Boolean(data && (data.free_gb < 20 || data.free_pct < 12));

          const renderRows = (items, mode) => {
            if (!items || !items.length) {
              return `<div class="empty-state">${
                mode === "files"
                  ? "Крупных файлов (от 50 МБ) на этом диске не найдено."
                  : "Нет данных для отображения."
              }</div>`;
            }
            const maxBytes = Math.max(...items.map((x) => Number(x.size_bytes || 0)), 1);
            return `
              <div class="disk-list">
                ${items
                  .map((item) => {
                    const relWidth = Math.max(4, Math.min(100, Math.round((Number(item.size_bytes || 0) / maxBytes) * 100)));
                    const title = mode === "categories" ? item.title : item.name;
                    const sub =
                      mode === "categories"
                        ? item.hint
                        : mode === "folders"
                          ? item.path
                          : item.parent_dir;
                    const badge =
                      mode === "folders" && item.category
                        ? `<span class="tag-chip muted">${escapeHtml(item.category)}</span>`
                        : mode === "files" && item.is_system
                          ? `<span class="tag-chip muted">Система</span>`
                          : "";

                    const isPendingDel = Boolean(pendingDeletePath && pendingDeletePath === item.path);
                    let actionHtml = "";
                    if (mode === "categories") {
                      if (item.action === "clean_temp") {
                        actionHtml = `
                          <button type="button" class="btn btn-ghost btn-sm" data-disk-clean="clean_temp" ${cleanupBusy ? "disabled" : ""}>Очистить</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-disk-open="${escapeHtml(item.path)}">Открыть</button>
                        `;
                      } else if (item.action === "clean_app_caches") {
                        actionHtml = `
                          <button type="button" class="btn btn-ghost btn-sm" data-disk-clean="clean_app_caches" ${cleanupBusy ? "disabled" : ""}>Очистить кэш</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-disk-open="${escapeHtml(item.path)}">Открыть</button>
                        `;
                      } else if (item.action === "open_storage") {
                        actionHtml = `
                          <button type="button" class="btn btn-ghost btn-sm" data-disk-clean="empty_recycle_bin" ${cleanupBusy ? "disabled" : ""}>Корзина</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-disk-storage="1">Хранилище</button>
                        `;
                      } else {
                        actionHtml = `<button type="button" class="btn btn-ghost btn-sm" data-disk-open="${escapeHtml(item.path)}">Открыть</button>`;
                      }
                    } else if (isPendingDel) {
                      actionHtml = `
                        <button type="button" class="btn btn-danger btn-sm" data-disk-delete-exec="${escapeHtml(item.path)}" ${cleanupBusy ? "disabled" : ""}>В корзину?</button>
                        <button type="button" class="btn btn-ghost btn-sm" data-disk-delete-cancel="1" ${cleanupBusy ? "disabled" : ""}>Отмена</button>
                      `;
                    } else {
                      actionHtml = `
                        ${
                          item.can_delete
                            ? `<button type="button" class="btn btn-danger-ghost btn-sm" data-disk-delete-ask="${escapeHtml(item.path)}" ${cleanupBusy ? "disabled" : ""}>Удалить</button>`
                            : ""
                        }
                        <button type="button" class="btn btn-ghost btn-sm" data-disk-open="${escapeHtml(item.path)}">${mode === "files" ? "Показать" : "Открыть"}</button>
                      `;
                    }

                    return `
                      <div class="disk-row ${isPendingDel ? "is-confirm" : ""}">
                        <div class="disk-row-main">
                          <div class="disk-row-head">
                            <span class="disk-row-title ${mode === "categories" ? "" : "no-i18n"}">${escapeHtml(title)}</span>
                            ${badge}
                          </div>
                          <div class="disk-row-path ${mode === "categories" ? "" : "no-i18n"}" title="${escapeHtml(item.path || "")}">${escapeHtml(sub)}</div>
                          <div class="disk-row-bar">
                            <div class="disk-row-fill ${warnSpace && mode === "categories" ? "is-warn" : ""}" style="width:${relWidth}%"></div>
                          </div>
                        </div>
                        <div class="disk-row-right">
                          <div class="disk-row-size tabular">${escapeHtml(formatDiskSize(item.size_bytes))}</div>
                          <div class="disk-row-pct tabular">${item.pct_of_used}%</div>
                        </div>
                        <div class="disk-row-action">
                          ${actionHtml}
                        </div>
                      </div>
                    `;
                  })
                  .join("")}
              </div>
            `;
          };

          bodyEl.innerHTML = `
            <div class="disk-analyzer-wrap">
              <div class="disk-toolbar">
                <div class="pill-group">
                  ${
                    drives.length
                      ? drives
                          .map(
                            (d) => `
                          <button
                            type="button"
                            class="pill-btn ${d.drive === driveLabel ? "active" : ""}"
                            data-disk-drive="${escapeHtml(d.drive)}"
                            ${loading ? "disabled" : ""}
                          >
                            <span class="no-i18n">${escapeHtml(d.drive)}</span> · ${d.free_gb} ГБ
                          </button>
                        `
                          )
                          .join("")
                      : `<span class="tag-chip muted no-i18n">${escapeHtml(driveLabel)}</span>`
                  }
                </div>
                <div class="btn-row">
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-disk-win-storage">Хранилище Windows</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-disk-rescan" ${loading ? "disabled" : ""}>
                    ${loading ? "Сканируем..." : "Пересканировать"}
                  </button>
                </div>
              </div>

              ${
                errorMsg
                  ? `<div class="update-alert is-error">${escapeHtml(errorMsg)}</div>`
                  : ""
              }

              ${
                loading
                  ? `
                    <div class="disk-loading-box">
                      <div class="disk-loading-title">Сканируем диск ${escapeHtml(driveLabel)}...</div>
                      <div class="card-caption">Подсчитываем размер папок, игр, загрузок и крупных файлов — это займёт несколько секунд.</div>
                      <div class="update-progress-track" style="margin-top:10px">
                        <div class="update-progress-fill indeterminate" style="width:100%"></div>
                      </div>
                    </div>
                  `
                  : data
                    ? `
                      <div class="disk-usage-card ${warnSpace ? "is-warn" : ""}">
                        <div class="disk-usage-head">
                          <div>
                            <div class="disk-usage-title">${data.is_system ? `Системный диск (${escapeHtml(data.drive)})` : `Диск (${escapeHtml(data.drive)})`}</div>
                            <div class="card-caption tabular">
                              Занято ${data.used_gb} ГБ из ${data.total_gb} ГБ · Свободно ${data.free_gb} ГБ (${data.free_pct}%)
                            </div>
                          </div>
                          <div class="btn-row" style="flex-wrap:wrap">
                            ${
                              data.is_system
                                ? `
                                  <button type="button" class="btn btn-ghost btn-sm" data-disk-clean="clean_temp" ${cleanupBusy ? "disabled" : ""}>Очистить TEMP</button>
                                  <button type="button" class="btn btn-ghost btn-sm" data-disk-clean="clean_shader_cache" ${cleanupBusy ? "disabled" : ""}>Кэш шейдеров</button>
                                  <button type="button" class="btn btn-ghost btn-sm" data-disk-clean="clean_app_caches" ${cleanupBusy ? "disabled" : ""}>Кэш приложений</button>
                                `
                                : ""
                            }
                            <button type="button" class="btn btn-ghost btn-sm" data-disk-clean="empty_recycle_bin" ${cleanupBusy ? "disabled" : ""}>Очистить корзину</button>
                          </div>
                        </div>
                        <div class="disk-usage-bar">
                          <div class="disk-usage-fill ${warnSpace ? "is-warn" : ""}" style="width:${Math.min(100, Math.max(2, data.used_pct))}%"></div>
                        </div>
                      </div>

                      <div class="pill-group" id="disk-modal-tabs">
                        <button type="button" class="pill-btn ${diskTab === "categories" ? "active" : ""}" data-disk-tab="categories">
                          По категориям (${data.categories?.length || 0})
                        </button>
                        <button type="button" class="pill-btn ${diskTab === "folders" ? "active" : ""}" data-disk-tab="folders">
                          Крупные папки (${data.top_folders?.length || 0})
                        </button>
                        <button type="button" class="pill-btn ${diskTab === "files" ? "active" : ""}" data-disk-tab="files">
                          Крупные файлы (${data.largest_files?.length || 0})
                        </button>
                      </div>

                      ${
                        diskTab === "categories"
                          ? renderRows(data.categories, "categories")
                          : diskTab === "folders"
                            ? renderRows(data.top_folders, "folders")
                            : renderRows(data.largest_files, "files")
                      }

                      <div class="disk-footnote">
                        <span>Кнопка «Удалить» безопасно перемещает выбранные объекты в Корзину Windows. Системные папки и программы защищены от удаления.</span>
                        ${
                          data.timed_out
                            ? `<span>Показаны самые крупные каталоги за быстрый скан.</span>`
                            : ""
                        }
                      </div>
                    `
                    : ""
              }
            </div>
          `;

          // Bind modal interactions
          bodyEl.querySelectorAll("[data-disk-drive]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const next = btn.dataset.diskDrive;
              if (next && next !== selectedDrive) {
                selectedDrive = next;
                pendingDeletePath = "";
                runScan(next);
              }
            });
          });

          bodyEl.querySelector("#btn-disk-rescan")?.addEventListener("click", () => {
            pendingDeletePath = "";
            runScan(selectedDrive);
          });

          bodyEl.querySelector("#btn-disk-win-storage")?.addEventListener("click", async () => {
            try {
              const res = await api.openWindowsStorage();
              showToast(res.message || "Открыты параметры хранилища Windows");
            } catch (err) {
              showToast(err.message);
            }
          });

          bodyEl.querySelectorAll("[data-disk-storage]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              try {
                const res = await api.openWindowsStorage();
                showToast(res.message || "Открыты параметры хранилища Windows");
              } catch (err) {
                showToast(err.message);
              }
            });
          });

          bodyEl.querySelectorAll("[data-disk-tab]").forEach((btn) => {
            btn.addEventListener("click", () => {
              diskTab = btn.dataset.diskTab || "categories";
              pendingDeletePath = "";
              renderModal();
            });
          });

          bodyEl.querySelectorAll("[data-disk-open]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              const targetPath = btn.dataset.diskOpen;
              if (!targetPath) return;
              try {
                await api.openDiskPath(targetPath);
              } catch (err) {
                showToast(err.message);
              }
            });
          });

          bodyEl.querySelectorAll("[data-disk-delete-ask]").forEach((btn) => {
            btn.addEventListener("click", () => {
              pendingDeletePath = btn.dataset.diskDeleteAsk || "";
              renderModal();
            });
          });

          bodyEl.querySelectorAll("[data-disk-delete-cancel]").forEach((btn) => {
            btn.addEventListener("click", () => {
              pendingDeletePath = "";
              renderModal();
            });
          });

          bodyEl.querySelectorAll("[data-disk-delete-exec]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              const targetPath = btn.dataset.diskDeleteExec;
              if (!targetPath) return;
              cleanupBusy = true;
              renderModal();
              try {
                const res = await api.recycleDiskItem(targetPath);
                pendingDeletePath = "";
                showToast(res.message || "Перемещено в Корзину");
                await refreshPreflight();
                await runScan(selectedDrive);
              } catch (err) {
                showToast(err.message);
              } finally {
                cleanupBusy = false;
                renderModal();
              }
            });
          });

          bodyEl.querySelectorAll("[data-disk-clean]").forEach((btn) => {
            btn.addEventListener("click", async () => {
              const action = btn.dataset.diskClean;
              if (!action) return;
              cleanupBusy = true;
              renderModal();
              try {
                let res;
                if (action === "clean_app_caches") {
                  res = await api.cleanAppCaches();
                } else if (action === "empty_recycle_bin") {
                  res = await api.emptyRecycleBin(selectedDrive || null);
                } else {
                  res = await api.runTweakAction(action);
                }
                showToast(res.message || `Очищено ${res.freed_mb ?? 0} МБ`);
                await refreshPreflight();
                await runScan(selectedDrive);
              } catch (err) {
                showToast(err.message);
              } finally {
                cleanupBusy = false;
                renderModal();
              }
            });
          });
        };

        const runScan = async (driveToScan) => {
          const reqId = ++scanSeq;
          if (driveToScan) selectedDrive = driveToScan;
          loading = true;
          errorMsg = "";
          renderModal();
          try {
            const res = await api.analyzeDiskSpace(driveToScan || null);
            if (reqId !== scanSeq || modalClosed) return;
            data = res;
            if (res?.drives?.length) cachedDrives = res.drives;
            selectedDrive = res?.drive || driveToScan || selectedDrive;
          } catch (err) {
            if (reqId !== scanSeq || modalClosed) return;
            errorMsg = err.message || "Не удалось проанализировать диск.";
          } finally {
            if (reqId === scanSeq && !modalClosed) {
              loading = false;
              renderModal();
            }
          }
        };

        runScan(selectedDrive);
      });
    }

    function renderPreflightCard() {
      const checks = preflight?.checks || [];
      const score = preflight?.score ?? 100;
      const scoreCls = score >= 90 ? "ok" : "warn";
      const runningGames = Array.isArray(preflight?.running_games) ? preflight.running_games : [];
      const runningNames = runningGames.map((g) => g.name || g.id).filter(Boolean).join(", ");
      const fixLabels = {
        open_boost: "Открыть Игровой буст",
        clean_temp: "Очистить TEMP",
        apply_preset: "Применить пресет",
      };
      return `
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Готовность ПК к игре (Pre-Flight Check)</h2>
              <div class="card-caption">Быстрая проверка герцовки монитора, свободной RAM, системного SSD и ключевых игровых настроек</div>
            </div>
            <div class="btn-row" style="align-items:center">
              ${
                runningNames
                  ? `<span class="tag-chip" style="border-color:var(--success);color:var(--success)">● В игре: ${escapeHtml(runningNames)}</span>`
                  : ""
              }
              ${preflight ? `<span class="preflight-score ${scoreCls} tabular">Готовность: ${score}%</span>` : ""}
              <button type="button" class="btn btn-ghost btn-sm" id="btn-preflight-refresh" ${preflightLoading ? "disabled" : ""}>
                ${preflightLoading ? "Проверяем..." : "Проверить ПК"}
              </button>
            </div>
          </div>
          ${
            checks.length
              ? `
                <div class="preflight-grid">
                  ${checks
                    .map((c) => {
                      const btns = [];
                      if (c.fix_action && fixLabels[c.fix_action]) {
                        btns.push(
                          `<button type="button" class="btn btn-ghost btn-sm" data-preflight-fix="${escapeHtml(c.fix_action)}">${escapeHtml(fixLabels[c.fix_action])}</button>`
                        );
                      }
                      if (c.id === "disk_space") {
                        btns.push(
                          `<button type="button" class="btn btn-ghost btn-sm" data-preflight-fix="analyze_disk">Что занимает место?</button>`
                        );
                      }
                      return `
                    <div class="preflight-tile status-${escapeHtml(c.status)}">
                      <div>
                        <div class="preflight-head">
                          <span class="preflight-title">${escapeHtml(c.title)}</span>
                          <span class="status-dot ${c.status === "ok" ? "ok" : "warn"}"></span>
                        </div>
                        <div class="preflight-value tabular" style="margin-top:4px">${escapeHtml(c.value)}</div>
                        <div class="preflight-detail" style="margin-top:4px">${escapeHtml(c.detail)}</div>
                      </div>
                      ${
                        btns.length
                          ? `<div class="preflight-actions">${btns.join("")}</div>`
                          : ""
                      }
                    </div>
                  `;
                    })
                    .join("")}
                </div>
              `
              : `<div class="empty-state">Загрузка диагностики ПК...</div>`
          }
        </section>
      `;
    }

    function renderHardwareDiagnosticsCard() {
      const hw = hardwareProfile;
      const bottleneck = hw?.summary?.bottleneck_label || "";
      const recs = Array.isArray(hw?.recommendations) ? hw.recommendations : [];
      return `
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Комплектующие, частоты и тайминги ПК</h2>
              <div class="card-caption">Реальные данные CPU, GPU/VRAM, модулей ОЗУ (SMBIOS), XMP/каналов и системного таймера Windows с рекомендациями</div>
            </div>
            <div class="btn-row" style="align-items:center">
              ${bottleneck ? `<span class="tag-chip">${escapeHtml(bottleneck)}</span>` : ""}
              <button type="button" class="btn btn-ghost btn-sm" id="btn-wt-hw-refresh" ${hardwareLoading ? "disabled" : ""}>
                ${hardwareLoading ? "Анализируем..." : "Обновить анализ"}
              </button>
            </div>
          </div>
          ${
            hw
              ? `
                ${renderHardwareSpecsGrid(hw)}
                ${
                  recs.length
                    ? `
                      <div style="margin-top:14px">
                        <div class="audit-section-title">Рекомендации по железу, частотам и таймингам (${recs.length})</div>
                        ${renderHardwareRecsList(recs)}
                      </div>
                    `
                    : ""
                }
              `
              : `<div class="empty-state">Считываем параметры комплектующих...</div>`
          }
        </section>
      `;
    }

    function renderHardwareQuickBanner() {
      const hw = hardwareProfile;
      const cpuName = hw?.cpu?.name || "";
      const gpuName = hw?.gpu?.name
        ? `${hw.gpu.name}${hw.gpu.vram_gb ? ` (${hw.gpu.vram_gb} ГБ)` : ""}`
        : "";
      const ramText = hw?.ram?.total_gb
        ? `${hw.ram.total_gb} ГБ${hw.ram.configured_mhz ? ` · ${hw.ram.configured_mhz} MT/s` : ""}`
        : "";
      const specLine = [cpuName, gpuName, ramText].filter(Boolean).join(" · ");
      const bottleneck = hw?.summary?.bottleneck_label || "";
      return `
        <div class="tweaks-banner admin-ok">
          <div class="tweaks-banner-left">
            <span class="status-dot ok"></span>
            <div>
              <div style="font-weight:700">Помощник по апгрейду ПК и анализ железа${bottleneck ? ` · ${escapeHtml(bottleneck)}` : ""}</div>
              <div class="card-caption no-i18n">${escapeHtml(specLine || "Определяем процессор, видеокарту, VRAM, частоты ОЗУ и тайминги системы...")}</div>
            </div>
          </div>
          <button type="button" class="btn btn-primary btn-sm" id="btn-open-upgrade-tab">
            Открыть помощник апгрейда →
          </button>
        </div>
      `;
    }

    function renderUpgradeAdvisorCard() {
      const runningIds = new Set(
        (preflight?.running_games || []).map((g) => g.id).filter(Boolean)
      );
      if (store.gameWatcher?.active_game) {
        runningIds.add(store.gameWatcher.active_game);
      }
      return `
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Помощник по апгрейду ПК под конкретную игру</h2>
              <div class="card-caption">Выберите игру — покажем, какие комплектующие стоит докупить или обновить в первую очередь именно на вашей платформе для реального профита</div>
            </div>
            <div class="btn-row" style="align-items:center">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-wt-upgrade-refresh" ${upgradeLoading || hardwareLoading ? "disabled" : ""}>
                ${upgradeLoading || hardwareLoading ? "Рассчитываем..." : "Обновить ПК"}
              </button>
            </div>
          </div>

          <div class="pill-group" id="wt-upgrade-game-pills" style="margin-bottom:14px">
            ${UPGRADE_GAMES.map(([gid, label]) => {
              const isRunning = runningIds.has(gid);
              return `
                <button type="button" class="pill-btn ${gid === upgradeGameId ? "active" : ""}" data-upgrade-game="${escapeHtml(gid)}" ${upgradeLoading ? "disabled" : ""}>
                  ${isRunning ? "● " : ""}${escapeHtml(label)}
                </button>`;
            }).join("")}
          </div>

          ${
            upgradeError
              ? `<div class="alert alert-warn" style="margin-bottom:10px">${escapeHtml(upgradeError)}</div>`
              : ""
          }
          ${
            upgradeLoading && !upgradePlan
              ? `<div class="empty-state">Рассчитываем план апгрейда под выбранную игру...</div>`
              : upgradePlan
              ? renderUpgradeAdvisorHtml(upgradePlan)
              : `<div class="empty-state">Выберите игру выше, чтобы получить рекомендации по апгрейду ПК.</div>`
          }
        </section>
      `;
    }

    function renderStartupTab() {
      const items = startupState?.items || [];
      const filtered = items.filter((it) => {
        if (startupFilter === "recommended") return it.safe_to_disable && it.enabled;
        if (startupFilter === "enabled") return it.enabled;
        if (startupFilter === "disabled") return !it.enabled;
        return true;
      });
      return `
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Менеджер автозагрузки Windows</h2>
              <div class="card-caption">Безопасно включает и отключает программы автозапуска через системный механизм StartupApproved (как в Диспетчере задач) без удаления записей.</div>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-startup-refresh" ${startupLoading ? "disabled" : ""}>
              ${startupLoading ? "Сканируем..." : "Обновить список"}
            </button>
          </div>

          <div class="grid-3" style="margin-bottom:16px">
            <div class="metric-card">
              <div class="metric-label">Всего в автозагрузке</div>
              <div class="metric-value tabular">${startupState ? startupState.total_count : "—"}</div>
              <div class="metric-sub">Пользователь + система</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Активно при старте</div>
              <div class="metric-value tabular">${startupState ? startupState.enabled_count : "—"}</div>
              <div class="metric-sub">Запускаются с Windows</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Можно безопасно отключить</div>
              <div class="metric-value tabular" style="color:${(startupState?.safe_enabled_count || 0) > 0 ? "#fbbf24" : "var(--accent)"}">${startupState ? startupState.safe_enabled_count : "—"}</div>
              <div class="metric-sub">Лаунчеры, браузеры, облака</div>
            </div>
          </div>

          <div class="tweaks-filter-bar" style="margin-bottom:16px">
            <div class="pill-group">
              ${STARTUP_FILTERS.map(
                (f) => `
                  <button type="button" class="pill-btn ${startupFilter === f.id ? "active" : ""}" data-startup-filter="${f.id}">
                    ${escapeHtml(f.label)}
                  </button>`
              ).join("")}
            </div>
            <span class="card-caption">Компоненты защиты Windows защищены от случайного отключения</span>
          </div>

          ${
            startupLoading && !startupState
              ? `<div class="empty-state">Чтение списка автозагрузки Windows...</div>`
              : !filtered.length
                ? `<div class="empty-state">Подходящих элементов автозагрузки не найдено.</div>`
                : `
                <div class="tweaks-list">
                  ${filtered
                    .map((it) => {
                      const pills = [`<span class="tweak-pill impact">${escapeHtml(it.category)}</span>`];
                      if (it.safe_to_disable && it.enabled) {
                        pills.push(`<span class="tweak-pill rec">Можно отключить</span>`);
                      }
                      if (it.protected) {
                        pills.push(`<span class="tweak-pill protected">Защищено</span>`);
                      } else if (it.locked) {
                        pills.push(`<span class="tweak-pill admin">Нужны права админа</span>`);
                      }
                      pills.push(`<span class="tweak-pill protected">${escapeHtml(it.scope_label)}</span>`);
                      return `
                        <div class="tweak-card ${it.enabled ? "enabled" : ""} ${it.locked ? "locked" : ""}">
                          <div class="tweak-info">
                            <div class="tweak-title-row">
                              <span class="tweak-title">${escapeHtml(it.name)}</span>
                              ${pills.join("")}
                            </div>
                            <div class="startup-cmd" title="${escapeHtml(it.command)}">${escapeHtml(it.command)}</div>
                          </div>
                          <label class="switch" title="${it.protected ? "Системная защита Windows" : it.locked ? "Требуются права администратора" : "Переключить автозагрузку"}">
                            <input
                              type="checkbox"
                              data-startup-scope="${escapeHtml(it.scope)}"
                              data-startup-name="${escapeHtml(it.name)}"
                              ${it.enabled ? "checked" : ""}
                              ${it.locked || startupBusy ? "disabled" : ""}
                            />
                            <span class="switch-slider"></span>
                          </label>
                        </div>
                      `;
                    })
                    .join("")}
                </div>
                `
          }
        </section>
      `;
    }

    function renderUwpTab() {
      const visible = getVisibleUwpItems();
      const visibleInstalled = visible.filter((it) => it.installed);
      const selectedInView = visibleInstalled.filter((it) => uwpSelected.has(it.id));
      const selectedCount = selectedInView.length;

      return `
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Удаление UWP приложений</h2>
              <div class="card-caption">
                <strong>Выберите UWP приложения, которые Вы хотите удалить.</strong>
                Обратите внимание: приложения удаляются не для всех пользователей (только для текущего профиля Windows).
              </div>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-uwp-refresh" ${uwpLoading || uwpRemoving ? "disabled" : ""}>
              ${uwpLoading ? "Сканируем..." : "Обновить список"}
            </button>
          </div>

          ${
            uwpLastResult
              ? `
              <div class="tweaks-banner ${uwpLastResult.failed_count > 0 && uwpLastResult.removed_count === 0 ? "admin-warn" : "admin-ok"}" style="margin-bottom:16px">
                <div class="tweaks-banner-left">
                  <span class="status-dot ${uwpLastResult.failed_count > 0 && uwpLastResult.removed_count === 0 ? "warn" : "ok"}"></span>
                  <div>
                    <div style="font-weight:700">${escapeHtml(uwpLastResult.message || "Операция завершена")}</div>
                    <div class="card-caption">
                      ${
                        uwpLastResult.removed?.length
                          ? `Удалено: ${escapeHtml(uwpLastResult.removed.map((r) => r.title).join(", "))}`
                          : ""
                      }
                      ${
                        uwpLastResult.failed?.length
                          ? `${uwpLastResult.removed?.length ? " · " : ""}Ошибки: ${escapeHtml(
                              uwpLastResult.failed.map((f) => `${f.title} (${f.error})`).join("; ")
                            )}`
                          : ""
                      }
                    </div>
                  </div>
                </div>
              </div>
              `
              : ""
          }

          <div class="grid-3" style="margin-bottom:16px">
            <div class="metric-card">
              <div class="metric-label">Установлено Bloatware</div>
              <div class="metric-value tabular" style="color:${(uwpState?.installed_bloat_count || 0) > 0 ? "#fbbf24" : "var(--accent)"}">
                ${uwpState ? `${uwpState.installed_bloat_count} / ${uwpState.total_catalog_bloat}` : "—"}
              </div>
              <div class="metric-sub">Из каталога лишних UWP</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Доступно в списке</div>
              <div class="metric-value tabular">${uwpState ? visibleInstalled.length : "—"}</div>
              <div class="metric-sub">Установленных в текущем фильтре</div>
            </div>
            <div class="metric-card">
              <div class="metric-label">Выбрано к удалению</div>
              <div class="metric-value tabular" style="color:${selectedCount > 0 ? "#f87171" : "var(--text-primary)"}">${selectedCount}</div>
              <div class="metric-sub">Microsoft Store и ядро защищены</div>
            </div>
          </div>

          ${
            uwpLoading && !uwpState
              ? `<div class="empty-state">Сканирование установленных UWP-приложений Windows...</div>`
              : !visible.length
                ? `<div class="empty-state">Подходящих установленных UWP-приложений не найдено.</div>`
                : `
                <div class="uwp-grid">
                  ${visible
                    .map((it) => {
                      const checked = it.installed && uwpSelected.has(it.id);
                      const disabled = !it.installed || uwpRemoving;
                      const pkgHint = it.package_names?.length
                        ? `${it.package_names.join(", ")}${it.version ? ` · v${it.version}` : ""}`
                        : it.description;
                      const badgeHtml = !it.installed
                        ? `<span class="uwp-status-tag">Не установлено</span>`
                        : it.caution
                          ? `<span class="tweak-pill admin" title="${escapeHtml(it.caution)}">Осторожно</span>`
                          : it.tier === "standard"
                            ? `<span class="tweak-pill protected">Стандартное</span>`
                            : it.tier === "other"
                              ? `<span class="tweak-pill impact">Store</span>`
                              : "";
                      return `
                        <label
                          class="uwp-row ${it.installed ? "is-installed" : "is-missing"} ${checked ? "is-selected" : ""}"
                          title="${escapeHtml(pkgHint || it.title)}"
                        >
                          <span class="switch switch-sm">
                            <input
                              type="checkbox"
                              data-uwp-id="${escapeHtml(it.id)}"
                              ${checked ? "checked" : ""}
                              ${disabled ? "disabled" : ""}
                            />
                            <span class="switch-slider"></span>
                          </span>
                          <span class="uwp-row-text">
                            <span class="uwp-row-head">
                              <span class="uwp-row-title ${it.custom ? "no-i18n" : ""}">${escapeHtml(it.title)}</span>
                              ${badgeHtml}
                            </span>
                            ${
                              it.installed && (it.caution || it.description)
                                ? `<span class="uwp-row-sub">${escapeHtml(it.caution || it.description)}</span>`
                                : ""
                            }
                          </span>
                        </label>
                      `;
                    })
                    .join("")}
                </div>
                `
          }

          <div class="uwp-footer-bar">
            <div class="uwp-footer-left">
              <div class="btn-row" style="flex-wrap:wrap">
                <button
                  type="button"
                  class="btn btn-ghost btn-sm"
                  id="btn-uwp-select-all"
                  ${!visibleInstalled.length || uwpRemoving ? "disabled" : ""}
                >
                  Выбрать установленные (${visibleInstalled.length})
                </button>
                <button
                  type="button"
                  class="btn btn-ghost btn-sm"
                  id="btn-uwp-clear"
                  ${selectedCount === 0 || uwpRemoving ? "disabled" : ""}
                >
                  Снять выбор
                </button>
              </div>
              ${
                state.is_admin
                  ? `
                  <label class="toggle-label uwp-deprov-toggle">
                    <input type="checkbox" id="uwp-deprovision" ${uwpDeprovision ? "checked" : ""} ${uwpRemoving ? "disabled" : ""} />
                    Также убрать из образа Windows для новых пользователей (Provisioned)
                  </label>
                  `
                  : ""
              }
            </div>
            <div class="uwp-footer-right">
              <select class="uwp-mode-select" id="uwp-mode-select" ${uwpRemoving ? "disabled" : ""}>
                ${UWP_MODES.map(
                  (m) => `
                    <option value="${escapeHtml(m.id)}" ${uwpMode === m.id ? "selected" : ""}>
                      ${escapeHtml(m.label)}
                    </option>
                  `
                ).join("")}
              </select>
              <button
                type="button"
                class="btn btn-primary"
                id="btn-uwp-remove"
                ${selectedCount === 0 || uwpRemoving ? "disabled" : ""}
              >
                ${
                  uwpRemoving
                    ? "Удаляем UWP..."
                    : selectedCount > 0
                      ? `Начать удаление UWP (${selectedCount})`
                      : "Начать удаление UWP"
                }
              </button>
            </div>
          </div>
        </section>
      `;
    }

    function renderDnsCard() {
      const providers = dnsResult?.providers || [];
      const curDnsStr = dnsResult?.current_dns?.length ? dnsResult.current_dns.join(", ") : "Авто (DHCP)";
      return `
        <section class="card">
          <div class="card-header">
            <div>
              <h2 class="card-title">Игровой DNS Benchmark — выбор самого быстрого DNS</h2>
              <div class="card-caption">
                Реальный замер UDP-отклика DNS (порт 53) и безопасная смена в 1 клик${
                  dnsResult?.interface ? ` · Адаптер: ${escapeHtml(dnsResult.interface)} (${escapeHtml(curDnsStr)})` : ""
                }
              </div>
            </div>
            <div class="btn-row">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-dns-dhcp" ${dnsApplying || !state.is_admin ? "disabled" : ""} title="${state.is_admin ? "Вернуть автоматический DNS (DHCP)" : "Доступно от имени администратора"}">
                ${dnsApplying === "dhcp" ? "Сброс..." : "Авто (DHCP)"}
              </button>
              <button type="button" class="btn btn-primary btn-sm" id="btn-dns-run" ${dnsLoading ? "disabled" : ""}>
                ${dnsLoading ? "Замеряем..." : "Замерить DNS"}
              </button>
            </div>
          </div>

          ${
            dnsResult?.best_provider
              ? `
              <div class="ping-best-banner" style="margin-bottom:16px">
                <div>
                  <div class="field-hint">Самый быстрый DNS для вашего подключения</div>
                  <div style="font-size:17px;font-weight:800;color:var(--text-primary)">
                    ${escapeHtml(dnsResult.best_provider.name)} <span class="field-hint">(${escapeHtml(dnsResult.best_provider.primary)} / ${escapeHtml(dnsResult.best_provider.secondary)})</span>
                  </div>
                </div>
                <div class="ping-best-ms tabular">${dnsResult.best_provider.avg_ms} мс</div>
              </div>
              `
              : ""
          }

          ${
            dnsLoading
              ? `<div class="empty-state">Замеряем задержку популярных DNS-провайдеров...</div>`
              : providers.length
                ? `
                <table class="data-table">
                  <thead>
                    <tr>
                      <th>Провайдер</th>
                      <th>DNS-адреса</th>
                      <th>Отклик</th>
                      <th>Качество</th>
                      <th style="text-align:right">Действие</th>
                    </tr>
                  </thead>
                  <tbody>
                    ${providers
                      .map(
                        (p) => `
                      <tr>
                        <td>
                          <strong>${escapeHtml(p.name)}</strong>
                          <span class="tweak-pill impact" style="margin-left:6px">${escapeHtml(p.badge)}</span>
                          <div class="field-hint">${escapeHtml(p.description)}</div>
                        </td>
                        <td class="tabular" style="color:var(--text-secondary)">${escapeHtml(p.primary)}<br/>${escapeHtml(p.secondary)}</td>
                        <td class="tabular" style="font-weight:700">${p.avg_ms != null ? `${p.avg_ms} мс` : "—"}</td>
                        <td><span class="ping-badge status-${escapeHtml(p.status)}">${escapeHtml(p.status_label)}</span></td>
                        <td style="text-align:right">
                          ${
                            p.active
                              ? `<span class="tweak-pill rec">Активен</span>`
                              : `<button type="button" class="btn btn-ghost btn-sm" data-apply-dns="${escapeHtml(p.id)}" ${dnsApplying || !state.is_admin ? "disabled" : ""} title="${state.is_admin ? "Применить этот DNS" : "Нужны права администратора"}">${dnsApplying === p.id ? "Применяем..." : "Применить"}</button>`
                          }
                        </td>
                      </tr>`
                      )
                      .join("")}
                  </tbody>
                </table>
                `
                : `<div class="empty-state">Нажмите «Замерить DNS», чтобы сравнить скорость Cloudflare, Google, Quad9, AdGuard, OpenDNS и Яндекс DNS.</div>`
          }
        </section>
      `;
    }

    function render() {
      if (disposed) return;
      const tweaks = state.tweaks || [];
      const filtered =
        activeCategory === "all"
          ? tweaks
          : tweaks.filter((t) => t.category === activeCategory);

      const adminBannerHtml = state.is_low_integrity
        ? `
          <div class="tweaks-banner admin-warn">
            <div class="tweaks-banner-left">
              <span class="status-dot warn"></span>
              <div>
                <div style="font-weight:600">Обнаружен ограниченный режим Windows (Low Integrity)</div>
                <div class="card-caption">GameEdit запущен из защищённой папки, поэтому Windows блокирует запись в реестр, конфиги игр и глобальные хоткеи. Установите GameEdit через установщик (в C:\\Program Files\\GameEdit) или скопируйте dist\\GameEdit в обычную папку.</div>
              </div>
            </div>
            <div class="tabular" style="font-weight:700;color:#fbbf24">
              Low Integrity
            </div>
          </div>
        `
        : state.is_admin
          ? `
          <div class="tweaks-banner admin-ok">
            <div class="tweaks-banner-left">
              <span class="status-dot ok"></span>
              <div>
                <div style="font-weight:600">Права администратора активны</div>
                <div class="card-caption">Доступны все ${state.total_count} твиков, смена DNS, сброс сети и точка восстановления Windows</div>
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
                <div class="card-caption">Твики мыши, клавиатуры, Game Mode, Game DVR, звука и Проводника работают сразу. Для HKLM-твиков, смены DNS и точки восстановления нужны права администратора.</div>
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
            title: "Оптимизация",
            description:
              "Поможет настроить Windows и игры под ваш компьютер: диагностика железа, 24 твика, Ping & DNS, автозагрузка, удаление UWP и Игровой буст. Стопроцентного прироста одними настройками никогда не будет — если есть возможность, реальный профит даст докупка комплектующих.",
            chips: [
              `Активно: ${state.enabled_count} / ${state.total_count}`,
              state.is_admin ? "Администратор" : "Обычный режим",
              "Апгрейд ПК",
              "Ping & DNS",
              "Автозагрузка",
              "Удаление UWP",
              "Игровой буст",
            ],
          })}

          <div class="subtabs" id="wt-subtabs">
            <button type="button" class="subtab-btn ${activeTab === "tweaks" ? "active" : ""}" data-wt-tab="tweaks">Оптимизация системы</button>
            <button type="button" class="subtab-btn ${activeTab === "upgrade" ? "active" : ""}" data-wt-tab="upgrade">Апгрейд ПК и чек-лист</button>
            <button type="button" class="subtab-btn ${activeTab === "rollback" ? "active" : ""}" data-wt-tab="rollback">Центр откатов и кэш</button>
            <button type="button" class="subtab-btn ${activeTab === "fps_bench" ? "active" : ""}" data-wt-tab="fps_bench">FPS Оверлей и Замер</button>
            <button type="button" class="subtab-btn ${activeTab === "ping" ? "active" : ""}" data-wt-tab="ping">Ping & DNS</button>
            <button type="button" class="subtab-btn ${activeTab === "startup" ? "active" : ""}" data-wt-tab="startup">Автозагрузка</button>
            <button type="button" class="subtab-btn ${activeTab === "uwp" ? "active" : ""}" data-wt-tab="uwp">Удаление UWP</button>
            <button type="button" class="subtab-btn ${activeTab === "boost" ? "active" : ""}" data-wt-tab="boost">Игровой буст</button>
          </div>

          <!-- TAB 1: WINDOWS TWEAKS -->
          <div class="stack-lg ${activeTab === "tweaks" ? "" : "hidden"}">
          ${renderPreflightCard()}
          ${renderHardwareQuickBanner()}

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
                  if (t.impact) pills.push(`<span class="tweak-pill impact">${escapeHtml(t.impact)}</span>`);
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
                <div class="card-caption">Разовые действия для очистки кэша шейдеров GPU, TEMP, сети, Проводника и резервного отката</div>
              </div>
            </div>
            <div class="actions-grid">
              <button type="button" class="action-tile" data-action="clean_temp">
                <span class="action-tile-title">Очистить TEMP</span>
                <span class="action-tile-sub">Удаляет свободные временные файлы пользователя</span>
              </button>
              <button type="button" class="action-tile" data-action="clean_shader_cache">
                <span class="action-tile-title">Кэш шейдеров GPU</span>
                <span class="action-tile-sub">Очищает кэш NVIDIA, AMD, Intel и DirectX от статтеров</span>
              </button>
              <button type="button" class="action-tile" data-action="analyze_disk">
                <span class="action-tile-title">Что занимает место?</span>
                <span class="action-tile-sub">Анализ крупных папок, игр, загрузок и файлов на диске</span>
              </button>
              <button type="button" class="action-tile" data-action="open_uwp">
                <span class="action-tile-title">Удаление UWP приложений</span>
                <span class="action-tile-sub">Удаляет предустановленный Bloatware Windows в пару кликов</span>
              </button>
              <button type="button" class="action-tile" data-action="flush_dns">
                <span class="action-tile-title">Сбросить DNS-кэш</span>
                <span class="action-tile-sub">Выполняет ipconfig /flushdns</span>
              </button>
              <button type="button" class="action-tile" data-action="reset_network_stack" ${state.is_admin ? "" : "disabled"}>
                <span class="action-tile-title">Сбросить сетевой стек</span>
                <span class="action-tile-sub">${state.is_admin ? "Очистка DNS и сброс Winsock при лагах сети" : "Доступно от имени администратора"}</span>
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

          <!-- TAB 1B: UPGRADE ADVISOR, SYSTEM CHECKLIST & HARDWARE DIAGNOSTICS -->
          <div class="stack-lg ${activeTab === "upgrade" ? "" : "hidden"}">
            ${renderUpgradeAdvisorCard()}
            ${renderSystemChecklistCard()}
            ${renderHardwareDiagnosticsCard()}
          </div>

          <!-- TAB 1C: UNIFIED ROLLBACK CENTER & SHADER CACHE -->
          <div class="stack-lg ${activeTab === "rollback" ? "" : "hidden"}">
            ${renderRollbackAndShadersTab()}
          </div>

          <!-- TAB 1D: REAL FPS LOG COMPARATOR -->
          <div class="stack-lg ${activeTab === "fps_bench" ? "" : "hidden"}">
            ${renderFpsBenchmarkTab()}
          </div>

          <!-- TAB 2: PING & GAMING DNS -->
          <div class="stack-lg ${activeTab === "ping" ? "" : "hidden"}">
            <section class="card">
              <div class="card-header">
                <div>
                  <h2 class="card-title">Ping Checker — реальная задержка до серверов (${PING_GAMES.length} игр)</h2>
                  <div class="card-caption">Реальный end-to-end TLS Keep-Alive RTT (4 пробы: медиана / мин. / джиттер) — защищён от подмены прокси, VPN и DPI-обхода</div>
                </div>
                <button type="button" class="btn btn-primary btn-sm" id="btn-ping-run" ${pingLoading ? "disabled" : ""}>
                  ${pingLoading ? "Замеряем..." : "Проверить пинг"}
                </button>
              </div>

              <div class="pill-group" id="ping-game-pills" style="margin-bottom:16px">
                ${PING_GAMES.map(
                  (g) => `
                  <button type="button" class="pill-btn ${pingGameId === g.id ? "active" : ""}" data-ping-game="${g.id}">
                    ${escapeHtml(g.label)}
                  </button>`
                ).join("")}
              </div>

              ${
                pingResult?.best_server
                  ? `
                  <div class="ping-best-banner" style="margin-bottom:16px">
                    <div>
                      <div class="field-hint">Лучший сервер для ${escapeHtml(pingResult.game_name)}</div>
                      <div style="font-size:18px;font-weight:800;color:var(--text-primary)">
                        ${escapeHtml(pingResult.best_server.city)} <span class="field-hint">(${escapeHtml(pingResult.best_server.region)})</span>
                      </div>
                    </div>
                    <div class="ping-best-ms tabular">${pingResult.best_server.avg_ms} мс</div>
                  </div>
                  `
                  : ""
              }

              ${
                pingLoading
                  ? `<div class="empty-state">Выполняется параллельный замер серверов ${escapeHtml(PING_GAMES.find((x) => x.id === pingGameId)?.label || pingGameId)}...</div>`
                  : pingResult?.servers?.length
                    ? `
                    <table class="data-table">
                      <thead>
                        <tr>
                          <th>Регион</th>
                          <th>Город / Узел</th>
                          <th>Средний</th>
                          <th>Мин.</th>
                          <th>Джиттер</th>
                          <th>Качество</th>
                        </tr>
                      </thead>
                      <tbody>
                        ${pingResult.servers
                          .map(
                            (s) => `
                          <tr>
                            <td style="color:var(--text-secondary)">${escapeHtml(s.region)}</td>
                            <td><strong>${escapeHtml(s.city)}</strong></td>
                            <td class="tabular" style="font-weight:700">${s.avg_ms != null ? `${s.avg_ms} мс` : "—"}</td>
                            <td class="tabular">${s.min_ms != null ? `${s.min_ms} мс` : "—"}</td>
                            <td class="tabular">${s.jitter_ms != null ? `±${s.jitter_ms} мс` : "—"}</td>
                            <td><span class="ping-badge status-${escapeHtml(s.status)}">${escapeHtml(s.status_label)}</span></td>
                          </tr>`
                          )
                          .join("")}
                      </tbody>
                    </table>
                    `
                    : `<div class="empty-state">Выберите игру выше и нажмите «Проверить пинг», чтобы найти регион с минимальной задержкой.</div>`
              }
            </section>

            ${renderDnsCard()}
          </div>

          <!-- TAB 3: STARTUP MANAGER -->
          <div class="stack-lg ${activeTab === "startup" ? "" : "hidden"}">
            ${renderStartupTab()}
          </div>

          <!-- TAB 4: UWP APPS REMOVER -->
          <div class="stack-lg ${activeTab === "uwp" ? "" : "hidden"}">
            ${state.is_low_integrity ? adminBannerHtml : ""}
            ${renderUwpTab()}
          </div>

          <!-- TAB 5: PRE-MATCH GAME BOOST -->
          <div class="stack-lg ${activeTab === "boost" ? "" : "hidden"}">
            <section class="card">
              <div class="card-header">
                <div>
                  <h2 class="card-title">Игровой буст перед матчем</h2>
                  <div class="card-caption">Безопасно закрывает только выбранные фоновые приложения (браузеры, лишние лаунчеры, OneDrive), сжимает RAM и очищает DNS. Системные процессы Windows никогда не затрагиваются.</div>
                </div>
                <div class="btn-row">
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-boost-rescan">Сканировать</button>
                  <button type="button" class="btn btn-primary btn-sm" id="btn-boost-run" ${boostRunning ? "disabled" : ""}>
                    ${boostRunning ? "Очищаем..." : "⚡ Запустить Игровой буст"}
                  </button>
                </div>
              </div>

              ${
                boostLastResult
                  ? `
                  <div class="tweaks-banner admin-ok" style="margin-bottom:16px">
                    <div class="tweaks-banner-left">
                      <span class="status-dot ok"></span>
                      <div>
                        <div style="font-weight:700">Игровой буст выполнен!</div>
                        <div class="card-caption">
                          Закрыто приложений: ${boostLastResult.closed_count} (процессов: ${boostLastResult.closed_processes}) · Освобождено ~${boostLastResult.freed_ram_mb} МБ RAM${boostLastResult.ram_trimmed_mb > 0 ? ` (в т.ч. Trim RAM: ${boostLastResult.ram_trimmed_mb} МБ)` : ""}${boostLastResult.dns_flushed ? " · DNS-кэш сброшен" : ""}
                        </div>
                      </div>
                    </div>
                  </div>
                  `
                  : ""
              }

              <div class="grid-3" style="margin-bottom:16px">
                <div class="metric-card">
                  <div class="metric-label">Найдено фоновых программ</div>
                  <div class="metric-value tabular">${boostScan ? boostScan.running.length : "—"}</div>
                  <div class="metric-sub tabular">${boostScan ? `${boostScan.total_processes} процессов` : "Нажмите Сканировать"}</div>
                </div>
                <div class="metric-card">
                  <div class="metric-label">Занято памяти (RAM)</div>
                  <div class="metric-value tabular">${boostScan ? `${boostScan.total_ram_mb} МБ` : "—"}</div>
                  <div class="metric-sub">Выбранные можно освободить</div>
                </div>
                <div class="metric-card" style="display:flex;flex-direction:column;justify-content:center;gap:8px">
                  <label class="toggle-label">
                    <input type="checkbox" id="boost-trim-ram" ${boostTrimRam ? "checked" : ""} />
                    Сжать рабочую память RAM (Trim Working Set)
                  </label>
                  <label class="toggle-label">
                    <input type="checkbox" id="boost-flush-dns" ${boostFlushDns ? "checked" : ""} />
                    Сбросить DNS-кэш (ipconfig /flushdns)
                  </label>
                </div>
              </div>

              ${
                !boostScan
                  ? `<div class="empty-state">Нажмите «Сканировать», чтобы увидеть фоновые браузеры и лаунчеры, потребляющие RAM.</div>`
                  : !boostScan.running.length
                    ? `<div class="empty-state">Система чиста! Лишних фоновых браузеров и лаунчеров из списка не запущено.</div>`
                    : `
                    <div class="stack-sm">
                      ${boostScan.running
                        .map(
                          (p) => `
                        <label class="boost-proc-row">
                          <div style="display:flex;align-items:center;gap:12px">
                            <input type="checkbox" data-boost-exe="${escapeHtml(p.exe)}" ${boostSelected.has(p.exe) ? "checked" : ""} />
                            <div>
                              <div style="font-weight:700">${escapeHtml(p.name)} <span class="tag-chip muted">${escapeHtml(p.category)}</span></div>
                              <div class="field-hint">${escapeHtml(p.exe)} · процессов: ${p.count}</div>
                            </div>
                          </div>
                          <div class="tabular" style="font-weight:700;color:var(--accent)">${p.ram_mb} МБ</div>
                        </label>`
                        )
                        .join("")}
                    </div>
                    `
              }
            </section>
          </div>
        </div>
      `;

      // Bind subtabs
      root.querySelectorAll("#wt-subtabs [data-wt-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTab = btn.dataset.wtTab;
          render();
          if (activeTab === "upgrade") {
            if (!upgradePlan && !upgradeLoading) loadUpgradePlan(upgradeGameId, false);
            if (!checklist && !checklistLoading) refreshChecklist(false);
          } else if (activeTab === "rollback") {
            refreshRollbackAndShaders();
          } else if (activeTab === "fps_bench") {
            refreshFpsOsdState({ ensureTelemetry: true });
            startFpsLivePolling();
          } else if (activeTab === "boost" && !boostScan) {
            scanBoostProcesses();
          } else if (activeTab === "startup" && !startupState) {
            refreshStartup();
          } else if (activeTab === "uwp" && !uwpState) {
            refreshUwpApps();
          }
          if (activeTab !== "fps_bench") {
            stopFpsLivePolling({ stopIdleTelemetry: true });
          }
        });
      });

      // Bind System Checklist, Rollback Center, Shader Cache & FPS Benchmark events
      root.querySelector("#btn-checklist-refresh")?.addEventListener("click", () => refreshChecklist(true));
      root.querySelectorAll("[data-checklist-fix]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const action = btn.dataset.checklistFix;
          if (action === "open_boost") {
            activeTab = "boost";
            render();
            scanBoostProcesses();
          } else if (action === "apply_preset") {
            await applyPreset();
            refreshChecklist(false);
          } else if (action === "apply_mouse_tweak") {
            try {
              const res = await api.setTweak("mouse_no_accel", true);
              state = res.state;
              store.windowsTweaks = state;
              showToast("Акселерация мыши Windows отключена");
              refreshChecklist(false);
            } catch (err) {
              showToast(err.message);
            }
          }
        });
      });

      root.querySelector("#btn-rollback-refresh")?.addEventListener("click", refreshRollbackAndShaders);
      root.querySelector("#btn-rollback-all-unified")?.addEventListener("click", executeRollbackAll);
      root.querySelectorAll("[data-rollback-kind]").forEach((btn) => {
        btn.addEventListener("click", () => {
          executeRollbackItem(btn.dataset.rollbackKind, btn.dataset.rollbackId);
        });
      });
      root.querySelector("#btn-shader-clean-all")?.addEventListener("click", () => runShaderCacheClean(null));
      root.querySelectorAll("[data-clean-shader-group]").forEach((btn) => {
        btn.addEventListener("click", () => runShaderCacheClean([btn.dataset.cleanShaderGroup]));
      });

      const fpsBeforeInput = root.querySelector("#input-fps-before");
      const fpsAfterInput = root.querySelector("#input-fps-after");
      root.querySelector("#btn-fps-pick-before")?.addEventListener("click", () => fpsBeforeInput?.click());
      root.querySelector("#btn-fps-pick-after")?.addEventListener("click", () => fpsAfterInput?.click());
      fpsBeforeInput?.addEventListener("change", async () => {
        const f = fpsBeforeInput.files?.[0];
        if (!f) return;
        fpsBeforeName = f.name;
        fpsBeforeContent = await f.text();
        fpsCompareError = "";
        render();
        if (fpsAfterContent) runFpsLogComparison();
      });
      fpsAfterInput?.addEventListener("change", async () => {
        const f = fpsAfterInput.files?.[0];
        if (!f) return;
        fpsAfterName = f.name;
        fpsAfterContent = await f.text();
        fpsCompareError = "";
        render();
        if (fpsBeforeContent) runFpsLogComparison();
      });
      root.querySelector("#btn-fps-compare-run")?.addEventListener("click", runFpsLogComparison);

      // Bind Built-in Transparent FPS OSD controls
      root.querySelector("#btn-fps-osd-toggle")?.addEventListener("click", toggleFpsOverlay);
      root.querySelector("#btn-fps-rec-toggle")?.addEventListener("click", toggleFpsRecording);
      root.querySelector("#btn-fps-enable-fso")?.addEventListener("click", enableFpsFullscreenCompat);
      root.querySelector("#btn-fps-use-before")?.addEventListener("click", () => {
        if (!fpsLastCapture?.captured) return;
        fpsBeforeName = fpsLastCapture.filename || "Замер ДО (GameEdit)";
        fpsBeforeContent = fpsLastCapture.csv;
        fpsCompareError = "";
        showToast("Замер загружен в слот «ДО настройки»");
        render();
        if (fpsAfterContent) runFpsLogComparison();
      });
      root.querySelector("#btn-fps-use-after")?.addEventListener("click", () => {
        if (!fpsLastCapture?.captured) return;
        fpsAfterName = fpsLastCapture.filename || "Замер ПОСЛЕ (GameEdit)";
        fpsAfterContent = fpsLastCapture.csv;
        fpsCompareError = "";
        showToast("Замер загружен в слот «ПОСЛЕ настройки»");
        render();
        if (fpsBeforeContent) runFpsLogComparison();
      });
      root.querySelector("#btn-fps-save-csv")?.addEventListener("click", async () => {
        if (!fpsLastCapture?.captured) return;
        try {
          const saved = await api.saveTextFile(fpsLastCapture.filename || "gameedit_fps.csv", fpsLastCapture.csv);
          if (saved?.saved) showToast(`CSV сохранён: ${saved.path}`);
        } catch (err) {
          showToast(err.message);
        }
      });
      root.querySelectorAll("[data-fps-attach]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const mode = btn.dataset.fpsAttach;
          await patchFpsOsdConfig({ attach_mode: mode });
          if (mode === "app") refreshAttachableAppsList();
        });
      });
      root.querySelector("#btn-fps-refresh-apps")?.addEventListener("click", refreshAttachableAppsList);
      root.querySelector("#fps-target-app-select")?.addEventListener("change", (e) => {
        const exe = String(e.target.value || "").trim();
        if (exe) patchFpsOsdConfig({ target_process: exe });
      });
      root.querySelector("#fps-target-app-input")?.addEventListener("change", (e) => {
        patchFpsOsdConfig({ target_process: String(e.target.value || "").trim() });
      });
      root.querySelector("#fps-auto-start")?.addEventListener("change", async (e) => {
        const enabled = Boolean(e.target.checked);
        await patchFpsOsdConfig({ auto_start: enabled }, { rerender: false });
        if (enabled && !fpsOsdState.active) {
          await toggleFpsOverlay();
        }
      });
      root.querySelector("#fps-win-autostart")?.addEventListener("change", (e) => {
        toggleWindowsAutostart(Boolean(e.target.checked));
      });
      root.querySelectorAll("[data-fps-layout]").forEach((btn) => {
        btn.addEventListener("click", () => patchFpsOsdConfig({ layout: btn.dataset.fpsLayout }));
      });
      root.querySelectorAll("[data-fps-refresh]").forEach((btn) => {
        btn.addEventListener("click", () => patchFpsOsdConfig({ refresh_ms: Number(btn.dataset.fpsRefresh) }));
      });
      root.querySelectorAll("[data-fps-pos]").forEach((btn) => {
        btn.addEventListener("click", () => patchFpsOsdConfig({ position: btn.dataset.fpsPos }));
      });
      root.querySelectorAll("[data-fps-flag]").forEach((chk) => {
        chk.addEventListener("change", () => {
          const key = chk.dataset.fpsFlag;
          if (key) patchFpsOsdConfig({ [key]: Boolean(chk.checked) }, { rerender: false });
        });
      });
      root.querySelector("#fps-show-bg")?.addEventListener("change", (e) => {
        patchFpsOsdConfig({ show_bg: Boolean(e.target.checked) }, { rerender: false });
      });
      root.querySelector("#fps-hotkeys-enabled")?.addEventListener("change", (e) => {
        patchFpsOsdConfig({ hotkeys_enabled: Boolean(e.target.checked) }, { rerender: false });
      });
      root.querySelector("#fps-monitor-select")?.addEventListener("change", (e) => {
        patchFpsOsdConfig({ monitor_index: Number(e.target.value) || 0 }, { rerender: false });
      });
      root.querySelector("#fps-scale-range")?.addEventListener("input", (e) => {
        const val = Number(e.target.value) || 1.0;
        const lbl = root.querySelector("#fps-scale-val");
        if (lbl) lbl.textContent = `${val.toFixed(2)}×`;
        patchFpsOsdConfig({ scale: val }, { rerender: false, debounceMs: 70 });
      });
      root.querySelector("#fps-opacity-range")?.addEventListener("input", (e) => {
        const val = Number(e.target.value) || 230;
        const lbl = root.querySelector("#fps-opacity-val");
        if (lbl) lbl.textContent = `${Math.round((val / 255) * 100)}%`;
        patchFpsOsdConfig({ opacity: val }, { rerender: false, debounceMs: 70 });
      });

      // Bind Pre-Flight & Hardware events
      root.querySelector("#btn-preflight-refresh")?.addEventListener("click", refreshPreflight);
      root.querySelector("#btn-wt-hw-refresh")?.addEventListener("click", () => refreshHardware(true));
      root.querySelector("#btn-wt-upgrade-refresh")?.addEventListener("click", () => refreshHardware(true));
      root.querySelector("#btn-open-upgrade-tab")?.addEventListener("click", () => {
        activeTab = "upgrade";
        render();
        if (!upgradePlan && !upgradeLoading) {
          loadUpgradePlan(upgradeGameId, false);
        }
      });
      root.querySelectorAll("#wt-upgrade-game-pills [data-upgrade-game]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const gid = btn.dataset.upgradeGame;
          if (gid) loadUpgradePlan(gid, false);
        });
      });
      root.querySelectorAll("[data-preflight-fix]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const fix = btn.dataset.preflightFix;
          if (fix === "open_boost") {
            activeTab = "boost";
            render();
            scanBoostProcesses();
          } else if (fix === "apply_preset") {
            await applyPreset();
          } else if (fix === "analyze_disk") {
            openDiskAnalyzerModal();
          } else if (fix === "clean_temp") {
            btn.disabled = true;
            try {
              const res = await api.runTweakAction("clean_temp");
              showToast(res.message || `Очищено ${res.freed_mb} МБ (удалено файлов: ${res.removed_items})`);
              await refreshPreflight();
            } catch (err) {
              showToast(err.message);
            } finally {
              btn.disabled = false;
            }
          }
        });
      });

      // Bind Ping Checker & DNS events
      root.querySelectorAll("#ping-game-pills [data-ping-game]").forEach((btn) => {
        btn.addEventListener("click", () => {
          pingGameId = btn.dataset.pingGame;
          pingResult = null;
          runPingCheck(pingGameId);
        });
      });
      root.querySelector("#btn-ping-run")?.addEventListener("click", () => runPingCheck(pingGameId));
      root.querySelector("#btn-dns-run")?.addEventListener("click", runDnsBenchmark);
      root.querySelector("#btn-dns-dhcp")?.addEventListener("click", () => applyDns("dhcp"));
      root.querySelectorAll("[data-apply-dns]").forEach((btn) => {
        btn.addEventListener("click", () => applyDns(btn.dataset.applyDns));
      });

      // Bind Startup Manager events
      root.querySelector("#btn-startup-refresh")?.addEventListener("click", refreshStartup);
      root.querySelectorAll("[data-startup-filter]").forEach((btn) => {
        btn.addEventListener("click", () => {
          startupFilter = btn.dataset.startupFilter;
          render();
        });
      });
      root.querySelectorAll("[data-startup-scope]").forEach((chk) => {
        chk.addEventListener("change", async () => {
          const scope = chk.dataset.startupScope;
          const name = chk.dataset.startupName;
          const desired = chk.checked;
          try {
            startupBusy = true;
            const res = await api.setStartupItem(scope, name, desired);
            startupState = res.state;
            showToast(`${name}: ${desired ? "Включено в автозагрузке" : "Отключено из автозагрузки"}`);
          } catch (err) {
            showToast(err.message);
          } finally {
            startupBusy = false;
            render();
          }
        });
      });

      // Bind UWP Apps Remover events
      root.querySelector("#btn-uwp-refresh")?.addEventListener("click", refreshUwpApps);
      root.querySelectorAll("[data-uwp-id]").forEach((chk) => {
        chk.addEventListener("change", () => {
          const id = chk.dataset.uwpId;
          if (!id) return;
          if (chk.checked) uwpSelected.add(id);
          else uwpSelected.delete(id);
          render();
        });
      });
      root.querySelector("#btn-uwp-select-all")?.addEventListener("click", () => {
        for (const it of getVisibleUwpItems()) {
          if (it.installed) uwpSelected.add(it.id);
        }
        render();
      });
      root.querySelector("#btn-uwp-clear")?.addEventListener("click", () => {
        for (const it of getVisibleUwpItems()) {
          uwpSelected.delete(it.id);
        }
        render();
      });
      root.querySelector("#uwp-deprovision")?.addEventListener("change", (e) => {
        uwpDeprovision = Boolean(e.target.checked);
      });
      root.querySelector("#uwp-mode-select")?.addEventListener("change", (e) => {
        uwpMode = e.target.value || "bloatware";
        render();
      });
      root.querySelector("#btn-uwp-remove")?.addEventListener("click", executeUwpRemoval);

      // Bind Game Boost events
      root.querySelector("#btn-boost-rescan")?.addEventListener("click", scanBoostProcesses);
      root.querySelector("#btn-boost-run")?.addEventListener("click", executeGameBoost);
      root.querySelector("#boost-flush-dns")?.addEventListener("change", (e) => {
        boostFlushDns = Boolean(e.target.checked);
      });
      root.querySelector("#boost-trim-ram")?.addEventListener("change", (e) => {
        boostTrimRam = Boolean(e.target.checked);
      });
      root.querySelectorAll("[data-boost-exe]").forEach((chk) => {
        chk.addEventListener("change", () => {
          const exe = chk.dataset.boostExe;
          if (chk.checked) boostSelected.add(exe);
          else boostSelected.delete(exe);
        });
      });

      // Bind category filters
      root.querySelectorAll("[data-cat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeCategory = btn.dataset.cat;
          render();
        });
      });

      // Bind admin elevation button
      const elevateBtn = root.querySelector("#btn-elevate-admin");
      if (elevateBtn) {
        elevateBtn.addEventListener("click", async () => {
          try {
            const res = await api.runTweakAction("elevate_admin");
            showToast(res.message || "Перезапуск от имени администратора...");
          } catch (err) {
            showToast(err.message);
          }
        });
      }

      // Bind individual tweak switches
      root.querySelectorAll("[data-tweak-id]").forEach((checkbox) => {
        checkbox.addEventListener("change", async () => {
          const tweakId = checkbox.dataset.tweakId;
          const desired = checkbox.checked;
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
            preflight = await api.getPreflightDiagnostics().catch(() => preflight);
          } catch (err) {
            showToast(err.message);
          } finally {
            busy = false;
            render();
          }
        });
      });

      // Bind quick maintenance actions
      root.querySelectorAll("[data-action]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const action = btn.dataset.action;
          if (action === "analyze_disk") {
            openDiskAnalyzerModal();
            return;
          }
          if (action === "open_uwp") {
            activeTab = "uwp";
            render();
            if (!uwpState) refreshUwpApps();
            return;
          }
          btn.disabled = true;
          try {
            const res = await api.runTweakAction(action);
            if (action === "clean_temp") {
              showToast(res.message || `Очищено ${res.freed_mb} МБ (удалено файлов: ${res.removed_items})`);
              await refreshPreflight();
            } else if (action === "clean_shader_cache") {
              showToast(res.message || `Кэш шейдеров GPU очищен: ${res.freed_mb} МБ (файлов: ${res.removed_items})`);
              await refreshPreflight();
            } else {
              showToast(res.message || "Готово");
            }
          } catch (err) {
            showToast(err.message);
          } finally {
            btn.disabled = (action === "restore_point" || action === "reset_network_stack") && !state.is_admin;
          }
        });
      });
    }

    // Bind topbar actions
    actionsEl.querySelector("#btn-tweaks-refresh").addEventListener("click", async () => {
      await refreshState();
      if (activeTab === "startup") await refreshStartup();
      if (activeTab === "uwp") await refreshUwpApps();
      showToast("Статусы оптимизации обновлены");
    });

    actionsEl.querySelector("#btn-tweaks-preset").addEventListener("click", applyPreset);

    actionsEl.querySelector("#btn-tweaks-revert").addEventListener("click", async () => {
      try {
        busy = true;
        render();
        const res = await api.revertAllTweaks();
        state = res.state;
        store.windowsTweaks = state;
        preflight = await api.getPreflightDiagnostics().catch(() => preflight);
        if (res.errors?.length && res.reverted_count === 0) {
          showToast(res.errors[0]);
        } else {
          showToast(`Откачено твиков: ${res.reverted_count}`);
        }
      } catch (err) {
        showToast(err.message);
      } finally {
        busy = false;
        render();
      }
    });

    render();
    refreshState();
    if (activeTab === "boost") scanBoostProcesses();
    if (activeTab === "startup") refreshStartup();
    if (activeTab === "uwp") refreshUwpApps();
    if (activeTab === "fps_bench") {
      refreshFpsOsdState({ ensureTelemetry: true });
      startFpsLivePolling();
    }

    return () => {
      disposed = true;
      stopFpsLivePolling({ stopIdleTelemetry: true });
    };
  };
}
