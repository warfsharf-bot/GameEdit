/** Games Hub module: banner gallery + per-game themed workspace (binds, optimization, config builder, pro profiles). */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { handleProError, isPro, openProUpgradeModal, proBadgeHtml } from "../pro-ui.js";
import { copyToClipboard, escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

const GAME_TABS = [
  { id: "binds", label: "Полезные бинды" },
  { id: "optimization", label: "Оптимизация игры" },
  { id: "builder", label: "Сборщик конфига" },
  { id: "pros", label: "Профили киберов" },
];

function formatCapturedKey(event, gameId) {
  const isSource = gameId === "cs2" || gameId === "deadlock" || gameId === "rust";
  const isApex = gameId === "apex";

  if (event.type === "wheel") {
    const up = event.deltaY < 0;
    if (isSource) return up ? "mwheelup" : "mwheeldown";
    if (isApex) return up ? "MWHEELUP" : "MWHEELDOWN";
    return up ? "MWheelUp" : "MWheelDown";
  }

  if (event.type === "mousedown") {
    const map = isSource
      ? { 0: "mouse1", 1: "mouse3", 2: "mouse2", 3: "mouse4", 4: "mouse5" }
      : isApex
        ? { 0: "MOUSE1", 1: "MOUSE3", 2: "MOUSE2", 3: "MOUSE4", 4: "MOUSE5" }
        : { 0: "Mouse1", 1: "Mouse3", 2: "Mouse2", 3: "Mouse4", 4: "Mouse5" };
    return map[event.button] || "";
  }

  const code = event.code || "";
  if (code.startsWith("Key") && code.length === 4) {
    const ch = code.slice(3);
    return isSource ? ch.toLowerCase() : ch.toUpperCase();
  }
  if (code.startsWith("Digit") && code.length === 6) {
    return code.slice(5);
  }
  if (/^F([1-9]|1[0-2])$/.test(code)) {
    return isSource ? code.toLowerCase() : code.toUpperCase();
  }
  const special = {
    Space: isSource ? "space" : isApex ? "SPACE" : "Space",
    ControlLeft: isSource ? "ctrl" : isApex ? "LCTRL" : "Left Ctrl",
    ControlRight: isSource ? "rctrl" : isApex ? "RCTRL" : "Right Ctrl",
    ShiftLeft: isSource ? "shift" : isApex ? "LSHIFT" : "Left Shift",
    ShiftRight: isSource ? "rshift" : isApex ? "RSHIFT" : "Right Shift",
    AltLeft: isSource ? (gameId === "rust" ? "leftalt" : "alt") : isApex ? "LALT" : "Left Alt",
    AltRight: isSource ? "ralt" : isApex ? "RALT" : "Right Alt",
    Tab: isSource ? "tab" : isApex ? "TAB" : "Tab",
    CapsLock: isSource ? "capslock" : isApex ? "CAPSLOCK" : "CapsLock",
    Backquote: isSource ? "`" : "`",
    Backspace: isSource ? "backspace" : "Backspace",
    Delete: isSource ? "delete" : "Delete",
  };
  if (special[code]) return special[code];
  const rawKey = (event.key || "").trim();
  if (rawKey.length === 1) return isSource ? rawKey.toLowerCase() : rawKey.toUpperCase();
  return rawKey;
}

export function createGamesHubView(store) {
  let gridQuery = "";
  let proSort = "closest";

  return function mountGamesHub(root, { actionsEl, params, navigate }) {
    let disposed = false;
    let selectedGameId = null;
    let activeSubtab = "binds";
    let proQuery = "";
    let activeBuilderCleanup = null;
    const hubs = store.gameHubs || [];
    const workspaceEl = document.querySelector(".workspace");
    const pageTitleEl = document.getElementById("page-title");
    const pageSubEl = document.getElementById("page-subtitle");

    if (!store.configBuilderState) {
      const savedDrafts = store.preferences?.config_builder_drafts;
      store.configBuilderState =
        savedDrafts && typeof savedDrafts === "object" ? JSON.parse(JSON.stringify(savedDrafts)) : {};
    }

    if (params?.gameId && hubs.some((h) => h.id === params.gameId)) {
      selectedGameId = params.gameId;
      if (params?.tab === "autoexec") {
        activeSubtab = "builder";
      } else if (params?.tab && ["binds", "optimization", "builder", "pros"].includes(params.tab)) {
        activeSubtab = params.tab;
      }
      if (params?.mYaw && Number.isFinite(Number(params.mYaw))) {
        store.configBuilderState.cs2 = store.configBuilderState.cs2 || { preset: "esports", values: {}, binds: {}, customBinds: [] };
        store.configBuilderState.cs2.values = store.configBuilderState.cs2.values || {};
        store.configBuilderState.cs2.values.m_yaw = Number(params.mYaw);
      }
    }

    function clearWorkspaceTheme() {
      if (!workspaceEl) return;
      workspaceEl.classList.remove("game-themed");
      workspaceEl.style.backgroundImage = "";
    }

    function applyWorkspaceTheme(hub) {
      if (!workspaceEl) return;
      workspaceEl.classList.add("game-themed");
      workspaceEl.style.backgroundImage = `linear-gradient(180deg, color-mix(in srgb, var(--bg-app) 72%, transparent) 0%, color-mix(in srgb, var(--bg-app) 88%, transparent) 42%, color-mix(in srgb, var(--bg-app) 96%, transparent) 100%), url("${hub.banner}")`;
    }

    function formatDelta(proCm) {
      const userCm = Number(store.currentAim?.cmPer360 || 0);
      if (!userCm || userCm <= 0) return "";
      const diffPct = ((userCm - proCm) / userCm) * 100;
      if (Math.abs(diffPct) < 3.5) {
        return `<span class="delta-pill match">Почти как у вас</span>`;
      }
      if (proCm < userCm) {
        return `<span class="delta-pill faster">Быстрее на ${Math.round(Math.abs(diffPct))}%</span>`;
      }
      return `<span class="delta-pill slower">Медленнее на ${Math.round(Math.abs(diffPct))}%</span>`;
    }

    // === 1. BANNER GALLERY VIEW ===
    function renderGallery() {
      if (activeBuilderCleanup) {
        activeBuilderCleanup();
        activeBuilderCleanup = null;
      }
      clearWorkspaceTheme();
      pageTitleEl.textContent = "Игры";
      pageSubEl.textContent = "Выберите игру — откроются бинды, оптимизация и профили про-игроков именно для неё";
      actionsEl.innerHTML = `
        <input
          id="games-grid-search"
          class="input-box"
          type="text"
          placeholder="Поиск игры..."
          value="${escapeHtml(gridQuery)}"
          style="width:220px;padding:7px 12px;font-size:13px"
        />
      `;

      const initialQ = gridQuery.trim().toLowerCase();

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/games.svg",
            eyebrow: "Games Hub · 14 шутеров",
            title: "Игровой хаб GameEdit",
            description:
              "Выберите игру — откроются проверенные про-бинды, авто-оптимизация, конструктор конфига с графикой и биндами и база киберспортсменов.",
            chips: [`${hubs.length} игр`, "Сборщик конфига", "Про-бинды", "Авто-оптимизация"],
          })}

          <section class="games-banner-grid" id="games-banner-grid">
            ${hubs
              .map((hub) => {
                const hay = `${hub.name} ${hub.short_name} ${hub.tagline} ${hub.category}`.toLowerCase();
                const hidden = initialQ && !hay.includes(initialQ) ? " hidden" : "";
                return `
                <button
                  type="button"
                  class="game-banner-card${hidden}"
                  data-open-game="${escapeHtml(hub.id)}"
                  data-search-hay="${escapeHtml(hay)}"
                  style="--game-accent:${escapeHtml(hub.color)}"
                >
                  <img class="game-banner-img" src="${escapeHtml(hub.banner)}" alt="${escapeHtml(hub.name)}" loading="lazy" decoding="async" />
                  <div class="game-banner-scrim"></div>
                  <div class="game-banner-content">
                    <div class="game-banner-top">
                      <span class="game-badge" style="background:${escapeHtml(hub.color)}">${escapeHtml(hub.short_name)}</span>
                      <span class="game-banner-tag">${escapeHtml(hub.category)}</span>
                    </div>
                    <div>
                      <h2 class="game-banner-title">${escapeHtml(hub.name)}</h2>
                      <div class="game-banner-sub">${escapeHtml(hub.tagline)}</div>
                    </div>
                  </div>
                </button>`;
              })
              .join("")}
            <div class="card hidden" id="games-grid-empty" style="grid-column:1 / -1">
              <div class="empty-state">Игры по запросу не найдены</div>
            </div>
          </section>

          ${renderAdBannerHtml(store, "main_leaderboard")}
        </div>
      `;

      bindAdBanners(root, store, () =>
        openProUpgradeModal(store, { onActivated: () => renderGallery() })
      );

      const cards = Array.from(root.querySelectorAll("[data-open-game]"));
      const emptyBanner = root.querySelector("#games-grid-empty");
      function applyGalleryFilter(queryText) {
        const q = String(queryText || "").trim().toLowerCase();
        let visibleCount = 0;
        for (const card of cards) {
          const match = !q || (card.dataset.searchHay || "").includes(q);
          card.classList.toggle("hidden", !match);
          if (match) visibleCount += 1;
        }
        emptyBanner?.classList.toggle("hidden", visibleCount > 0);
      }
      applyGalleryFilter(gridQuery);

      const searchInput = actionsEl.querySelector("#games-grid-search");
      searchInput.addEventListener("input", () => {
        gridQuery = searchInput.value;
        applyGalleryFilter(gridQuery);
      });

      cards.forEach((card) => {
        card.addEventListener("click", () => {
          selectedGameId = card.dataset.openGame;
          activeSubtab = "binds";
          proQuery = "";
          renderGameDetail();
        });
      });
    }

    // === 2. SELECTED GAME DETAIL VIEW ===
    function renderGameDetail() {
      const hub = hubs.find((h) => h.id === selectedGameId);
      if (!hub) {
        selectedGameId = null;
        renderGallery();
        return;
      }

      applyWorkspaceTheme(hub);
      pageTitleEl.textContent = hub.name;
      pageSubEl.textContent = hub.tagline;
      actionsEl.innerHTML = `
        <button type="button" class="btn btn-ghost btn-sm" id="btn-back-games">← Все игры</button>
        <button type="button" class="btn btn-primary btn-sm" id="btn-open-in-converter">Открыть в конвертере</button>
      `;

      actionsEl.querySelector("#btn-back-games").addEventListener("click", () => {
        selectedGameId = null;
        renderGallery();
      });

      actionsEl.querySelector("#btn-open-in-converter").addEventListener("click", () => {
        navigate("converter", { sourceGameId: hub.id });
      });

      const detailTabs = GAME_TABS;
      if (!detailTabs.some((t) => t.id === activeSubtab)) {
        activeSubtab = "binds";
      }

      root.innerHTML = `
        <div class="stack-lg">
          <section class="game-hero" style="border-color:${escapeHtml(hub.color)}55">
            <img class="game-hero-img" src="${escapeHtml(hub.banner)}" alt="${escapeHtml(hub.name)}" />
            <div class="game-hero-scrim"></div>
            <div class="game-hero-inner">
              <div>
                <span class="game-badge" style="background:${escapeHtml(hub.color)};display:inline-grid">${escapeHtml(hub.short_name)}</span>
                <h2 class="game-hero-title">${escapeHtml(hub.name)}</h2>
                <div class="game-banner-sub">${escapeHtml(hub.tagline)} · ${escapeHtml(hub.engine)}</div>
              </div>
            </div>
          </section>

          <div class="subtabs" id="game-detail-tabs">
            ${detailTabs
              .map(
                (t) => `
                <button type="button" class="subtab-btn ${activeSubtab === t.id ? "active" : ""}" data-tab="${t.id}">
                  ${escapeHtml(t.label)}
                </button>`
              )
              .join("")}
          </div>

          <div id="game-detail-pane"></div>
        </div>
      `;

      const pane = root.querySelector("#game-detail-pane");

      function renderSubtab() {
        if (typeof activeBuilderCleanup === "function") {
          activeBuilderCleanup();
          activeBuilderCleanup = null;
        }
        root.querySelectorAll("#game-detail-tabs .subtab-btn").forEach((b) => {
          b.classList.toggle("active", b.dataset.tab === activeSubtab);
        });

        if (activeSubtab === "binds") renderBindsTab(pane, hub, () => { activeSubtab = "builder"; renderSubtab(); });
        else if (activeSubtab === "optimization") renderOptimizationTab(pane, hub);
        else if (activeSubtab === "builder") renderConfigBuilderTab(pane, hub, () => { activeSubtab = "optimization"; renderSubtab(); });
        else renderProsTab(pane, hub);
      }

      root.querySelectorAll("#game-detail-tabs .subtab-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeSubtab = btn.dataset.tab;
          renderSubtab();
        });
      });

      renderSubtab();
    }

    function renderBindsTab(pane, hub, openBuilder) {
      const binds = hub.binds || [];
      const consoleBinds = binds.filter((b) => b.command).map((b) => b.command);
      const uniqueTags = [...new Set(binds.map((b) => b.tag).filter(Boolean))];
      let activeTag = "all";
      let bindSearch = "";

      pane.innerHTML = `
        <section class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Полезные бинды для ${escapeHtml(hub.name)}</h3>
              <div class="card-caption">Картотека проверенных биндов и команд про-сцены</div>
            </div>
            <div class="btn-row">
              <button type="button" class="btn btn-primary btn-sm" id="btn-open-cfg-builder">Собрать конфиг с биндами →</button>
              ${
                consoleBinds.length
                  ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-copy-all-binds">Копировать все команды</button>`
                  : ""
              }
            </div>
          </div>

          <div class="filter-toolbar" style="margin-bottom:14px">
            <input
              id="hub-bind-search"
              class="input-box"
              type="text"
              placeholder="Поиск бинда, клавиши или команды..."
            />
            <div class="pill-group" id="hub-bind-tags">
              <button type="button" class="pill-btn active" data-bind-tag="all">Все</button>
              ${uniqueTags
                .map(
                  (tag) =>
                    `<button type="button" class="pill-btn" data-bind-tag="${escapeHtml(tag)}">${escapeHtml(tag)}</button>`
                )
                .join("")}
            </div>
          </div>

          <div class="grid-2" id="hub-binds-grid"></div>
        </section>
      `;

      const gridEl = pane.querySelector("#hub-binds-grid");

      function drawBinds() {
        const q = bindSearch.trim().toLowerCase();
        const filtered = binds
          .map((b, origIdx) => ({ ...b, origIdx }))
          .filter((b) => {
            if (activeTag !== "all" && b.tag !== activeTag) return false;
            if (!q) return true;
            return `${b.title} ${b.key_hint} ${b.command || ""} ${b.description} ${b.tag || ""}`
              .toLowerCase()
              .includes(q);
          });

        if (!filtered.length) {
          gridEl.innerHTML = `<div class="empty-state" style="grid-column:1/-1">Бинды по запросу не найдены</div>`;
          return;
        }

        gridEl.innerHTML = filtered
          .map(
            (b) => `
          <article class="bind-card">
            <div class="bind-top">
              <span class="tweak-title">${escapeHtml(b.title)}</span>
              <span class="tag-chip muted">${escapeHtml(b.tag || "Бинд")}</span>
            </div>
            <div><span class="keycap">${escapeHtml(b.key_hint)}</span></div>
            <div class="tweak-desc">${escapeHtml(b.description)}</div>
            ${
              b.command
                ? `
              <div class="bind-cmd-row">
                <code class="bind-cmd-code">${escapeHtml(b.command)}</code>
                <button type="button" class="btn btn-ghost btn-sm" data-copy-bind="${b.origIdx}">Копировать</button>
              </div>`
                : ""
            }
          </article>`
          )
          .join("");

        gridEl.querySelectorAll("[data-copy-bind]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const item = binds[Number(btn.dataset.copyBind)];
            if (!item?.command) return;
            await copyToClipboard(item.command);
            showToast(`Команда «${item.title}» скопирована`);
          });
        });
      }

      pane.querySelector("#hub-bind-search").addEventListener("input", (e) => {
        bindSearch = e.target.value;
        drawBinds();
      });

      pane.querySelectorAll("#hub-bind-tags [data-bind-tag]").forEach((btn) => {
        btn.addEventListener("click", () => {
          activeTag = btn.dataset.bindTag;
          pane.querySelectorAll("#hub-bind-tags [data-bind-tag]").forEach((b) =>
            b.classList.toggle("active", b.dataset.bindTag === activeTag)
          );
          drawBinds();
        });
      });

      pane.querySelector("#btn-open-cfg-builder")?.addEventListener("click", () => {
        if (typeof openBuilder === "function") openBuilder();
      });

      const copyAllBtn = pane.querySelector("#btn-copy-all-binds");
      if (copyAllBtn) {
        copyAllBtn.addEventListener("click", async () => {
          await copyToClipboard(consoleBinds.join("\n"));
          showToast("Все консольные команды скопированы");
        });
      }

      drawBinds();
    }

    function renderOptimizationTab(pane, hub) {
      const settings = hub.graphics_settings || [];
      const tips = hub.optimization_tips || [];
      let selectedProfile = "esports";
      let latestStatus = null;

      pane.innerHTML = `
        <div class="stack-lg">
          <!-- One-Click 4-Tier Auto-Optimization Card -->
          <section class="card" id="auto-opt-card">
            <div class="card-header" style="margin-bottom:14px">
              <div style="display:flex;align-items:center;gap:12px">
                <span class="status-dot warn" id="auto-opt-dot"></span>
                <div>
                  <h3 class="card-title">Автоматическая оптимизация ${escapeHtml(hub.name)} ${!isPro(store) ? proBadgeHtml() : ""}</h3>
                  <div class="card-caption" id="auto-opt-status-text">Поиск файлов конфигурации на компьютере...</div>
                </div>
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap">
                <button type="button" class="btn btn-ghost btn-sm hidden" id="btn-restore-opt">Откатить бэкап</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-pick-opt">Выбрать файл вручную</button>
                <button type="button" class="btn ${isPro(store) ? "btn-primary" : "btn-pro"} btn-sm" id="btn-run-auto-opt">
                  ${isPro(store) ? "Применить пресет" : "★ Открыть в PRO"}
                </button>
              </div>
            </div>

            <!-- 4 PC Tier Cards -->
            <div class="tier-grid" id="opt-tier-grid"></div>

            <!-- Selected Tier Live Preview -->
            <div class="tier-preview-grid" id="opt-tier-preview"></div>

            <div id="auto-opt-summary" class="alert alert-info" style="margin-bottom:10px">
              Перед изменением GameEdit автоматически создаст резервную копию оригинального конфига. Закройте игру перед применением.
            </div>
            <div id="auto-opt-files" class="card-caption" style="font-family:var(--font-mono);font-size:11.5px;word-break:break-all"></div>
          </section>

          <div class="grid-2">
            <section class="card">
              <div class="card-header">
                <div>
                  <h3 class="card-title">Параметры запуска</h3>
                  <div class="card-caption">${escapeHtml(hub.launch_notes || "")}</div>
                </div>
              </div>
              ${
                hub.launch_options
                  ? `
                <div class="bind-cmd-row">
                  <code class="bind-cmd-code">${escapeHtml(hub.launch_options)}</code>
                  <button type="button" class="btn btn-primary btn-sm" id="btn-copy-launch">Копировать</button>
                </div>`
                  : `<div class="alert alert-info">Дополнительные параметры запуска не требуются — всё настраивается внутри игры.</div>`
              }
            </section>

            <section class="card">
              <div class="card-header" style="margin-bottom:10px">
                <div>
                  <h3 class="card-title" style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    Папка конфига
                    <span class="tag-chip muted" id="cfg-dir-badge">Поиск...</span>
                  </h3>
                  <div class="card-caption" id="cfg-dir-caption">Определяем расположение игры на этом ПК...</div>
                </div>
              </div>
              <div class="bind-cmd-row" style="margin-bottom:10px">
                <code class="bind-cmd-code" id="cfg-dir-path" title="${escapeHtml(hub.config_path || "")}">${escapeHtml(hub.config_path || "—")}</code>
              </div>
              <div style="display:flex;gap:8px;flex-wrap:wrap">
                <button type="button" class="btn btn-primary btn-sm" id="btn-open-cfg-dir">Открыть</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-pick-cfg-dir">Выбрать папку</button>
                <button type="button" class="btn btn-ghost btn-sm hidden" id="btn-reset-cfg-dir">Автопоиск</button>
                <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-cfg-path">Копировать путь</button>
              </div>
            </section>
          </div>

          <section class="card">
            <div class="card-header">
              <div>
                <h3 class="card-title">Подробный разбор настроек (${escapeHtml(hub.name)})</h3>
                <div class="card-caption">Почему именно эти параметры влияют на FPS, видимость врагов и Input Lag</div>
              </div>
            </div>
            <table class="data-table">
              <thead>
                <tr>
                  <th>Параметр</th>
                  <th>Рекомендуется</th>
                  <th>Эффект</th>
                  <th>Почему важно</th>
                </tr>
              </thead>
              <tbody>
                ${settings
                  .map(
                    (s) => `
                  <tr>
                    <td><strong>${escapeHtml(s.setting)}</strong></td>
                    <td style="color:var(--accent);font-weight:700">${escapeHtml(s.value)}</td>
                    <td><span class="tag-chip">${escapeHtml(s.impact)}</span></td>
                    <td style="color:var(--text-secondary)">${escapeHtml(s.reason)}</td>
                  </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </section>

          <section class="card">
            <div class="card-header">
              <h3 class="card-title">Важные советы по оптимизации</h3>
            </div>
            <ul class="tip-list">
              ${tips.map((tip) => `<li>${escapeHtml(tip)}</li>`).join("")}
            </ul>
          </section>

          ${renderAdBannerHtml(store, "main_leaderboard")}
        </div>
      `;

      bindAdBanners(pane, store, () =>
        openProUpgradeModal(store, { onActivated: () => renderOptimizationTab(pane, hub) })
      );

      const dotEl = pane.querySelector("#auto-opt-dot");
      const statusTextEl = pane.querySelector("#auto-opt-status-text");
      const tierGridEl = pane.querySelector("#opt-tier-grid");
      const tierPreviewEl = pane.querySelector("#opt-tier-preview");
      const summaryEl = pane.querySelector("#auto-opt-summary");
      const filesEl = pane.querySelector("#auto-opt-files");
      const runBtn = pane.querySelector("#btn-run-auto-opt");
      const pickBtn = pane.querySelector("#btn-pick-opt");
      const restoreBtn = pane.querySelector("#btn-restore-opt");
      const cfgPathEl = pane.querySelector("#cfg-dir-path");
      const cfgBadgeEl = pane.querySelector("#cfg-dir-badge");
      const cfgCaptionEl = pane.querySelector("#cfg-dir-caption");
      const pickCfgDirBtn = pane.querySelector("#btn-pick-cfg-dir");
      const resetCfgDirBtn = pane.querySelector("#btn-reset-cfg-dir");
      const openCfgDirBtn = pane.querySelector("#btn-open-cfg-dir");
      let currentConfigDir = hub.config_path || "";

      function paintProfileDetails() {
        if (!latestStatus?.profiles?.length) return;
        const profiles = latestStatus.profiles;
        const activeProf = profiles.find((p) => p.id === selectedProfile) || profiles[profiles.length - 1];

        tierGridEl.innerHTML = profiles
          .map((p) => {
            const isApplied = latestStatus.last_applied_profile === p.id;
            return `
              <button type="button" class="tier-card ${p.id === activeProf.id ? "active" : ""}" data-tier="${escapeHtml(p.id)}">
                <div class="tier-card-top">
                  <span class="tier-title">${escapeHtml(p.label)}</span>
                  <span class="tier-badge">${escapeHtml(isApplied ? "Применён" : p.badge)}</span>
                </div>
                <div class="tier-desc">${escapeHtml(p.description)}</div>
              </button>
            `;
          })
          .join("");

        tierGridEl.querySelectorAll("[data-tier]").forEach((btn) => {
          btn.addEventListener("click", () => {
            selectedProfile = btn.dataset.tier;
            paintProfileDetails();
          });
        });

        tierPreviewEl.innerHTML = (activeProf.preview || [])
          .map(
            (row) => `
            <div class="tier-preview-row">
              <span style="color:var(--text-secondary)">${escapeHtml(row.setting)}</span>
              <span style="color:var(--accent);font-weight:700">${escapeHtml(row.value)}</span>
            </div>`
          )
          .join("");

        summaryEl.textContent = `Выбран профиль «${activeProf.label}»: ${activeProf.summary} Перед записью автоматически сохраняется бэкап.`;
        runBtn.textContent = isPro(store) ? `Применить «${activeProf.label}»` : "★ Открыть в PRO";
      }

      function paintStatus(st) {
        if (!st) return;
        latestStatus = st;
        if (st.last_applied_profile && !pane.dataset.userPickedTier) {
          selectedProfile = st.last_applied_profile;
        }
        dotEl.className = `status-dot ${st.detected ? "ok" : "warn"}`;
        if (st.detected) {
          const srcHint = st.config_dir_source === "custom" ? "в выбранной папке" : "автоматически";
          statusTextEl.textContent = `Конфиг найден ${srcHint} (файлов: ${st.files.length}) · выберите пресет и нажмите «Применить»`;
          filesEl.textContent = `Найдено: ${st.files.join("  |  ")}`;
          runBtn.disabled = false;
        } else {
          statusTextEl.textContent = "Конфиг не найден — укажите папку конфига ниже, выберите файл вручную или запустите игру один раз";
          filesEl.textContent = "";
          runBtn.disabled = isPro(store);
        }
        restoreBtn.classList.toggle("hidden", !st.has_backup);

        // Update "Папка конфига" card with real auto-detected / custom directory
        currentConfigDir = st.config_dir || hub.config_path || "";
        cfgPathEl.textContent = currentConfigDir || "—";
        cfgPathEl.title = currentConfigDir || "";
        if (st.config_dir_source === "custom") {
          cfgBadgeEl.textContent = st.config_dir_exists ? "Выбрана вручную" : "Папка недоступна";
          cfgBadgeEl.className = `tag-chip ${st.config_dir_exists ? "" : "muted"}`;
          cfgCaptionEl.textContent = st.config_dir_exists
            ? "Используется указанная вами папка (сохранена для этого ПК)"
            : "Выбранная ранее папка не найдена — выберите новую или нажмите «Автопоиск»";
          resetCfgDirBtn.textContent = "Автопоиск";
          resetCfgDirBtn.classList.remove("hidden");
        } else if (st.config_dir_exists) {
          cfgBadgeEl.textContent = "Найдена на ПК";
          cfgBadgeEl.className = "tag-chip";
          cfgCaptionEl.textContent = "Папка конфигурации определена автоматически";
          resetCfgDirBtn.classList.add("hidden");
        } else {
          cfgBadgeEl.textContent = "Не найдена";
          cfgBadgeEl.className = "tag-chip muted";
          cfgCaptionEl.textContent = "Игра не найдена по стандартным путям — нажмите «Выбрать папку» и укажите папку игры или конфига";
          resetCfgDirBtn.textContent = "Найти снова";
          resetCfgDirBtn.classList.remove("hidden");
        }
        openCfgDirBtn.disabled = !st.config_dir_exists;

        paintProfileDetails();
      }

      async function loadOptStatus() {
        try {
          const st = await api.getGameOptStatus(hub.id);
          paintStatus(st);
        } catch (err) {
          statusTextEl.textContent = err.message;
        }
      }

      runBtn.addEventListener("click", async () => {
        if (!isPro(store)) {
          openProUpgradeModal(store, {
            featureId: "game_optimizer",
            onActivated: () => renderOptimizationTab(pane, hub),
          });
          return;
        }
        pane.dataset.userPickedTier = "1";
        runBtn.disabled = true;
        runBtn.textContent = "Применяем...";
        let applyError = "";
        try {
          const res = await api.autoOptimizeGame(hub.id, selectedProfile);
          paintStatus(res.status);
          showToast(`Применён профиль «${res.profile_label}» (параметров: ${res.applied_settings})`);
        } catch (err) {
          applyError = err?.message || "Не удалось применить конфиг";
          handleProError(err, store, () => renderOptimizationTab(pane, hub));
        } finally {
          await loadOptStatus();
          if (applyError) {
            summaryEl.className = "alert alert-warning";
            summaryEl.textContent = `Ошибка применения: ${applyError}`;
          } else {
            summaryEl.className = "alert alert-info";
          }
          if (runBtn.textContent === "Применяем...") {
            paintProfileDetails();
            runBtn.disabled = !latestStatus?.detected;
          }
        }
      });

      pickBtn.addEventListener("click", async () => {
        if (!isPro(store)) {
          openProUpgradeModal(store, {
            featureId: "game_optimizer",
            onActivated: () => renderOptimizationTab(pane, hub),
          });
          return;
        }
        pane.dataset.userPickedTier = "1";
        try {
          const res = await api.pickAndOptimizeGame(hub.id, selectedProfile);
          if (res.cancelled) return;
          paintStatus(res.status);
          showToast(`Применён «${res.profile_label}» в выбранный файл (параметров: ${res.applied_settings})`);
        } catch (err) {
          handleProError(err, store, () => renderOptimizationTab(pane, hub));
        }
      });

      restoreBtn.addEventListener("click", async () => {
        restoreBtn.disabled = true;
        try {
          const res = await api.restoreGameOptimization(hub.id);
          paintStatus(res.status);
          showToast(`Оригинальные настройки восстановлены (файлов: ${res.restored_files.length})`);
        } catch (err) {
          handleProError(err, store, () => renderOptimizationTab(pane, hub));
        } finally {
          restoreBtn.disabled = false;
        }
      });

      loadOptStatus();

      const copyLaunch = pane.querySelector("#btn-copy-launch");
      if (copyLaunch) {
        copyLaunch.addEventListener("click", async () => {
          await copyToClipboard(hub.launch_options);
          showToast("Параметры запуска скопированы");
        });
      }

      pane.querySelector("#btn-copy-cfg-path").addEventListener("click", async () => {
        await copyToClipboard(currentConfigDir || hub.config_path || "");
        showToast("Путь к папке конфига скопирован");
      });

      openCfgDirBtn.addEventListener("click", async () => {
        try {
          await api.openConfigFolder(currentConfigDir || "", hub.id);
          showToast("Папка конфига открыта в Проводнике");
        } catch (err) {
          showToast(err.message);
        }
      });

      pickCfgDirBtn.addEventListener("click", async () => {
        try {
          const res = await api.pickGameConfigFolder(hub.id);
          if (res.cancelled) return;
          paintStatus(res.status);
          showToast(`Папка конфига сохранена: ${res.path}`);
        } catch (err) {
          // Fallback for --web browser debug mode where native folder dialog is unavailable
          if (String(err.message || "").includes("десктопном окне")) {
            const manual = window.prompt("Укажите путь к папке игры или папке конфига:", currentConfigDir || "");
            if (!manual || !manual.trim()) return;
            try {
              const res = await api.setGameConfigFolder(hub.id, manual.trim());
              paintStatus(res.status);
              showToast(`Папка конфига сохранена: ${res.path}`);
            } catch (setErr) {
              showToast(setErr.message);
            }
            return;
          }
          showToast(err.message);
        }
      });

      resetCfgDirBtn.addEventListener("click", async () => {
        try {
          const res = await api.resetGameConfigFolder(hub.id);
          paintStatus(res.status);
          showToast(
            res.status.config_dir_exists
              ? `Папка найдена автоматически: ${res.status.config_dir}`
              : "Автопоиск завершён: папка не найдена, выберите её вручную"
          );
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    function renderProsTab(pane, hub) {
      const players = hub.pro_players || [];
      const userCm = Number(store.currentAim?.cmPer360 || 41.56);

      pane.innerHTML = `
        <section class="card">
          <div class="card-header">
            <div>
              <h3 class="card-title">Профили киберспортсменов · ${escapeHtml(hub.name)}</h3>
              <div class="card-caption">Сравнение с вашей текущей сенсой (<strong class="tabular" style="color:var(--accent)">${escapeHtml(userCm)} см/360°</strong>) и перенос в конвертер</div>
            </div>
          </div>

          <div class="filter-toolbar" style="margin-bottom:14px">
            <input
              id="hub-pro-search"
              class="input-box"
              type="text"
              placeholder="Поиск игрока, команды, мыши..."
              value="${escapeHtml(proQuery)}"
            />
            <select id="hub-pro-sort" class="input-box" style="min-width:200px">
              <option value="closest" ${proSort === "closest" ? "selected" : ""}>Сначала ближе к вашей сенсе</option>
              <option value="cm_asc" ${proSort === "cm_asc" ? "selected" : ""}>От быстрых к медленным (cm/360°)</option>
              <option value="cm_desc" ${proSort === "cm_desc" ? "selected" : ""}>От медленных к быстрым (cm/360°)</option>
              <option value="name" ${proSort === "name" ? "selected" : ""}>По алфавиту</option>
            </select>
          </div>

          <table class="data-table">
            <thead>
              <tr>
                <th>Игрок</th>
                <th>DPI</th>
                <th>Сенса</th>
                <th>eDPI</th>
                <th>cm/360° / Сравнение</th>
                <th>Мышь / Разрешение</th>
                <th></th>
              </tr>
            </thead>
            <tbody id="hub-pro-tbody"></tbody>
          </table>
        </section>
      `;

      function drawRows() {
        const q = proQuery.trim().toLowerCase();
        let list = players.filter((p) => {
          if (!q) return true;
          return `${p.player} ${p.team} ${p.role} ${p.mouse}`.toLowerCase().includes(q);
        });

        if (proSort === "closest") {
          list = [...list].sort((a, b) => Math.abs(a.cm_per_360 - userCm) - Math.abs(b.cm_per_360 - userCm));
        } else if (proSort === "cm_asc") {
          list = [...list].sort((a, b) => a.cm_per_360 - b.cm_per_360);
        } else if (proSort === "cm_desc") {
          list = [...list].sort((a, b) => b.cm_per_360 - a.cm_per_360);
        } else {
          list = [...list].sort((a, b) => a.player.localeCompare(b.player));
        }

        const tbody = pane.querySelector("#hub-pro-tbody");
        if (!list.length) {
          tbody.innerHTML = `<tr><td colspan="7"><div class="empty-state">Игроки не найдены</div></td></tr>`;
          return;
        }

        tbody.innerHTML = list
          .map(
            (row) => `
            <tr>
              <td>
                <strong>${escapeHtml(row.player)}</strong>
                <div style="font-size:11.5px;color:var(--text-muted)">${escapeHtml(row.team)}${row.role ? ` · ${escapeHtml(row.role)}` : ""}</div>
              </td>
              <td class="tabular">${escapeHtml(row.dpi)}</td>
              <td class="tabular" style="color:var(--accent);font-weight:700">${escapeHtml(row.sensitivity)}${escapeHtml(row.unit || "")}</td>
              <td class="tabular">${escapeHtml(row.edpi)}</td>
              <td class="tabular">
                <div><strong>${escapeHtml(row.cm_per_360)} см</strong></div>
                ${formatDelta(row.cm_per_360)}
              </td>
              <td style="font-size:12px;color:var(--text-secondary)">
                <div>${escapeHtml(row.mouse || "—")}</div>
                <div style="color:var(--text-muted)">${escapeHtml(row.resolution || "")}</div>
              </td>
              <td style="text-align:right">
                <button type="button" class="btn btn-primary btn-sm" data-apply-hub-pro="${escapeHtml(row.player)}">Применить</button>
              </td>
            </tr>`
          )
          .join("");

        tbody.querySelectorAll("[data-apply-hub-pro]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const entry = players.find((p) => p.player === btn.dataset.applyHubPro);
            if (!entry) return;
            navigate("converter", {
              sourceGameId: entry.game_id,
              sensitivity: entry.sensitivity,
              dpi: entry.dpi,
            });
            showToast(`Настройки ${entry.player} загружены в конвертер`);
          });
        });
      }

      pane.querySelector("#hub-pro-search").addEventListener("input", (e) => {
        proQuery = e.target.value;
        drawRows();
      });

      pane.querySelector("#hub-pro-sort").addEventListener("change", (e) => {
        proSort = e.target.value;
        drawRows();
      });

      drawRows();
    }

    function renderConfigBuilderTab(pane, hub, openOptimization) {
      pane.innerHTML = `
        <section class="card">
          <div class="empty-state">Загружаем Сборщик конфига для ${escapeHtml(hub.name)}...</div>
        </section>
      `;

      let saveDraftTimer = null;
      let activeCaptureCleanup = null;

      function stopKeyCapture() {
        if (typeof activeCaptureCleanup === "function") {
          activeCaptureCleanup();
          activeCaptureCleanup = null;
        }
      }

      activeBuilderCleanup = () => {
        stopKeyCapture();
        clearTimeout(saveDraftTimer);
      };

      function persistDraftsSoon() {
        clearTimeout(saveDraftTimer);
        saveDraftTimer = setTimeout(() => {
          if (disposed) return;
          store.preferences = store.preferences || {};
          store.preferences.config_builder_drafts = store.configBuilderState;
          api.updatePreferences({ config_builder_drafts: store.configBuilderState }).catch(() => {});
        }, 600);
      }

      function buildCrosshairCommandsFromStore() {
        const c = store.crosshairSettings || {};
        const presetRgb = [
          [0, 255, 136],
          [0, 232, 255],
          [255, 224, 51],
          [255, 255, 255],
          [255, 68, 102],
          [255, 77, 255],
        ];
        let rgb = presetRgb[Number(c.colorIdx ?? 0)] || presetRgb[0];
        if (typeof c.customColor === "string" && /^#[0-9a-f]{6}$/i.test(c.customColor.trim())) {
          const hex = c.customColor.trim().slice(1);
          rgb = [parseInt(hex.slice(0, 2), 16), parseInt(hex.slice(2, 4), 16), parseInt(hex.slice(4, 6), 16)];
        }
        return [
          `cl_crosshairstyle 4`,
          `cl_crosshairsize ${Number(c.length ?? 4)}`,
          `cl_crosshairthickness ${Number(c.thickness ?? 1)}`,
          `cl_crosshairgap ${Number(c.gap ?? -2)}`,
          `cl_crosshair_drawoutline ${c.outline ? 1 : 0}`,
          `cl_crosshair_outlinethickness ${Number(c.outlineThickness ?? 1)}`,
          `cl_crosshairdot ${c.dot ? 1 : 0}`,
          `cl_crosshair_t ${c.tStyle ? 1 : 0}`,
          `cl_crosshaircolor 5`,
          `cl_crosshaircolor_r ${rgb[0]}`,
          `cl_crosshaircolor_g ${rgb[1]}`,
          `cl_crosshaircolor_b ${rgb[2]}`,
          `cl_crosshairalpha ${Number(c.alpha ?? 255)}`,
          `cl_crosshairusealpha 1`,
        ].join("\n");
      }

      function formatBindCommandPreview(item, key, gameId) {
        if (item.command) {
          return item.command
            .replaceAll("{key}", String(key || item.default_key).toLowerCase())
            .replaceAll("{KEY}", String(key || item.default_key).toUpperCase());
        }
        if (item.mc_key_id) {
          return `${item.mc_key_id}:${String(key || item.default_key)}`;
        }
        return `[${key || item.default_key}] → ${item.title}`;
      }

      function ensureDraft(schema) {
        const existing = store.configBuilderState[hub.id];
        const presetId = existing?.preset && schema.presets[existing.preset] ? existing.preset : "esports";
        const presetDefaults = schema.presets[presetId] || schema.presets.esports || {};

        const values = {};
        for (const sec of schema.sections || []) {
          for (const f of sec.fields || []) {
            if (existing?.values && existing.values[f.id] !== undefined) {
              values[f.id] = existing.values[f.id];
            } else if (presetDefaults[f.id] !== undefined) {
              values[f.id] = presetDefaults[f.id];
            } else {
              values[f.id] = f.default;
            }
          }
        }

        const binds = {};
        for (const b of schema.binds || []) {
          const prev = existing?.binds?.[b.id];
          binds[b.id] = {
            enabled: prev && typeof prev.enabled === "boolean" ? prev.enabled : Boolean(b.default_enabled),
            key: prev && typeof prev.key === "string" && prev.key.trim() ? prev.key : b.default_key,
          };
        }

        const customBinds = Array.isArray(existing?.customBinds)
          ? existing.customBinds.filter((r) => r && r.key && r.command).map((r) => ({ key: String(r.key), command: String(r.command) }))
          : [];

        const firstFileId = schema.files_meta?.[0]?.id || "ini";
        const activeFileId =
          existing?.activeFileId && schema.files_meta.some((f) => f.id === existing.activeFileId)
            ? existing.activeFileId
            : firstFileId;

        const draft = { preset: presetId, values, binds, customBinds, activeFileId };
        store.configBuilderState[hub.id] = draft;
        return draft;
      }

      async function initBuilder() {
        let schema;
        try {
          schema = await api.getConfigBuilderSchema(hub.id);
        } catch (err) {
          if (!disposed) {
            pane.innerHTML = `<section class="card"><div class="alert alert-warning">${escapeHtml(err.message)}</div></section>`;
          }
          return;
        }
        if (disposed || activeSubtab !== "builder") return;

        const draft = ensureDraft(schema);
        let installStatus = schema.install_status || {};
        let lastBuilt = null;
        let bindSearch = "";
        let activeBindTag = "all";
        let buildSeq = 0;

        const uniqueBindTags = [...new Set((schema.binds || []).map((b) => b.tag).filter(Boolean))];

        function renderFieldHtml(f) {
          const val = draft.values[f.id];
          const fid = `cb-f-${escapeHtml(f.id)}`;
          if (f.type === "select") {
            return `
              <div class="field">
                <label class="field-label" for="${fid}">${escapeHtml(f.label)}</label>
                <select id="${fid}" class="input-box" data-cb-field="${escapeHtml(f.id)}">
                  ${(f.options || [])
                    .map(
                      (opt) =>
                        `<option value="${escapeHtml(opt.value)}" ${String(val) === String(opt.value) ? "selected" : ""}>${escapeHtml(opt.label)}</option>`
                    )
                    .join("")}
                </select>
              </div>
            `;
          }
          if (f.type === "range") {
            const step = Number(f.step || 1);
            const fmtVal = step < 1 ? Number(val).toFixed(step < 0.1 ? 2 : 1) : String(val);
            return `
              <div class="field">
                <div class="field-row">
                  <label class="field-label" for="${fid}">${escapeHtml(f.label)}</label>
                  <span class="field-hint tabular" data-cb-range-val="${escapeHtml(f.id)}">${escapeHtml(fmtVal)}</span>
                </div>
                <input
                  id="${fid}"
                  type="range"
                  min="${escapeHtml(f.min)}"
                  max="${escapeHtml(f.max)}"
                  step="${escapeHtml(f.step)}"
                  value="${escapeHtml(val)}"
                  data-cb-field="${escapeHtml(f.id)}"
                  style="width:100%;accent-color:var(--accent)"
                />
              </div>
            `;
          }
          if (f.type === "number") {
            return `
              <div class="field">
                <label class="field-label" for="${fid}">${escapeHtml(f.label)}</label>
                <input
                  id="${fid}"
                  class="input-box tabular"
                  type="number"
                  min="${escapeHtml(f.min)}"
                  max="${escapeHtml(f.max)}"
                  step="${escapeHtml(f.step)}"
                  value="${escapeHtml(val)}"
                  data-cb-field="${escapeHtml(f.id)}"
                />
              </div>
            `;
          }
          return "";
        }

        function renderSectionCard(sec) {
          const nonToggles = (sec.fields || []).filter((f) => f.type !== "toggle");
          const toggles = (sec.fields || []).filter((f) => f.type === "toggle");
          return `
            <section class="card">
              <div class="card-header" style="margin-bottom:14px">
                <div>
                  <h3 class="card-title">${escapeHtml(sec.title)}</h3>
                </div>
              </div>
              ${
                nonToggles.length
                  ? `<div class="cb-fields-grid">${nonToggles.map(renderFieldHtml).join("")}</div>`
                  : ""
              }
              ${
                toggles.length
                  ? `
                  <div class="cb-toggles-row">
                    ${toggles
                      .map(
                        (f) => `
                      <label class="toggle-label cb-toggle-pill">
                        <input type="checkbox" data-cb-field="${escapeHtml(f.id)}" ${draft.values[f.id] ? "checked" : ""} />
                        <span>${escapeHtml(f.label)}</span>
                      </label>`
                      )
                      .join("")}
                  </div>`
                  : ""
              }
            </section>
          `;
        }

        pane.innerHTML = `
          <div class="stack-lg">
            <!-- Header & 4-Tier Preset Bar -->
            <section class="card">
              <div class="card-header" style="margin-bottom:14px">
                <div>
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                    <h3 class="card-title">Сборщик конфига · ${escapeHtml(hub.name)}</h3>
                    <span class="tag-chip">${escapeHtml(schema.files_meta.map((f) => f.filename).join(" + "))}</span>
                    ${
                      schema.native_binds
                        ? `<span class="tag-chip" style="border-color:var(--success);color:var(--success)">Бинды в конфиг</span>`
                        : `<span class="tag-chip muted">Графика в файл · бинды памяткой</span>`
                    }
                  </div>
                  <div class="card-caption" style="margin-top:4px">
                    Настройте графику, экран и нужные бинды прямо в приложении — файл собирается в реальном времени
                  </div>
                </div>
                <div class="btn-row">
                  ${
                    schema.has_sensitivity
                      ? `<button type="button" class="btn btn-ghost btn-sm" id="cb-sync-sens">Подтянуть сенсу из Конвертера</button>`
                      : ""
                  }
                  <button type="button" class="btn btn-ghost btn-sm" id="cb-reset-preset">Сбросить</button>
                </div>
              </div>

              <div class="cb-preset-grid" id="cb-preset-grid">
                ${(schema.preset_buttons || [])
                  .map(
                    (p) => `
                  <button type="button" class="tier-card ${draft.preset === p.id ? "active" : ""}" data-cb-preset="${escapeHtml(p.id)}">
                    <div class="tier-card-top">
                      <span class="tier-title">${escapeHtml(p.label)}</span>
                      <span class="tier-badge">${escapeHtml(p.badge)}</span>
                    </div>
                  </button>`
                  )
                  .join("")}
              </div>

              <div class="alert alert-info" style="margin-top:12px;margin-bottom:0">
                ${escapeHtml(schema.binds_note || "")}
              </div>
            </section>

            <!-- Graphics / Display / Gameplay Sections -->
            <div class="stack-lg" id="cb-sections-wrap">
              ${(schema.sections || []).map(renderSectionCard).join("")}
            </div>

            <!-- Interactive Binds Picker -->
            <section class="card">
              <div class="card-header" style="margin-bottom:12px">
                <div>
                  <h3 class="card-title" style="display:flex;align-items:center;gap:8px">
                    Выбор биндов для конфига
                    <span class="tag-chip" id="cb-binds-counter">0 выбрано</span>
                  </h3>
                  <div class="card-caption">Отмечайте нужные бинды и меняйте клавиши на удобные (введите вручную или нажмите ⌨)</div>
                </div>
                <div class="btn-row">
                  <button type="button" class="btn btn-ghost btn-sm" id="cb-binds-pro">Про-набор</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="cb-binds-all">Выбрать все</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="cb-binds-none">Снять все</button>
                </div>
              </div>

              <div class="filter-toolbar" style="margin-bottom:14px">
                <input
                  id="cb-bind-search"
                  class="input-box"
                  type="text"
                  placeholder="Поиск бинда или клавиши..."
                />
                <div class="pill-group" id="cb-bind-tags">
                  <button type="button" class="pill-btn active" data-cb-btag="all">Все</button>
                  ${uniqueBindTags
                    .map((tag) => `<button type="button" class="pill-btn" data-cb-btag="${escapeHtml(tag)}">${escapeHtml(tag)}</button>`)
                    .join("")}
                </div>
              </div>

              <div class="cb-binds-grid" id="cb-binds-grid"></div>

              <!-- Custom User Binds -->
              <div class="cb-custom-binds-box">
                <div class="cb-custom-title">Добавить свой бинд</div>
                <div class="cb-custom-form">
                  <input id="cb-custom-key" class="input-box" type="text" placeholder="Клавиша (напр. mouse5, f, alt)" style="max-width:200px" />
                  <input
                    id="cb-custom-cmd"
                    class="input-box"
                    type="text"
                    placeholder="${
                      schema.native_binds
                        ? hub.id === "minecraft"
                          ? "Действие (напр. key_key.attack или swapOffhand)"
                          : "Команда (напр. +jump, noclip, attack)"
                        : "Действие (напр. Быстрый бросок гранаты)"
                    }"
                  />
                  <button type="button" class="btn btn-primary btn-sm" id="cb-add-custom-bind">+ Добавить</button>
                </div>
                <div id="cb-custom-binds-list" class="cb-custom-list"></div>
              </div>
            </section>

            <!-- Assembled File Preview & Actions -->
            <section class="card">
              <div class="card-header" style="margin-bottom:12px">
                <div>
                  <h3 class="card-title">Собранный файл конфига</h3>
                  <div class="card-caption" id="cb-install-caption">Проверяем папку конфига игры на этом ПК...</div>
                </div>
                <div class="btn-row">
                  <button type="button" class="btn btn-ghost btn-sm hidden" id="cb-restore-btn">Откатить бэкап</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="cb-copy-btn">Копировать</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="cb-save-btn">Сохранить файл...</button>
                  <button type="button" class="btn btn-primary btn-sm" id="cb-install-btn">Установить в игру</button>
                </div>
              </div>

              <div class="cb-file-tabs" id="cb-file-tabs"></div>

              <div class="cb-preview-meta" id="cb-preview-meta"></div>
              <pre class="code-preview" id="cb-preview" style="max-height:360px;overflow:auto"></pre>

              <div id="cb-launch-wrap" class="hidden" style="margin-top:12px">
                <div class="card-caption" style="margin-bottom:6px">Рекомендуемые параметры запуска (Steam / лаунчер):</div>
                <div class="bind-cmd-row">
                  <code class="bind-cmd-code" id="cb-launch-code"></code>
                  <button type="button" class="btn btn-ghost btn-sm" id="cb-copy-launch">Копировать</button>
                </div>
              </div>
            </section>
          </div>
        `;

        const bindsGridEl = pane.querySelector("#cb-binds-grid");
        const bindsCounterEl = pane.querySelector("#cb-binds-counter");
        const customListEl = pane.querySelector("#cb-custom-binds-list");
        const fileTabsEl = pane.querySelector("#cb-file-tabs");
        const previewMetaEl = pane.querySelector("#cb-preview-meta");
        const previewEl = pane.querySelector("#cb-preview");
        const installCaptionEl = pane.querySelector("#cb-install-caption");
        const restoreBtn = pane.querySelector("#cb-restore-btn");
        const installBtn = pane.querySelector("#cb-install-btn");
        const launchWrap = pane.querySelector("#cb-launch-wrap");
        const launchCodeEl = pane.querySelector("#cb-launch-code");

        function paintInstallStatus() {
          const st = installStatus || {};
          restoreBtn.classList.toggle("hidden", !st.has_backup);
          if (st.config_dir_exists && st.config_dir) {
            installCaptionEl.innerHTML = `Папка игры найдена: <code style="font-size:11.5px">${escapeHtml(st.config_dir)}</code> · перед записью создаётся автобэкап`;
          } else {
            installCaptionEl.innerHTML = `Папка игры не найдена автоматически — сохраните файл вручную или <button type="button" class="link-inline-btn" id="cb-goto-opt-dir">укажите папку во вкладке «Оптимизация»</button>`;
            installCaptionEl.querySelector("#cb-goto-opt-dir")?.addEventListener("click", () => {
              if (typeof openOptimization === "function") openOptimization();
            });
          }
        }

        function updateBindsCounter() {
          const enabledCat = Object.values(draft.binds).filter((b) => b.enabled).length;
          const total = enabledCat + draft.customBinds.length;
          bindsCounterEl.textContent = `${total} выбрано`;
        }

        function syncControlInputsFromDraft() {
          pane.querySelectorAll("[data-cb-field]").forEach((el) => {
            const fid = el.dataset.cbField;
            const val = draft.values[fid];
            if (el.type === "checkbox") {
              el.checked = Boolean(val);
            } else {
              el.value = String(val ?? "");
              const rangeReadout = pane.querySelector(`[data-cb-range-val="${CSS.escape(fid)}"]`);
              if (rangeReadout) {
                const step = Number(el.step || 1);
                rangeReadout.textContent = step < 1 ? Number(val).toFixed(step < 0.1 ? 2 : 1) : String(val);
              }
            }
          });
          pane.querySelectorAll("[data-cb-preset]").forEach((btn) => {
            btn.classList.toggle("active", btn.dataset.cbPreset === draft.preset);
          });
        }

        function buildPayload() {
          return {
            game_id: hub.id,
            preset: draft.preset,
            values: draft.values,
            binds: draft.binds,
            custom_binds: draft.customBinds,
            crosshair_commands:
              schema.has_crosshair_sync && draft.values.include_crosshair ? buildCrosshairCommandsFromStore() : "",
          };
        }

        function renderActiveFilePreview() {
          if (!lastBuilt?.files?.length) return;
          const files = lastBuilt.files;
          if (!files.some((f) => f.id === draft.activeFileId)) {
            draft.activeFileId = files[0].id;
          }
          const active = files.find((f) => f.id === draft.activeFileId) || files[0];

          fileTabsEl.innerHTML = files
            .map(
              (f) => `
              <button type="button" class="pill-btn ${f.id === active.id ? "active" : ""}" data-cb-file="${escapeHtml(f.id)}">
                ${escapeHtml(f.label || f.filename)}
              </button>`
            )
            .join("");

          fileTabsEl.querySelectorAll("[data-cb-file]").forEach((btn) => {
            btn.addEventListener("click", () => {
              draft.activeFileId = btn.dataset.cbFile;
              renderActiveFilePreview();
            });
          });

          previewMetaEl.innerHTML = `
            <span>Файл: <strong>${escapeHtml(active.filename)}</strong></span>
            <span>Строк: <strong class="tabular">${escapeHtml(active.line_count)}</strong></span>
            <span>Биндов в сборке: <strong class="tabular">${escapeHtml(lastBuilt.binds_count)}</strong></span>
            ${active.is_reference_only ? `<span class="tag-chip muted">Только памятка (экспорт)</span>` : ""}
          `;
          previewEl.textContent = active.content || "";

          if (lastBuilt.launch_options) {
            launchWrap.classList.remove("hidden");
            launchCodeEl.textContent = lastBuilt.launch_options;
          } else {
            launchWrap.classList.add("hidden");
          }
        }

        async function refreshBuild() {
          const seq = ++buildSeq;
          persistDraftsSoon();
          try {
            const res = await api.buildGameConfig(buildPayload());
            if (disposed || activeSubtab !== "builder" || seq !== buildSeq) return;
            lastBuilt = res;
            renderActiveFilePreview();
          } catch (err) {
            if (!disposed) showToast(err.message);
          }
        }

        function renderBindsGrid() {
          stopKeyCapture();
          updateBindsCounter();
          const q = bindSearch.trim().toLowerCase();
          const list = (schema.binds || []).filter((item) => {
            if (activeBindTag !== "all" && item.tag !== activeBindTag) return false;
            if (!q) return true;
            const st = draft.binds[item.id] || {};
            return `${item.title} ${item.tag || ""} ${item.description || ""} ${st.key || item.default_key}`
              .toLowerCase()
              .includes(q);
          });

          if (!list.length) {
            bindsGridEl.innerHTML = `<div class="empty-state" style="grid-column:1/-1">Бинды по запросу не найдены</div>`;
            return;
          }

          bindsGridEl.innerHTML = list
            .map((item) => {
              const st = draft.binds[item.id] || { enabled: false, key: item.default_key };
              const cmdPreview = formatBindCommandPreview(item, st.key, hub.id);
              return `
                <article class="cb-bind-card ${st.enabled ? "selected" : ""}" data-cb-bcard="${escapeHtml(item.id)}">
                  <div class="cb-bind-head">
                    <label class="cb-bind-check">
                      <input type="checkbox" data-cb-btoggle="${escapeHtml(item.id)}" ${st.enabled ? "checked" : ""} />
                      <span class="cb-bind-title">${escapeHtml(item.title)}</span>
                    </label>
                    <span class="tag-chip muted">${escapeHtml(item.tag || "Бинд")}</span>
                  </div>
                  <div class="cb-bind-desc">${escapeHtml(item.description || "")}</div>
                  <div class="cb-bind-key-row">
                    <span class="cb-bind-key-label">Клавиша:</span>
                    <input
                      type="text"
                      class="input-box cb-key-input"
                      data-cb-bkey="${escapeHtml(item.id)}"
                      value="${escapeHtml(st.key)}"
                      maxlength="32"
                    />
                    <button
                      type="button"
                      class="btn btn-ghost btn-sm cb-capture-btn"
                      data-cb-bcapture="${escapeHtml(item.id)}"
                      title="Нажмите и задайте клавишу клавиатуры или мыши"
                    >⌨</button>
                  </div>
                  ${
                    schema.native_binds
                      ? `<code class="cb-bind-cmd" data-cb-bcmd="${escapeHtml(item.id)}">${escapeHtml(cmdPreview)}</code>`
                      : ""
                  }
                </article>
              `;
            })
            .join("");

          bindsGridEl.querySelectorAll("[data-cb-btoggle]").forEach((cb) => {
            cb.addEventListener("change", () => {
              const bid = cb.dataset.cbBtoggle;
              draft.binds[bid] = draft.binds[bid] || { enabled: false, key: "" };
              draft.binds[bid].enabled = cb.checked;
              const card = bindsGridEl.querySelector(`[data-cb-bcard="${CSS.escape(bid)}"]`);
              card?.classList.toggle("selected", cb.checked);
              updateBindsCounter();
              refreshBuild();
            });
          });

          let buildDebounceTimer = null;
          function scheduleRefreshBuild(delayMs = 120) {
            if (buildDebounceTimer) clearTimeout(buildDebounceTimer);
            buildDebounceTimer = setTimeout(() => {
              buildDebounceTimer = null;
              refreshBuild();
            }, delayMs);
          }

          bindsGridEl.querySelectorAll("[data-cb-bkey]").forEach((inp) => {
            inp.addEventListener("input", () => {
              const bid = inp.dataset.cbBkey;
              const item = schema.binds.find((b) => b.id === bid);
              draft.binds[bid] = draft.binds[bid] || { enabled: true, key: "" };
              draft.binds[bid].key = inp.value;
              const cmdEl = bindsGridEl.querySelector(`[data-cb-bcmd="${CSS.escape(bid)}"]`);
              if (cmdEl && item) {
                cmdEl.textContent = formatBindCommandPreview(item, inp.value || item.default_key, hub.id);
              }
              scheduleRefreshBuild();
            });
          });

          bindsGridEl.querySelectorAll("[data-cb-bcapture]").forEach((btn) => {
            btn.addEventListener("click", (ev) => {
              ev.stopPropagation();
              const bid = btn.dataset.cbBcapture;
              const inp = bindsGridEl.querySelector(`[data-cb-bkey="${CSS.escape(bid)}"]`);
              const item = schema.binds.find((b) => b.id === bid);
              if (!inp || !item) return;

              stopKeyCapture();
              btn.classList.add("capturing");
              btn.textContent = "...";
              showToast("Нажмите клавишу, кнопку мыши или покрутите колёсико (Esc — отмена)");

              const onKey = (e) => {
                e.preventDefault();
                e.stopPropagation();
                if (e.code === "Escape") {
                  stopKeyCapture();
                  return;
                }
                const mapped = formatCapturedKey(e, hub.id);
                if (mapped) applyCaptured(mapped);
              };
              const suppressFollowup = (e) => {
                e.preventDefault();
                e.stopPropagation();
              };
              const onMouse = (e) => {
                if (e.target === btn) return;
                e.preventDefault();
                e.stopPropagation();
                window.addEventListener("click", suppressFollowup, { capture: true, once: true });
                window.addEventListener("contextmenu", suppressFollowup, { capture: true, once: true });
                setTimeout(() => {
                  window.removeEventListener("click", suppressFollowup, true);
                  window.removeEventListener("contextmenu", suppressFollowup, true);
                }, 250);
                const mapped = formatCapturedKey(e, hub.id);
                if (mapped) applyCaptured(mapped);
              };
              const onWheel = (e) => {
                e.preventDefault();
                e.stopPropagation();
                const mapped = formatCapturedKey(e, hub.id);
                if (mapped) applyCaptured(mapped);
              };

              function applyCaptured(keyStr) {
                stopKeyCapture();
                draft.binds[bid].key = keyStr;
                draft.binds[bid].enabled = true;
                inp.value = keyStr;
                const toggleEl = bindsGridEl.querySelector(`[data-cb-btoggle="${CSS.escape(bid)}"]`);
                if (toggleEl) toggleEl.checked = true;
                const cardEl = bindsGridEl.querySelector(`[data-cb-bcard="${CSS.escape(bid)}"]`);
                cardEl?.classList.add("selected");
                const cmdEl = bindsGridEl.querySelector(`[data-cb-bcmd="${CSS.escape(bid)}"]`);
                if (cmdEl) cmdEl.textContent = formatBindCommandPreview(item, keyStr, hub.id);
                updateBindsCounter();
                refreshBuild();
              }

              activeCaptureCleanup = () => {
                window.removeEventListener("keydown", onKey, true);
                window.removeEventListener("mousedown", onMouse, true);
                window.removeEventListener("wheel", onWheel, true);
                btn.classList.remove("capturing");
                btn.textContent = "⌨";
              };

              window.addEventListener("keydown", onKey, true);
              window.addEventListener("mousedown", onMouse, true);
              window.addEventListener("wheel", onWheel, { capture: true, passive: false });
            });
          });
        }

        function renderCustomBindsList() {
          updateBindsCounter();
          if (!draft.customBinds.length) {
            customListEl.innerHTML = "";
            return;
          }
          customListEl.innerHTML = draft.customBinds
            .map(
              (c, idx) => `
              <div class="cb-custom-chip">
                <span class="keycap">${escapeHtml(c.key)}</span>
                <code>${escapeHtml(c.command)}</code>
                <button type="button" class="cb-custom-del" data-cb-del-custom="${idx}" title="Удалить">×</button>
              </div>`
            )
            .join("");

          customListEl.querySelectorAll("[data-cb-del-custom]").forEach((btn) => {
            btn.addEventListener("click", () => {
              const i = Number(btn.dataset.cbDelCustom);
              draft.customBinds.splice(i, 1);
              renderCustomBindsList();
              refreshBuild();
            });
          });
        }

        // Bind Preset Buttons
        pane.querySelectorAll("[data-cb-preset]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const pid = btn.dataset.cbPreset;
            const presetVals = schema.presets[pid];
            if (!presetVals) return;
            draft.preset = pid;
            Object.entries(presetVals).forEach(([k, v]) => {
              draft.values[k] = v;
            });
            syncControlInputsFromDraft();
            refreshBuild();
            showToast(`Пресет «${btn.querySelector(".tier-title")?.textContent || pid}» загружен в сборщик`);
          });
        });

        // Bind Reset Button
        pane.querySelector("#cb-reset-preset")?.addEventListener("click", () => {
          const presetVals = schema.presets[draft.preset] || schema.presets.esports;
          for (const sec of schema.sections || []) {
            for (const f of sec.fields || []) {
              draft.values[f.id] = presetVals[f.id] !== undefined ? presetVals[f.id] : f.default;
            }
          }
          for (const b of schema.binds || []) {
            draft.binds[b.id] = { enabled: Boolean(b.default_enabled), key: b.default_key };
          }
          draft.customBinds = [];
          syncControlInputsFromDraft();
          renderBindsGrid();
          renderCustomBindsList();
          refreshBuild();
          showToast("Настройки сборщика сброшены к пресету");
        });

        // Bind Graphics & Gameplay Controls
        let fieldBuildTimer = null;
        pane.querySelectorAll("[data-cb-field]").forEach((el) => {
          const evName = el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input";
          el.addEventListener(evName, () => {
            const fid = el.dataset.cbField;
            if (el.type === "checkbox") {
              draft.values[fid] = el.checked;
            } else if (el.type === "number" || el.type === "range") {
              const num = parseFloat(el.value);
              if (Number.isFinite(num)) draft.values[fid] = num;
              const readout = pane.querySelector(`[data-cb-range-val="${CSS.escape(fid)}"]`);
              if (readout && Number.isFinite(num)) {
                const step = Number(el.step || 1);
                readout.textContent = step < 1 ? num.toFixed(step < 0.1 ? 2 : 1) : String(num);
              }
            } else {
              draft.values[fid] = el.value;
            }
            if (evName === "change") {
              refreshBuild();
            } else {
              if (fieldBuildTimer) clearTimeout(fieldBuildTimer);
              fieldBuildTimer = setTimeout(() => {
                fieldBuildTimer = null;
                refreshBuild();
              }, 120);
            }
          });
        });

        // Sync Sensitivity from Converter for any game with sensitivity support
        pane.querySelector("#cb-sync-sens")?.addEventListener("click", async () => {
          const cur = store.currentAim || {};
          const prefs = store.preferences || {};
          const srcGame = cur.gameId || prefs.last_source_game || "cs2";
          const srcSens = Number(cur.sensitivity || prefs.last_sensitivity || 0);
          const srcDpi = Number(cur.dpi || prefs.last_source_dpi || 800);
          if (!srcSens || srcSens <= 0) {
            showToast("Сначала задайте сенсу в Конвертере");
            return;
          }
          try {
            let nextSens = srcSens;
            if (srcGame !== hub.id) {
              const conv = await api.convert({
                source_game_id: srcGame,
                target_game_id: hub.id,
                sensitivity: srcSens,
                source_dpi: srcDpi,
                target_dpi: srcDpi,
                persist_preferences: false,
              });
              nextSens = Number(conv.target_sensitivity);
            }
            if (Number.isFinite(nextSens) && nextSens > 0) {
              if (hub.id === "minecraft") {
                // Converter uses raw options.txt 0.0..1.0 scale; Config Builder displays 1..200%
                draft.values.sensitivity = Math.max(1, Math.min(200, Math.round(nextSens * 200)));
              } else if (hub.id === "r6s") {
                draft.values.sensitivity = Math.max(1, Math.min(100, Math.round(nextSens)));
              } else {
                draft.values.sensitivity = Number(nextSens.toFixed(3));
              }
              syncControlInputsFromDraft();
              refreshBuild();
              showToast(`Сенса подтянута из Конвертера: ${draft.values.sensitivity}`);
            }
          } catch (err) {
            showToast(err.message);
          }
        });

        // Bind Binds Picker filters & bulk actions
        pane.querySelector("#cb-bind-search")?.addEventListener("input", (e) => {
          bindSearch = e.target.value;
          renderBindsGrid();
        });

        pane.querySelectorAll("#cb-bind-tags [data-cb-btag]").forEach((btn) => {
          btn.addEventListener("click", () => {
            activeBindTag = btn.dataset.cbBtag;
            pane.querySelectorAll("#cb-bind-tags [data-cb-btag]").forEach((b) =>
              b.classList.toggle("active", b.dataset.cbBtag === activeBindTag)
            );
            renderBindsGrid();
          });
        });

        pane.querySelector("#cb-binds-pro")?.addEventListener("click", () => {
          for (const b of schema.binds || []) {
            draft.binds[b.id] = { enabled: Boolean(b.default_enabled), key: draft.binds[b.id]?.key || b.default_key };
          }
          renderBindsGrid();
          refreshBuild();
        });

        pane.querySelector("#cb-binds-all")?.addEventListener("click", () => {
          for (const b of schema.binds || []) {
            draft.binds[b.id] = { enabled: true, key: draft.binds[b.id]?.key || b.default_key };
          }
          renderBindsGrid();
          refreshBuild();
        });

        pane.querySelector("#cb-binds-none")?.addEventListener("click", () => {
          for (const b of schema.binds || []) {
            draft.binds[b.id] = { enabled: false, key: draft.binds[b.id]?.key || b.default_key };
          }
          renderBindsGrid();
          refreshBuild();
        });

        // Custom bind add
        const customKeyInp = pane.querySelector("#cb-custom-key");
        const customCmdInp = pane.querySelector("#cb-custom-cmd");
        function addCustomBind() {
          const k = (customKeyInp?.value || "").trim();
          const cmd = (customCmdInp?.value || "").trim();
          if (!k || !cmd) {
            showToast("Укажите клавишу и команду/действие");
            return;
          }
          draft.customBinds.push({ key: k, command: cmd });
          customKeyInp.value = "";
          customCmdInp.value = "";
          renderCustomBindsList();
          refreshBuild();
        }
        pane.querySelector("#cb-add-custom-bind")?.addEventListener("click", addCustomBind);
        customCmdInp?.addEventListener("keydown", (e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            addCustomBind();
          }
        });

        // Copy / Save / Install / Restore / Copy Launch
        function getActiveFile() {
          const files = lastBuilt?.files || [];
          return files.find((f) => f.id === draft.activeFileId) || files[0] || null;
        }

        pane.querySelector("#cb-copy-btn")?.addEventListener("click", async () => {
          const f = getActiveFile();
          if (!f?.content) return;
          await copyToClipboard(f.content);
          showToast(`Файл ${f.filename} скопирован в буфер обмена`);
        });

        pane.querySelector("#cb-save-btn")?.addEventListener("click", async () => {
          const f = getActiveFile();
          if (!f?.content) return;
          try {
            const res = await api.saveTextFile(f.filename, f.content);
            if (!res.cancelled) {
              showToast(`Сохранено: ${res.path}`);
            }
          } catch (err) {
            showToast(err.message);
          }
        });

        installBtn?.addEventListener("click", async () => {
          installBtn.disabled = true;
          const prevLabel = installBtn.textContent;
          installBtn.textContent = "Устанавливаем...";
          try {
            const res = await api.installGameConfig(buildPayload());
            installStatus = res.status || installStatus;
            paintInstallStatus();
            const count = res.installed_files?.length || 1;
            const extra = res.launch_options ? ` · Параметр запуска: ${res.launch_options}` : "";
            showToast(`Конфиг установлен в ${hub.name} (файлов: ${count})${extra}`);
          } catch (err) {
            showToast(err.message);
          } finally {
            installBtn.disabled = false;
            installBtn.textContent = prevLabel;
          }
        });

        restoreBtn?.addEventListener("click", async () => {
          restoreBtn.disabled = true;
          try {
            const res = await api.restoreGameConfig(hub.id);
            installStatus = res.status || installStatus;
            paintInstallStatus();
            showToast(`Оригинальные файлы восстановлены (${res.restored_files?.length || 0})`);
          } catch (err) {
            showToast(err.message);
          } finally {
            restoreBtn.disabled = false;
          }
        });

        pane.querySelector("#cb-copy-launch")?.addEventListener("click", async () => {
          if (!lastBuilt?.launch_options) return;
          await copyToClipboard(lastBuilt.launch_options);
          showToast("Параметры запуска скопированы");
        });

        paintInstallStatus();
        renderBindsGrid();
        renderCustomBindsList();
        await refreshBuild();
      }

      initBuilder();
    }

    if (selectedGameId) {
      renderGameDetail();
    } else {
      renderGallery();
    }

    return () => {
      disposed = true;
      if (typeof activeBuilderCleanup === "function") {
        activeBuilderCleanup();
        activeBuilderCleanup = null;
      }
      clearWorkspaceTheme();
    };
  };
}
