/** Curated GameEdit Themes, Full Custom Theme Engine, and Live Appearance Applier. */

export const THEMES = [
  {
    id: "cyber_cyan",
    name: "Cyber Cyan",
    subtitle: "Глубокий обсидиан + неон-циан",
    bg: "#070a12",
    side: "#0a0f1c",
    surface: "#111827",
    input: "#0b1120",
    accent: "#38bdf8",
    accent2: "#818cf8",
    textPrimary: "#f8fafc",
    textSecondary: "#94a3b8",
    borderColor: "#94a3b8",
    bannerBg1: "#09111f",
    bannerBg2: "#171232",
  },
  {
    id: "obsidian_dark",
    name: "Obsidian Dark",
    subtitle: "Чистая тёмная OLED-тема без оттенков",
    bg: "#060608",
    side: "#0b0b0e",
    surface: "#121216",
    input: "#0d0d11",
    accent: "#e4e4e7",
    accent2: "#71717a",
    textPrimary: "#fafafa",
    textSecondary: "#a1a1aa",
    borderColor: "#ffffff",
    bannerBg1: "#09090b",
    bannerBg2: "#1c1c22",
  },
  {
    id: "crimson_esports",
    name: "Crimson Esports",
    subtitle: "Карбон + киберспортивный красный",
    bg: "#0d070a",
    side: "#130a0f",
    surface: "#1b1016",
    input: "#130b10",
    accent: "#fb3b5c",
    accent2: "#f97316",
    textPrimary: "#fff5f7",
    textSecondary: "#c4a4ae",
    borderColor: "#f43f5e",
    bannerBg1: "#12080d",
    bannerBg2: "#2a1410",
  },
  {
    id: "hyper_violet",
    name: "Hyper Violet",
    subtitle: "Ночной ультрафиолет + маджента",
    bg: "#080614",
    side: "#0e0a21",
    surface: "#15102c",
    input: "#0e0a1f",
    accent: "#c084fc",
    accent2: "#ec4899",
    textPrimary: "#faf5ff",
    textSecondary: "#b7a8d4",
    borderColor: "#a855f7",
    bannerBg1: "#0b071b",
    bannerBg2: "#28102d",
  },
  {
    id: "emerald_tactical",
    name: "Emerald Tactical",
    subtitle: "Тактический тёмный + изумруд",
    bg: "#050c0a",
    side: "#081310",
    surface: "#0e1c17",
    input: "#091410",
    accent: "#34d399",
    accent2: "#06b6d4",
    textPrimary: "#ecfdf5",
    textSecondary: "#98bfb2",
    borderColor: "#10b981",
    bannerBg1: "#06120e",
    bannerBg2: "#0a2029",
  },
  {
    id: "solar_amber",
    name: "Solar Amber",
    subtitle: "Матовый графит + золото CS2",
    bg: "#0c0a07",
    side: "#130f0a",
    surface: "#1b160f",
    input: "#120e09",
    accent: "#fbbf24",
    accent2: "#ea580c",
    textPrimary: "#fffbeb",
    textSecondary: "#c7b59a",
    borderColor: "#f59e0b",
    bannerBg1: "#120d07",
    bannerBg2: "#2a170c",
  },
  {
    id: "arctic_frost",
    name: "Arctic Frost",
    subtitle: "Светлая кристаллическая тема",
    bg: "#edf2f9",
    side: "#ffffff",
    surface: "#ffffff",
    input: "#f1f5fb",
    accent: "#0284c7",
    accent2: "#4f46e5",
    textPrimary: "#0f172a",
    textSecondary: "#475569",
    borderColor: "#0f172a",
    bannerBg1: "#f8fbff",
    bannerBg2: "#e7e8fb",
  },
];

export const FONT_PRESETS = {
  system: {
    id: "system",
    label: "Системный (Segoe UI)",
    stack: '"Segoe UI Variable", "Segoe UI", system-ui, -apple-system, sans-serif',
  },
  geometric: {
    id: "geometric",
    label: "Геометрический",
    stack: '"Bahnschrift", "Inter", "Segoe UI", system-ui, sans-serif',
  },
  mono: {
    id: "mono",
    label: "Кибер-моно (HUD)",
    stack: '"Cascadia Code", "Consolas", ui-monospace, monospace',
  },
};

export const DEFAULT_CUSTOM_THEME = {
  name: "Моя тема",
  bg_app: "#090a0f",
  bg_sidebar: "#0e1017",
  bg_surface: "#151822",
  bg_input: "#0f121a",
  accent: "#38bdf8",
  accent_secondary: "#818cf8",
  text_primary: "#f8fafc",
  text_secondary: "#94a3b8",
  border_color: "#94a3b8",
  banner_auto: true,
  banner_bg_1: "#0b1120",
  banner_bg_2: "#172033",
  banner_art_opacity: 95,
  glow_intensity: 100,
  border_strength: 100,
  radius: 18,
  font_preset: "system",
};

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

// --- Color Math Helpers ---

export function normalizeHex(hex, fallback = "#000000") {
  const s = String(hex || "").trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(s)) return s;
  if (/^#[0-9a-f]{3}$/.test(s)) {
    return `#${s[1]}${s[1]}${s[2]}${s[2]}${s[3]}${s[3]}`;
  }
  return fallback;
}

export function hexToRgb(hex) {
  const clean = normalizeHex(hex, "#000000").slice(1);
  return {
    r: parseInt(clean.slice(0, 2), 16),
    g: parseInt(clean.slice(2, 4), 16),
    b: parseInt(clean.slice(4, 6), 16),
  };
}

export function rgbToHex(r, g, b) {
  const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
  return (
    "#" +
    [clamp(r), clamp(g), clamp(b)]
      .map((n) => n.toString(16).padStart(2, "0"))
      .join("")
  );
}

export function mixHex(hexA, hexB, weightB = 0.5) {
  const a = hexToRgb(hexA);
  const b = hexToRgb(hexB);
  const w = Math.max(0, Math.min(1, Number(weightB) || 0));
  return rgbToHex(
    a.r + (b.r - a.r) * w,
    a.g + (b.g - a.g) * w,
    a.b + (b.b - a.b) * w
  );
}

export function rgbaStr(hex, alpha) {
  const { r, g, b } = hexToRgb(hex);
  const a = Math.max(0, Math.min(1, Number(alpha) || 0));
  return `rgba(${r}, ${g}, ${b}, ${a.toFixed(3).replace(/0+$/, "").replace(/\.$/, "")})`;
}

export function relativeLuminance(hex) {
  const { r, g, b } = hexToRgb(hex);
  const ch = [r, g, b].map((v) => {
    const s = v / 255;
    return s <= 0.03928 ? s / 12.92 : Math.pow((s + 0.055) / 1.055, 2.4);
  });
  return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
}

export function isLightColor(hex) {
  return relativeLuminance(hex) > 0.42;
}

export function hslToHex(h, s, l) {
  const hh = ((h % 360) + 360) % 360;
  const ss = Math.max(0, Math.min(100, s)) / 100;
  const ll = Math.max(0, Math.min(100, l)) / 100;
  const c = (1 - Math.abs(2 * ll - 1)) * ss;
  const x = c * (1 - Math.abs(((hh / 60) % 2) - 1));
  const m = ll - c / 2;
  let r = 0, g = 0, b = 0;
  if (hh < 60) [r, g, b] = [c, x, 0];
  else if (hh < 120) [r, g, b] = [x, c, 0];
  else if (hh < 180) [r, g, b] = [0, c, x];
  else if (hh < 240) [r, g, b] = [0, x, c];
  else if (hh < 300) [r, g, b] = [x, 0, c];
  else [r, g, b] = [c, 0, x];
  return rgbToHex((r + m) * 255, (g + m) * 255, (b + m) * 255);
}

// --- Custom Theme Normalization, Presets & Sharing ---

export function sanitizeCustomTheme(raw) {
  const src = raw && typeof raw === "object" ? raw : {};
  const base = DEFAULT_CUSTOM_THEME;
  const clamp = (v, lo, hi, fb) => {
    const n = Number(v);
    if (!Number.isFinite(n)) return fb;
    return Math.max(lo, Math.min(hi, Math.round(n)));
  };
  const font = FONT_PRESETS[src.font_preset] ? src.font_preset : "system";
  const name = String(src.name || base.name).trim().slice(0, 32) || base.name;
  return {
    name,
    bg_app: normalizeHex(src.bg_app, base.bg_app),
    bg_sidebar: normalizeHex(src.bg_sidebar, base.bg_sidebar),
    bg_surface: normalizeHex(src.bg_surface, base.bg_surface),
    bg_input: normalizeHex(src.bg_input, base.bg_input),
    accent: normalizeHex(src.accent, base.accent),
    accent_secondary: normalizeHex(src.accent_secondary, base.accent_secondary),
    text_primary: normalizeHex(src.text_primary, base.text_primary),
    text_secondary: normalizeHex(src.text_secondary, base.text_secondary),
    border_color: normalizeHex(src.border_color, base.border_color),
    banner_auto: src.banner_auto === undefined ? true : Boolean(src.banner_auto),
    banner_bg_1: normalizeHex(src.banner_bg_1, base.banner_bg_1),
    banner_bg_2: normalizeHex(src.banner_bg_2, base.banner_bg_2),
    banner_art_opacity: clamp(src.banner_art_opacity, 0, 100, base.banner_art_opacity),
    glow_intensity: clamp(src.glow_intensity, 0, 150, base.glow_intensity),
    border_strength: clamp(src.border_strength, 40, 220, base.border_strength),
    radius: clamp(src.radius, 4, 24, base.radius),
    font_preset: font,
  };
}

export function customThemeFromPreset(presetId) {
  const t = THEMES.find((x) => x.id === presetId) || THEMES[0];
  return sanitizeCustomTheme({
    name: `${t.name} Custom`,
    bg_app: t.bg,
    bg_sidebar: t.side,
    bg_surface: t.surface,
    bg_input: t.input,
    accent: t.accent,
    accent_secondary: t.accent2,
    text_primary: t.textPrimary,
    text_secondary: t.textSecondary,
    border_color: t.borderColor,
    banner_auto: true,
    banner_bg_1: t.bannerBg1,
    banner_bg_2: t.bannerBg2,
    banner_art_opacity: 95,
    glow_intensity: presetId === "obsidian_dark" ? 60 : 100,
    border_strength: 100,
    radius: 18,
    font_preset: "system",
  });
}

export function generateRandomCustomTheme({ light = false } = {}) {
  const hue = Math.floor(Math.random() * 360);
  const hue2 = (hue + 28 + Math.floor(Math.random() * 55)) % 360;
  if (light) {
    const bgApp = hslToHex(hue, 28, 95);
    const bgSide = "#ffffff";
    const bgSurf = "#ffffff";
    const bgInp = hslToHex(hue, 26, 97);
    const accent = hslToHex(hue, 78, 42);
    const accent2 = hslToHex(hue2, 74, 48);
    return sanitizeCustomTheme({
      name: "Светлый микс",
      bg_app: bgApp,
      bg_sidebar: bgSide,
      bg_surface: bgSurf,
      bg_input: bgInp,
      accent,
      accent_secondary: accent2,
      text_primary: "#0f172a",
      text_secondary: "#475569",
      border_color: "#0f172a",
      banner_auto: true,
      banner_bg_1: hslToHex(hue, 45, 97),
      banner_bg_2: hslToHex(hue2, 42, 93),
      banner_art_opacity: 90,
      glow_intensity: 85,
      border_strength: 100,
      radius: 18,
      font_preset: "system",
    });
  }
  const bgApp = hslToHex(hue, 26, 5);
  const bgSide = hslToHex(hue, 26, 8);
  const bgSurf = hslToHex(hue, 24, 12);
  const bgInp = hslToHex(hue, 25, 8);
  const accent = hslToHex(hue, 88, 62);
  const accent2 = hslToHex(hue2, 82, 60);
  return sanitizeCustomTheme({
    name: "Случайный стиль",
    bg_app: bgApp,
    bg_sidebar: bgSide,
    bg_surface: bgSurf,
    bg_input: bgInp,
    accent,
    accent_secondary: accent2,
    text_primary: "#f8fafc",
    text_secondary: hslToHex(hue, 18, 68),
    border_color: accent,
    banner_auto: true,
    banner_bg_1: hslToHex(hue, 32, 9),
    banner_bg_2: hslToHex(hue2, 34, 15),
    banner_art_opacity: 95,
    glow_intensity: 105,
    border_strength: 100,
    radius: 18,
    font_preset: "system",
  });
}

export function encodeCustomThemeCode(cfg) {
  const clean = sanitizeCustomTheme(cfg);
  const json = JSON.stringify(clean);
  const bytes = new TextEncoder().encode(json);
  let bin = "";
  bytes.forEach((b) => {
    bin += String.fromCharCode(b);
  });
  return `GETHEME-${btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "")}`;
}

export function decodeCustomThemeCode(rawText) {
  const text = String(rawText || "").trim();
  if (!text) throw new Error("Вставьте код темы GETHEME-... или JSON.");
  let parsed = null;
  if (text.startsWith("GETHEME-")) {
    const b64 = text.slice(8).replace(/-/g, "+").replace(/_/g, "/");
    const padded = b64 + "=".repeat((4 - (b64.length % 4)) % 4);
    const bin = atob(padded);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    parsed = JSON.parse(new TextDecoder().decode(bytes));
  } else {
    parsed = JSON.parse(text);
  }
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
    throw new Error("Неверный формат кода темы.");
  }
  return sanitizeCustomTheme(parsed);
}

// --- CSS Variable Computation for Custom Themes ---

export const CUSTOM_CSS_VAR_KEYS = [
  "--bg-app",
  "--bg-sidebar",
  "--bg-topbar",
  "--bg-surface",
  "--bg-surface-elevated",
  "--bg-input",
  "--bg-code",
  "--bg-dropdown",
  "--bg-hover",
  "--glass-highlight",
  "--border-subtle",
  "--border-strong",
  "--border-accent",
  "--text-primary",
  "--text-secondary",
  "--text-muted",
  "--btn-primary-text",
  "--accent",
  "--accent-strong",
  "--accent-secondary",
  "--accent-soft",
  "--accent-glow",
  "--glow-bg-1",
  "--glow-bg-2",
  "--banner-bg-1",
  "--banner-bg-2",
  "--banner-bg-3",
  "--banner-scrim-start",
  "--banner-scrim-mid",
  "--banner-scrim-end",
  "--banner-title",
  "--banner-title-shadow",
  "--banner-desc",
  "--banner-chip-bg",
  "--banner-chip-border",
  "--banner-chip-text",
  "--banner-panel-fill",
  "--banner-dot-core",
  "--banner-art-opacity",
  "--radius-sm",
  "--radius-md",
  "--radius-lg",
  "--shadow-card",
  "--shadow-dropdown",
  "--font-sans",
];

export function computeCustomThemeCssVars(rawCfg) {
  const c = sanitizeCustomTheme(rawCfg);
  const lightApp = isLightColor(c.bg_app);
  const lightSurface = isLightColor(c.bg_surface);
  const glow = c.glow_intensity / 100;
  const borderMul = c.border_strength / 100;

  const surfaceElevated = lightSurface
    ? mixHex(c.bg_surface, c.bg_app, 0.45)
    : mixHex(c.bg_surface, "#ffffff", 0.06);
  const dropdownBg = lightSurface
    ? c.bg_surface
    : mixHex(c.bg_surface, c.bg_app, 0.2);
  const codeBg = lightApp ? "#0f172a" : mixHex(c.bg_app, "#000000", 0.28);
  const accentStrong = isLightColor(c.accent)
    ? mixHex(c.accent, "#000000", 0.24)
    : mixHex(c.accent, "#000000", 0.18);
  const btnPrimaryText = isLightColor(c.accent) ? "#090b10" : "#ffffff";
  const textMuted = mixHex(c.text_secondary, c.bg_surface, 0.34);

  const bSubtleAlpha = Math.min(0.45, (lightApp ? 0.1 : 0.13) * borderMul);
  const bStrongAlpha = Math.min(0.75, (lightApp ? 0.2 : 0.26) * borderMul);
  const bAccentAlpha = Math.min(0.95, 0.48 * borderMul);

  // Banner palette (auto-harmonized or manual override)
  const bannerBg1 = c.banner_auto
    ? mixHex(c.bg_app, c.bg_surface, 0.35)
    : c.banner_bg_1;
  const bannerBg2 = c.banner_auto
    ? mixHex(c.bg_surface, c.accent, lightApp ? 0.12 : 0.14)
    : mixHex(c.banner_bg_1, c.banner_bg_2, 0.52);
  const bannerBg3 = c.banner_auto
    ? mixHex(c.bg_surface, c.accent_secondary, lightApp ? 0.14 : 0.18)
    : c.banner_bg_2;

  const lightBanner = isLightColor(bannerBg1);
  const scrimBase = lightBanner ? mixHex(bannerBg1, "#ffffff", 0.5) : mixHex(bannerBg1, "#000000", 0.35);

  const radiusLg = c.radius;
  const radiusMd = Math.max(4, Math.round(radiusLg * 0.67));
  const radiusSm = Math.max(3, Math.round(radiusLg * 0.44));
  const fontStack = (FONT_PRESETS[c.font_preset] || FONT_PRESETS.system).stack;

  return {
    "--bg-app": c.bg_app,
    "--bg-sidebar": c.bg_sidebar,
    "--bg-topbar": rgbaStr(c.bg_sidebar, lightApp ? 0.86 : 0.8),
    "--bg-surface": c.bg_surface,
    "--bg-surface-elevated": surfaceElevated,
    "--bg-input": c.bg_input,
    "--bg-code": codeBg,
    "--bg-dropdown": dropdownBg,
    "--bg-hover": lightApp ? "rgba(15, 23, 42, 0.055)" : "rgba(255, 255, 255, 0.055)",
    "--glass-highlight": lightApp ? "rgba(255, 255, 255, 0.88)" : "rgba(255, 255, 255, 0.06)",

    "--border-subtle": rgbaStr(c.border_color, bSubtleAlpha),
    "--border-strong": rgbaStr(c.border_color, bStrongAlpha),
    "--border-accent": rgbaStr(c.accent, bAccentAlpha),

    "--text-primary": c.text_primary,
    "--text-secondary": c.text_secondary,
    "--text-muted": textMuted,
    "--btn-primary-text": btnPrimaryText,

    "--accent": c.accent,
    "--accent-strong": accentStrong,
    "--accent-secondary": c.accent_secondary,
    "--accent-soft": rgbaStr(c.accent, lightApp ? 0.12 : 0.15),
    "--accent-glow": rgbaStr(c.accent, Math.min(0.65, 0.34 * glow)),
    "--glow-bg-1": rgbaStr(c.accent, Math.min(0.32, 0.14 * glow)),
    "--glow-bg-2": rgbaStr(c.accent_secondary, Math.min(0.28, 0.11 * glow)),

    "--banner-bg-1": bannerBg1,
    "--banner-bg-2": bannerBg2,
    "--banner-bg-3": bannerBg3,
    "--banner-scrim-start": rgbaStr(scrimBase, lightBanner ? 0.92 : 0.93),
    "--banner-scrim-mid": rgbaStr(scrimBase, lightBanner ? 0.7 : 0.7),
    "--banner-scrim-end": rgbaStr(scrimBase, lightBanner ? 0.14 : 0.18),
    "--banner-title": lightBanner ? "#0f172a" : "#ffffff",
    "--banner-title-shadow": lightBanner ? "none" : "0 2px 16px rgba(0, 0, 0, 0.62)",
    "--banner-desc": lightBanner ? "#334155" : mixHex(c.text_primary, c.text_secondary, 0.45),
    "--banner-chip-bg": lightBanner ? "rgba(255, 255, 255, 0.82)" : rgbaStr(bannerBg1, 0.78),
    "--banner-chip-border": lightBanner ? "rgba(15, 23, 42, 0.14)" : rgbaStr(c.accent, 0.28),
    "--banner-chip-text": lightBanner ? "#0f172a" : c.text_primary,
    "--banner-panel-fill": lightBanner ? "rgba(255, 255, 255, 0.88)" : rgbaStr(c.bg_surface, 0.86),
    "--banner-dot-core": lightBanner ? "#0f172a" : "#ffffff",
    "--banner-art-opacity": (c.banner_art_opacity / 100).toFixed(2),

    "--radius-sm": `${radiusSm}px`,
    "--radius-md": `${radiusMd}px`,
    "--radius-lg": `${radiusLg}px`,

    "--shadow-card": lightApp
      ? "0 8px 26px rgba(15, 23, 42, 0.08)"
      : "0 14px 36px rgba(0, 0, 0, 0.42)",
    "--shadow-dropdown": lightApp
      ? "0 18px 42px rgba(15, 23, 42, 0.14)"
      : "0 22px 48px rgba(0, 0, 0, 0.66)",
    "--font-sans": fontStack,
  };
}

export function clearCustomThemeVars() {
  const rootStyle = document.documentElement.style;
  for (const key of CUSTOM_CSS_VAR_KEYS) {
    rootStyle.removeProperty(key);
  }
}

export function applyCustomThemeVars(rawCfg) {
  const vars = computeCustomThemeCssVars(rawCfg);
  const rootStyle = document.documentElement.style;
  for (const [key, val] of Object.entries(vars)) {
    rootStyle.setProperty(key, val);
  }
}

export function previewThemeLive(themeId, customThemeCfg = null) {
  if (themeId === "custom") {
    const clean = sanitizeCustomTheme(customThemeCfg || DEFAULT_CUSTOM_THEME);
    document.documentElement.setAttribute("data-theme", "custom");
    document.documentElement.style.colorScheme = isLightColor(clean.bg_app) ? "light" : "dark";
    applyCustomThemeVars(clean);
  } else {
    clearCustomThemeVars();
    document.documentElement.style.removeProperty("color-scheme");
    const theme = THEMES.find((t) => t.id === themeId) || THEMES[0];
    document.documentElement.setAttribute("data-theme", theme.id);
  }
}

export function getThemeById(themeId, customThemeCfg = null) {
  if (themeId === "custom") {
    const c = sanitizeCustomTheme(customThemeCfg);
    return {
      id: "custom",
      name: c.name || "Своя тема",
      subtitle: "Настроена в конструкторе",
      bg: c.bg_app,
      side: c.bg_sidebar,
      surface: c.bg_surface,
      input: c.bg_input,
      accent: c.accent,
      accent2: c.accent_secondary,
    };
  }
  return THEMES.find((t) => t.id === themeId) || THEMES[0];
}

export function renderBrandLogoSvg() {
  return `
    <svg class="brand-logo-svg" viewBox="0 0 256 256" fill="none" aria-hidden="true">
      <defs>
        <linearGradient id="geLiveBg" x1="0" y1="0" x2="256" y2="256" gradientUnits="userSpaceOnUse">
          <stop offset="0%" style="stop-color:var(--bg-surface-elevated)"/>
          <stop offset="100%" style="stop-color:var(--bg-app)"/>
        </linearGradient>
        <radialGradient id="geLiveHalo" cx="128" cy="128" r="102" gradientUnits="userSpaceOnUse">
          <stop offset="0%" style="stop-color:var(--accent);stop-opacity:0.26"/>
          <stop offset="100%" style="stop-color:var(--accent);stop-opacity:0"/>
        </radialGradient>
        <linearGradient id="geLiveBrand" x1="38" y1="34" x2="218" y2="222" gradientUnits="userSpaceOnUse">
          <stop offset="0%" style="stop-color:var(--accent)"/>
          <stop offset="100%" style="stop-color:var(--accent-secondary)"/>
        </linearGradient>
      </defs>
      <rect x="8" y="8" width="240" height="240" rx="58" fill="url(#geLiveBg)" style="stroke:var(--border-accent)" stroke-width="3"/>
      <circle cx="128" cy="128" r="102" fill="url(#geLiveHalo)"/>
      <path d="M 191.96 130.23 A 64 64 0 1 1 167.40 77.57" stroke="url(#geLiveBrand)" stroke-width="27" stroke-linecap="round"/>
      <line x1="156" y1="128" x2="192" y2="128" stroke="url(#geLiveBrand)" stroke-width="23" stroke-linecap="round"/>
      <path d="M 128 39 V 55 M 128 201 V 217 M 39 128 H 55 M 201 128 H 217" stroke="url(#geLiveBrand)" stroke-width="13" stroke-linecap="round"/>
      <polygon points="128,112.5 143.5,128 128,143.5 112.5,128" style="fill:var(--banner-dot-core);stroke:var(--accent)" stroke-width="3.2" stroke-linejoin="round"/>
    </svg>
  `;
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
  previewThemeLive(account.theme, account.custom_theme);

  const logoWrap = document.getElementById("brand-logo-wrap");
  if (logoWrap && !logoWrap.querySelector(".brand-logo-svg")) {
    logoWrap.innerHTML = renderBrandLogoSvg();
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
