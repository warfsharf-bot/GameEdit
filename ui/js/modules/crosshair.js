/** Dedicated Crosshair Lab (Precision Editor, Fun Randomizer, Global Hotkeys, Saved Collection, Catalog & Win32 Overlay). */

import { bindAdBanners, renderAdBannerHtml } from "../ads.js";
import { api } from "../bridge.js";
import { handleProError, isPro, openProUpgradeModal, proBadgeHtml } from "../pro-ui.js";
import { copyToClipboard, escapeHtml, openModal, renderSectionHero, showToast } from "../ui-helpers.js";

const CROSSHAIR_SWATCHES = [
  { name: "Зелёный", hex: "#22ff55", r: 34, g: 255, b: 85, valIdx: 1 },
  { name: "Циан", hex: "#00f0ff", r: 0, g: 240, b: 255, valIdx: 5 },
  { name: "Белый", hex: "#ffffff", r: 255, g: 255, b: 255, valIdx: 0 },
  { name: "Жёлтый", hex: "#ffe600", r: 255, g: 230, b: 0, valIdx: 2 },
  { name: "Розовый", hex: "#ff33aa", r: 255, g: 51, b: 170, valIdx: 6 },
  { name: "Красный", hex: "#ff3333", r: 255, g: 51, b: 51, valIdx: 7 },
];

const CROSSHAIR_PRESETS = {
  classic: {
    length: 4, thickness: 1, gap: -2, outline: true, outlineThickness: 1, outlineColor: "#000000",
    dot: false, dotSize: 0, tStyle: false, rotation: 0, ring: false, ringRadius: 10, ringThickness: 1,
    alpha: 255, colorIdx: 0, customColor: "",
  },
  donk: {
    length: 2.5, thickness: 0.5, gap: -3, outline: false, outlineThickness: 1, outlineColor: "#000000",
    dot: false, dotSize: 0, tStyle: false, rotation: 0, ring: false, ringRadius: 10, ringThickness: 1,
    alpha: 255, colorIdx: 1, customColor: "",
  },
  dot: {
    length: 0, thickness: 1.5, gap: 0, outline: true, outlineThickness: 1, outlineColor: "#000000",
    dot: true, dotSize: 2.0, tStyle: false, rotation: 0, ring: false, ringRadius: 10, ringThickness: 1,
    alpha: 255, colorIdx: 2, customColor: "",
  },
  tshape: {
    length: 4, thickness: 1, gap: -1, outline: true, outlineThickness: 1, outlineColor: "#000000",
    dot: false, dotSize: 0, tStyle: true, rotation: 0, ring: false, ringRadius: 10, ringThickness: 1,
    alpha: 240, colorIdx: 3, customColor: "",
  },
  xcross: {
    length: 3.5, thickness: 1, gap: -1, outline: true, outlineThickness: 1, outlineColor: "#000000",
    dot: true, dotSize: 1.4, tStyle: false, rotation: 45, ring: false, ringRadius: 10, ringThickness: 1,
    alpha: 255, colorIdx: 4, customColor: "",
  },
  ring_tac: {
    length: 2.5, thickness: 1, gap: 1, outline: true, outlineThickness: 1, outlineColor: "#000000",
    dot: true, dotSize: 1.5, tStyle: false, rotation: 0, ring: true, ringRadius: 12, ringThickness: 1.2,
    alpha: 245, colorIdx: 1, customColor: "",
  },
};

const CATALOG_CATEGORIES = [
  { id: "all", label: "Все" },
  { id: "cs2_pro", label: "CS2 Pro" },
  { id: "val_pro", label: "VALORANT Pro" },
  { id: "dot", label: "Точки" },
  { id: "tstyle", label: "T-стиль" },
  { id: "tactical", label: "Оверлей / Тактика" },
];

const FUN_NAMES_PLAYABLE = [
  "Лазерный Ван-Тап",
  "Кибер-Хирург",
  "Точка Удачи",
  "Неон-Флик",
  "Аим-Магнит",
  "Тихий Хэдшот",
  "Про-Прицел 3000",
  "Снайперский Компас",
  "Точный Пиксель",
  "Золотой Клатч",
];

const FUN_NAMES_CHAOS = [
  "Ядерный Пончик",
  "Прицел Шрёдингера",
  "Кибер-Краб 45°",
  "Ослепляющий Квадрат",
  "Лазерный Вентилятор",
  "Мега-Тролль 9000",
  "Космический Бублик",
  "Хаос-Пропеллер",
  "Рандомный Шедевр",
  "Гроза Паблика",
];

const GAMEPAD_OPTIONS = [
  { value: "", label: "Не назначено" },
  { value: "LT", label: "LT (Левый триггер)" },
  { value: "RT", label: "RT (Правый триггер)" },
  { value: "LB", label: "LB" },
  { value: "RB", label: "RB" },
  { value: "A", label: "A" },
  { value: "B", label: "B" },
  { value: "X", label: "X" },
  { value: "Y", label: "Y" },
  { value: "LS", label: "LS (Клик стика)" },
  { value: "RS", label: "RS (Клик стика)" },
  { value: "DPADUP", label: "D-Pad ↑" },
  { value: "DPADDOWN", label: "D-Pad ↓" },
  { value: "DPADLEFT", label: "D-Pad ←" },
  { value: "DPADRIGHT", label: "D-Pad →" },
  { value: "BACK", label: "Back / View" },
  { value: "START", label: "Start / Menu" },
];

function defaultHotkeysState() {
  return {
    enabled: true,
    toggle_overlay: { kb: "Shift+Alt+Z", pad: "" },
    aim: { action: "none", kb: "RightClick", pad: "LT" },
    fire: { action: "none", kb: "LeftClick", pad: "RT" },
    reload: { action: "none", kb: "R", pad: "X" },
    randomize: { action: "playable", kb: "", pad: "" },
    quick_slots: [],
  };
}

function hexToRgb(hex, fallback = { r: 34, g: 255, b: 85 }) {
  const clean = String(hex || "").trim().replace(/^#/, "");
  if (/^[0-9a-fA-F]{6}$/.test(clean)) {
    return {
      r: parseInt(clean.slice(0, 2), 16),
      g: parseInt(clean.slice(2, 4), 16),
      b: parseInt(clean.slice(4, 6), 16),
    };
  }
  return fallback;
}

function resolveColor(s) {
  const custom = String(s?.customColor || "").trim();
  if (/^#[0-9a-fA-F]{6}$/.test(custom)) {
    const rgb = hexToRgb(custom);
    return { hex: custom.toLowerCase(), name: custom.toUpperCase(), ...rgb, valIdx: 8 };
  }
  return CROSSHAIR_SWATCHES[s?.colorIdx] || CROSSHAIR_SWATCHES[0];
}

function buildOverlayPayload(s) {
  const col = resolveColor(s);
  const olRgb = hexToRgb(s.outlineColor || "#000000", { r: 0, g: 0, b: 0 });
  return {
    length: Number(s.length ?? 4),
    thickness: Number(s.thickness ?? 1),
    gap: Number(s.gap ?? -2),
    outline: Boolean(s.outline ?? true),
    outline_thickness: Number(s.outlineThickness ?? 1),
    outline_r: olRgb.r,
    outline_g: olRgb.g,
    outline_b: olRgb.b,
    dot: Boolean(s.dot ?? false),
    dot_size: Number(s.dotSize ?? 0),
    t_style: Boolean(s.tStyle ?? false),
    rotation: Number(s.rotation ?? 0),
    ring: Boolean(s.ring ?? false),
    ring_radius: Number(s.ringRadius ?? 10),
    ring_thickness: Number(s.ringThickness ?? 1),
    alpha: Number(s.alpha ?? 255),
    r: col.r,
    g: col.g,
    b: col.b,
    scale: Number(s.overlayScale ?? 1.0),
    offset_x: Number(s.offsetX ?? 0),
    offset_y: Number(s.offsetY ?? 0),
    monitor_index: Number(s.monitorIndex ?? 0),
  };
}

function buildCs2CrosshairCommands(s) {
  const col = resolveColor(s);
  return [
    "cl_crosshairstyle 4",
    `cl_crosshairsize ${s.length}`,
    `cl_crosshairthickness ${s.thickness}`,
    `cl_crosshairgap ${s.gap}`,
    `cl_crosshair_drawoutline ${s.outline ? 1 : 0}`,
    `cl_crosshair_outlinethickness ${s.outlineThickness ?? 1}`,
    `cl_crosshairdot ${s.dot ? 1 : 0}`,
    `cl_crosshair_t ${s.tStyle ? 1 : 0}`,
    "cl_crosshairusealpha 1",
    `cl_crosshairalpha ${s.alpha}`,
    "cl_crosshaircolor 5",
    `cl_crosshaircolor_r ${col.r}`,
    `cl_crosshaircolor_g ${col.g}`,
    `cl_crosshaircolor_b ${col.b}`,
  ].join("\n");
}

function buildValorantCrosshairCode(s) {
  const col = resolveColor(s);
  const opacity = ((s.alpha ?? 255) / 255).toFixed(2);
  const valLen = Math.max(0, Math.min(20, Math.round((s.length ?? 4) * 1.4)));
  const valThick = Math.max(1, Math.min(10, Math.round((s.thickness ?? 1) * 2)));
  const valOffset = Math.max(0, Math.min(20, Math.round((s.gap ?? -2) + 4)));
  const outlineThick = Math.max(1, Math.min(6, Math.round(s.outlineThickness ?? 1)));
  const dotSize = Math.max(1, Math.min(6, Math.round((s.dotSize ?? s.thickness ?? 1) * 2)));
  const colorParts =
    col.valIdx === 8
      ? [`c;8`, `u;${col.hex.replace("#", "").toUpperCase()}FF`, "b;1"]
      : [`c;${col.valIdx}`];
  return [
    "0",
    "P",
    ...colorParts,
    `h;${s.outline ? 1 : 0}`,
    `o;${s.outline ? 1 : 0}`,
    `t;${outlineThick}`,
    `d;${s.dot ? 1 : 0}`,
    `z;${dotSize}`,
    `0b;${valLen > 0 ? 1 : 0}`,
    `0t;${valThick}`,
    `0l;${valLen}`,
    `0o;${valOffset}`,
    `0a;${opacity}`,
    "0f;0",
    "1b;0",
  ].join(";");
}

const CROSSHAIR_BACKGROUNDS = [
  { id: "mirage", label: "Тёмный", shortLabel: "Тёмный", kind: "studio" },
  { id: "bright", label: "Светлый", shortLabel: "Светлый", kind: "studio" },
  { id: "target", label: "Мишень", shortLabel: "Мишень", kind: "studio" },
  { id: "dust", label: "CS2 · Dust2", shortLabel: "Dust2", kind: "game", img: "assets/crosshair_bgs/cs2_dust2.jpg", fallbackColor: "#b89c78" },
  { id: "cs2_mirage", label: "CS2 · Mirage", shortLabel: "Mirage", kind: "game", img: "assets/crosshair_bgs/cs2_mirage.jpg", fallbackColor: "#c09b72" },
  { id: "valorant", label: "VALORANT", shortLabel: "VALORANT", kind: "game", img: "assets/crosshair_bgs/valorant.jpg", fallbackColor: "#546b82" },
  { id: "apex", label: "Apex Legends", shortLabel: "Apex", kind: "game", img: "assets/crosshair_bgs/apex.jpg", fallbackColor: "#4f5966" },
  { id: "fortnite", label: "Fortnite", shortLabel: "Fortnite", kind: "game", img: "assets/crosshair_bgs/fortnite.jpg", fallbackColor: "#5d8746" },
  { id: "pubg", label: "PUBG", shortLabel: "PUBG", kind: "game", img: "assets/crosshair_bgs/pubg.jpg", fallbackColor: "#7a765c" },
  { id: "rust", label: "Rust", shortLabel: "Rust", kind: "game", img: "assets/crosshair_bgs/rust.jpg", fallbackColor: "#46553d" },
  { id: "tarkov", label: "Tarkov", shortLabel: "Tarkov", kind: "game", img: "assets/crosshair_bgs/tarkov.jpg", fallbackColor: "#4c5442" },
  { id: "r6s", label: "R6 Siege", shortLabel: "R6S", kind: "game", img: "assets/crosshair_bgs/r6s.jpg", fallbackColor: "#38414e" },
  { id: "overwatch2", label: "Overwatch 2", shortLabel: "OW2", kind: "game", img: "assets/crosshair_bgs/overwatch2.jpg", fallbackColor: "#8b543b" },
  { id: "warzone", label: "Warzone", shortLabel: "Warzone", kind: "game", img: "assets/crosshair_bgs/warzone.jpg", fallbackColor: "#505249" },
  { id: "the_finals", label: "THE FINALS", shortLabel: "Finals", kind: "game", img: "assets/crosshair_bgs/the_finals.jpg", fallbackColor: "#4e473f" },
];

const CROSSHAIR_BG_MAP = new Map(CROSSHAIR_BACKGROUNDS.map((b) => [b.id, b]));
const STUDIO_BACKGROUNDS = CROSSHAIR_BACKGROUNDS.filter((b) => b.kind === "studio");
const GAME_BACKGROUNDS = CROSSHAIR_BACKGROUNDS.filter((b) => b.kind === "game");
const bgImageCache = new Map();
let canvasDrawSeq = 0;

function getBgMeta(bgId) {
  return CROSSHAIR_BG_MAP.get(bgId) || CROSSHAIR_BG_MAP.get("mirage");
}

function getBgImageEntry(imgSrc) {
  if (!imgSrc) return null;
  let entry = bgImageCache.get(imgSrc);
  if (entry) return entry;
  const img = new Image();
  entry = { img, loaded: false, failed: false, waiters: new Set() };
  bgImageCache.set(imgSrc, entry);
  img.onload = () => {
    entry.loaded = true;
    const cbs = [...entry.waiters];
    entry.waiters.clear();
    cbs.forEach((cb) => cb());
  };
  img.onerror = () => {
    entry.failed = true;
    entry.waiters.clear();
  };
  img.src = imgSrc;
  return entry;
}

function drawCoverImage(ctx, img, w, h, zoom = 1.0) {
  const iw = img.naturalWidth || img.width;
  const ih = img.naturalHeight || img.height;
  if (!iw || !ih) return;
  const scale = Math.max(w / iw, h / ih) * zoom;
  const dw = iw * scale;
  const dh = ih * scale;
  const dx = (w - dw) / 2;
  const dy = (h - dh) / 2;
  ctx.drawImage(img, dx, dy, dw, dh);
}

function renderCardBgToolbarHtml(activeBg) {
  const quickIds = ["mirage", "bright", "dust", "valorant", "rust"];
  return `
    <div class="crosshair-card-bg-bar" data-card-bg-group="1">
      <div class="pill-group">
        ${quickIds
          .map((id) => {
            const meta = getBgMeta(id);
            return `<button type="button" class="pill-btn ${activeBg === id ? "active" : ""}" data-card-bg="${id}">${escapeHtml(meta.shortLabel)}</button>`;
          })
          .join("")}
      </div>
      <select class="input-box crosshair-bg-select" data-card-bg-select="1" title="Выбрать фон игры для превью">
        <optgroup label="Фоны игр">
          ${GAME_BACKGROUNDS.map(
            (b) => `<option value="${b.id}" ${activeBg === b.id ? "selected" : ""}>${escapeHtml(b.label)}</option>`
          ).join("")}
        </optgroup>
        <optgroup label="Базовые фоны">
          ${STUDIO_BACKGROUNDS.map(
            (b) => `<option value="${b.id}" ${activeBg === b.id ? "selected" : ""}>${escapeHtml(b.label)}</option>`
          ).join("")}
        </optgroup>
      </select>
    </div>
  `;
}

function drawCrosshairOnCanvas(canvas, settings, bg = "mirage", scaleFactor = 1.0) {
  if (!canvas) return;
  const token = ++canvasDrawSeq;
  canvas._chDrawToken = token;

  const ctx = canvas.getContext("2d");
  const w = canvas.width;
  const h = canvas.height;
  const cx = Math.round(w / 2);
  const cy = Math.round(h / 2);
  const bgMeta = getBgMeta(bg);

  if (bgMeta?.kind === "game" && bgMeta.img) {
    const entry = getBgImageEntry(bgMeta.img);
    if (entry?.loaded && entry.img.naturalWidth > 0) {
      const bgZoom = scaleFactor > 1 ? 1 + (scaleFactor - 1) * 0.35 : 1.0;
      drawCoverImage(ctx, entry.img, w, h, bgZoom);
    } else {
      const grad = ctx.createLinearGradient(0, 0, 0, h);
      grad.addColorStop(0, bgMeta.fallbackColor || "#2a3444");
      grad.addColorStop(1, "#161c26");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);
      if (entry && !entry.failed) {
        entry.waiters.add(() => {
          if (canvas.isConnected && canvas._chDrawToken === token) {
            drawCrosshairOnCanvas(canvas, settings, bg, scaleFactor);
          }
        });
      }
    }
  } else if (bg === "bright") {
    ctx.fillStyle = "#dbe4ee";
    ctx.fillRect(0, 0, w, h);
  } else if (bg === "target") {
    ctx.fillStyle = "#1e2636";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    for (let x = 0; x < w; x += 26) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    for (let y = 0; y < h; y += 26) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }
    ctx.fillStyle = "#475569";
    ctx.beginPath();
    ctx.arc(cx, cy, 16, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillRect(cx - 24, cy + 18, 48, 56);
  } else {
    const grad = ctx.createLinearGradient(0, 0, w, h);
    grad.addColorStop(0, "#121824");
    grad.addColorStop(1, "#1f2a3e");
    ctx.fillStyle = grad;
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(255,255,255,0.04)";
    for (let x = 0; x < w; x += 28) {
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, h);
      ctx.stroke();
    }
    for (let y = 0; y < h; y += 28) {
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(w, y);
      ctx.stroke();
    }
  }

  const col = resolveColor(settings);
  const olRgb = hexToRgb(settings.outlineColor || "#000000", { r: 0, g: 0, b: 0 });
  const alpha = (settings.alpha ?? 255) / 255;
  const fill = `rgba(${col.r},${col.g},${col.b},${alpha})`;
  const stroke = `rgba(${olRgb.r},${olRgb.g},${olRgb.b},${Math.min(1, alpha * 0.96)})`;

  const len = (settings.length ?? 0) * 4 * scaleFactor;
  const thick = Math.max(1, (settings.thickness ?? 1) * 2.5 * scaleFactor);
  const gap = Math.max(0, ((settings.gap ?? 0) + 4) * 2.4 * scaleFactor);
  const ol = settings.outline ? Math.max(1, (settings.outlineThickness ?? 1) * 1.25 * scaleFactor) : 0;
  const dotSizeRaw = Number(settings.dotSize ?? 0);
  const dotPx = Math.max(1, (dotSizeRaw > 0 ? dotSizeRaw : settings.thickness ?? 1) * 2.5 * scaleFactor);
  const rotDeg = Number(settings.rotation ?? 0);

  // Optional outer tactical ring
  if (settings.ring) {
    const rPx = Math.max(3, (settings.ringRadius ?? 10) * 2.8 * scaleFactor);
    const rThick = Math.max(1, (settings.ringThickness ?? 1) * 2.2 * scaleFactor);
    if (ol > 0) {
      ctx.beginPath();
      ctx.arc(cx, cy, rPx, 0, Math.PI * 2);
      ctx.strokeStyle = stroke;
      ctx.lineWidth = rThick + ol * 2;
      ctx.stroke();
    }
    ctx.beginPath();
    ctx.arc(cx, cy, rPx, 0, Math.PI * 2);
    ctx.strokeStyle = fill;
    ctx.lineWidth = rThick;
    ctx.stroke();
  }

  const drawRectAt = (x, y, rw, rh) => {
    if (ol > 0) {
      ctx.fillStyle = stroke;
      ctx.fillRect(x - ol, y - ol, rw + ol * 2, rh + ol * 2);
    }
    ctx.fillStyle = fill;
    ctx.fillRect(x, y, rw, rh);
  };

  if (len > 0) {
    ctx.save();
    ctx.translate(cx, cy);
    if (rotDeg) {
      ctx.rotate((rotDeg * Math.PI) / 180);
    }
    drawRectAt(-gap - len, -thick / 2, len, thick);
    drawRectAt(gap, -thick / 2, len, thick);
    drawRectAt(-thick / 2, gap, thick, len);
    if (!settings.tStyle) {
      drawRectAt(-thick / 2, -gap - len, thick, len);
    }
    ctx.restore();
  }

  if (settings.dot) {
    drawRectAt(cx - dotPx / 2, cy - dotPx / 2, dotPx, dotPx);
  }
}

function extractCoreSettings(s) {
  return {
    length: Number(s.length ?? 4),
    thickness: Number(s.thickness ?? 1),
    gap: Number(s.gap ?? -2),
    outline: Boolean(s.outline ?? true),
    outlineThickness: Number(s.outlineThickness ?? 1),
    outlineColor: String(s.outlineColor || "#000000"),
    dot: Boolean(s.dot ?? false),
    dotSize: Number(s.dotSize ?? 0),
    tStyle: Boolean(s.tStyle ?? false),
    rotation: Number(s.rotation ?? 0),
    ring: Boolean(s.ring ?? false),
    ringRadius: Number(s.ringRadius ?? 10),
    ringThickness: Number(s.ringThickness ?? 1),
    alpha: Number(s.alpha ?? 255),
    colorIdx: Number(s.colorIdx ?? 0),
    customColor: String(s.customColor || ""),
  };
}

function formatSpecChips(s) {
  const chips = [`L ${s.length}`, `T ${s.thickness}`, `Gap ${s.gap}`];
  if (s.outline) chips.push(`Обводка ${s.outlineThickness ?? 1}`);
  if (s.dot) chips.push(s.dotSize > 0 ? `Точка ${s.dotSize}` : "Точка");
  if (s.tStyle) chips.push("T-стиль");
  if (Number(s.rotation || 0) > 0) chips.push(`${s.rotation}°`);
  if (s.ring) chips.push(`Кольцо R${s.ringRadius ?? 10}`);
  return chips.map((c) => `<span class="crosshair-spec-chip">${escapeHtml(c)}</span>`).join("");
}

function generateRandomCrosshairClient(mode = "playable") {
  const rand = (min, max, decimals = 1) => {
    const v = min + Math.random() * (max - min);
    const p = 10 ** decimals;
    return Math.round(v * p) / p;
  };
  const pick = (arr) => arr[Math.floor(Math.random() * arr.length)];

  if (mode === "chaos") {
    const palette = [
      "#00ff88", "#00f0ff", "#ff00cc", "#ffe600", "#ff3333",
      "#a855f7", "#ff6600", "#39ff14", "#ffffff", "#00aaff",
    ];
    return {
      funName: pick(FUN_NAMES_CHAOS),
      settings: {
        length: rand(0, 16, 1),
        thickness: rand(0.5, 5.0, 1),
        gap: rand(-5, 12, 1),
        outline: Math.random() < 0.8,
        outlineThickness: rand(0.5, 3.5, 1),
        outlineColor: pick(["#000000", "#000000", "#ff00ff", "#00ffff", "#ffffff"]),
        dot: Math.random() < 0.65,
        dotSize: rand(1.0, 5.5, 1),
        tStyle: Math.random() < 0.45,
        rotation: pick([0, 15, 22, 30, 45, 45, 60, 75]),
        ring: Math.random() < 0.65,
        ringRadius: rand(5, 26, 1),
        ringThickness: rand(0.5, 3.5, 1),
        alpha: Math.round(rand(140, 255, 0)),
        colorIdx: 0,
        customColor: pick(palette),
      },
    };
  }

  const style = pick(["classic", "classic", "dot", "tstyle", "xcross", "ring"]);
  const colorIdx = Math.floor(Math.random() * CROSSHAIR_SWATCHES.length);
  const sw = CROSSHAIR_SWATCHES[colorIdx];
  const base = {
    outline: Math.random() < 0.78,
    outlineThickness: rand(0.8, 1.5, 1),
    outlineColor: "#000000",
    alpha: Math.round(rand(220, 255, 0)),
    colorIdx,
    customColor: sw.hex,
    rotation: 0,
    ring: false,
    ringRadius: 10,
    ringThickness: 1,
    tStyle: false,
    dot: false,
    dotSize: 0,
  };

  if (style === "dot") {
    return {
      funName: pick(FUN_NAMES_PLAYABLE),
      settings: {
        ...base,
        length: 0,
        thickness: rand(1.0, 2.0, 1),
        gap: 0,
        outline: true,
        dot: true,
        dotSize: rand(1.4, 3.0, 1),
        ring: Math.random() < 0.3,
        ringRadius: rand(7, 13, 1),
      },
    };
  }
  if (style === "xcross") {
    return {
      funName: pick(FUN_NAMES_PLAYABLE),
      settings: {
        ...base,
        length: rand(2.5, 5.5, 1),
        thickness: rand(0.8, 1.6, 1),
        gap: rand(-2, 1.5, 1),
        dot: Math.random() < 0.45,
        dotSize: rand(1.0, 2.0, 1),
        rotation: 45,
      },
    };
  }
  if (style === "ring") {
    return {
      funName: pick(FUN_NAMES_PLAYABLE),
      settings: {
        ...base,
        length: rand(0, 3.0, 1),
        thickness: rand(0.8, 1.5, 1),
        gap: rand(-1, 2.5, 1),
        dot: true,
        dotSize: rand(1.2, 2.2, 1),
        ring: true,
        ringRadius: rand(8, 16, 1),
        ringThickness: rand(0.8, 1.6, 1),
      },
    };
  }
  return {
    funName: pick(FUN_NAMES_PLAYABLE),
    settings: {
      ...base,
      length: rand(2.0, 6.0, 1),
      thickness: rand(0.6, 1.8, 1),
      gap: rand(-3.0, 1.5, 1),
      dot: Math.random() < 0.3,
      dotSize: rand(1.0, 2.0, 1),
      tStyle: style === "tstyle",
    },
  };
}

function renderKeycapMarkup(comboStr, isRecording = false) {
  if (isRecording) {
    return `<span>Нажмите клавишу / кнопку мыши… (Esc — отмена)</span>`;
  }
  const cleaned = String(comboStr || "").trim();
  if (!cleaned) {
    return `<span style="color:var(--text-muted)">Не назначено</span>`;
  }
  return cleaned
    .split("+")
    .map((part) => `<span class="hotkey-key-pill">${escapeHtml(part.trim())}</span>`)
    .join(`<span class="hotkey-key-plus">+</span>`);
}

function keyEventToCombo(e) {
  if (e.code === "Escape" || e.key === "Escape") return "__CANCEL__";
  const ignoreCodes = new Set([
    "ShiftLeft", "ShiftRight",
    "ControlLeft", "ControlRight",
    "AltLeft", "AltRight",
    "MetaLeft", "MetaRight",
  ]);
  const ignoreKeys = new Set(["Shift", "Control", "Alt", "Meta", "AltGraph"]);
  if (ignoreCodes.has(e.code) || ignoreKeys.has(e.key)) return null;

  const mods = [];
  if (e.ctrlKey && !e.getModifierState?.("AltGraph")) mods.push("Ctrl");
  if (e.shiftKey) mods.push("Shift");
  if (e.altKey || e.getModifierState?.("AltGraph")) mods.push("Alt");

  let keyName = "";
  const code = e.code || "";
  if (code.startsWith("Key") && code.length === 4) {
    keyName = code.slice(3).toUpperCase();
  } else if (code.startsWith("Digit") && code.length === 6) {
    keyName = code.slice(5);
  } else if (/^Numpad[0-9]$/.test(code)) {
    keyName = code;
  } else if (/^F([1-9]|1[0-2])$/.test(code)) {
    keyName = code;
  } else if (/^F([1-9]|1[0-2])$/.test(e.key)) {
    keyName = e.key.toUpperCase();
  } else {
    const codeMap = {
      Space: "Space",
      Tab: "Tab",
      Enter: "Enter",
      NumpadEnter: "Enter",
      Backspace: "Backspace",
      CapsLock: "CapsLock",
      Pause: "Pause",
      Insert: "Insert",
      Delete: "Delete",
      Home: "Home",
      End: "End",
      PageUp: "PageUp",
      PageDown: "PageDown",
      ArrowUp: "Up",
      ArrowDown: "Down",
      ArrowLeft: "Left",
      ArrowRight: "Right",
      Backquote: "`",
      Minus: "-",
      Equal: "=",
      BracketLeft: "[",
      BracketRight: "]",
      Semicolon: ";",
      Quote: "'",
      Comma: ",",
      Period: ".",
      Slash: "/",
      Backslash: "\\",
    };
    keyName = codeMap[code] || "";
  }
  if (!keyName) return null;
  return [...mods, keyName].join("+");
}

function mouseButtonToName(button) {
  const map = {
    0: "LeftClick",
    1: "MiddleClick",
    2: "RightClick",
    3: "Mouse4",
    4: "Mouse5",
  };
  return map[button] || "";
}

export function createCrosshairView(store) {
  let activeTab = "editor";
  let cardPreviewBg = "mirage";
  let editorZoom = 1;
  let catalogCategory = "all";
  let catalogSearch = "";
  let savedSearch = "";
  let editingSavedId = null;
  let lastRandomName = "";

  return function mountCrosshair(root, { actionsEl }) {
    const chState = {
      ...CROSSHAIR_PRESETS.classic,
      bg: "dust",
      overlayScale: 1.0,
      offsetX: 0,
      offsetY: 0,
      monitorIndex: 0,
      ...(store.crosshairSettings || {}),
    };

    let hotkeysState = {
      ...defaultHotkeysState(),
      ...(store.crosshairHotkeys || {}),
    };
    const undoStack = [];

    let disposed = false;
    let recordingTarget = null;
    let cleanupRecorder = null;
    let overlayThrottleTimer = null;
    let lastOverlayPushTs = 0;

    function pushOverlayThrottled() {
      if (!store.overlay?.active) return;
      const now = performance.now();
      const elapsed = now - lastOverlayPushTs;
      if (elapsed >= 40) {
        lastOverlayPushTs = now;
        api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
      } else if (!overlayThrottleTimer) {
        overlayThrottleTimer = setTimeout(() => {
          overlayThrottleTimer = null;
          if (!disposed && store.overlay?.active) {
            lastOverlayPushTs = performance.now();
            api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
          }
        }, 40 - elapsed);
      }
    }

    let hotkeyServiceStatus = {
      running: true,
      enabled: true,
      is_low_integrity: false,
      last_event: "",
      last_error: "",
    };

    async function refreshHotkeysStatus({ rerender = false } = {}) {
      try {
        const st = await api.getHotkeysStatus();
        if (disposed) return;
        if (st) {
          const changed =
            st.running !== hotkeyServiceStatus.running ||
            st.is_low_integrity !== hotkeyServiceStatus.is_low_integrity ||
            st.last_event !== hotkeyServiceStatus.last_event ||
            st.last_error !== hotkeyServiceStatus.last_error;
          hotkeyServiceStatus = st;
          if (rerender && changed && activeTab === "hotkeys") {
            render();
          }
        }
      } catch {
        // Ignore transient errors
      }
    }

    // Prevent WebView2 Back/Forward navigation on Mouse4 / Mouse5 while configuring hotkeys
    const preventSideNav = (e) => {
      if (e.button === 3 || e.button === 4) {
        e.preventDefault();
      }
    };
    window.addEventListener("mouseup", preventSideNav, true);
    window.addEventListener("auxclick", preventSideNav, true);

    const overlayState = store.overlay || { active: false, monitors: [] };
    const monitors = overlayState.monitors?.length
      ? overlayState.monitors
      : [{ index: 0, label: "Монитор 1 (Основной)" }];

    let saveTimer = null;
    function persistCrosshair() {
      store.crosshairSettings = { ...chState };
      clearTimeout(saveTimer);
      saveTimer = setTimeout(() => {
        api.updateCrosshairSettings(chState).catch(() => {});
      }, 220);
    }

    async function persistHotkeys(toastMsg = "") {
      try {
        const saved = await api.updateCrosshairHotkeys(hotkeysState);
        hotkeysState = saved;
        store.crosshairHotkeys = saved;
        if (toastMsg) showToast(toastMsg);
      } catch (err) {
        showToast(err.message);
      }
    }

    function stopRecording({ skipBackendStop = false } = {}) {
      if (cleanupRecorder) {
        cleanupRecorder();
        cleanupRecorder = null;
      }
      if (recordingTarget) {
        recordingTarget = null;
        if (!skipBackendStop) {
          api.stopHotkeyCapture().catch(() => {
            api.setHotkeysPaused(false).catch(() => {});
          });
        }
      }
    }

    function pushUndo() {
      undoStack.push(extractCoreSettings(chState));
      if (undoStack.length > 20) undoStack.shift();
    }

    function applySettingsToEditor(settings, { switchToEditor = false, label = "" } = {}) {
      pushUndo();
      lastRandomName = "";
      Object.assign(chState, extractCoreSettings(settings));
      persistCrosshair();
      if (store.overlay?.active) {
        api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
      }
      if (switchToEditor) {
        activeTab = "editor";
      }
      render();
      if (label) {
        showToast(`Применён прицел «${label}»`);
      }
    }

    async function applyAndLaunchOverlay(settings, label = "") {
      pushUndo();
      Object.assign(chState, extractCoreSettings(settings));
      persistCrosshair();
      try {
        if (store.overlay?.active) {
          store.overlay = await api.updateOverlay(buildOverlayPayload(chState));
          showToast(label ? `Оверлей обновлён: «${label}»` : "Оверлей обновлён");
        } else {
          store.overlay = await api.startOverlay(buildOverlayPayload(chState));
          showToast(label ? `Прицел «${label}» выведен на монитор` : "Прицел выведен на монитор");
        }
        render();
      } catch (err) {
        handleProError(err, store, () => render());
      }
    }

    function openSaveCrosshairModal(existingItem = null, overrideSettings = null, suggestedName = "") {
      const isEdit = Boolean(existingItem);
      const freeLimit = store.license?.limits?.free_max_crosshairs ?? 3;
      if (!isEdit && !isPro(store) && (store.savedCrosshairs || []).length >= freeLimit) {
        openProUpgradeModal(store, { featureId: "unlimited_storage", onActivated: () => render() });
        return;
      }
      const settingsToSave = extractCoreSettings(overrideSettings || existingItem?.settings || chState);
      const defaultName = existingItem?.name || suggestedName || lastRandomName || "";
      const defaultGame = existingItem?.game || "CS2 / VALORANT";
      const defaultTag = existingItem?.tag || (lastRandomName ? "Рандом" : "Свой");
      const defaultNotes = existingItem?.notes || "";

      openModal(
        isEdit ? "Редактировать прицел" : "Сохранить прицел в коллекцию",
        `
          <div class="crosshair-mini-wrap" style="height:104px">
            <canvas id="modal-ch-preview" width="380" height="104"></canvas>
            <span class="crosshair-mini-badge">Превью</span>
          </div>
          <div class="field">
            <label class="field-label" for="save-ch-name">Название прицела</label>
            <input id="save-ch-name" class="input-box" type="text" maxlength="48" placeholder="Например: Основной CS2 / Ван-тап точка" value="${escapeHtml(defaultName)}" />
          </div>
          <div class="grid-2" style="gap:10px">
            <div class="field">
              <label class="field-label" for="save-ch-game">Игра</label>
              <input id="save-ch-game" class="input-box" type="text" maxlength="28" placeholder="CS2 / VALORANT / Rust" value="${escapeHtml(defaultGame)}" />
            </div>
            <div class="field">
              <label class="field-label" for="save-ch-tag">Тег</label>
              <input id="save-ch-tag" class="input-box" type="text" maxlength="20" placeholder="Rifle / AWP / Оверлей" value="${escapeHtml(defaultTag)}" />
            </div>
          </div>
          <div class="field">
            <label class="field-label" for="save-ch-notes">Заметка (необязательно)</label>
            <input id="save-ch-notes" class="input-box" type="text" maxlength="160" placeholder="Например: Для 1280×960 4:3 или стрельбы от бедра" value="${escapeHtml(defaultNotes)}" />
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-ghost" id="save-ch-cancel">Отмена</button>
            <button type="button" class="btn btn-primary" id="save-ch-confirm">${isEdit ? "Сохранить изменения" : "Сохранить прицел"}</button>
          </div>
        `,
        (bodyEl, close) => {
          const previewCanvas = bodyEl.querySelector("#modal-ch-preview");
          drawCrosshairOnCanvas(previewCanvas, settingsToSave, "mirage", 0.9);

          bodyEl.querySelector("#save-ch-cancel").addEventListener("click", close);
          bodyEl.querySelector("#save-ch-confirm").addEventListener("click", async () => {
            const name = bodyEl.querySelector("#save-ch-name").value.trim();
            const game = bodyEl.querySelector("#save-ch-game").value.trim() || "CS2 / VALORANT";
            const tag = bodyEl.querySelector("#save-ch-tag").value.trim() || "Свой";
            const notes = bodyEl.querySelector("#save-ch-notes").value.trim();

            if (!name) {
              showToast("Введите название прицела");
              return;
            }
            try {
              const saved = await api.saveCrosshair({
                id: existingItem?.id || undefined,
                name,
                game,
                tag,
                notes,
                settings: settingsToSave,
              });
              store.savedCrosshairs = await api.listSavedCrosshairs();
              editingSavedId = saved.id;
              lastRandomName = "";
              close();
              render();
              showToast(isEdit ? `Прицел «${name}» обновлён` : `Прицел «${name}» сохранён`);
            } catch (err) {
              close();
              handleProError(err, store, () => render());
            }
          });
        }
      );
    }

    function openImportCrosshairsModal() {
      const freeLimit = store.license?.limits?.free_max_crosshairs ?? 3;
      if (!isPro(store) && (store.savedCrosshairs || []).length >= freeLimit) {
        openProUpgradeModal(store, { featureId: "unlimited_storage", onActivated: () => render() });
        return;
      }
      openModal(
        "Импорт коллекции прицелов (JSON)",
        `
          <div class="field">
            <label class="field-label" for="import-ch-json">Вставьте JSON, экспортированный из GameEdit</label>
            <textarea id="import-ch-json" class="code-block" placeholder='{"crosshairs": [...]}'></textarea>
          </div>
          <div class="modal-actions">
            <button type="button" class="btn btn-ghost" id="imp-ch-cancel">Отмена</button>
            <button type="button" class="btn btn-primary" id="imp-ch-confirm">Импортировать</button>
          </div>
        `,
        (bodyEl, close) => {
          bodyEl.querySelector("#imp-ch-cancel").addEventListener("click", close);
          bodyEl.querySelector("#imp-ch-confirm").addEventListener("click", async () => {
            const raw = bodyEl.querySelector("#import-ch-json").value.trim();
            if (!raw) {
              showToast("Вставьте JSON со списком прицелов");
              return;
            }
            try {
              const res = await api.importCrosshairs(raw);
              store.savedCrosshairs = res.crosshairs || [];
              close();
              render();
              showToast(`Импортировано прицелов: ${res.added}`);
            } catch (err) {
              close();
              handleProError(err, store, () => render());
            }
          });
        }
      );
    }

    actionsEl.innerHTML = `
      <button type="button" class="btn btn-primary btn-sm" id="btn-top-save-ch">+ Сохранить текущий прицел</button>
    `;
    actionsEl.querySelector("#btn-top-save-ch").addEventListener("click", () => {
      openSaveCrosshairModal(null, chState);
    });

    function precisionFieldHtml(id, label, value, min, max, step, suffix = "") {
      return `
        <div class="precision-field">
          <div class="field-row">
            <span class="field-label">${escapeHtml(label)}</span>
            ${suffix ? `<span class="field-hint">${escapeHtml(suffix)}</span>` : ""}
          </div>
          <div class="precision-controls">
            <input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${value}" />
            <input type="number" class="precision-num" id="num-${id}" min="${min}" max="${max}" step="${step}" value="${value}" />
          </div>
        </div>
      `;
    }

    function renderEditorTab() {
      const editingItem = editingSavedId
        ? (store.savedCrosshairs || []).find((c) => c.id === editingSavedId)
        : null;
      const activeCol = resolveColor(chState);
      const effectiveDotSize = Number(chState.dotSize || 0) > 0 ? chState.dotSize : chState.thickness;

      return `
        <section class="card">
          <div class="card-header" style="flex-wrap:wrap">
            <div>
              <h2 class="card-title">Точный редактор прицела</h2>
              <div class="card-caption">
                ${
                  editingItem
                    ? `Редактируете сохранённый прицел «${escapeHtml(editingItem.name)}» — можно обновить его или сохранить как новый`
                    : "Шаг 0.1, кастомный HEX-цвет, поворот 0–90°, тактическое кольцо и живой оверлей прицела"
                }
              </div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
              ${
                editingItem
                  ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-update-editing-ch">Обновить «${escapeHtml(editingItem.name)}»</button>`
                  : ""
              }
              <button type="button" class="btn btn-primary btn-sm" id="btn-save-ch-editor">Сохранить прицел</button>
            </div>
          </div>

          <!-- Fun Crosshair Randomizer Bar -->
          <div class="randomizer-bar">
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap">
              <span style="font-size:13px;font-weight:700">🎲 Рандомайзер прицелов</span>
              ${
                lastRandomName
                  ? `<span class="randomizer-fun-tag">Выпал: «${escapeHtml(lastRandomName)}»</span>`
                  : `<span class="card-caption">Сгенерируйте случайный прицел для фана или челленджа</span>`
              }
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn btn-primary btn-sm" id="btn-rand-playable">🎲 Рандом (Игровой)</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-rand-chaos">🤪 Хаос / Фан</button>
              <button type="button" class="btn btn-ghost btn-sm ${undoStack.length ? "" : "hidden"}" id="btn-ch-undo">↩ Назад (${undoStack.length})</button>
            </div>
          </div>

          <div class="field-row" style="margin-bottom:14px;flex-wrap:wrap">
            <span class="field-label">Быстрые заготовки</span>
            <div class="pill-group" id="ch-presets">
              <button type="button" class="pill-btn" data-preset="classic">Классика</button>
              <button type="button" class="pill-btn" data-preset="donk">Тонкий Pro</button>
              <button type="button" class="pill-btn" data-preset="dot">Точка</button>
              <button type="button" class="pill-btn" data-preset="tshape">T-прицел</button>
              <button type="button" class="pill-btn" data-preset="xcross">X-крест 45°</button>
              <button type="button" class="pill-btn" data-preset="ring_tac">Кольцо</button>
            </div>
          </div>

          <div class="crosshair-stage">
            <div class="stack-lg" style="gap:12px">
              <div class="crosshair-canvas-wrap">
                <canvas id="ch-canvas" width="520" height="290"></canvas>
                <span class="crosshair-canvas-badge" id="ch-bg-badge">${escapeHtml(getBgMeta(chState.bg).label)}</span>
              </div>

              <div class="field-row" style="flex-wrap:wrap;gap:10px">
                <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
                  <span class="field-label">Фон</span>
                  <div class="pill-group" id="ch-bg-pills">
                    ${STUDIO_BACKGROUNDS.map(
                      (b) => `<button type="button" class="pill-btn ${chState.bg === b.id ? "active" : ""}" data-bg="${b.id}">${escapeHtml(b.label)}</button>`
                    ).join("")}
                  </div>
                </div>
                <div style="display:flex;align-items:center;gap:6px">
                  <span class="field-label">Лупа</span>
                  <div class="pill-group" id="ch-zoom-pills">
                    <button type="button" class="pill-btn ${editorZoom === 1 ? "active" : ""}" data-zoom="1">1×</button>
                    <button type="button" class="pill-btn ${editorZoom === 2 ? "active" : ""}" data-zoom="2">2×</button>
                    <button type="button" class="pill-btn ${editorZoom === 4 ? "active" : ""}" data-zoom="4">4×</button>
                  </div>
                </div>
              </div>

              <div class="crosshair-bg-section">
                <span class="field-label">Фоны игр (реальные карты и скриншоты)</span>
                <div class="crosshair-bg-grid" id="ch-bg-game-grid">
                  ${GAME_BACKGROUNDS.map(
                    (b) => `
                    <button
                      type="button"
                      class="crosshair-bg-tile ${chState.bg === b.id ? "active" : ""}"
                      data-bg="${b.id}"
                      title="${escapeHtml(b.label)}"
                    >
                      <img src="${escapeHtml(b.img)}" alt="${escapeHtml(b.label)}" loading="lazy" />
                      <span class="crosshair-bg-tile-label">${escapeHtml(b.label)}</span>
                    </button>`
                  ).join("")}
                </div>
              </div>

              <div class="field">
                <div class="field-row">
                  <span class="field-label">Импорт кода CS2 / VALORANT / консоли</span>
                  <span class="field-hint">CSGO-xxxxx-... · 0;P;... · cl_crosshair*</span>
                </div>
                <div class="btn-row">
                  <input id="ch-import-code-input" class="input-box" style="flex:1;font-family:var(--font-mono);font-size:12px" type="text" placeholder="Вставьте CSGO-... или 0;P;... и нажмите Импорт" />
                  <button type="button" class="btn btn-primary btn-sm" id="btn-import-ch-code">Импорт</button>
                </div>
              </div>

              <div class="field">
                <div class="field-row">
                  <span class="field-label">Share-код CS2 (CSGO-...)</span>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-cs2-share">Копировать CSGO-код</button>
                </div>
                <input id="ch-cs2-share-code" class="input-box tabular" style="font-family:var(--font-mono);font-size:12px" readonly placeholder="CSGO-..." />
              </div>

              <div class="field">
                <div class="field-row">
                  <span class="field-label">Код для VALORANT</span>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-copy-val-ch">Копировать код</button>
                </div>
                <input id="ch-val-code" class="input-box tabular" style="font-family:var(--font-mono);font-size:12px" readonly />
              </div>

              <div class="field">
                <div class="field-row">
                  <span class="field-label">Команды для CS2 (консоль)</span>
                  <button type="button" class="btn btn-primary btn-sm" id="btn-copy-cs2-ch">Копировать</button>
                </div>
                <textarea id="ch-cs2-cmds" class="code-block" readonly></textarea>
              </div>
            </div>

            <div class="stack-lg" style="gap:12px">
              <div class="field">
                <span class="field-label">Цвет прицела и обводки</span>
                <div class="color-picker-row">
                  <div class="swatch-row" id="ch-swatches">
                    ${CROSSHAIR_SWATCHES.map(
                      (sw, idx) => `
                      <button
                        type="button"
                        class="swatch-btn ${!chState.customColor && idx === chState.colorIdx ? "active" : ""}"
                        data-color-idx="${idx}"
                        style="background:${sw.hex}"
                        title="${escapeHtml(sw.name)}"
                      ></button>`
                    ).join("")}
                  </div>
                  <input type="color" id="ch-color-native" class="color-native-input" value="${escapeHtml(activeCol.hex)}" title="Любой цвет прицела" />
                  <input type="text" id="ch-color-hex" class="color-hex-input" maxlength="7" value="${escapeHtml(activeCol.hex.toUpperCase())}" title="HEX-код цвета" />
                  <label style="display:inline-flex;align-items:center;gap:5px;font-size:11.5px;color:var(--text-muted)" title="Цвет обводки">
                    Обв.
                    <input type="color" id="ch-outline-color" class="color-native-input" value="${escapeHtml(chState.outlineColor || "#000000")}" />
                  </label>
                </div>
              </div>

              ${precisionFieldHtml("ch-length", "Длина линий", chState.length, 0, 20, 0.1)}
              ${precisionFieldHtml("ch-thickness", "Толщина линий", chState.thickness, 0.5, 6, 0.1)}
              ${precisionFieldHtml("ch-gap", "Зазор (Gap)", chState.gap, -6, 15, 0.1)}
              ${precisionFieldHtml("ch-alpha", "Прозрачность (Alpha)", chState.alpha, 20, 255, 1)}

              <div class="grid-2" style="gap:8px">
                <label class="toggle-label"><input type="checkbox" id="ch-outline" ${chState.outline ? "checked" : ""} /> Обводка</label>
                <label class="toggle-label"><input type="checkbox" id="ch-dot" ${chState.dot ? "checked" : ""} /> Точка в центре</label>
                <label class="toggle-label"><input type="checkbox" id="ch-tstyle" ${chState.tStyle ? "checked" : ""} /> T-образный стиль</label>
                <label class="toggle-label"><input type="checkbox" id="ch-ring" ${chState.ring ? "checked" : ""} /> Кольцо вокруг центра</label>
              </div>

              <div style="border-top:1px solid var(--border-subtle);padding-top:10px;display:flex;flex-direction:column;gap:10px">
                <span class="field-label">Тонкая геометрия</span>
                ${precisionFieldHtml("ch-outline-thick", "Толщина обводки", chState.outlineThickness ?? 1, 0.5, 4, 0.1)}
                ${precisionFieldHtml("ch-dot-size", "Размер центральной точки", effectiveDotSize, 0.5, 6, 0.1)}

                <div class="precision-field">
                  <div class="field-row">
                    <span class="field-label">Поворот (угол °)</span>
                    <div style="display:flex;gap:4px">
                      <button type="button" class="pill-btn ${Number(chState.rotation || 0) === 0 ? "active" : ""}" data-rot-quick="0" style="padding:2px 8px;font-size:11px">0° (+)</button>
                      <button type="button" class="pill-btn ${Number(chState.rotation || 0) === 45 ? "active" : ""}" data-rot-quick="45" style="padding:2px 8px;font-size:11px">45° (×)</button>
                    </div>
                  </div>
                  <div class="precision-controls">
                    <input type="range" id="ch-rotation" min="0" max="90" step="1" value="${chState.rotation ?? 0}" />
                    <input type="number" class="precision-num" id="num-ch-rotation" min="0" max="90" step="1" value="${chState.rotation ?? 0}" />
                  </div>
                </div>

                <div id="ch-ring-controls" class="${chState.ring ? "" : "hidden"}" style="display:${chState.ring ? "flex" : "none"};flex-direction:column;gap:10px">
                  ${precisionFieldHtml("ch-ring-radius", "Радиус кольца", chState.ringRadius ?? 10, 3, 36, 0.5)}
                  ${precisionFieldHtml("ch-ring-thick", "Толщина кольца", chState.ringThickness ?? 1, 0.5, 4, 0.1)}
                </div>
              </div>

              <div style="border-top:1px solid var(--border-subtle);padding-top:12px;display:flex;flex-direction:column;gap:10px">
                <div class="field-row">
                  <span class="field-label">Позиция и масштаб оверлея на мониторе</span>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-reset-overlay-pos">Центр (0, 0)</button>
                </div>

                <div class="field">
                  <label class="field-label" for="ov-monitor">Монитор</label>
                  <select id="ov-monitor" class="input-box">
                    ${monitors
                      .map(
                        (m) =>
                          `<option value="${m.index}" ${m.index === chState.monitorIndex ? "selected" : ""}>${escapeHtml(m.label)}</option>`
                      )
                      .join("")}
                  </select>
                </div>

                ${precisionFieldHtml("ov-scale", "Масштаб оверлея", Number(chState.overlayScale ?? 1.0).toFixed(2), 0.5, 3.0, 0.05, "×")}

                <div class="grid-2" style="gap:10px">
                  <div class="field">
                    <label class="field-label" for="ov-off-x">Смещение X (px)</label>
                    <input id="ov-off-x" class="input-box tabular" type="number" min="-200" max="200" step="1" value="${chState.offsetX}" />
                  </div>
                  <div class="field">
                    <label class="field-label" for="ov-off-y">Смещение Y (px)</label>
                    <input id="ov-off-y" class="input-box tabular" type="number" min="-200" max="200" step="1" value="${chState.offsetY}" />
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderGamepadSelect(idAttr, selectedValue) {
      return `
        <select class="input-box hotkey-pad-select" ${idAttr}>
          ${GAMEPAD_OPTIONS.map(
            (opt) =>
              `<option value="${escapeHtml(opt.value)}" ${opt.value === (selectedValue || "") ? "selected" : ""}>${escapeHtml(opt.label)}</option>`
          ).join("")}
        </select>
      `;
    }

    function getBindableCrosshairs() {
      const presetLabels = {
        classic: "Классика (Заготовка)",
        donk: "Тонкий Pro (Заготовка)",
        dot: "Точка (Заготовка)",
        tshape: "T-прицел (Заготовка)",
        xcross: "X-крест 45° (Заготовка)",
        ring_tac: "Кольцо (Заготовка)",
      };
      return [
        ...(store.savedCrosshairs || []).map((c) => ({
          id: `saved:${c.id}`,
          name: `${c.name} (Мой)`,
          rawName: c.name,
          settings: c.settings,
        })),
        ...(isPro(store) ? store.crosshairCatalog || [] : []).map((c) => ({
          id: `cat:${c.id}`,
          name: `${c.name} (Каталог)`,
          rawName: c.name,
          settings: c.settings,
        })),
        ...Object.entries(CROSSHAIR_PRESETS).map(([k, st]) => ({
          id: `preset:${k}`,
          name: presetLabels[k] || k,
          rawName: (presetLabels[k] || k).replace(" (Заготовка)", ""),
          settings: st,
        })),
      ];
    }

    function formatHotkeyEventLabel(evId) {
      const labels = {
        toggle_overlay: "Переключение оверлея",
        randomize: "Случайный прицел",
        aim_toggle: "Прицеливание",
        fire_random_color: "Цвет при стрельбе",
        reload_hide_2s: "Перезарядка (скрыть 2с)",
      };
      if (!evId) return "";
      if (evId.startsWith("slot:")) return "Быстрый слот прицела";
      return labels[evId] || evId;
    }

    function renderHotkeysTab() {
      const hk = hotkeysState;
      const slots = hk.quick_slots || [];
      const allBindable = getBindableCrosshairs();
      const svcOk = Boolean(hotkeyServiceStatus?.running && hk.enabled && !hotkeyServiceStatus?.is_low_integrity);
      const lastEvLabel = formatHotkeyEventLabel(hotkeyServiceStatus?.last_event);
      const statusTitle = hotkeyServiceStatus?.is_low_integrity
        ? "Бинды заблокированы Windows (Low Integrity)"
        : hk.enabled
          ? hotkeyServiceStatus?.running
            ? "Глобальные бинды активны (100 Гц)"
            : "Служба биндов не запущена"
          : "Глобальные бинды выключены";

      return `
        <section class="card">
          <div class="card-header" style="flex-wrap:wrap">
            <div>
              <h2 class="card-title">Настройка горячих клавиш</h2>
              <div class="card-caption">
                Если нужно переключить видимость прицела, скрыть его при прицеливании или быстро сменить прицел (клавиатура, мышь, геймпад), настройте это здесь.
              </div>
            </div>
            <button type="button" class="btn btn-ghost btn-sm" id="btn-reset-hotkeys">Сбросить по умолчанию</button>
          </div>

          ${
            hotkeyServiceStatus?.is_low_integrity
              ? `
              <div class="alert alert-warning" style="margin-bottom:12px">
                <strong>Windows блокирует глобальные хоткеи (UIPI / Low Integrity):</strong> GameEdit запущен из папки с ограниченным уровнем целостности. Установите его через установщик в <code>C:\\Program Files\\GameEdit</code> или скопируйте <code>dist\\GameEdit</code> в обычную папку на диске.
              </div>`
              : ""
          }

          <div class="hotkey-status-bar">
            <div class="hotkey-status-left">
              <span class="status-dot ${svcOk ? "ok" : "warn"}"></span>
              <strong style="color:var(--text-primary)">
                ${escapeHtml(statusTitle)}
              </strong>
              ${lastEvLabel ? `<span class="tag-chip">Сработал: ${escapeHtml(lastEvLabel)}</span>` : ""}
              ${hotkeyServiceStatus?.last_error ? `<span style="color:#f87171">${escapeHtml(hotkeyServiceStatus.last_error)}</span>` : ""}
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
              <span style="color:var(--text-muted)">Быстрый бинд оверлея:</span>
              <button type="button" class="pill-btn ${hk.toggle_overlay?.kb === "F8" ? "active" : ""}" data-quick-toggle-kb="F8" style="padding:3px 9px;font-size:11.5px">F8</button>
              <button type="button" class="pill-btn ${hk.toggle_overlay?.kb === "Alt+Z" ? "active" : ""}" data-quick-toggle-kb="Alt+Z" style="padding:3px 9px;font-size:11.5px">Alt+Z</button>
              <button type="button" class="pill-btn ${hk.toggle_overlay?.kb === "Mouse4" ? "active" : ""}" data-quick-toggle-kb="Mouse4" style="padding:3px 9px;font-size:11.5px">Mouse4</button>
            </div>
          </div>

          <div class="hotkey-section-head">⌨ ГОРЯЧИЕ КЛАВИШИ</div>
          <div class="hotkey-table">
            <div class="hotkey-grid-row hotkey-header">
              <div class="hotkey-cell">КЛАВИША / ДЕЙСТВИЕ</div>
              <div class="hotkey-cell">🖥 Клавиатура / Мышь</div>
              <div class="hotkey-cell">🎮 Геймпад (XInput)</div>
            </div>

            <!-- Global Toggle -->
            <div class="hotkey-grid-row">
              <div class="hotkey-cell hotkey-cell-label">
                <span class="hotkey-action-name">👁 Глобальное переключение</span>
                <div class="hotkey-seg-toggle">
                  <button type="button" class="hotkey-seg-btn ${!hk.enabled ? "active" : ""}" data-hk-master="0">ВЫКЛ</button>
                  <button type="button" class="hotkey-seg-btn ${hk.enabled ? "active" : ""}" data-hk-master="1">ВКЛ</button>
                </div>
              </div>
              <div class="hotkey-cell">
                <button type="button" class="hotkey-keycap-btn ${recordingTarget === "toggle_overlay" ? "recording" : ""}" data-record-kb="toggle_overlay">
                  ${renderKeycapMarkup(hk.toggle_overlay?.kb, recordingTarget === "toggle_overlay")}
                </button>
                ${hk.toggle_overlay?.kb ? `<button type="button" class="hotkey-clear-btn" data-clear-kb="toggle_overlay" title="Очистить">✕</button>` : ""}
              </div>
              <div class="hotkey-cell">
                ${renderGamepadSelect('data-pad-key="toggle_overlay"', hk.toggle_overlay?.pad)}
              </div>
            </div>

            <!-- Aim (ADS) -->
            <div class="hotkey-grid-row ${hk.aim?.action === "none" ? "hotkey-row-muted" : ""}">
              <div class="hotkey-cell hotkey-cell-label">
                <span class="hotkey-action-name">🎯 Прицеливание</span>
                <select class="input-box hotkey-action-select" data-hk-action="aim">
                  <option value="none" ${hk.aim?.action === "none" ? "selected" : ""}>Нет действия</option>
                  <option value="hide_hold" ${hk.aim?.action === "hide_hold" ? "selected" : ""}>Скрыть пока зажато</option>
                  <option value="show_hold" ${hk.aim?.action === "show_hold" ? "selected" : ""}>Показать пока зажато</option>
                  <option value="dim_hold" ${hk.aim?.action === "dim_hold" ? "selected" : ""}>Приглушить (30%)</option>
                  <option value="toggle_hide" ${hk.aim?.action === "toggle_hide" ? "selected" : ""}>Скрыть по нажатию</option>
                </select>
              </div>
              <div class="hotkey-cell">
                <button type="button" class="hotkey-keycap-btn ${recordingTarget === "aim" ? "recording" : ""}" data-record-kb="aim">
                  ${renderKeycapMarkup(hk.aim?.kb, recordingTarget === "aim")}
                </button>
                ${hk.aim?.kb ? `<button type="button" class="hotkey-clear-btn" data-clear-kb="aim" title="Очистить">✕</button>` : ""}
              </div>
              <div class="hotkey-cell">
                ${renderGamepadSelect('data-pad-key="aim"', hk.aim?.pad)}
              </div>
            </div>

            <!-- Fire -->
            <div class="hotkey-grid-row ${hk.fire?.action === "none" ? "hotkey-row-muted" : ""}">
              <div class="hotkey-cell hotkey-cell-label">
                <span class="hotkey-action-name">💥 Стрельба</span>
                <select class="input-box hotkey-action-select" data-hk-action="fire">
                  <option value="none" ${hk.fire?.action === "none" ? "selected" : ""}>Нет действия</option>
                  <option value="hide_hold" ${hk.fire?.action === "hide_hold" ? "selected" : ""}>Скрыть пока зажато</option>
                  <option value="show_hold" ${hk.fire?.action === "show_hold" ? "selected" : ""}>Показать пока зажато</option>
                  <option value="expand_hold" ${hk.fire?.action === "expand_hold" ? "selected" : ""}>Расширять зазор (Отдача)</option>
                  <option value="random_color" ${hk.fire?.action === "random_color" ? "selected" : ""}>Случайный цвет (Фан)</option>
                </select>
              </div>
              <div class="hotkey-cell">
                <button type="button" class="hotkey-keycap-btn ${recordingTarget === "fire" ? "recording" : ""}" data-record-kb="fire">
                  ${renderKeycapMarkup(hk.fire?.kb, recordingTarget === "fire")}
                </button>
                ${hk.fire?.kb ? `<button type="button" class="hotkey-clear-btn" data-clear-kb="fire" title="Очистить">✕</button>` : ""}
              </div>
              <div class="hotkey-cell">
                ${renderGamepadSelect('data-pad-key="fire"', hk.fire?.pad)}
              </div>
            </div>

            <!-- Reload -->
            <div class="hotkey-grid-row ${hk.reload?.action === "none" ? "hotkey-row-muted" : ""}">
              <div class="hotkey-cell hotkey-cell-label">
                <span class="hotkey-action-name">🔄 Перезарядка</span>
                <select class="input-box hotkey-action-select" data-hk-action="reload">
                  <option value="none" ${hk.reload?.action === "none" ? "selected" : ""}>Нет действия</option>
                  <option value="hide_2s" ${hk.reload?.action === "hide_2s" ? "selected" : ""}>Скрыть на 2 сек</option>
                  <option value="hide_hold" ${hk.reload?.action === "hide_hold" ? "selected" : ""}>Скрыть пока зажато</option>
                </select>
              </div>
              <div class="hotkey-cell">
                <button type="button" class="hotkey-keycap-btn ${recordingTarget === "reload" ? "recording" : ""}" data-record-kb="reload">
                  ${renderKeycapMarkup(hk.reload?.kb, recordingTarget === "reload")}
                </button>
                ${hk.reload?.kb ? `<button type="button" class="hotkey-clear-btn" data-clear-kb="reload" title="Очистить">✕</button>` : ""}
              </div>
              <div class="hotkey-cell">
                ${renderGamepadSelect('data-pad-key="reload"', hk.reload?.pad)}
              </div>
            </div>

            <!-- Fun Randomizer Hotkey -->
            <div class="hotkey-grid-row">
              <div class="hotkey-cell hotkey-cell-label">
                <span class="hotkey-action-name">🎲 Случайный прицел</span>
                <select class="input-box hotkey-action-select" data-hk-action="randomize">
                  <option value="playable" ${hk.randomize?.action === "playable" ? "selected" : ""}>Игровой режим</option>
                  <option value="chaos" ${hk.randomize?.action === "chaos" ? "selected" : ""}>Хаос / Фан</option>
                </select>
              </div>
              <div class="hotkey-cell">
                <button type="button" class="hotkey-keycap-btn ${recordingTarget === "randomize" ? "recording" : ""}" data-record-kb="randomize">
                  ${renderKeycapMarkup(hk.randomize?.kb, recordingTarget === "randomize")}
                </button>
                ${hk.randomize?.kb ? `<button type="button" class="hotkey-clear-btn" data-clear-kb="randomize" title="Очистить">✕</button>` : ""}
              </div>
              <div class="hotkey-cell">
                ${renderGamepadSelect('data-pad-key="randomize"', hk.randomize?.pad)}
              </div>
            </div>
          </div>

          <div class="hotkey-tip-box">
            <strong>Подсказка:</strong> Чтобы назначить клавишу или кнопку мыши (включая <strong>Mouse4 / Mouse5</strong>), нажмите на поле бинда и нажмите нужную клавишу (клик внутри поля — <strong>LeftClick</strong>, клик снаружи или <strong>Esc</strong> — отмена).
            Если <strong>Shift+Alt</strong> в Windows переключает раскладку, выберите <strong>F8</strong>, <strong>Alt+Z</strong> или <strong>Mouse4</strong>.
            Для «Прицеливание», «Стрельба» и «Перезарядка» сначала выберите действие вместо «Нет действия» и включите оверлей.
          </div>

          <div class="hotkey-section-head">🎯 БЫСТРЫЙ ДОСТУП К ПРИЦЕЛАМ</div>
          <div class="hotkey-table">
            <div class="hotkey-grid-row hotkey-header">
              <div class="hotkey-cell">ПРИЦЕЛЫ</div>
              <div class="hotkey-cell">🖥 Клавиатура / Мышь</div>
              <div class="hotkey-cell">🎮 Геймпад</div>
            </div>

            ${slots
              .map((slot) => {
                const slotRecKey = `slot:${slot.id}`;
                const col = resolveColor(slot.settings || {});
                return `
                <div class="hotkey-grid-row">
                  <div class="hotkey-cell" style="justify-content:space-between">
                    <div style="display:flex;align-items:center;gap:8px;min-width:0;flex:1">
                      <span style="width:12px;height:12px;border-radius:50%;background:${escapeHtml(col.hex)};flex-shrink:0;border:1px solid rgba(255,255,255,0.25)"></span>
                      <select class="input-box" data-slot-select="${escapeHtml(slot.id)}" style="padding:5px 8px;font-size:12.5px;flex:1;min-width:0">
                        <option value="">${escapeHtml(slot.crosshair_name || "Текущий прицел")}</option>
                        ${allBindable
                          .map(
                            (b) =>
                              `<option value="${escapeHtml(b.id)}" ${slot.crosshair_id === b.id ? "selected" : ""}>${escapeHtml(b.name)}</option>`
                          )
                          .join("")}
                      </select>
                    </div>
                    <button type="button" class="hotkey-clear-btn" data-del-slot="${escapeHtml(slot.id)}" title="Удалить слот">✕</button>
                  </div>
                  <div class="hotkey-cell">
                    <button type="button" class="hotkey-keycap-btn ${recordingTarget === slotRecKey ? "recording" : ""}" data-record-kb="${escapeHtml(slotRecKey)}">
                      ${renderKeycapMarkup(slot.kb, recordingTarget === slotRecKey)}
                    </button>
                    ${slot.kb ? `<button type="button" class="hotkey-clear-btn" data-clear-kb="${escapeHtml(slotRecKey)}" title="Очистить">✕</button>` : ""}
                  </div>
                  <div class="hotkey-cell">
                    ${renderGamepadSelect(`data-pad-key="${escapeHtml(slotRecKey)}"`, slot.pad)}
                  </div>
                </div>
              `;
              })
              .join("")}

            <div class="hotkey-grid-row">
              <div class="hotkey-cell" style="grid-column:1/-1">
                <button type="button" class="hotkey-add-btn" id="btn-add-hotkey-slot">
                  <span class="hotkey-key-pill" style="color:var(--accent)">+</span>
                  <span>Новый</span>
                </button>
                <span class="card-caption" style="margin-left:8px">
                  Привяжите любой прицел из коллекции к клавише или боковой кнопке мыши (Mouse4 / Mouse5) для смены прямо в игре
                </span>
              </div>
            </div>
          </div>
        </section>
      `;
    }

    function renderSavedTab() {
      const allSaved = store.savedCrosshairs || [];
      const q = savedSearch.trim().toLowerCase();
      const filtered = q
        ? allSaved.filter((item) =>
            `${item.name} ${item.game} ${item.tag} ${item.notes}`.toLowerCase().includes(q)
          )
        : allSaved;

      return `
        <section class="card">
          <div class="card-header" style="flex-wrap:wrap">
            <div>
              <h2 class="card-title">Мои сохранённые прицелы</h2>
              <div class="card-caption">Хранятся отдельно для активного аккаунта «${escapeHtml(store.activeAccount?.email || store.activeAccount?.name || "Гость")}»</div>
            </div>
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              <button type="button" class="btn btn-ghost btn-sm" id="btn-import-ch">Импорт JSON</button>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-export-ch">Экспорт JSON</button>
              <button type="button" class="btn btn-primary btn-sm" id="btn-save-new-from-saved">+ Сохранить текущий</button>
            </div>
          </div>

          <div class="filter-toolbar" style="justify-content:space-between;margin-bottom:16px">
            <input
              id="saved-ch-search"
              class="input-box"
              type="search"
              placeholder="Поиск по названию, игре или тегу..."
              value="${escapeHtml(savedSearch)}"
            />
            ${renderCardBgToolbarHtml(cardPreviewBg)}
          </div>

          ${
            allSaved.length === 0
              ? `
              <div class="empty-state">
                <div style="font-size:15px;font-weight:700;color:var(--text-primary);margin-bottom:6px">
                  Коллекция прицелов пока пуста
                </div>
                <div style="margin-bottom:14px">
                  Настройте свой прицел в редакторе и нажмите «Сохранить прицел», либо добавьте готовые варианты из каталога про-игроков.
                </div>
                <div style="display:flex;gap:8px;justify-content:center;flex-wrap:wrap">
                  <button type="button" class="btn btn-primary btn-sm" id="btn-empty-save-current">Сохранить текущий прицел</button>
                  <button type="button" class="btn btn-ghost btn-sm" id="btn-empty-open-catalog">Открыть каталог прицелов</button>
                </div>
              </div>
              `
              : filtered.length === 0
                ? `<div class="empty-state">По запросу «${escapeHtml(savedSearch)}» ничего не найдено.</div>`
                : `
                <div class="crosshair-grid">
                  ${filtered
                    .map((item) => {
                      const col = resolveColor(item.settings || {});
                      return `
                      <article class="crosshair-card ${editingSavedId === item.id ? "active" : ""}">
                        <div class="crosshair-mini-wrap">
                          <canvas data-mini-ch-saved="${escapeHtml(item.id)}" width="300" height="112"></canvas>
                          <span class="crosshair-mini-badge">${escapeHtml(item.game || "CS2 / VAL")}</span>
                          <span class="crosshair-mini-color" style="background:${col.hex}" title="${escapeHtml(col.name)}"></span>
                        </div>
                        <div class="crosshair-card-head">
                          <div style="min-width:0">
                            <h3 class="crosshair-card-title">${escapeHtml(item.name)}</h3>
                            <div class="crosshair-card-sub">${escapeHtml(item.tag || "Свой")}</div>
                          </div>
                          <button type="button" class="btn btn-ghost btn-sm" data-edit-saved-ch="${escapeHtml(item.id)}" title="Изменить название и заметку">Изм.</button>
                        </div>
                        ${item.notes ? `<p class="crosshair-card-desc">${escapeHtml(item.notes)}</p>` : ""}
                        <div class="crosshair-specs">${formatSpecChips(item.settings || {})}</div>
                        <div class="crosshair-card-actions">
                          <div class="crosshair-card-actions-group">
                            <button type="button" class="btn btn-primary btn-sm" data-apply-saved-ch="${escapeHtml(item.id)}">Применить</button>
                            <button type="button" class="btn btn-ghost btn-sm" data-overlay-saved-ch="${escapeHtml(item.id)}">В оверлей</button>
                          </div>
                          <div class="crosshair-card-actions-group">
                            <button type="button" class="btn btn-ghost btn-sm" data-copy-saved-cs2="${escapeHtml(item.id)}" title="Копировать команды CS2">CS2</button>
                            <button type="button" class="btn btn-ghost btn-sm" data-copy-saved-val="${escapeHtml(item.id)}" title="Копировать код VALORANT">VAL</button>
                            <button type="button" class="btn btn-danger-ghost btn-sm" data-del-saved-ch="${escapeHtml(item.id)}" title="Удалить">✕</button>
                          </div>
                        </div>
                      </article>
                    `;
                    })
                    .join("")}
                </div>
                `
          }
        </section>
      `;
    }

    function renderCatalogTab() {
      const catalog = store.crosshairCatalog || [];
      const q = catalogSearch.trim().toLowerCase();
      const filtered = catalog.filter((item) => {
        if (catalogCategory !== "all" && item.category !== catalogCategory) return false;
        if (!q) return true;
        return `${item.name} ${item.subtitle} ${item.game} ${item.description}`.toLowerCase().includes(q);
      });

      const savedNames = new Set((store.savedCrosshairs || []).map((c) => c.name.toLowerCase()));

      return `
        <section class="card">
          <div class="card-header" style="flex-wrap:wrap">
            <div>
              <h2 class="card-title">Каталог прицелов</h2>
              <div class="card-caption">
                Популярные про-прицелы CS2, VALORANT, ван-тап точки, T-стиль и готовые тактические оверлеи
              </div>
            </div>
            ${renderCardBgToolbarHtml(cardPreviewBg)}
          </div>

          <div class="filter-toolbar" style="justify-content:space-between;margin-bottom:16px">
            <div class="pill-group" id="catalog-cat-pills">
              ${CATALOG_CATEGORIES.map(
                (cat) => `
                <button type="button" class="pill-btn ${catalogCategory === cat.id ? "active" : ""}" data-cat="${cat.id}">
                  ${escapeHtml(cat.label)}
                </button>`
              ).join("")}
            </div>
            <input
              id="catalog-ch-search"
              class="input-box"
              type="search"
              placeholder="Поиск игрока или стиля (donk, TenZ, точка)..."
              value="${escapeHtml(catalogSearch)}"
            />
          </div>

          ${
            filtered.length === 0
              ? `<div class="empty-state">В каталоге не найдено прицелов по заданному фильтру.</div>`
              : `
              <div class="crosshair-grid">
                ${filtered
                  .map((item) => {
                    const col = resolveColor(item.settings || {});
                    const alreadySaved = savedNames.has(item.name.toLowerCase());
                    return `
                    <article class="crosshair-card">
                      <div class="crosshair-mini-wrap">
                        <canvas data-mini-ch-cat="${escapeHtml(item.id)}" width="300" height="112"></canvas>
                        <span class="crosshair-mini-badge">${escapeHtml(item.game)}</span>
                        <span class="crosshair-mini-color" style="background:${col.hex}" title="${escapeHtml(col.name)}"></span>
                      </div>
                      <div class="crosshair-card-head">
                        <div style="min-width:0">
                          <h3 class="crosshair-card-title">${escapeHtml(item.name)}</h3>
                          <div class="crosshair-card-sub">${escapeHtml(item.subtitle)}</div>
                        </div>
                        ${alreadySaved ? `<span class="tag-chip">В коллекции</span>` : ""}
                      </div>
                      <p class="crosshair-card-desc">${escapeHtml(item.description)}</p>
                      <div class="crosshair-specs">${formatSpecChips(item.settings || {})}</div>
                      <div class="crosshair-card-actions">
                        <div class="crosshair-card-actions-group">
                          <button type="button" class="btn btn-primary btn-sm" data-apply-cat-ch="${escapeHtml(item.id)}">Применить</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-save-cat-ch="${escapeHtml(item.id)}">
                            ${alreadySaved ? "Сохранить ещё" : "+ В мои"}
                          </button>
                        </div>
                        <div class="crosshair-card-actions-group">
                          <button type="button" class="btn btn-ghost btn-sm" data-overlay-cat-ch="${escapeHtml(item.id)}" title="Вывести на монитор">Оверлей</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-copy-cat-cs2="${escapeHtml(item.id)}" title="Копировать CS2">CS2</button>
                          <button type="button" class="btn btn-ghost btn-sm" data-copy-cat-val="${escapeHtml(item.id)}" title="Копировать VALORANT">VAL</button>
                        </div>
                      </div>
                    </article>
                  `;
                  })
                  .join("")}
              </div>
              `
          }
        </section>
      `;
    }

    function bindEditorEvents() {
      const canvas = root.querySelector("#ch-canvas");

      let cs2ShareTimer = null;
      let cs2ShareSeq = 0;

      function refreshCs2ShareCode() {
        clearTimeout(cs2ShareTimer);
        const seq = ++cs2ShareSeq;
        cs2ShareTimer = setTimeout(async () => {
          try {
            const res = await api.encodeCrosshairCodes({ ...chState });
            if (seq !== cs2ShareSeq) return;
            const shareEl = root.querySelector("#ch-cs2-share-code");
            if (shareEl && res?.cs2_code) shareEl.value = res.cs2_code;
          } catch {
            // ignore transient errors
          }
        }, 60);
      }

      function drawEditor() {
        drawCrosshairOnCanvas(canvas, chState, chState.bg, editorZoom);
        const cs2El = root.querySelector("#ch-cs2-cmds");
        const valEl = root.querySelector("#ch-val-code");
        if (cs2El) cs2El.value = buildCs2CrosshairCommands(chState);
        if (valEl) valEl.value = buildValorantCrosshairCode(chState);
        refreshCs2ShareCode();

        if (store.overlay?.active) {
          pushOverlayThrottled();
        }
      }

      function bindPrecisionPair(id, key, { min, max, isInt = false, onChange = null } = {}) {
        const rangeEl = root.querySelector(`#${id}`);
        const numEl = root.querySelector(`#num-${id}`);
        if (!rangeEl || !numEl) return;

        const applyVal = (raw) => {
          let v = isInt ? parseInt(raw, 10) : parseFloat(raw);
          if (Number.isNaN(v)) return;
          v = Math.max(min, Math.min(max, v));
          if (!isInt) v = Math.round(v * 100) / 100;
          chState[key] = v;
          rangeEl.value = v;
          numEl.value = v;
          if (onChange) onChange(v);
          drawEditor();
          persistCrosshair();
        };

        rangeEl.addEventListener("input", (e) => applyVal(e.target.value));
        numEl.addEventListener("input", (e) => applyVal(e.target.value));
      }

      bindPrecisionPair("ch-length", "length", { min: 0, max: 20 });
      bindPrecisionPair("ch-thickness", "thickness", { min: 0.5, max: 6 });
      bindPrecisionPair("ch-gap", "gap", { min: -6, max: 15 });
      bindPrecisionPair("ch-alpha", "alpha", { min: 20, max: 255, isInt: true });
      bindPrecisionPair("ch-outline-thick", "outlineThickness", { min: 0.5, max: 4 });
      bindPrecisionPair("ch-dot-size", "dotSize", { min: 0.5, max: 6 });
      bindPrecisionPair("ch-rotation", "rotation", {
        min: 0,
        max: 90,
        isInt: true,
        onChange: (v) => {
          root.querySelectorAll("[data-rot-quick]").forEach((b) =>
            b.classList.toggle("active", Number(b.dataset.rotQuick) === v)
          );
        },
      });
      bindPrecisionPair("ch-ring-radius", "ringRadius", { min: 3, max: 36 });
      bindPrecisionPair("ch-ring-thick", "ringThickness", { min: 0.5, max: 4 });
      bindPrecisionPair("ov-scale", "overlayScale", { min: 0.5, max: 3.0 });

      root.querySelectorAll("[data-rot-quick]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const deg = Number(btn.dataset.rotQuick);
          chState.rotation = deg;
          root.querySelector("#ch-rotation").value = deg;
          root.querySelector("#num-ch-rotation").value = deg;
          root.querySelectorAll("[data-rot-quick]").forEach((b) =>
            b.classList.toggle("active", Number(b.dataset.rotQuick) === deg)
          );
          drawEditor();
          persistCrosshair();
        });
      });

      // Randomizer buttons
      const runRandom = (mode) => {
        pushUndo();
        editingSavedId = null;
        const { funName, settings } = generateRandomCrosshairClient(mode);
        lastRandomName = funName;
        Object.assign(chState, settings);
        persistCrosshair();
        if (store.overlay?.active) {
          pushOverlayThrottled();
        }
        render();
        showToast(mode === "chaos" ? `🤪 Хаос-прицел: «${funName}»` : `🎲 Рандом: «${funName}»`);
      };

      root.querySelector("#btn-rand-playable").addEventListener("click", () => runRandom("playable"));
      root.querySelector("#btn-rand-chaos").addEventListener("click", () => runRandom("chaos"));
      root.querySelector("#btn-ch-undo")?.addEventListener("click", () => {
        if (!undoStack.length) return;
        const prev = undoStack.pop();
        lastRandomName = "";
        Object.assign(chState, prev);
        persistCrosshair();
        if (store.overlay?.active) {
          pushOverlayThrottled();
        }
        render();
        showToast("Возвращён предыдущий прицел");
      });

      root.querySelector("#btn-save-ch-editor").addEventListener("click", () => {
        openSaveCrosshairModal(null, chState, lastRandomName);
      });

      const updateBtn = root.querySelector("#btn-update-editing-ch");
      if (updateBtn) {
        updateBtn.addEventListener("click", async () => {
          const item = (store.savedCrosshairs || []).find((c) => c.id === editingSavedId);
          if (!item) return;
          try {
            await api.saveCrosshair({
              id: item.id,
              name: item.name,
              game: item.game,
              tag: item.tag,
              notes: item.notes,
              settings: extractCoreSettings(chState),
            });
            store.savedCrosshairs = await api.listSavedCrosshairs();
            showToast(`Прицел «${item.name}» обновлён`);
          } catch (err) {
            showToast(err.message);
          }
        });
      }

      root.querySelector("#ov-monitor").addEventListener("change", (e) => {
        chState.monitorIndex = parseInt(e.target.value, 10) || 0;
        persistCrosshair();
        if (store.overlay?.active) {
          pushOverlayThrottled();
        }
      });

      root.querySelector("#ov-off-x").addEventListener("input", (e) => {
        chState.offsetX = parseInt(e.target.value, 10) || 0;
        persistCrosshair();
        if (store.overlay?.active) {
          pushOverlayThrottled();
        }
      });

      root.querySelector("#ov-off-y").addEventListener("input", (e) => {
        chState.offsetY = parseInt(e.target.value, 10) || 0;
        persistCrosshair();
        if (store.overlay?.active) {
          pushOverlayThrottled();
        }
      });

      root.querySelector("#btn-reset-overlay-pos").addEventListener("click", () => {
        chState.offsetX = 0;
        chState.offsetY = 0;
        chState.overlayScale = 1.0;
        root.querySelector("#ov-off-x").value = 0;
        root.querySelector("#ov-off-y").value = 0;
        root.querySelector("#ov-scale").value = 1.0;
        root.querySelector("#num-ov-scale").value = 1.0;
        persistCrosshair();
        if (store.overlay?.active) {
          pushOverlayThrottled();
        }
        showToast("Позиция оверлея сброшена в центр");
      });

      root.querySelector("#ch-outline").addEventListener("change", (e) => {
        chState.outline = e.target.checked;
        drawEditor();
        persistCrosshair();
      });
      root.querySelector("#ch-dot").addEventListener("change", (e) => {
        chState.dot = e.target.checked;
        drawEditor();
        persistCrosshair();
      });
      root.querySelector("#ch-tstyle").addEventListener("change", (e) => {
        chState.tStyle = e.target.checked;
        drawEditor();
        persistCrosshair();
      });
      root.querySelector("#ch-ring").addEventListener("change", (e) => {
        chState.ring = e.target.checked;
        const box = root.querySelector("#ch-ring-controls");
        if (box) {
          box.classList.toggle("hidden", !chState.ring);
          box.style.display = chState.ring ? "flex" : "none";
        }
        drawEditor();
        persistCrosshair();
      });

      // Swatches + native color + hex + outline color
      const nativeColEl = root.querySelector("#ch-color-native");
      const hexColEl = root.querySelector("#ch-color-hex");
      root.querySelectorAll("#ch-swatches .swatch-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const idx = Number(btn.dataset.colorIdx);
          chState.colorIdx = idx;
          chState.customColor = "";
          const sw = CROSSHAIR_SWATCHES[idx] || CROSSHAIR_SWATCHES[0];
          nativeColEl.value = sw.hex;
          hexColEl.value = sw.hex.toUpperCase();
          root.querySelectorAll("#ch-swatches .swatch-btn").forEach((b) =>
            b.classList.toggle("active", Number(b.dataset.colorIdx) === idx)
          );
          drawEditor();
          persistCrosshair();
        });
      });

      nativeColEl.addEventListener("input", (e) => {
        const hex = e.target.value.toLowerCase();
        chState.customColor = hex;
        hexColEl.value = hex.toUpperCase();
        root.querySelectorAll("#ch-swatches .swatch-btn").forEach((b) => b.classList.remove("active"));
        drawEditor();
        persistCrosshair();
      });

      hexColEl.addEventListener("input", (e) => {
        let val = e.target.value.trim();
        if (val && !val.startsWith("#")) val = `#${val}`;
        if (/^#[0-9a-fA-F]{6}$/.test(val)) {
          chState.customColor = val.toLowerCase();
          nativeColEl.value = val.toLowerCase();
          root.querySelectorAll("#ch-swatches .swatch-btn").forEach((b) => b.classList.remove("active"));
          drawEditor();
          persistCrosshair();
        }
      });

      root.querySelector("#ch-outline-color").addEventListener("input", (e) => {
        chState.outlineColor = e.target.value.toLowerCase();
        drawEditor();
        persistCrosshair();
      });

      root.querySelectorAll("#ch-bg-pills [data-bg], #ch-bg-game-grid [data-bg]").forEach((btn) => {
        btn.addEventListener("click", () => {
          chState.bg = btn.dataset.bg;
          root.querySelectorAll("#ch-bg-pills [data-bg], #ch-bg-game-grid [data-bg]").forEach((b) =>
            b.classList.toggle("active", b.dataset.bg === chState.bg)
          );
          const badge = root.querySelector("#ch-bg-badge");
          if (badge) badge.textContent = getBgMeta(chState.bg).label;
          drawEditor();
          persistCrosshair();
        });
      });

      root.querySelectorAll("#ch-zoom-pills .pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          editorZoom = Number(btn.dataset.zoom) || 1;
          root.querySelectorAll("#ch-zoom-pills .pill-btn").forEach((b) =>
            b.classList.toggle("active", Number(b.dataset.zoom) === editorZoom)
          );
          drawEditor();
        });
      });

      root.querySelectorAll("#ch-presets .pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const preset = CROSSHAIR_PRESETS[btn.dataset.preset];
          if (!preset) return;
          pushUndo();
          editingSavedId = null;
          lastRandomName = "";
          Object.assign(chState, preset);
          persistCrosshair();
          if (store.overlay?.active) {
            api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
          }
          render();
          showToast(`Применён пресет «${btn.textContent}»`);
        });
      });

      root.querySelector("#btn-copy-cs2-share")?.addEventListener("click", async () => {
        const val = root.querySelector("#ch-cs2-share-code")?.value;
        if (!val) return;
        await copyToClipboard(val);
        showToast(`CS2 Share-код скопирован: ${val}`);
      });

      const importCodeInp = root.querySelector("#ch-import-code-input");
      async function runImportCrosshairCode() {
        const raw = importCodeInp?.value?.trim() || "";
        if (!raw) {
          showToast("Вставьте код CSGO-..., 0;P;... или команды cl_crosshair*");
          return;
        }
        try {
          const decoded = await api.decodeCrosshairCode(raw);
          if (decoded?.settings) {
            Object.assign(chState, decoded.settings);
            persistCrosshair();
            if (store.overlay?.active) {
              api.updateOverlay(buildOverlayPayload(chState)).catch(() => {});
            }
            const sourceLabels = {
              cs2_code: "CS2 Share-код",
              valorant_code: "VALORANT",
              cs2_console: "консоль CS2",
            };
            render();
            showToast(`Прицел импортирован (${sourceLabels[decoded.source] || decoded.source})!`);
          }
        } catch (err) {
          showToast(err.message);
        }
      }

      root.querySelector("#btn-import-ch-code")?.addEventListener("click", runImportCrosshairCode);
      importCodeInp?.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          runImportCrosshairCode();
        }
      });

      root.querySelector("#btn-copy-val-ch").addEventListener("click", async () => {
        await copyToClipboard(root.querySelector("#ch-val-code").value);
        showToast("Код прицела VALORANT скопирован");
      });

      root.querySelector("#btn-copy-cs2-ch").addEventListener("click", async () => {
        await copyToClipboard(root.querySelector("#ch-cs2-cmds").value);
        showToast("Команды прицела CS2 скопированы");
      });

      drawEditor();
    }

    function bindHotkeysEvents() {
      function setKbForTarget(targetKey, combo) {
        if (targetKey.startsWith("slot:")) {
          const slotId = targetKey.slice(5);
          const slot = (hotkeysState.quick_slots || []).find((s) => s.id === slotId);
          if (slot) slot.kb = combo;
        } else if (hotkeysState[targetKey]) {
          hotkeysState[targetKey].kb = combo;
        }
      }

      function setPadForTarget(targetKey, padBtn) {
        if (targetKey.startsWith("slot:")) {
          const slotId = targetKey.slice(5);
          const slot = (hotkeysState.quick_slots || []).find((s) => s.id === slotId);
          if (slot) slot.pad = padBtn;
        } else if (hotkeysState[targetKey]) {
          hotkeysState[targetKey].pad = padBtn;
        }
      }

      root.querySelector("#btn-reset-hotkeys")?.addEventListener("click", async () => {
        stopRecording();
        hotkeysState = defaultHotkeysState();
        await persistHotkeys("Горячие клавиши сброшены по умолчанию");
        render();
      });

      root.querySelectorAll("[data-hk-master]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          hotkeysState.enabled = btn.dataset.hkMaster === "1";
          await persistHotkeys(
            hotkeysState.enabled ? "Глобальные горячие клавиши включены" : "Глобальные горячие клавиши выключены"
          );
          render();
        });
      });

      root.querySelectorAll("[data-quick-toggle-kb]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          stopRecording();
          hotkeysState.toggle_overlay.kb = btn.dataset.quickToggleKb;
          await persistHotkeys(`Переключение оверлея: ${hotkeysState.toggle_overlay.kb}`);
          render();
        });
      });

      root.querySelectorAll("[data-hk-action]").forEach((sel) => {
        sel.addEventListener("change", async () => {
          const key = sel.dataset.hkAction;
          if (hotkeysState[key]) {
            hotkeysState[key].action = sel.value;
            await persistHotkeys("Настройка действия сохранена");
            render();
          }
        });
      });

      root.querySelectorAll("[data-pad-key]").forEach((sel) => {
        sel.addEventListener("change", async () => {
          setPadForTarget(sel.dataset.padKey, sel.value);
          await persistHotkeys("Кнопка геймпада сохранена");
        });
      });

      root.querySelectorAll("[data-clear-kb]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          stopRecording();
          setKbForTarget(btn.dataset.clearKb, "");
          await persistHotkeys("Клавиша очищена");
          render();
        });
      });

      root.querySelectorAll("[data-record-kb]").forEach((btn) => {
        btn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          const targetKey = btn.dataset.recordKb;
          if (recordingTarget === targetKey) {
            stopRecording();
            render();
            return;
          }
          stopRecording();
          recordingTarget = targetKey;
          api.startHotkeyCapture().catch(() => {
            api.setHotkeysPaused(true).catch(() => {});
          });
          render();

          let finished = false;
          const finishCapture = async (combo, { fromNative = false } = {}) => {
            if (finished) return;
            finished = true;
            stopRecording({ skipBackendStop: fromNative });
            if (combo && combo !== "__CANCEL__") {
              setKbForTarget(targetKey, combo);
              await persistHotkeys(`Назначено: ${combo}`);
            }
            render();
          };

          const onKeyDown = (e) => {
            e.preventDefault();
            e.stopPropagation();
            const combo = keyEventToCombo(e);
            if (!combo) return;
            finishCapture(combo);
          };

          const onMouseDown = (e) => {
            const activeBtn = root.querySelector(`[data-record-kb="${CSS.escape(targetKey)}"]`);
            const clickedInside = Boolean(activeBtn && activeBtn.contains(e.target));
            // Left click outside the recording button cancels cleanly instead of overwriting with LeftClick
            if (e.button === 0 && !clickedInside) {
              finishCapture("__CANCEL__");
              return;
            }
            e.preventDefault();
            e.stopPropagation();
            const mName = mouseButtonToName(e.button);
            if (mName) {
              finishCapture(mName);
            }
          };

          const onCtxMenu = (e) => {
            e.preventDefault();
          };

          // Poll native Win32 key/mouse capture so Mouse4/Mouse5/Alt/F-keys/RU-layout always work
          const nativePollId = setInterval(async () => {
            if (finished) return;
            try {
              const res = await api.pollHotkeyCapture();
              if (!finished && res?.combo) {
                finishCapture(res.combo, { fromNative: true });
              }
            } catch {
              // Ignore transient poll errors
            }
          }, 55);

          const timerId = setTimeout(() => {
            window.addEventListener("keydown", onKeyDown, true);
            window.addEventListener("mousedown", onMouseDown, true);
            window.addEventListener("contextmenu", onCtxMenu, true);
          }, 90);

          cleanupRecorder = () => {
            finished = true;
            clearTimeout(timerId);
            clearInterval(nativePollId);
            window.removeEventListener("keydown", onKeyDown, true);
            window.removeEventListener("mousedown", onMouseDown, true);
            window.removeEventListener("contextmenu", onCtxMenu, true);
          };
        });
      });

      // Quick-access crosshair slots
      const allBindable = getBindableCrosshairs();
      const bindableMap = new Map(allBindable.map((b) => [b.id, b]));

      root.querySelector("#btn-add-hotkey-slot")?.addEventListener("click", async () => {
        const first = allBindable[0];
        const newSlot = {
          id: `slot_${Date.now().toString(36)}`,
          crosshair_id: first ? first.id : "",
          crosshair_name: first ? first.rawName : "Текущий прицел",
          settings: first ? extractCoreSettings(first.settings) : extractCoreSettings(chState),
          kb: "",
          pad: "",
        };
        hotkeysState.quick_slots = [...(hotkeysState.quick_slots || []), newSlot];
        await persistHotkeys("Добавлен слот быстрого доступа");
        render();
      });

      root.querySelectorAll("[data-slot-select]").forEach((sel) => {
        sel.addEventListener("change", async () => {
          const slotId = sel.dataset.slotSelect;
          const slot = (hotkeysState.quick_slots || []).find((s) => s.id === slotId);
          const chosen = bindableMap.get(sel.value);
          if (!slot || !chosen) return;
          slot.crosshair_id = chosen.id;
          slot.crosshair_name = chosen.rawName;
          slot.settings = extractCoreSettings(chosen.settings);
          await persistHotkeys(`Слот привязан к «${chosen.rawName}»`);
          render();
        });
      });

      root.querySelectorAll("[data-del-slot]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const slotId = btn.dataset.delSlot;
          hotkeysState.quick_slots = (hotkeysState.quick_slots || []).filter((s) => s.id !== slotId);
          await persistHotkeys("Слот удалён");
          render();
        });
      });
    }

    function bindSavedEvents() {
      const savedMap = new Map((store.savedCrosshairs || []).map((c) => [c.id, c]));

      root.querySelectorAll("canvas[data-mini-ch-saved]").forEach((canvas) => {
        const item = savedMap.get(canvas.dataset.miniChSaved);
        if (item) {
          drawCrosshairOnCanvas(canvas, item.settings || {}, cardPreviewBg, 0.92);
        }
      });

      root.querySelector("#btn-save-new-from-saved")?.addEventListener("click", () => {
        openSaveCrosshairModal(null, chState);
      });

      root.querySelector("#btn-empty-save-current")?.addEventListener("click", () => {
        openSaveCrosshairModal(null, chState);
      });

      root.querySelector("#btn-empty-open-catalog")?.addEventListener("click", () => {
        activeTab = "catalog";
        render();
      });

      root.querySelector("#btn-export-ch")?.addEventListener("click", async () => {
        try {
          const { filename, content } = await api.exportCrosshairs();
          const saved = await api.saveTextFile(filename, content);
          if (saved.saved) {
            showToast(`Коллекция прицелов сохранена: ${saved.path}`);
          }
        } catch (err) {
          showToast(err.message);
        }
      });

      root.querySelector("#btn-import-ch")?.addEventListener("click", openImportCrosshairsModal);

      const searchEl = root.querySelector("#saved-ch-search");
      if (searchEl) {
        searchEl.addEventListener("input", (e) => {
          savedSearch = e.target.value;
          const pos = e.target.selectionStart;
          render();
          const nextEl = root.querySelector("#saved-ch-search");
          if (nextEl) {
            nextEl.focus();
            nextEl.setSelectionRange(pos, pos);
          }
        });
      }

      root.querySelectorAll("[data-card-bg]").forEach((btn) => {
        btn.addEventListener("click", () => {
          cardPreviewBg = btn.dataset.cardBg;
          render();
        });
      });
      root.querySelector("[data-card-bg-select]")?.addEventListener("change", (e) => {
        cardPreviewBg = e.target.value;
        render();
      });

      root.querySelectorAll("[data-apply-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = savedMap.get(btn.dataset.applySavedCh);
          if (!item) return;
          editingSavedId = item.id;
          applySettingsToEditor(item.settings, { switchToEditor: true, label: item.name });
        });
      });

      root.querySelectorAll("[data-overlay-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = savedMap.get(btn.dataset.overlaySavedCh);
          if (!item) return;
          editingSavedId = item.id;
          applyAndLaunchOverlay(item.settings, item.name);
        });
      });

      root.querySelectorAll("[data-edit-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const item = savedMap.get(btn.dataset.editSavedCh);
          if (item) openSaveCrosshairModal(item, item.settings);
        });
      });

      root.querySelectorAll("[data-copy-saved-cs2]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const item = savedMap.get(btn.dataset.copySavedCs2);
          if (!item) return;
          await copyToClipboard(buildCs2CrosshairCommands(item.settings));
          showToast(`Команды CS2 для «${item.name}» скопированы`);
        });
      });

      root.querySelectorAll("[data-copy-saved-val]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const item = savedMap.get(btn.dataset.copySavedVal);
          if (!item) return;
          await copyToClipboard(buildValorantCrosshairCode(item.settings));
          showToast(`Код VALORANT для «${item.name}» скопирован`);
        });
      });

      root.querySelectorAll("[data-del-saved-ch]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const id = btn.dataset.delSavedCh;
          const item = savedMap.get(id);
          try {
            await api.deleteSavedCrosshair(id);
            if (editingSavedId === id) editingSavedId = null;
            store.savedCrosshairs = await api.listSavedCrosshairs();
            render();
            showToast(item ? `Прицел «${item.name}» удалён` : "Прицел удалён");
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    }

    function bindCatalogEvents() {
      const catMap = new Map((store.crosshairCatalog || []).map((c) => [c.id, c]));

      root.querySelectorAll("canvas[data-mini-ch-cat]").forEach((canvas) => {
        const item = catMap.get(canvas.dataset.miniChCat);
        if (item) {
          drawCrosshairOnCanvas(canvas, item.settings || {}, cardPreviewBg, 0.92);
        }
      });

      root.querySelectorAll("#catalog-cat-pills .pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          catalogCategory = btn.dataset.cat;
          render();
        });
      });

      root.querySelectorAll("[data-card-bg]").forEach((btn) => {
        btn.addEventListener("click", () => {
          cardPreviewBg = btn.dataset.cardBg;
          render();
        });
      });
      root.querySelector("[data-card-bg-select]")?.addEventListener("change", (e) => {
        cardPreviewBg = e.target.value;
        render();
      });

      const searchEl = root.querySelector("#catalog-ch-search");
      if (searchEl) {
        searchEl.addEventListener("input", (e) => {
          catalogSearch = e.target.value;
          const pos = e.target.selectionStart;
          render();
          const nextEl = root.querySelector("#catalog-ch-search");
          if (nextEl) {
            nextEl.focus();
            nextEl.setSelectionRange(pos, pos);
          }
        });
      }

      root.querySelectorAll("[data-apply-cat-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.applyCatCh);
          if (!item) return;
          editingSavedId = null;
          applySettingsToEditor(item.settings, { switchToEditor: true, label: item.name });
        });
      });

      root.querySelectorAll("[data-overlay-cat-ch]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.overlayCatCh);
          if (!item) return;
          editingSavedId = null;
          applyAndLaunchOverlay(item.settings, item.name);
        });
      });

      root.querySelectorAll("[data-save-cat-ch]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.saveCatCh);
          if (!item) return;
          try {
            await api.saveCrosshair({
              name: item.name,
              game: item.game,
              tag: "Каталог",
              notes: item.description,
              settings: item.settings,
              from_catalog: true,
            });
            store.savedCrosshairs = await api.listSavedCrosshairs();
            render();
            showToast(`Прицел «${item.name}» добавлен в «Мои прицелы»`);
          } catch (err) {
            handleProError(err, store, () => render());
          }
        });
      });

      root.querySelectorAll("[data-copy-cat-cs2]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.copyCatCs2);
          if (!item) return;
          await copyToClipboard(buildCs2CrosshairCommands(item.settings));
          showToast(`Команды CS2 для «${item.name}» скопированы`);
        });
      });

      root.querySelectorAll("[data-copy-cat-val]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (!isPro(store)) {
            openProUpgradeModal(store, { featureId: "pro_crosshairs_catalog", onActivated: () => render() });
            return;
          }
          const item = catMap.get(btn.dataset.copyCatVal);
          if (!item) return;
          await copyToClipboard(buildValorantCrosshairCode(item.settings));
          showToast(`Код VALORANT для «${item.name}» скопирован`);
        });
      });
    }

    function render() {
      const activeOverlay = Boolean(store.overlay?.active);
      const savedCount = (store.savedCrosshairs || []).length;
      const catalogCount = (store.crosshairCatalog || []).length;
      const toggleHint = hotkeysState.enabled && hotkeysState.toggle_overlay?.kb
        ? ` · Хоткей: ${hotkeysState.toggle_overlay.kb}`
        : "";

      root.innerHTML = `
        <div class="stack-lg">
          ${renderSectionHero({
            banner: "assets/banners/crosshair.svg",
            eyebrow: "Crosshair Lab · Рандомайзер · Горячие клавиши",
            title: "Лаборатория прицелов",
            description:
              "Точный редактор (шаг 0.1, HEX-цвет, поворот, кольцо), фановый рандомайзер, глобальные горячие клавиши и оверлей прицела.",
            chips: [
              isPro(store)
                ? `Мои прицелы: ${savedCount}`
                : `Мои прицелы: ${savedCount} / ${store.license?.limits?.free_max_crosshairs ?? 3} (Free)`,
              `Каталог: ${catalogCount}`,
              activeOverlay ? "Оверлей прицела активен" : "Оверлей прицела",
            ],
          })}

          <!-- Screen Overlay Control Banner -->
          <section class="tweaks-banner ${activeOverlay ? "admin-ok" : ""}" id="overlay-banner">
            <div class="tweaks-banner-left">
              <span class="status-dot ${activeOverlay ? "ok" : "warn"}" id="overlay-dot"></span>
              <div>
                <div style="font-weight:700" id="overlay-status-title">
                  ${activeOverlay ? "Экранный прицел активен на мониторе" : "Экранный оверлей выключен"}${escapeHtml(toggleHint)}
                </div>
                <div class="card-caption">
                  Поверх окон, полностью прозрачен для кликов мыши, обновляется мгновенно. Для игр используйте режим «Окно без рамки» (Borderless).
                </div>
              </div>
            </div>
            <button
              type="button"
              class="btn ${activeOverlay ? "btn-ghost" : "btn-primary"}"
              id="btn-toggle-overlay"
            >
              ${activeOverlay ? "Выключить оверлей" : "Поставить на монитор"}
            </button>
          </section>

          <!-- Subtabs -->
          <div class="subtabs" id="crosshair-subtabs">
            <button type="button" class="subtab-btn ${activeTab === "editor" ? "active" : ""}" data-ch-tab="editor">
              Редактор и рандом
            </button>
            <button type="button" class="subtab-btn ${activeTab === "hotkeys" ? "active" : ""}" data-ch-tab="hotkeys">
              Горячие клавиши ${hotkeysState.enabled ? `<span class="subtab-count">ВКЛ</span>` : ""}
            </button>
            <button type="button" class="subtab-btn ${activeTab === "saved" ? "active" : ""}" data-ch-tab="saved">
              Мои прицелы <span class="subtab-count">${isPro(store) ? savedCount : `${savedCount}/${store.license?.limits?.free_max_crosshairs ?? 3}`}</span>
            </button>
            <button type="button" class="subtab-btn ${activeTab === "catalog" ? "active" : ""}" data-ch-tab="catalog">
              Каталог прицелов ${!isPro(store) ? proBadgeHtml() : ""} <span class="subtab-count">${catalogCount}</span>
            </button>
          </div>

          ${
            activeTab === "editor"
              ? renderEditorTab()
              : activeTab === "hotkeys"
                ? renderHotkeysTab()
                : activeTab === "saved"
                  ? renderSavedTab()
                  : renderCatalogTab()
          }

          ${renderAdBannerHtml(store, "tools_banner")}
        </div>
      `;

      bindAdBanners(root, store, () =>
        openProUpgradeModal(store, { onActivated: () => render() })
      );

      root.querySelectorAll("#crosshair-subtabs .subtab-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          stopRecording();
          activeTab = btn.dataset.chTab;
          render();
          if (activeTab === "hotkeys") {
            refreshHotkeysStatus({ rerender: true });
          }
        });
      });

      root.querySelector("#btn-toggle-overlay").addEventListener("click", async () => {
        try {
          if (store.overlay?.active) {
            store.overlay = await api.stopOverlay();
            showToast("Оверлей прицела выключен");
          } else {
            store.overlay = await api.startOverlay(buildOverlayPayload(chState));
            showToast("Прицел установлен на монитор");
          }
          render();
        } catch (err) {
          handleProError(err, store, () => render());
        }
      });

      if (activeTab === "editor") {
        bindEditorEvents();
      } else if (activeTab === "hotkeys") {
        bindHotkeysEvents();
      } else if (activeTab === "saved") {
        bindSavedEvents();
      } else {
        bindCatalogEvents();
      }
    }

    // Keep UI synchronized when user toggles overlay or swaps crosshair via global hotkey
    let lastKnownOverlayVer = store.overlay?.version ?? -1;
    let lastKnownOverlayActive = Boolean(store.overlay?.active);
    const syncInterval = setInterval(async () => {
      if (disposed || document.hidden || recordingTarget) return;
      const activeTag = document.activeElement?.tagName;
      if (activeTag && ["INPUT", "SELECT", "TEXTAREA"].includes(activeTag)) return;
      try {
        const ov = await api.getOverlayState();
        if (disposed) return;
        const ver = ov?.version ?? 0;
        const activeChanged = Boolean(ov?.active) !== lastKnownOverlayActive;
        const verChanged = ver !== lastKnownOverlayVer;
        let hkStatusChanged = false;
        if (activeTab === "hotkeys") {
          const st = await api.getHotkeysStatus().catch(() => null);
          if (disposed) return;
          if (st) {
            hkStatusChanged =
              st.running !== hotkeyServiceStatus.running ||
              st.is_low_integrity !== hotkeyServiceStatus.is_low_integrity ||
              st.last_event !== hotkeyServiceStatus.last_event ||
              st.last_error !== hotkeyServiceStatus.last_error;
            hotkeyServiceStatus = st;
          }
        }
        if (activeChanged || verChanged || hkStatusChanged) {
          lastKnownOverlayVer = ver;
          lastKnownOverlayActive = Boolean(ov?.active);
          store.overlay = ov;
          const fresh = await api.getCrosshairSettings();
          if (disposed) return;
          if (fresh) {
            const changed = JSON.stringify(extractCoreSettings(fresh)) !== JSON.stringify(extractCoreSettings(chState));
            if (changed || activeChanged || hkStatusChanged) {
              Object.assign(chState, fresh);
              store.crosshairSettings = { ...chState };
              render();
            }
          }
        }
      } catch {
        // Ignore transient errors during unmount
      }
    }, 1100);

    render();
    refreshHotkeysStatus({ rerender: true });

    return () => {
      disposed = true;
      clearInterval(syncInterval);
      if (overlayThrottleTimer) {
        clearTimeout(overlayThrottleTimer);
        overlayThrottleTimer = null;
      }
      if (saveTimer) {
        clearTimeout(saveTimer);
        saveTimer = null;
        api.updateCrosshairSettings(chState).catch(() => {});
      }
      stopRecording();
      window.removeEventListener("mouseup", preventSideNav, true);
      window.removeEventListener("auxclick", preventSideNav, true);
    };
  };
}
