/** Curated GameEdit Themes, Brand Logo Catalogue, and Live Appearance Applier. */

export const THEMES = [
  {
    id: "cyber_cyan",
    name: "Cyber Cyan",
    subtitle: "Глубокий обсидиан + неон-циан",
    bg: "#070a12",
    side: "#0a0f1c",
    surface: "#111827",
    accent: "#38bdf8",
    accent2: "#818cf8",
  },
  {
    id: "crimson_esports",
    name: "Crimson Esports",
    subtitle: "Карбон + киберспортивный красный",
    bg: "#0d070a",
    side: "#130a0f",
    surface: "#1b1016",
    accent: "#fb3b5c",
    accent2: "#f97316",
  },
  {
    id: "hyper_violet",
    name: "Hyper Violet",
    subtitle: "Ночной ультрафиолет + маджента",
    bg: "#080614",
    side: "#0e0a21",
    surface: "#15102c",
    accent: "#c084fc",
    accent2: "#ec4899",
  },
  {
    id: "emerald_tactical",
    name: "Emerald Tactical",
    subtitle: "Тактический тёмный + изумруд",
    bg: "#050c0a",
    side: "#081310",
    surface: "#0e1c17",
    accent: "#34d399",
    accent2: "#06b6d4",
  },
  {
    id: "solar_amber",
    name: "Solar Amber",
    subtitle: "Матовый графит + золото CS2",
    bg: "#0c0a07",
    side: "#130f0a",
    surface: "#1b160f",
    accent: "#fbbf24",
    accent2: "#ea580c",
  },
  {
    id: "arctic_frost",
    name: "Arctic Frost",
    subtitle: "Светлая кристаллическая тема",
    bg: "#edf2f9",
    side: "#ffffff",
    surface: "#f3f7fd",
    accent: "#0284c7",
    accent2: "#4f46e5",
  },
];

export const APP_ICON_SRC = "assets/logos/logo_reticle.svg";

export const AVATAR_COLORS = [
  "#38bdf8",
  "#818cf8",
  "#f43f5e",
  "#f97316",
  "#22c55e",
  "#a855f7",
  "#eab308",
  "#06b6d4",
];

export function getThemeById(themeId) {
  return THEMES.find((t) => t.id === themeId) || THEMES[0];
}

export const GOOGLE_G_SVG = `
<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
  <path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58v3h3.86c2.26-2.09 3.56-5.17 3.56-8.82z"/>
  <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96H1.29v3.09C3.26 21.3 7.31 24 12 24z"/>
  <path fill="#FBBC05" d="M5.27 14.29c-.25-.72-.38-1.49-.38-2.29s.14-1.57.38-2.29V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.98-3.09z"/>
  <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.98 3.09c.95-2.85 3.6-4.96 6.73-4.96z"/>
</svg>`;

export function getInitials(name) {
  const clean = String(name || "G").trim();
  const parts = clean.split(/\s+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

export function applyAppearance(account) {
  if (!account) return;
  const theme = getThemeById(account.theme);

  document.documentElement.setAttribute("data-theme", theme.id);

  const logoImg = document.getElementById("brand-logo-img");
  if (logoImg) {
    logoImg.src = APP_ICON_SRC;
    logoImg.alt = "GameEdit";
  }

  const avatarEl = document.getElementById("sidebar-account-avatar");
  const nameEl = document.getElementById("sidebar-account-name");
  const tagEl = document.getElementById("sidebar-account-tag");
  const isGoogle = Boolean(account.is_google);

  if (avatarEl) {
    const pic = account.picture_data || account.picture || "";
    avatarEl.innerHTML = "";
    avatarEl.classList.toggle("is-photo", isGoogle && Boolean(pic));
    avatarEl.classList.toggle("is-google-guest", !isGoogle);
    if (isGoogle && pic) {
      avatarEl.style.background = "transparent";
      const img = document.createElement("img");
      img.src = pic;
      img.alt = account.name || "Google";
      img.referrerPolicy = "no-referrer";
      img.onerror = () => {
        avatarEl.classList.remove("is-photo");
        avatarEl.style.background = `linear-gradient(135deg, ${account.avatar_color || "#38bdf8"}, var(--accent-secondary))`;
        avatarEl.textContent = getInitials(account.name);
      };
      avatarEl.appendChild(img);
    } else if (isGoogle) {
      avatarEl.style.background = `linear-gradient(135deg, ${account.avatar_color || "#38bdf8"}, var(--accent-secondary))`;
      avatarEl.textContent = getInitials(account.name);
    } else {
      avatarEl.style.background = "#ffffff";
      avatarEl.innerHTML = GOOGLE_G_SVG;
    }
  }

  if (nameEl) {
    nameEl.textContent = isGoogle ? account.name || "Google User" : "Войти через Google";
  }
  if (tagEl) {
    tagEl.textContent = isGoogle ? account.email || "Google" : "Вход / Регистрация";
    tagEl.classList.toggle("is-email", isGoogle);
  }
}
