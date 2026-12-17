/** Settings module: 1-Click Google Sign-In and 6 Visual Themes. */

import { api } from "../bridge.js";
import { openProUpgradeModal, proBadgeHtml, syncProBundle } from "../pro-ui.js";
import {
  GOOGLE_G_SVG,
  THEMES,
  getInitials,
  getThemeById,
} from "../theme.js";
import { escapeHtml, renderSectionHero, showToast } from "../ui-helpers.js";

const GOOGLE_VERIFIED_SVG = `
<svg viewBox="0 0 20 20" width="14" height="14" fill="currentColor" aria-hidden="true">
  <path fill-rule="evenodd" d="M10 18a8 8 0 1 0 0-16 8 8 0 0 0 0 16zm3.707-9.293a1 1 0 0 0-1.414-1.414L9 10.586 7.707 9.293a1 1 0 0 0-1.414 1.414l2 2a1 1 0 0 0 1.414 0l4-4z" clip-rule="evenodd"/>
</svg>`;

export function createSettingsView(store) {
  function syncBundle(bundle) {
    syncProBundle(store, bundle);
  }

  return function mountSettings(root, { actionsEl, params }) {
    let pollTimer = null;
    let authPending = false;
    let pendingAuthUrl = "";
    let mounted = true;

    function stopPolling() {
      if (pollTimer !== null) {
        clearInterval(pollTimer);
        pollTimer = null;
      }
    }

    function updateTopbarActions() {
      const googleAccounts = store.accounts || [];
      actionsEl.innerHTML = `
        <button type="button" class="btn btn-google btn-sm" id="btn-top-google-signin" ${authPending ? "disabled" : ""}>
          <span class="btn-google-icon">${GOOGLE_G_SVG}</span>
          <span>${googleAccounts.length > 0 ? "Добавить аккаунт Google" : "Войти через Google"}</span>
        </button>
      `;

      actionsEl.querySelector("#btn-top-google-signin")?.addEventListener("click", () => {
        beginGoogleSignIn();
      });
    }

    function startPolling() {
      stopPolling();
      pollTimer = setInterval(async () => {
        if (!mounted) {
          stopPolling();
          return;
        }
        try {
          const st = await api.getGoogleAuthStatus();
          if (!mounted) return;
          if (st.status === "pending") {
            return;
          }
          stopPolling();
          authPending = false;
          pendingAuthUrl = "";

          if (st.status === "completed") {
            if (st.bundle) {
              syncBundle(st.bundle);
            }
            const name = st.profile?.name || store.activeAccount?.name || "Google";
            showToast(`Вы вошли как ${name}`);
            render();
          } else if (st.status === "error") {
            showToast(st.error || "Не удалось выполнить вход через Google");
            render();
          } else if (st.status === "cancelled") {
            showToast("Вход через Google отменён");
            render();
          } else {
            render();
          }
        } catch (err) {
          stopPolling();
          authPending = false;
          pendingAuthUrl = "";
          if (mounted) {
            showToast(err.message);
            render();
          }
        }
      }, 650);
    }

    async function beginGoogleSignIn() {
      if (authPending) return;
      try {
        const res = await api.startGoogleAuth();
        authPending = true;
        pendingAuthUrl = res.auth_url || "";
        render();
        startPolling();
        showToast("Выберите аккаунт Google в открывшемся окне браузера");
      } catch (err) {
        authPending = false;
        pendingAuthUrl = "";
        showToast(err.message);
        render();
      }
    }

    function renderAvatar(acc) {
      const pic = acc.picture_data || acc.picture || "";
      if (pic) {
        return `
          <div class="account-card-avatar is-photo">
            <img src="${escapeHtml(pic)}" alt="${escapeHtml(acc.name)}" referrerpolicy="no-referrer" />
            <span class="account-google-badge" title="Аккаунт Google">${GOOGLE_G_SVG}</span>
          </div>
        `;
      }
      return `
        <div class="account-card-avatar" style="background:linear-gradient(135deg, ${escapeHtml(acc.avatar_color || "#38bdf8")}, var(--accent-secondary))">
          ${escapeHtml(getInitials(acc.name))}
          <span class="account-google-badge" title="Аккаунт Google">${GOOGLE_G_SVG}</span>
        </div>
      `;
    }

    function renderGoogleSection(googleAccounts) {
      if (authPending) {
        return `
          <div class="google-pending-box">
            <div class="google-spinner" aria-hidden="true"></div>
            <div class="google-pending-text">
              <div class="google-pending-title">Выберите аккаунт Google в браузере...</div>
              <div class="card-caption">
                Мы открыли страницу входа Google в вашем браузере. После выбора аккаунта GameEdit войдёт автоматически.
              </div>
            </div>
            <div class="google-pending-actions">
              ${
                pendingAuthUrl
                  ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-reopen-google">Открыть браузер снова</button>`
                  : ""
              }
              <button type="button" class="btn btn-danger-ghost btn-sm" id="btn-cancel-google">Отмена</button>
            </div>
          </div>
        `;
      }

      if (googleAccounts.length === 0) {
        return `
          <div class="google-auth-hero">
            <div class="google-auth-hero-copy">
              <h3 class="google-auth-title">Войдите через аккаунт Google</h3>
              <p class="google-auth-desc">
                Нажмите кнопку ниже — откроется ваш браузер, где вы сможете выбрать нужный аккаунт Google.
                Все ваши профили сенсы, сохранённые прицелы, история и тема оформления сохранятся для выбранного аккаунта.
              </p>

              <div class="google-auth-cta-row">
                <button type="button" class="btn btn-google" id="btn-hero-google-signin">
                  <span class="btn-google-icon">${GOOGLE_G_SVG}</span>
                  <span>Войти через Google</span>
                </button>
              </div>
            </div>
          </div>
        `;
      }

      return `
        <div class="accounts-grid">
          ${googleAccounts
            .map(
              (acc) => `
              <article class="account-card ${acc.is_active ? "active" : ""}">
                <div class="account-card-head">
                  ${renderAvatar(acc)}
                  <div style="min-width:0;flex:1">
                    <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
                      <strong class="account-card-name">${escapeHtml(acc.name)}</strong>
                      ${acc.is_active ? `<span class="tag-chip">Активен</span>` : ""}
                      ${
                        acc.email_verified
                          ? `<span class="verified-chip" title="Подтверждённый аккаунт Google">${GOOGLE_VERIFIED_SVG} Google</span>`
                          : ""
                      }
                    </div>
                    <div class="account-card-email" title="${escapeHtml(acc.email)}">
                      ${escapeHtml(acc.email)}
                    </div>
                    <div class="card-caption" style="margin-top:2px">
                      Тема: ${escapeHtml(getThemeById(acc.theme).name)}
                    </div>
                  </div>
                </div>

                <div class="account-card-stats">
                  <span class="tag-chip muted">Профилей: ${acc.presets_count ?? 0}</span>
                  <span class="tag-chip muted">Прицелов: ${acc.crosshairs_count ?? 0}</span>
                  <span class="tag-chip muted">Истории: ${acc.history_count ?? 0}</span>
                </div>

                <div class="account-card-actions">
                  <div style="display:flex;gap:6px;flex-wrap:wrap">
                    ${
                      acc.is_active
                        ? `<button type="button" class="btn btn-ghost btn-sm" data-refresh-google="${escapeHtml(acc.id)}">Обновить профиль</button>`
                        : `<button type="button" class="btn btn-primary btn-sm" data-switch-acc="${escapeHtml(acc.id)}">Переключить</button>`
                    }
                  </div>
                  <button type="button" class="btn btn-danger-ghost btn-sm" data-signout-google="${escapeHtml(acc.id)}">Выйти</button>
                </div>
              </article>
            `
            )
            .join("")}
        </div>
      `;
    }

    function render() {
      const active = store.activeAccount || {
        id: "guest",
        name: "Гость",
        email: "",
        is_google: false,
        is_guest: true,
        theme: "cyber_cyan",
      };
      const googleAccounts = store.accounts || [];
      const currentTheme = getThemeById(active.theme);

      updateTopbarActions();

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/settings.svg",
            eyebrow: "Аккаунт · Персонализация",
            title: "Настройки GameEdit",
            description:
              "Войдите через аккаунт Google, чтобы хранить свои профили сенсы и коллекцию прицелов, а также выбирайте тему оформления.",
            chips: [
              active.is_google ? `Аккаунт: ${active.email || active.name}` : "Вход не выполнен",
              `Тема: ${currentTheme.name}`,
            ],
          })}

          <!-- 1. GOOGLE ACCOUNT -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Аккаунт Google</h2>
                <div class="card-caption">
                  У каждого аккаунта собственные профили сенсы, сохранённые прицелы, история конвертаций и тема
                </div>
              </div>
              ${
                googleAccounts.length > 0
                  ? `
                    <button type="button" class="btn btn-google btn-sm" id="btn-card-google-signin" ${authPending ? "disabled" : ""}>
                      <span class="btn-google-icon">${GOOGLE_G_SVG}</span>
                      <span>+ Добавить аккаунт</span>
                    </button>
                  `
                  : ""
              }
            </div>

            ${renderGoogleSection(googleAccounts)}
          </section>

          <!-- 2. PRO SUBSCRIPTION -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Подписка GameEdit ${proBadgeHtml()}</h2>
                <div class="card-caption">
                  Авто-оптимизация 14 игр, каталог 18 про-прицелов, Windows Tweaks, безлимит профилей и без рекламы
                </div>
              </div>
              ${
                store.license?.is_pro
                  ? `<span class="tag-chip">${escapeHtml(store.license.plan_label || "PRO")}</span>`
                  : `<button type="button" class="btn btn-pro btn-sm" id="btn-settings-open-pro">★ Перейти на PRO</button>`
              }
            </div>

            ${
              store.license?.is_pro
                ? `
                <div class="pro-status-card">
                  <div style="display:flex;flex-direction:column;gap:5px">
                    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                      <span class="status-dot ok"></span>
                      <strong style="font-size:15px">GameEdit ${escapeHtml(store.license.plan_label || "PRO")} активен</strong>
                      <span class="tag-chip muted">${escapeHtml(store.license.license_id || "LIC-PRO")}</span>
                    </div>
                    <div class="card-caption">
                      ${
                        store.license.is_lifetime
                          ? "Пожизненная лицензия — все PRO-функции открыты навсегда."
                          : `Активна · осталось дней: ${escapeHtml(store.license.days_left ?? 0)}`
                      }
                      ${store.license.bound_email ? ` · Привязана к ${escapeHtml(store.license.bound_email)}` : ""}
                    </div>
                    ${
                      store.license.key_preview
                        ? `<div class="card-caption" style="font-family:var(--font-mono)">Ключ: ${escapeHtml(store.license.key_preview)}</div>`
                        : ""
                    }
                  </div>
                  <button type="button" class="btn btn-danger-ghost btn-sm" id="btn-settings-deactivate-pro">Деактивировать ключ</button>
                </div>
                `
                : `
                <div class="pro-status-card is-free">
                  <div style="flex:1;min-width:240px;display:flex;flex-direction:column;gap:8px">
                    <div style="font-weight:700;font-size:14.5px">Текущий тариф: Free</div>
                    <div class="card-caption">
                      Бесплатно: Конвертер сенсы, бинды 14 игр, редактор прицелов, до ${store.license?.limits?.free_max_presets ?? 3} профилей и до ${store.license?.limits?.free_max_crosshairs ?? 3} прицелов.
                    </div>
                    ${
                      store.license?.error
                        ? `<div class="card-caption" style="color:var(--warning)">${escapeHtml(store.license.error)}</div>`
                        : ""
                    }
                    <div class="pro-key-row" style="margin-top:4px">
                      <input
                        id="settings-pro-key"
                        class="input-box"
                        type="text"
                        placeholder="Вставьте ключ GEPRO-..."
                        autocomplete="off"
                        spellcheck="false"
                      />
                      <button type="button" class="btn btn-primary btn-sm" id="btn-settings-activate-pro">Активировать</button>
                    </div>
                  </div>
                </div>
                `
            }
          </section>

          <!-- 3. THEMES -->
          <section class="card">
            <div class="card-header">
              <div>
                <h2 class="card-title">Темы оформления</h2>
                <div class="card-caption">Мгновенно меняет палитру, неоновые акценты и стиль всего интерфейса</div>
              </div>
              <span class="tag-chip">${escapeHtml(currentTheme.name)}</span>
            </div>

            <div class="theme-grid">
              ${THEMES.map(
                (t) => `
                <button type="button" class="theme-card ${t.id === active.theme ? "active" : ""}" data-select-theme="${escapeHtml(t.id)}">
                  <div class="theme-preview" style="background:${t.bg}">
                    <div class="theme-preview-side" style="background:${t.side}">
                      <span style="height:6px;border-radius:3px;background:${t.accent}"></span>
                      <span style="height:5px;border-radius:3px;background:rgba(148,163,184,0.28)"></span>
                      <span style="height:5px;border-radius:3px;background:rgba(148,163,184,0.2)"></span>
                    </div>
                    <div class="theme-preview-main" style="background:${t.surface}">
                      <div class="theme-preview-bar" style="background:linear-gradient(90deg, ${t.accent}, ${t.accent2})"></div>
                      <div class="theme-preview-dots">
                        <span class="theme-preview-dot" style="background:${t.accent}"></span>
                        <span class="theme-preview-dot" style="background:${t.accent2}"></span>
                      </div>
                    </div>
                  </div>
                  <div class="theme-card-meta">
                    <div>
                      <div class="theme-card-name">${escapeHtml(t.name)}</div>
                      <div class="theme-card-sub">${escapeHtml(t.subtitle)}</div>
                    </div>
                    ${t.id === active.theme ? `<span class="tag-chip">Выбрана</span>` : ""}
                  </div>
                </button>`
              ).join("")}
            </div>
          </section>
        </div>
      `;

      root.querySelector("#btn-hero-google-signin")?.addEventListener("click", () => beginGoogleSignIn());
      root.querySelector("#btn-card-google-signin")?.addEventListener("click", () => beginGoogleSignIn());

      root.querySelector("#btn-settings-open-pro")?.addEventListener("click", () => {
        openProUpgradeModal(store, { onActivated: () => render() });
      });

      root.querySelector("#btn-settings-activate-pro")?.addEventListener("click", async () => {
        const input = root.querySelector("#settings-pro-key");
        const key = input?.value?.trim() || "";
        if (!key) {
          showToast("Введите лицензионный ключ GEPRO-...");
          return;
        }
        try {
          const bundle = await api.activateLicense(key);
          syncBundle(bundle);
          render();
          showToast(`GameEdit ${bundle.license?.plan_label || "PRO"} активирован!`);
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-settings-deactivate-pro")?.addEventListener("click", async () => {
        try {
          const bundle = await api.deactivateLicense();
          syncBundle(bundle);
          render();
          showToast("Лицензионный ключ деактивирован");
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-reopen-google")?.addEventListener("click", async () => {
        if (!pendingAuthUrl) return;
        try {
          await api.openGoogleUrl(pendingAuthUrl);
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-cancel-google")?.addEventListener("click", async () => {
        stopPolling();
        authPending = false;
        pendingAuthUrl = "";
        try {
          await api.cancelGoogleAuth();
        } catch {
          // ignore
        }
        render();
        showToast("Вход через Google отменён");
      });

      root.querySelectorAll("[data-switch-acc]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            const bundle = await api.switchAccount(btn.dataset.switchAcc);
            syncBundle(bundle);
            render();
            showToast(`Активный аккаунт: ${bundle.active_account.name}`);
          } catch (err) {
            showToast(err.message);
          }
        });
      });

      root.querySelectorAll("[data-refresh-google]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          btn.disabled = true;
          try {
            const bundle = await api.refreshGoogleAccount(btn.dataset.refreshGoogle);
            syncBundle(bundle);
            render();
            showToast("Профиль Google обновлён");
          } catch (err) {
            btn.disabled = false;
            showToast(err.message);
          }
        });
      });

      root.querySelectorAll("[data-signout-google]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const target = (store.accounts || []).find((a) => a.id === btn.dataset.signoutGoogle);
          try {
            const bundle = await api.signOutGoogleAccount(btn.dataset.signoutGoogle);
            syncBundle(bundle);
            render();
            showToast(`Вы вышли из аккаунта ${target?.email || target?.name || "Google"}`);
          } catch (err) {
            showToast(err.message);
          }
        });
      });

      root.querySelectorAll("[data-select-theme]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const themeId = btn.dataset.selectTheme;
          try {
            const bundle = await api.updateAccount({ theme: themeId });
            syncBundle(bundle);
            render();
            showToast(`Тема «${getThemeById(themeId).name}» применена`);
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    }

    // Resume pending auth if already in progress, or auto-start if clicked from sidebar "Войти через Google"
    api
      .getGoogleAuthStatus()
      .then((st) => {
        if (!mounted) return;
        if (st.status === "pending") {
          authPending = true;
          pendingAuthUrl = st.auth_url || "";
          render();
          startPolling();
        } else if (st.status === "completed" && st.bundle) {
          syncBundle(st.bundle);
          render();
        } else if (params?.autoSignIn && (store.accounts || []).length === 0) {
          beginGoogleSignIn();
        }
      })
      .catch(() => {});

    render();

    return () => {
      mounted = false;
      stopPolling();
    };
  };
}
