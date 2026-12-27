/** Standalone FPS Overlay (RTSS) & Before/After Benchmark Comparator module view. */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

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

export function createFpsOverlayView(store) {
  let fpsBeforeName = "";
  let fpsBeforeContent = "";
  let fpsAfterName = "";
  let fpsAfterContent = "";
  let fpsCompareResult = null;
  let fpsCompareError = "";
  let fpsLastCapture = null;

  return function mountFpsOverlay(root, { actionsEl }) {
    let disposed = false;
    let activeTab = "osd"; // osd | compare
    let fpsOsdState = store.fpsOverlay || {
      active: false,
      visible_now: false,
      attached_process: "",
      active_backend: "rtss",
      rtss: { installed: false, running: false, shared_memory_version: "", slot_claimed: false, hooked_apps: 0 },
      telemetry_running: false,
      windows_autostart: false,
      config: {
        preset: "default",
        attach_mode: "games",
        render_backend: "rtss",
        target_process: "",
        auto_start: false,
        layout: "vertical",
        position: "top_left",
        scale: 1.0,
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
      running_apps: [],
      telemetry: null,
      osd_lines: [],
    };
    let fpsOsdBusy = false;
    let fpsRecBusy = false;
    let fpsRtssBusy = false;
    let fpsWinAutostartBusy = false;
    let fpsCompareLoading = false;
    let fpsLivePollTimer = null;
    let fpsPollInFlight = false;
    let fpsPatchDebounce = null;

    actionsEl.innerHTML = "";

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
          <div class="fps-osd-graph-box no-bg">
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

      const fontPx = Math.round(13 * Math.max(0.8, Math.min(1.35, cfg.scale || 1.0)));
      return `
        <div class="fps-osd-box no-bg" style="font-size:${fontPx}px">
          ${bodyHtml}
          ${graphHtml}
        </div>
      `;
    }

    function formatOsdMetaText(tel) {
      if (!tel) return "Готов к запуску";
      const modeLabel =
        tel.source_mode === "etw"
          ? "ETW Kernel"
          : tel.source_mode === "rtss"
            ? "RTSS"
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
      if (!st.rtss?.running || st.active_backend === "rtss_waiting") {
        return { text: "◷ Ждёт запуска RTSS", cls: "impact" };
      }
      if (st.visible_now) {
        return {
          text: st.attached_process ? `● RTSS: ${st.attached_process}` : "● Через RTSS",
          cls: "rec",
        };
      }
      if (mode === "app") {
        const tgt = st.config?.target_process;
        return { text: tgt ? `◷ RTSS ждёт ${tgt}` : "◷ Выберите игру", cls: "impact" };
      }
      return { text: "◷ RTSS ждёт игру", cls: "impact" };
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
          if (live.rtss) fpsOsdState.rtss = live.rtss;
        }
        render();
      } catch {
        // Ignore transient poll errors
      }
    }

    function startFpsLivePolling() {
      stopFpsLivePolling();
      fpsLivePollTimer = setInterval(async () => {
        if (disposed || document.hidden || fpsPollInFlight) return;
        fpsPollInFlight = true;
        try {
          const live = await api.getFpsTelemetry(true);
          if (disposed) return;
          const prevActive = fpsOsdState.active;
          const prevRec = Boolean(fpsOsdState.telemetry?.recording);
          const prevRtssRunning = Boolean(fpsOsdState.rtss?.running);
          fpsOsdState.active = Boolean(live.active);
          fpsOsdState.visible_now = Boolean(live.visible_now);
          fpsOsdState.attached_process = live.attached_process || "";
          fpsOsdState.active_backend = live.active_backend || "rtss";
          if (live.rtss) fpsOsdState.rtss = live.rtss;
          fpsOsdState.telemetry = live.telemetry;
          fpsOsdState.osd_lines = live.osd_lines;
          store.fpsOverlay = fpsOsdState;
          if (
            prevActive !== fpsOsdState.active ||
            prevRec !== Boolean(live.telemetry?.recording) ||
            prevRtssRunning !== Boolean(fpsOsdState.rtss?.running)
          ) {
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

    async function launchRtssServer() {
      if (fpsRtssBusy) return;
      fpsRtssBusy = true;
      render();
      try {
        const res = await api.launchRtss();
        if (res?.state) {
          fpsOsdState = res.state;
          store.fpsOverlay = res.state;
        }
        if (res?.running) {
          showToast(`RTSS запущен и подключён (v${res.shared_memory_version || "2"}) — оверлей готов для Fullscreen!`);
        } else {
          showToast(res?.error || "RTSS запущен, но ещё инициализируется — подождите пару секунд.");
        }
      } catch (err) {
        showToast(err.message);
      } finally {
        fpsRtssBusy = false;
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
        showToast(st.active ? "FPS оверлей (RTSS) включён" : "FPS оверлей выключен");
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

    function render() {
      const cfg = fpsOsdState?.config || {};
      const tel = fpsOsdState?.telemetry || {};
      const runningApps = fpsOsdState?.running_apps || [];
      const attachMode = cfg.attach_mode === "app" ? "app" : "games";
      const rtss = fpsOsdState?.rtss || { installed: false, running: false, shared_memory_version: "", hooked_apps: 0 };
      const targetProc = cfg.target_process || "";
      const statusBadge = formatOsdStatusBadge(fpsOsdState);
      const pos = cfg.position || "top_left";
      const alignJustify = pos.endsWith("_right") ? "flex-end" : pos.endsWith("_center") ? "center" : "flex-start";
      const alignItems = pos.startsWith("bottom_") ? "flex-end" : "flex-start";

      const res = fpsCompareResult;
      const d = res?.delta;
      const fmtSign = (n, suffix = "") => `${n > 0 ? "+" : ""}${n}${suffix}`;

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/fps_overlay.svg",
            eyebrow: "RTSS Telemetry · Exclusive Fullscreen",
            title: "FPS Оверлей и Замер",
            description:
              "Вывод счётчика FPS, 1% / 0.1% Low, frametime, графика и датчиков GPU/CPU/RAM поверх любых игр напрямую через подписанный движок RTSS — запускается вместе с GameEdit.",
            chips: [
              rtss.running ? `RTSS v${rtss.shared_memory_version || "2"} активен` : rtss.installed ? "RTSS установлен" : "Нужен RTSS",
              "Exclusive Fullscreen",
              "1% / 0.1% Low",
              "Замер До / После",
            ],
          })}

          <div class="subtabs" id="fps-subtabs">
            <button type="button" class="subtab-btn ${activeTab === "osd" ? "active" : ""}" data-fps-tab="osd">
              Мониторинг и оверлей RTSS
            </button>
            <button type="button" class="subtab-btn ${activeTab === "compare" ? "active" : ""}" data-fps-tab="compare">
              Сравнение FPS «До / После» ${res ? `<span class="subtab-count">1</span>` : ""}
            </button>
          </div>

          <!-- TAB 1: LIVE RTSS OSD STUDIO -->
          <div class="stack-lg ${activeTab === "osd" ? "" : "hidden"}">
            <section class="card" id="wt-fps-osd-card">
              <div class="card-header" style="flex-wrap:wrap;gap:12px">
                <div>
                  <h2 class="card-title">Счётчик FPS и мониторинг комплектующих (RTSS)</h2>
                  <div class="card-caption">
                    Вывод оверлея поверх игр напрямую через RTSS: FPS, 1% / 0.1% Low, frametime, график и сенсоры GPU / CPU / RAM / Диск. Работает в эксклюзивном Fullscreen (PUBG, DX11, DX12, Vulkan).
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
                rtss.running
                  ? `
                  <div class="tweaks-banner admin-ok" style="margin-bottom:14px;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
                    <div class="tweaks-banner-left">
                      <span class="status-dot ok"></span>
                      <div>
                        <div style="font-weight:700">RTSS подключён${rtss.shared_memory_version ? ` (Shared Memory v${escapeHtml(rtss.shared_memory_version)})` : ""}${rtss.hooked_apps > 0 ? ` · активных 3D-игр: ${rtss.hooked_apps}` : ""}</div>
                        <div class="card-caption">
                          Оверлей GameEdit передаётся напрямую в подписанный движок RTSS — запускается вместе с GameEdit и работает в эксклюзивном Fullscreen и Borderless.
                        </div>
                      </div>
                    </div>
                  </div>
                  `
                  : rtss.installed
                    ? `
                    <div class="tweaks-banner admin-warn" style="margin-bottom:14px;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap">
                      <div class="tweaks-banner-left">
                        <span class="status-dot warn"></span>
                        <div>
                          <div style="font-weight:700">RTSS установлен, но не запущен</div>
                          <div class="card-caption">
                            Нажмите «Запустить RTSS» или сразу включите оверлей — GameEdit автоматически запустит RTSS в фоне.
                          </div>
                        </div>
                      </div>
                      <button type="button" class="btn btn-primary btn-sm" id="btn-fps-launch-rtss" ${fpsRtssBusy ? "disabled" : ""}>
                        ${fpsRtssBusy ? "Запускаем..." : "Запустить RTSS"}
                      </button>
                    </div>
                    `
                    : `
                    <div class="tweaks-banner admin-warn" style="margin-bottom:14px">
                      <div class="tweaks-banner-left">
                        <span class="status-dot warn"></span>
                        <div>
                          <div style="font-weight:700">Не найден RivaTuner Statistics Server (RTSS)</div>
                          <div class="card-caption">
                            Для работы оверлея поверх полноэкранных игр установите RTSS (например, <code>winget install Guru3D.RTSS</code>) и перезапустите GameEdit.
                          </div>
                        </div>
                      </div>
                    </div>
                    `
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
                    Оверлей рендерится напрямую через <strong>RTSS</strong> внутри 3D-игр (эксклюзивный Fullscreen и Borderless) и не висит на рабочем столе.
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
                    <div class="field-label" style="margin-bottom:6px">Где показывать оверлей RTSS</div>
                    <div class="pill-group">
                      <button type="button" class="pill-btn ${attachMode === "games" ? "active" : ""}" data-fps-attach="games">Во всех играх</button>
                      <button type="button" class="pill-btn ${attachMode === "app" ? "active" : ""}" data-fps-attach="app">Только в выбранной игре</button>
                    </div>
                    <div class="field-hint" style="margin-top:5px">
                      ${
                        attachMode === "games"
                          ? "Автоматически появляется в любой запущенной 3D-игре, которую видит RTSS (PUBG, CS2, Valorant и др.)."
                          : "Передаётся в RTSS только когда запущен и активен указанный .exe процесс."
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
                          placeholder="Или введите процесс вручную, напр. TslGame.exe"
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

                  <div>
                    <label class="field-row">
                      <span class="field-label">Масштаб текста в RTSS: <strong id="fps-scale-val">${Number(cfg.scale || 1).toFixed(2)}×</strong></span>
                      <input type="range" id="fps-scale-range" min="0.75" max="1.8" step="0.05" value="${cfg.scale || 1.0}" />
                    </label>
                  </div>

                  <div class="stack-xs">
                    <label class="toggle-label">
                      <input type="checkbox" id="fps-auto-start" ${cfg.auto_start ? "checked" : ""} />
                      <span>Автозапуск оверлея (и RTSS) при старте GameEdit</span>
                    </label>
                    <label class="toggle-label">
                      <input type="checkbox" id="fps-win-autostart" ${fpsOsdState.windows_autostart ? "checked" : ""} ${fpsWinAutostartBusy ? "disabled" : ""} />
                      <span>Автозапуск GameEdit с Windows (в трей)</span>
                    </label>
                    <label class="toggle-label">
                      <input type="checkbox" id="fps-hotkeys-enabled" ${cfg.hotkeys_enabled !== false ? "checked" : ""} />
                      <span>Глобальные хоткеи (Shift+Alt+F / B)</span>
                    </label>
                  </div>
                </div>
              </div>
            </section>
          </div>

          <!-- TAB 2: BEFORE/AFTER FPS BENCHMARK COMPARATOR -->
          <div class="stack-lg ${activeTab === "compare" ? "" : "hidden"}">
            <section class="card" id="wt-fps-bench-card">
              <div class="card-header" style="flex-wrap:wrap;gap:10px">
                <div>
                  <h2 class="card-title">Сравнение реального FPS «До / После» по логам</h2>
                  <div class="card-caption">
                    Запишите два замера прямо счётчиком (кнопка «● Записать замер FPS» или Shift+Alt+B) либо загрузите CSV/JSON лог frametime — один до настройки, второй после.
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
                  : `<div class="empty-state">Запишите замер FPS на вкладке «Мониторинг и оверлей RTSS» или выберите два CSV/JSON лога, чтобы честно сравнить FPS До и После настройки.</div>`
              }
            </section>
          </div>

          ${renderAdBannerHtml(store, "tools_banner")}
        </div>
      `;

      bindAdBanners(root);

      root.querySelectorAll("#fps-subtabs [data-fps-tab]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTab = btn.dataset.fpsTab;
          render();
        });
      });

      root.querySelector("#btn-fps-osd-toggle")?.addEventListener("click", toggleFpsOverlay);
      root.querySelector("#btn-fps-rec-toggle")?.addEventListener("click", toggleFpsRecording);
      root.querySelector("#btn-fps-launch-rtss")?.addEventListener("click", launchRtssServer);
      root.querySelector("#btn-fps-use-before")?.addEventListener("click", () => {
        if (!fpsLastCapture?.captured) return;
        fpsBeforeName = fpsLastCapture.filename || "Замер ДО (GameEdit)";
        fpsBeforeContent = fpsLastCapture.csv;
        fpsCompareError = "";
        showToast("Замер загружен в слот «ДО настройки»");
        if (fpsAfterContent) {
          activeTab = "compare";
          runFpsLogComparison();
        } else {
          render();
        }
      });
      root.querySelector("#btn-fps-use-after")?.addEventListener("click", () => {
        if (!fpsLastCapture?.captured) return;
        fpsAfterName = fpsLastCapture.filename || "Замер ПОСЛЕ (GameEdit)";
        fpsAfterContent = fpsLastCapture.csv;
        fpsCompareError = "";
        showToast("Замер загружен в слот «ПОСЛЕ настройки»");
        if (fpsBeforeContent) {
          activeTab = "compare";
          runFpsLogComparison();
        } else {
          render();
        }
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
      root.querySelector("#fps-hotkeys-enabled")?.addEventListener("change", (e) => {
        patchFpsOsdConfig({ hotkeys_enabled: Boolean(e.target.checked) }, { rerender: false });
      });
      root.querySelector("#fps-scale-range")?.addEventListener("input", (e) => {
        const val = Number(e.target.value) || 1.0;
        const lbl = root.querySelector("#fps-scale-val");
        if (lbl) lbl.textContent = `${val.toFixed(2)}×`;
        patchFpsOsdConfig({ scale: val }, { rerender: false, debounceMs: 70 });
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
    }

    render();
    refreshFpsOsdState({ ensureTelemetry: true });
    startFpsLivePolling();

    return () => {
      disposed = true;
      stopFpsLivePolling({ stopIdleTelemetry: true });
    };
  };
}
