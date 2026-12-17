/** Games Hub module: banner gallery + per-game themed workspace (binds, optimization, pro profiles). */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { handleProError, isPro, openProUpgradeModal, proBadgeHtml } from "../pro-ui.js";
import { copyToClipboard, escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

const GAME_TABS = [
  { id: "binds", label: "Полезные бинды" },
  { id: "optimization", label: "Оптимизация игры" },
  { id: "pros", label: "Профили киберов" },
];

export function createGamesHubView(store) {
  let gridQuery = "";
  let proSort = "closest";

  return function mountGamesHub(root, { actionsEl, params, navigate }) {
    let selectedGameId = null;
    let activeSubtab = "binds";
    let proQuery = "";
    const hubs = store.gameHubs || [];
    const workspaceEl = document.querySelector(".workspace");
    const pageTitleEl = document.getElementById("page-title");
    const pageSubEl = document.getElementById("page-subtitle");

    if (params?.gameId && hubs.some((h) => h.id === params.gameId)) {
      selectedGameId = params.gameId;
    }

    function clearWorkspaceTheme() {
      if (!workspaceEl) return;
      workspaceEl.classList.remove("game-themed");
      workspaceEl.style.backgroundImage = "";
    }

    function applyWorkspaceTheme(hub) {
      if (!workspaceEl) return;
      workspaceEl.classList.add("game-themed");
      workspaceEl.style.backgroundImage = `linear-gradient(180deg, rgba(11,14,20,0.72) 0%, rgba(11,14,20,0.88) 42%, rgba(11,14,20,0.96) 100%), url("${hub.banner}")`;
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

      const q = gridQuery.trim().toLowerCase();
      const filtered = hubs.filter((h) => {
        if (!q) return true;
        return `${h.name} ${h.short_name} ${h.tagline} ${h.category}`.toLowerCase().includes(q);
      });

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/games.svg",
            eyebrow: "Games Hub · 14 шутеров",
            title: "Игровой хаб GameEdit",
            description:
              "Выберите игру — откроются проверенные про-бинды, авто-оптимизация конфига под ваш ПК и база настроек киберспортсменов.",
            chips: [`${hubs.length} игр`, "Про-бинды", "Авто-оптимизация"],
          })}

          <section class="games-banner-grid">
            ${
              filtered.length
                ? filtered
                    .map(
                      (hub) => `
                <button
                  type="button"
                  class="game-banner-card"
                  data-open-game="${escapeHtml(hub.id)}"
                  style="--game-accent:${escapeHtml(hub.color)}"
                >
                  <img class="game-banner-img" src="${escapeHtml(hub.banner)}" alt="${escapeHtml(hub.name)}" />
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
                </button>`
                    )
                    .join("")
                : `<div class="card"><div class="empty-state">Игры по запросу не найдены</div></div>`
            }
          </section>

          ${renderAdBannerHtml(store, "main_leaderboard")}
        </div>
      `;

      bindAdBanners(root, store, () =>
        openProUpgradeModal(store, { onActivated: () => renderGallery() })
      );

      const searchInput = actionsEl.querySelector("#games-grid-search");
      searchInput.addEventListener("input", () => {
        gridQuery = searchInput.value;
        renderGallery();
        const nextInput = actionsEl.querySelector("#games-grid-search");
        if (nextInput) {
          nextInput.focus();
          nextInput.setSelectionRange(nextInput.value.length, nextInput.value.length);
        }
      });

      root.querySelectorAll("[data-open-game]").forEach((card) => {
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
            ${GAME_TABS.map(
              (t) => `
                <button type="button" class="subtab-btn ${activeSubtab === t.id ? "active" : ""}" data-tab="${t.id}">
                  ${escapeHtml(t.label)}
                </button>`
            ).join("")}
          </div>

          <div id="game-detail-pane"></div>
        </div>
      `;

      const pane = root.querySelector("#game-detail-pane");

      function renderSubtab() {
        root.querySelectorAll("#game-detail-tabs .subtab-btn").forEach((b) => {
          b.classList.toggle("active", b.dataset.tab === activeSubtab);
        });

        if (activeSubtab === "binds") renderBindsTab(pane, hub);
        else if (activeSubtab === "optimization") renderOptimizationTab(pane, hub);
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

    function renderBindsTab(pane, hub) {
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
            ${
              consoleBinds.length
                ? `<button type="button" class="btn btn-primary btn-sm" id="btn-copy-all-binds">Копировать все команды</button>`
                : ""
            }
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
              <div class="card-header">
                <div>
                  <h3 class="card-title">Папка конфига</h3>
                  <div class="card-caption">Расположение файлов конфигурации на Windows</div>
                </div>
              </div>
              <div class="bind-cmd-row">
                <code class="bind-cmd-code">${escapeHtml(hub.config_path || "—")}</code>
                <div style="display:flex;gap:6px;flex-shrink:0">
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-cfg-path">Путь</button>
                  <button type="button" class="btn btn-primary btn-sm" id="btn-open-cfg-dir">Открыть</button>
                </div>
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
        runBtn.textContent = `Применить «${activeProf.label}»`;
      }

      function paintStatus(st) {
        if (!st) return;
        latestStatus = st;
        if (st.last_applied_profile && !pane.dataset.userPickedTier) {
          selectedProfile = st.last_applied_profile;
        }
        dotEl.className = `status-dot ${st.detected ? "ok" : "warn"}`;
        if (st.detected) {
          statusTextEl.textContent = `Конфиг найден автоматически (файлов: ${st.files.length}) · выберите пресет и нажмите «Применить»`;
          filesEl.textContent = `Найдено: ${st.files.join("  |  ")}`;
          runBtn.disabled = false;
        } else {
          statusTextEl.textContent = "Конфиг не найден по стандартному пути — укажите файл вручную или запустите игру один раз";
          filesEl.textContent = "";
          runBtn.disabled = true;
        }
        restoreBtn.classList.toggle("hidden", !st.has_backup);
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
        try {
          const res = await api.autoOptimizeGame(hub.id, selectedProfile);
          paintStatus(res.status);
          showToast(`Применён профиль «${res.profile_label}» (параметров: ${res.applied_settings})`);
        } catch (err) {
          handleProError(err, store, () => renderOptimizationTab(pane, hub));
        } finally {
          loadOptStatus();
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
        await copyToClipboard(hub.config_path || "");
        showToast("Путь к папке конфига скопирован");
      });

      pane.querySelector("#btn-open-cfg-dir").addEventListener("click", async () => {
        try {
          await api.openConfigFolder(hub.config_path || "");
          showToast("Папка конфига открыта в Проводнике");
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

    if (selectedGameId) {
      renderGameDetail();
    } else {
      renderGallery();
    }

    return () => {
      clearWorkspaceTheme();
    };
  };
}
