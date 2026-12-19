/** Owner Admin Panel module: Ed25519 PRO Key Generator, Ad Banners Manager, and Checkout URLs. */

import { api } from "../bridge.js";
import { isPro, syncProBundle } from "../pro-ui.js";
import { copyToClipboard, escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

export function createAdminView(store) {
  return function mountAdmin(root, { actionsEl }) {
    let dashboard = null;
    let lastMinted = [];

    function updateTopbar() {
      const proActive = isPro(store);
      actionsEl.innerHTML = proActive
        ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-admin-test-free">Тестировать Free-режим (с рекламой)</button>`
        : `<button type="button" class="btn btn-pro btn-sm" id="btn-admin-grant-pro">★ Включить себе PRO</button>`;

      actionsEl.querySelector("#btn-admin-grant-pro")?.addEventListener("click", async () => {
        try {
          const res = await api.adminGrantSelfPro();
          syncProBundle(store, res.bundle);
          await loadDashboard();
          showToast("Owner PRO Lifetime активирован на ваш аккаунт!");
        } catch (err) {
          showToast(err.message);
        }
      });

      actionsEl.querySelector("#btn-admin-test-free")?.addEventListener("click", async () => {
        try {
          const bundle = await api.deactivateLicense();
          syncProBundle(store, bundle);
          render();
          showToast("Включён Free-режим — теперь видны рекламные баннеры и замки PRO");
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    async function loadDashboard() {
      try {
        dashboard = await api.getAdminDashboard();
        render();
      } catch (err) {
        root.innerHTML = `
          <div class="card">
            <h2 class="card-title">Доступ запрещён</h2>
            <p class="card-caption">${escapeHtml(err.message)}</p>
          </div>
        `;
      }
    }

    function render() {
      updateTopbar();
      if (!dashboard) {
        root.innerHTML = `<div class="card"><div class="empty-state">Загрузка Админ-панели...</div></div>`;
        return;
      }

      const plans = dashboard.plans || [];
      const slots = dashboard.ad_slots || [];
      const issued = dashboard.issued_keys || [];

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/settings.svg",
            eyebrow: "Owner Console · Только для владельца",
            title: "Админ-панель GameEdit",
            description:
              "Выпускайте криптографически подписанные PRO-ключи, настраивайте ссылки оплаты и управляйте рекламными баннерами для бесплатной версии.",
            chips: [
              `Админ: ${dashboard.admin_email}`,
              dashboard.can_mint_keys ? "Ed25519 ключ: подключён" : "Ed25519 ключ не найден",
              isPro(store) ? "Сейчас: PRO" : "Сейчас: Free (предпросмотр рекламы)",
            ],
          })}

          <!-- 1. ED25519 KEY GENERATOR -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Генератор PRO-ключей (Ed25519)</h2>
                <div class="card-caption">
                  Админ-панель привязана к вашему Google-аккаунту (${escapeHtml(dashboard.admin_email)}). Приватный ключ подписи никогда не вшивается в установщик — на новом ПК подключите его 1 раз ниже (шифруется через Windows DPAPI).
                </div>
              </div>
              <div style="display:flex;gap:8px;align-items:center">
                <span class="tag-chip">${dashboard.can_mint_keys ? "Готов к выпуску" : "Ключ не подключён"}</span>
                ${
                  dashboard.key_stored_dpapi
                    ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-adm-clear-key" title="Удалить зашифрованный ключ с этого ПК">Отвязать с ПК</button>`
                    : ""
                }
              </div>
            </div>

            ${
              !dashboard.can_mint_keys
                ? `
                <div style="margin-bottom:14px;padding:12px;border-radius:10px;background:rgba(245,158,11,0.08);border:1px solid rgba(245,158,11,0.28)">
                  <div style="font-weight:700;margin-bottom:6px">🔐 Подключите приватный ключ владельца на этом ПК</div>
                  <div class="card-caption" style="margin-bottom:10px">
                    Вставьте 64-символьный ключ из <code>owner_tools/ed25519_private.key</code>. Он проверяется по публичному ключу и сохраняется в зашифрованном виде (Windows DPAPI).
                  </div>
                  <div style="display:flex;gap:8px;flex-wrap:wrap">
                    <input id="adm-owner-seed" class="input-box" type="password" autocomplete="off" placeholder="64 hex-символа приватного ключа Ed25519" style="flex:1;min-width:260px" />
                    <button type="button" class="btn btn-pro btn-sm" id="btn-adm-import-key">Подключить ключ</button>
                  </div>
                </div>
              `
                : ""
            }

            <div class="grid-3" style="gap:12px">
              <div class="field">
                <label class="field-label" for="adm-key-plan">Тариф</label>
                <select id="adm-key-plan" class="input-box">
                  <option value="pro_monthly">PRO Месяц (30 дней)</option>
                  <option value="pro_yearly">PRO Год (365 дней)</option>
                  <option value="pro_lifetime" selected>PRO Навсегда (Lifetime)</option>
                </select>
              </div>
              <div class="field">
                <label class="field-label" for="adm-key-email">Привязка к Gmail (необязательно)</label>
                <input id="adm-key-email" class="input-box" type="email" placeholder="buyer@gmail.com (пусто = любой)" />
              </div>
              <div class="field">
                <label class="field-label" for="adm-key-count">Количество ключей (1–20)</label>
                <input id="adm-key-count" class="input-box tabular" type="number" min="1" max="20" value="1" />
              </div>
            </div>

            <div class="grid-2" style="gap:12px;margin-top:10px">
              <div class="field">
                <label class="field-label" for="adm-key-days">Свой срок в днях (пусто = стандарт тарифа)</label>
                <input id="adm-key-days" class="input-box tabular" type="number" min="1" max="3650" placeholder="Например: 7 для триала" />
              </div>
              <div class="field">
                <label class="field-label" for="adm-key-note">Заметка (покупатель / заказ)</label>
                <input id="adm-key-note" class="input-box" type="text" maxlength="80" placeholder="Например: Boosty #1042" />
              </div>
            </div>

            <div style="margin-top:14px;display:flex;gap:10px;align-items:center;flex-wrap:wrap">
              <button type="button" class="btn btn-pro" id="btn-adm-mint" ${!dashboard.can_mint_keys ? "disabled" : ""}>
                ★ Сгенерировать PRO-ключ
              </button>
              ${
                lastMinted.length > 0
                  ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-adm-copy-all">Скопировать все (${lastMinted.length})</button>`
                  : ""
              }
            </div>

            ${
              lastMinted.length > 0
                ? `
                <div class="admin-minted-list" style="margin-top:14px">
                  ${lastMinted
                    .map(
                      (item) => `
                      <div class="bind-cmd-row">
                        <code class="bind-cmd-code" style="font-size:11.5px;word-break:break-all">${escapeHtml(item.key)}</code>
                        <button type="button" class="btn btn-primary btn-sm" data-copy-key="${escapeHtml(item.key)}">Копировать</button>
                      </div>
                    `
                    )
                    .join("")}
                </div>
              `
                : ""
            }

            ${
              issued.length > 0
                ? `
                <div style="margin-top:18px;border-top:1px solid var(--border-subtle);padding-top:14px">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:8px;flex-wrap:wrap">
                    <div>
                      <div class="card-caption" style="font-weight:700;color:var(--text-primary)">Неиспользуемые ключи (${issued.length})</div>
                      <div class="card-caption">Активированные ключи и самоактивация владельца автоматически убираются из списка</div>
                    </div>
                    <button type="button" class="btn btn-ghost btn-sm" id="btn-adm-clear-keys">Очистить все</button>
                  </div>
                  <table class="data-table">
                    <thead>
                      <tr>
                        <th>Тариф</th>
                        <th>Gmail</th>
                        <th>Заметка</th>
                        <th>Ключ</th>
                        <th></th>
                      </tr>
                    </thead>
                    <tbody>
                      ${issued
                        .map(
                          (row) => `
                          <tr>
                            <td><strong>${escapeHtml(row.plan_label || row.plan)}</strong></td>
                            <td>${escapeHtml(row.email || "Любой")}</td>
                            <td style="color:var(--text-secondary)">${escapeHtml(row.note || "—")}</td>
                            <td style="font-family:var(--font-mono);font-size:11.5px">${escapeHtml(row.key.slice(0, 18))}…${escapeHtml(row.key.slice(-6))}</td>
                            <td style="text-align:right;white-space:nowrap">
                              <button type="button" class="btn btn-ghost btn-sm" data-copy-key="${escapeHtml(row.key)}">Копировать</button>
                              <button type="button" class="btn btn-ghost btn-sm" data-del-key="${escapeHtml(row.key)}" title="Удалить ключ из списка неиспользуемых">Удалить</button>
                            </td>
                          </tr>
                        `
                        )
                        .join("")}
                    </tbody>
                  </table>
                </div>
              `
                : ""
            }
          </section>

          <!-- 2. PAYMENT LINKS & PLANS -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Тарифы и ссылки на оплату</h2>
                <div class="card-caption">
                  Вставьте ссылки на ваши страницы оплаты (Boosty, Tribute, Telegram-бот, Lava.top или ЮKassa) — при нажатии «Перейти к оплате» пользователь попадёт прямо туда
                </div>
              </div>
              <button type="button" class="btn btn-primary btn-sm" id="btn-adm-save-plans">Сохранить тарифы и рекламу</button>
            </div>

            <div class="stack-md">
              ${plans
                .map(
                  (p) => `
                  <div class="admin-edit-row" data-plan-row="${escapeHtml(p.id)}">
                    <div class="grid-3" style="gap:10px">
                      <div class="field">
                        <label class="field-label">Название (${escapeHtml(p.id)})</label>
                        <input class="input-box" data-pf="name" value="${escapeHtml(p.name || "")}" />
                      </div>
                      <div class="field">
                        <label class="field-label">Цена</label>
                        <input class="input-box" data-pf="price" value="${escapeHtml(p.price || "")}" />
                      </div>
                      <div class="field">
                        <label class="field-label">Бейдж</label>
                        <input class="input-box" data-pf="badge" value="${escapeHtml(p.badge || "")}" placeholder="Выгода 45%" />
                      </div>
                    </div>
                    <div class="grid-2" style="gap:10px;margin-top:8px">
                      <div class="field">
                        <label class="field-label">Ссылка оплаты (https://...)</label>
                        <input class="input-box" data-pf="payment_url" value="${escapeHtml(p.payment_url || "")}" placeholder="https://t.me/your_bot или https://boosty.to/..." />
                      </div>
                      <div class="field">
                        <label class="field-label">Описание</label>
                        <input class="input-box" data-pf="description" value="${escapeHtml(p.description || "")}" />
                      </div>
                    </div>
                  </div>
                `
                )
                .join("")}
            </div>
          </section>

          <!-- 3. AD BANNER SLOTS -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Рекламные баннеры (слоты Free-версии)</h2>
                <div class="card-caption">
                  Настройте текст, кнопку, цвет акцента и партнёрскую ссылку для каждого рекламного места
                </div>
              </div>
              <div class="btn-row" style="gap:16px">
                <label class="toggle-label">
                  <input type="checkbox" id="adm-hide-ads-pro" ${dashboard.hide_ads_for_pro ? "checked" : ""} />
                  Скрывать рекламу в PRO
                </label>
                <label class="toggle-label" title="Если включено, фоновая автоматизация Game Watcher требует GameEdit PRO">
                  <input type="checkbox" id="adm-gw-pro-only" ${dashboard.game_watcher_pro_only ? "checked" : ""} />
                  Game Watcher только для PRO
                </label>
              </div>
            </div>

            <div class="stack-md">
              ${slots
                .map(
                  (s) => `
                  <div class="admin-edit-row" data-slot-row="${escapeHtml(s.id)}">
                    <div style="display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:10px;flex-wrap:wrap">
                      <div>
                        <strong>${escapeHtml(s.placement || s.id)}</strong>
                        <span class="tag-chip muted" style="margin-left:6px">${escapeHtml(s.id)}</span>
                      </div>
                      <label class="toggle-label">
                        <input type="checkbox" data-sf="enabled" ${s.enabled ? "checked" : ""} />
                        Показывать слот
                      </label>
                    </div>
                    <div class="grid-3" style="gap:10px">
                      <div class="field">
                        <label class="field-label">Бейдж</label>
                        <input class="input-box" data-sf="badge" value="${escapeHtml(s.badge || "Реклама")}" />
                      </div>
                      <div class="field">
                        <label class="field-label">Заголовок баннера</label>
                        <input class="input-box" data-sf="title" value="${escapeHtml(s.title || "")}" />
                      </div>
                      <div class="field">
                        <label class="field-label">Текст кнопки</label>
                        <input class="input-box" data-sf="cta_text" value="${escapeHtml(s.cta_text || "Подробнее ↗")}" />
                      </div>
                    </div>
                    <div class="grid-3" style="gap:10px;margin-top:8px">
                      <div class="field" style="grid-column:span 2">
                        <label class="field-label">Описание</label>
                        <input class="input-box" data-sf="subtitle" value="${escapeHtml(s.subtitle || "")}" />
                      </div>
                      <div class="field">
                        <label class="field-label">Цвет акцента</label>
                        <input class="input-box" type="color" data-sf="accent" value="${escapeHtml(s.accent || "#38bdf8")}" style="height:38px;padding:4px" />
                      </div>
                    </div>
                    <div class="field" style="margin-top:8px">
                      <label class="field-label">Партнёрская ссылка (https://...)</label>
                      <input class="input-box" data-sf="url" value="${escapeHtml(s.url || "")}" placeholder="https://..." />
                    </div>
                  </div>
                `
                )
                .join("")}
            </div>

            <div style="margin-top:14px;display:flex;justify-content:flex-end">
              <button type="button" class="btn btn-primary" id="btn-adm-save-all">Сохранить локально</button>
            </div>
          </section>

          <!-- 4. SIGNED REMOTE CONFIG PUBLISH (LIVE FOR ALL USERS) -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Обновление для всех пользователей (Remote Config · Ed25519)</h2>
                <div class="card-caption">
                  Подписывает баннеры, цены и ссылки оплаты вашим приватным ключом Ed25519 и публикует в облако — все установленные GameEdit.exe автоматически обновятся при запуске
                </div>
              </div>
              <span class="tag-chip">Ревизия #${escapeHtml(dashboard.revision || 1)}</span>
            </div>

            <div class="field">
              <label class="field-label" for="adm-remote-url">URL удалённого конфига (https://...)</label>
              <input
                id="adm-remote-url"
                class="input-box"
                type="url"
                value="${escapeHtml(dashboard.remote_config_url || "")}"
                placeholder="Заполнится автоматически после публикации в GitHub Gist, либо укажите свой HTTPS URL"
              />
            </div>

            <div class="grid-2" style="gap:12px;margin-top:10px">
              <div class="field">
                <label class="field-label" for="adm-gh-token">
                  GitHub Token (право <code>gist</code>) ${dashboard.has_github_token ? "· <span style='color:var(--success)'>сохранён в DPAPI</span>" : ""}
                </label>
                <input
                  id="adm-gh-token"
                  class="input-box"
                  type="password"
                  placeholder="${dashboard.has_github_token ? "Токен уже сохранён (введите новый, чтобы заменить)" : "ghp_... или github_pat_..."}"
                  autocomplete="off"
                />
              </div>
              <div class="field">
                <label class="field-label" for="adm-gist-id">GitHub Gist ID (пусто = создать новый автоматически)</label>
                <input
                  id="adm-gist-id"
                  class="input-box"
                  type="text"
                  value="${escapeHtml(dashboard.gist_id || "")}"
                  placeholder="Создастся автоматически при первой публикации"
                />
              </div>
            </div>

            <div style="margin-top:14px;display:flex;gap:10px;flex-wrap:wrap;align-items:center">
              <button type="button" class="btn btn-pro" id="btn-adm-publish-gist" ${!dashboard.can_mint_keys ? "disabled" : ""}>
                ★ Опубликовать для всех (GitHub Gist)
              </button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-adm-export-signed" ${!dashboard.can_mint_keys ? "disabled" : ""}>
                Скачать подписанный JSON
              </button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-adm-test-sync">
                Проверить загрузку сейчас
              </button>
            </div>

            <div class="card-caption" style="margin-top:10px">
              После первой публикации пересоберите <code>GameEdit_Setup.exe</code> один раз через <code>build_setup.bat</code>, чтобы URL вшился в установщик — дальше все правки баннеров и цен будут прилетать пользователям автоматически без обновлений программы.
            </div>
          </section>
        </div>
      `;

      root.querySelector("#btn-adm-import-key")?.addEventListener("click", async () => {
        const seed = (root.querySelector("#adm-owner-seed")?.value || "").trim();
        if (!seed) {
          showToast("Вставьте 64-символьный приватный ключ Ed25519");
          return;
        }
        try {
          dashboard = await api.adminImportOwnerKey(seed);
          render();
          showToast("Приватный ключ владельца проверен и зашифрован (DPAPI)!");
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-adm-clear-key")?.addEventListener("click", async () => {
        try {
          dashboard = await api.adminClearOwnerKey();
          render();
          showToast("Приватный ключ владельца удалён с этого ПК");
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-adm-mint")?.addEventListener("click", async () => {
        const plan = root.querySelector("#adm-key-plan").value;
        const email = root.querySelector("#adm-key-email").value.trim();
        const count = parseInt(root.querySelector("#adm-key-count").value, 10) || 1;
        const daysRaw = root.querySelector("#adm-key-days").value.trim();
        const note = root.querySelector("#adm-key-note").value.trim();
        try {
          const res = await api.adminMintKeys({
            plan,
            email,
            count,
            days: daysRaw ? parseInt(daysRaw, 10) : null,
            note,
          });
          lastMinted = res.created || [];
          dashboard.issued_keys = res.issued_keys || [];
          render();
          showToast(`Сгенерировано PRO-ключей: ${lastMinted.length}`);
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-adm-copy-all")?.addEventListener("click", async () => {
        const text = lastMinted.map((x) => x.key).join("\n");
        await copyToClipboard(text);
        showToast("Все ключи скопированы");
      });

      root.querySelectorAll("[data-copy-key]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await copyToClipboard(btn.dataset.copyKey);
          showToast("Ключ скопирован в буфер обмена");
        });
      });

      root.querySelectorAll("[data-del-key]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const key = btn.dataset.delKey;
          try {
            const res = await api.adminDeleteIssuedKey(key);
            dashboard.issued_keys = res.issued_keys || [];
            lastMinted = lastMinted.filter((x) => x.key !== key);
            render();
            showToast("Ключ удалён из списка");
          } catch (err) {
            showToast(err.message);
          }
        });
      });

      root.querySelector("#btn-adm-clear-keys")?.addEventListener("click", async () => {
        try {
          const res = await api.adminClearIssuedKeys();
          dashboard.issued_keys = res.issued_keys || [];
          lastMinted = [];
          render();
          showToast("Список неиспользуемых ключей очищен");
        } catch (err) {
          showToast(err.message);
        }
      });

      async function saveAllConfig() {
        const updatedPlans = plans.map((orig) => {
          const row = root.querySelector(`[data-plan-row="${CSS.escape(orig.id)}"]`);
          if (!row) return orig;
          return {
            ...orig,
            name: row.querySelector('[data-pf="name"]').value.trim(),
            price: row.querySelector('[data-pf="price"]').value.trim(),
            badge: row.querySelector('[data-pf="badge"]').value.trim(),
            payment_url: row.querySelector('[data-pf="payment_url"]').value.trim(),
            description: row.querySelector('[data-pf="description"]').value.trim(),
          };
        });

        const updatedSlots = slots.map((orig) => {
          const row = root.querySelector(`[data-slot-row="${CSS.escape(orig.id)}"]`);
          if (!row) return orig;
          return {
            ...orig,
            enabled: row.querySelector('[data-sf="enabled"]').checked,
            badge: row.querySelector('[data-sf="badge"]').value.trim(),
            title: row.querySelector('[data-sf="title"]').value.trim(),
            subtitle: row.querySelector('[data-sf="subtitle"]').value.trim(),
            cta_text: row.querySelector('[data-sf="cta_text"]').value.trim(),
            accent: row.querySelector('[data-sf="accent"]').value,
            url: row.querySelector('[data-sf="url"]').value.trim(),
          };
        });

        const hideAdsForPro = Boolean(root.querySelector("#adm-hide-ads-pro")?.checked);
        const gameWatcherProOnly = Boolean(root.querySelector("#adm-gw-pro-only")?.checked);
        const remoteConfigUrl = (root.querySelector("#adm-remote-url")?.value || "").trim();

        try {
          const res = await api.adminSaveConfig({
            hide_ads_for_pro: hideAdsForPro,
            game_watcher_pro_only: gameWatcherProOnly,
            remote_config_url: remoteConfigUrl,
            plans: updatedPlans,
            ad_slots: updatedSlots,
          });
          dashboard = res.dashboard;
          if (res.bundle) {
            syncProBundle(store, res.bundle);
          }
          render();
          showToast("Тарифы, ссылки оплаты и рекламные баннеры сохранены!");
          return true;
        } catch (err) {
          showToast(err.message);
          return false;
        }
      }

      root.querySelector("#btn-adm-save-plans")?.addEventListener("click", saveAllConfig);
      root.querySelector("#btn-adm-save-all")?.addEventListener("click", saveAllConfig);

      root.querySelector("#btn-adm-publish-gist")?.addEventListener("click", async () => {
        const pubBtn = root.querySelector("#btn-adm-publish-gist");
        const ghToken = (root.querySelector("#adm-gh-token")?.value || "").trim();
        const gistId = (root.querySelector("#adm-gist-id")?.value || "").trim();
        pubBtn.disabled = true;
        pubBtn.textContent = "Подпись и публикация...";
        try {
          const savedOk = await saveAllConfig();
          if (!savedOk) return;
          const res = await api.adminPublishGist({ github_token: ghToken, gist_id: gistId });
          dashboard = res.dashboard;
          if (res.bundle) {
            syncProBundle(store, res.bundle);
          }
          render();
          showToast(`Опубликовано для всех! Ревизия #${res.revision}`);
        } catch (err) {
          showToast(err.message);
          render();
        }
      });

      root.querySelector("#btn-adm-export-signed")?.addEventListener("click", async () => {
        try {
          const savedOk = await saveAllConfig();
          if (!savedOk) return;
          const exp = await api.adminExportSignedConfig();
          const saved = await api.saveTextFile(exp.filename, exp.content);
          if (saved.saved) {
            showToast(`Подписанный конфиг сохранён: ${saved.path}`);
          }
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-adm-test-sync")?.addEventListener("click", async () => {
        try {
          const res = await api.syncRemoteConfig();
          if (res.error) {
            showToast(`Ошибка синхронизации: ${res.error}`);
            return;
          }
          if (!res.configured) {
            showToast("Сначала укажите URL удалённого конфига или опубликуйте в Gist");
            return;
          }
          if (res.bundle) {
            syncProBundle(store, res.bundle);
          }
          await loadDashboard();
          showToast(`Подпись Ed25519 проверена! Актуальная ревизия #${res.revision}`);
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    render();
    loadDashboard();
  };
}
