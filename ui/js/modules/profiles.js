/** Personal Profiles & Presets module view (full CRUD + JSON export/import). */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { handleProError, isPro, openProUpgradeModal } from "../pro-ui.js";
import { openImportSetupCardModal, openShareSetupCardModal } from "../setup-card-ui.js";
import { escapeHtml, openModal, renderSectionHero, showToast } from "../ui-helpers.js";

export function createProfilesView(store) {
  return function mountProfiles(root, { actionsEl, navigate }) {
    actionsEl.innerHTML = `
      <button type="button" class="btn btn-ghost btn-sm" id="btn-import-gesetup">Импорт GESETUP</button>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-import-presets">Импорт JSON</button>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-export-presets">Экспорт JSON</button>
      <button type="button" class="btn btn-primary btn-sm" id="btn-new-preset">+ Новый профиль</button>
    `;

    function openCreateModal() {
      const freeLimit = store.license?.limits?.free_max_presets ?? 3;
      if (!isPro(store) && (store.presets || []).length >= freeLimit) {
        openProUpgradeModal(store, { featureId: "unlimited_storage", onActivated: () => render() });
        return;
      }
      const games = store.games || [];
      const current = store.currentAim || { gameId: "cs2", sensitivity: 1.25, dpi: 800 };

      openModal(
        "Создать профиль / пресет",
        `
          <div class="field">
            <label class="field-label" for="np-name">Название профиля</label>
            <input id="np-name" class="input-box" type="text" placeholder="Например: Основная CS2 · Superlight" />
          </div>
          <div class="field">
            <label class="field-label" for="np-game">Игра</label>
            <select id="np-game" class="input-box">
              ${games
                .map(
                  (g) =>
                    `<option value="${escapeHtml(g.id)}" ${g.id === current.gameId ? "selected" : ""}>${escapeHtml(g.name)}</option>`
                )
                .join("")}
            </select>
          </div>
          <div class="grid-2" style="gap:10px">
            <div class="field">
              <label class="field-label" for="np-sens">Чувствительность</label>
              <input id="np-sens" class="input-box tabular" type="number" step="any" value="${escapeHtml(current.sensitivity)}" />
            </div>
            <div class="field">
              <label class="field-label" for="np-dpi">DPI</label>
              <input id="np-dpi" class="input-box tabular" type="number" step="50" value="${escapeHtml(current.dpi)}" />
            </div>
          </div>
          <div class="grid-2" style="gap:10px">
            <div class="field">
              <label class="field-label" for="np-mouse">Мышь</label>
              <input id="np-mouse" class="input-box" type="text" placeholder="Logitech G Pro X..." />
            </div>
            <div class="field">
              <label class="field-label" for="np-pad">Коврик</label>
              <input id="np-pad" class="input-box" type="text" placeholder="Artisan Zero / QCK..." />
            </div>
          </div>
          <div class="field">
            <label class="field-label" for="np-notes">Заметка</label>
            <input id="np-notes" class="input-box" type="text" placeholder="Например: 1280×960 4:3 Stretch" />
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-ghost" id="np-cancel">Отмена</button>
            <button type="button" class="btn btn-primary" id="np-save">Сохранить</button>
          </div>
        `,
        (bodyEl, close) => {
          bodyEl.querySelector("#np-cancel").addEventListener("click", close);
          bodyEl.querySelector("#np-save").addEventListener("click", async () => {
            try {
              const payload = {
                name: bodyEl.querySelector("#np-name").value,
                game_id: bodyEl.querySelector("#np-game").value,
                sensitivity: parseFloat(bodyEl.querySelector("#np-sens").value),
                dpi: parseInt(bodyEl.querySelector("#np-dpi").value, 10),
                mouse: bodyEl.querySelector("#np-mouse").value,
                mousepad: bodyEl.querySelector("#np-pad").value,
                notes: bodyEl.querySelector("#np-notes").value,
              };
              await api.savePreset(payload);
              store.presets = await api.listPresets();
              close();
              render();
              showToast("Профиль сохранён");
            } catch (err) {
              close();
              handleProError(err, store, () => render());
            }
          });
        }
      );
    }

    function openImportModal() {
      openModal(
        "Импорт профилей из JSON",
        `
          <div class="field">
            <label class="field-label" for="imp-file">Выберите файл (.json) или вставьте содержимое ниже</label>
            <input id="imp-file" type="file" accept=".json,application/json" class="input-box" />
          </div>
          <div class="field">
            <textarea id="imp-text" class="code-block" placeholder='{"presets": [...]}'></textarea>
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-ghost" id="imp-cancel">Отмена</button>
            <button type="button" class="btn btn-primary" id="imp-confirm">Импортировать</button>
          </div>
        `,
        (bodyEl, close) => {
          const fileInput = bodyEl.querySelector("#imp-file");
          const textEl = bodyEl.querySelector("#imp-text");
          fileInput.addEventListener("change", () => {
            const file = fileInput.files?.[0];
            if (!file) return;
            const reader = new FileReader();
            reader.onload = () => {
              textEl.value = String(reader.result || "");
            };
            reader.readAsText(file);
          });
          bodyEl.querySelector("#imp-cancel").addEventListener("click", close);
          bodyEl.querySelector("#imp-confirm").addEventListener("click", async () => {
            try {
              const res = await api.importPresets(textEl.value);
              store.presets = res.presets;
              close();
              render();
              showToast(`Импортировано профилей: ${res.added}`);
            } catch (err) {
              close();
              handleProError(err, store, () => render());
            }
          });
        }
      );
    }

    function render() {
      const presets = store.presets || [];
      const presetsHtml = presets.length
        ? `
          <table class="data-table">
            <thead>
              <tr>
                <th>Профиль</th>
                <th>Игра</th>
                <th>Сенса</th>
                <th>DPI</th>
                <th>cm/360°</th>
                <th>Девайсы / Заметка</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              ${presets
                .map((p) => {
                  const gear = [p.mouse, p.mousepad, p.notes].filter(Boolean).join(" · ") || "—";
                  return `
                    <tr>
                      <td><strong>${escapeHtml(p.name)}</strong></td>
                      <td>${escapeHtml(p.game_name)}</td>
                      <td class="tabular" style="color:var(--accent);font-weight:700">${escapeHtml(p.sensitivity)}</td>
                      <td class="tabular">${escapeHtml(p.dpi)}</td>
                      <td class="tabular">${escapeHtml(p.cm_per_360)} см</td>
                      <td style="color:var(--text-secondary)">${escapeHtml(gear)}</td>
                      <td style="text-align:right;white-space:nowrap">
                        <button type="button" class="btn btn-ghost btn-sm" data-share-preset="${escapeHtml(p.id)}" title="Создать PNG-карточку и код GESETUP">Share PNG</button>
                        <button type="button" class="btn btn-ghost btn-sm" data-load-preset="${escapeHtml(p.id)}">В конвертер</button>
                        <button type="button" class="btn btn-danger-ghost btn-sm" data-del-preset="${escapeHtml(p.id)}" title="Удалить">✕</button>
                      </td>
                    </tr>
                  `;
                })
                .join("")}
            </tbody>
          </table>
        `
        : `<div class="empty-state">У вас пока нет сохранённых профилей. Нажмите «+ Новый профиль» сверху или сохраните результат прямо из Конвертера.</div>`;

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/profiles.svg",
            eyebrow: "Loadout Vault · JSON",
            title: "Личные профили и пресеты",
            description:
              "Сохраняйте конфигурации мыши, DPI и коврика для вашего активного аккаунта, загружайте в конвертер в один клик и переносите через JSON.",
            chips: [
              isPro(store)
                ? `Сохранено: ${presets.length} (PRO)`
                : `Сохранено: ${presets.length} / ${store.license?.limits?.free_max_presets ?? 3} (Free)`,
              `Аккаунт: ${store.activeAccount?.is_google ? store.activeAccount.name : "Гость"}`,
            ],
          })}

          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Ваши профили</h2>
                <div class="card-caption">Хранятся локально в %APPDATA%\\GameEdit\\state.json · доступен экспорт и импорт в JSON</div>
              </div>
            </div>
            ${presetsHtml}
          </section>

          ${renderAdBannerHtml(store, "tools_banner")}
        </div>
      `;

      bindAdBanners(root, store, () =>
        openProUpgradeModal(store, { onActivated: () => render() })
      );

      root.querySelectorAll("[data-share-preset]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const preset = presets.find((p) => p.id === btn.dataset.sharePreset);
          if (!preset) return;
          openShareSetupCardModal(store, {
            player: preset.name,
            game_id: preset.game_id,
            game_name: preset.game_name,
            sensitivity: preset.sensitivity,
            dpi: preset.dpi,
            cm_per_360: preset.cm_per_360,
            edpi: Math.round(Number(preset.sensitivity) * Number(preset.dpi) * 10) / 10,
            fov: preset.fov,
            mouse: preset.mouse,
            mousepad: preset.mousepad,
            notes: preset.notes,
          });
        });
      });

      root.querySelectorAll("[data-load-preset]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const preset = presets.find((p) => p.id === btn.dataset.loadPreset);
          if (!preset) return;
          navigate("converter", {
            sourceGameId: preset.game_id,
            sensitivity: preset.sensitivity,
            dpi: preset.dpi,
            fov: preset.fov,
          });
          showToast(`Загружен профиль «${preset.name}»`);
        });
      });

      root.querySelectorAll("[data-del-preset]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await api.deletePreset(btn.dataset.delPreset);
          store.presets = await api.listPresets();
          render();
          showToast("Профиль удалён");
        });
      });
    }

    actionsEl.querySelector("#btn-import-gesetup").addEventListener("click", () => {
      openImportSetupCardModal(store, { navigate });
    });
    actionsEl.querySelector("#btn-new-preset").addEventListener("click", openCreateModal);
    actionsEl.querySelector("#btn-import-presets").addEventListener("click", openImportModal);
    actionsEl.querySelector("#btn-export-presets").addEventListener("click", async () => {
      try {
        const exp = await api.exportPresets();
        const saved = await api.saveTextFile(exp.filename, exp.content);
        if (saved.saved) {
          showToast(`Профили экспортированы: ${saved.path}`);
        }
      } catch (err) {
        showToast(err.message);
      }
    });

    render();
  };
}
