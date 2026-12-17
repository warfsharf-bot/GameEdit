/** Pro Players Directory module with search, game filters, sorting, and live cm/360° comparison. */

import { escapeHtml, showToast } from "../ui-helpers.js";

export function createProSettingsView(store) {
  let filterGame = "all";
  let searchQuery = "";
  let sortMode = "closest";

  return function mountProSettings(root, { navigate }) {
    const players = store.proPlayers || [];
    const userCm = Number(store.currentAim?.cmPer360 || 41.56);

    const uniqueGames = [];
    const seen = new Set();
    for (const p of players) {
      if (!seen.has(p.game_id)) {
        seen.add(p.game_id);
        uniqueGames.push({ id: p.game_id, short: p.game_short, name: p.game_name });
      }
    }

    function formatDelta(proCm) {
      if (!userCm || userCm <= 0) return "";
      const diffPct = ((userCm - proCm) / userCm) * 100;
      // Smaller cm/360 means faster sensitivity!
      if (Math.abs(diffPct) < 3.5) {
        return `<span class="delta-pill match">Почти как у вас</span>`;
      }
      if (proCm < userCm) {
        return `<span class="delta-pill faster">Быстрее на ${Math.round(Math.abs(diffPct))}%</span>`;
      }
      return `<span class="delta-pill slower">Медленнее на ${Math.round(Math.abs(diffPct))}%</span>`;
    }

    function renderList() {
      const q = searchQuery.trim().toLowerCase();
      let list = players.filter((p) => {
        if (filterGame !== "all" && p.game_id !== filterGame) return false;
        if (!q) return true;
        const hay = `${p.player} ${p.team} ${p.role} ${p.game_name} ${p.mouse}`.toLowerCase();
        return hay.includes(q);
      });

      if (sortMode === "closest") {
        list = [...list].sort((a, b) => Math.abs(a.cm_per_360 - userCm) - Math.abs(b.cm_per_360 - userCm));
      } else if (sortMode === "cm_asc") {
        list = [...list].sort((a, b) => a.cm_per_360 - b.cm_per_360);
      } else if (sortMode === "cm_desc") {
        list = [...list].sort((a, b) => b.cm_per_360 - a.cm_per_360);
      } else {
        list = [...list].sort((a, b) => a.player.localeCompare(b.player));
      }

      const tbody = root.querySelector("#pro-tbody");
      const countEl = root.querySelector("#pro-count");
      countEl.textContent = `Найдено игроков: ${list.length}`;

      if (!list.length) {
        tbody.innerHTML = `<tr><td colspan="8"><div class="empty-state">Игроки по вашему фильтру не найдены</div></td></tr>`;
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
            <td>
              <span class="game-badge" style="background:${escapeHtml(row.game_color)};display:inline-grid;height:24px;min-width:44px;font-size:10px">${escapeHtml(row.game_short)}</span>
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
              <button
                type="button"
                class="btn btn-primary btn-sm"
                data-apply-player="${escapeHtml(row.player)}"
              >Применить</button>
            </td>
          </tr>
        `
        )
        .join("");

      tbody.querySelectorAll("[data-apply-player]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const entry = players.find((p) => p.player === btn.dataset.applyPlayer);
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

    root.innerHTML = `
      <div class="stack-lg">
        <section class="tweaks-banner admin-ok" style="border-color:rgba(56,189,248,0.28);background:linear-gradient(120deg,rgba(56,189,248,0.08),var(--bg-surface) 55%)">
          <div class="tweaks-banner-left">
            <div>
              <div style="font-weight:600">Сравнение с вашей текущей чувствительностью</div>
              <div class="card-caption">Ваша текущая база из конвертера: <strong class="tabular" style="color:var(--accent)">${escapeHtml(userCm)} см/360°</strong>. Можно отсортировать про-игроков по близости к вашему стилю аима.</div>
            </div>
          </div>
          <div id="pro-count" class="card-caption tabular" style="font-weight:600"></div>
        </section>

        <section class="card">
          <div class="filter-toolbar" style="margin-bottom:14px">
            <input
              id="pro-search"
              class="input-box"
              type="text"
              placeholder="Поиск: donk, TenZ, NAVI, Superlight..."
              value="${escapeHtml(searchQuery)}"
            />
            <select id="pro-sort" class="input-box" style="min-width:200px">
              <option value="closest" ${sortMode === "closest" ? "selected" : ""}>Сначала ближе к вашей сенсе</option>
              <option value="cm_asc" ${sortMode === "cm_asc" ? "selected" : ""}>От быстрых к медленным (cm/360°)</option>
              <option value="cm_desc" ${sortMode === "cm_desc" ? "selected" : ""}>От медленных к быстрым (cm/360°)</option>
              <option value="name" ${sortMode === "name" ? "selected" : ""}>По алфавиту</option>
            </select>
          </div>

          <div class="pill-group" id="pro-game-pills" style="margin-bottom:16px">
            <button type="button" class="pill-btn ${filterGame === "all" ? "active" : ""}" data-game="all">Все (${players.length})</button>
            ${uniqueGames
              .map((g) => {
                const cnt = players.filter((p) => p.game_id === g.id).length;
                return `<button type="button" class="pill-btn ${filterGame === g.id ? "active" : ""}" data-game="${escapeHtml(g.id)}">${escapeHtml(g.short)} (${cnt})</button>`;
              })
              .join("")}
          </div>

          <table class="data-table">
            <thead>
              <tr>
                <th>Игрок</th>
                <th>Игра</th>
                <th>DPI</th>
                <th>Сенса</th>
                <th>eDPI</th>
                <th>cm/360° / Сравнение</th>
                <th>Мышь / Разрешение</th>
                <th></th>
              </tr>
            </thead>
            <tbody id="pro-tbody"></tbody>
          </table>
        </section>
      </div>
    `;

    root.querySelector("#pro-search").addEventListener("input", (e) => {
      searchQuery = e.target.value;
      renderList();
    });

    root.querySelector("#pro-sort").addEventListener("change", (e) => {
      sortMode = e.target.value;
      renderList();
    });

    root.querySelectorAll("#pro-game-pills [data-game]").forEach((btn) => {
      btn.addEventListener("click", () => {
        filterGame = btn.dataset.game;
        root.querySelectorAll("#pro-game-pills [data-game]").forEach((b) =>
          b.classList.toggle("active", b.dataset.game === filterGame)
        );
        renderList();
      });
    });

    renderList();
  };
}
