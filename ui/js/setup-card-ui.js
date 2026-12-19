/** Portable Setup Share Card (`GESETUP-...`) & 1200x630 PNG Esports Card renderer. */

import { api } from "./bridge.js";
import { copyToClipboard, escapeHtml, openModal, showToast } from "./ui-helpers.js";

const SWATCH_HEX = ["#22ff55", "#00f0ff", "#ffffff", "#ffe600", "#ff33aa", "#ff3333"];

function roundRectPath(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function drawReticleLogo(ctx, cx, cy, radius, accent, accent2) {
  ctx.save();
  const grad = ctx.createLinearGradient(cx - radius, cy - radius, cx + radius, cy + radius);
  grad.addColorStop(0, accent);
  grad.addColorStop(1, accent2);

  // Outer rounded badge
  roundRectPath(ctx, cx - radius, cy - radius, radius * 2, radius * 2, radius * 0.42);
  ctx.fillStyle = "rgba(15, 23, 42, 0.9)";
  ctx.fill();
  ctx.lineWidth = 2.5;
  ctx.strokeStyle = grad;
  ctx.stroke();

  // Reticle ring + 4 ticks + dot
  const r = radius * 0.52;
  ctx.beginPath();
  ctx.arc(cx, cy, r, 0, Math.PI * 2);
  ctx.strokeStyle = accent;
  ctx.lineWidth = 2.4;
  ctx.stroke();

  const tickIn = r * 0.65;
  const tickOut = r * 1.28;
  ctx.beginPath();
  ctx.moveTo(cx, cy - tickOut);
  ctx.lineTo(cx, cy - tickIn);
  ctx.moveTo(cx, cy + tickIn);
  ctx.lineTo(cx, cy + tickOut);
  ctx.moveTo(cx - tickOut, cy);
  ctx.lineTo(cx - tickIn, cy);
  ctx.moveTo(cx + tickIn, cy);
  ctx.lineTo(cx + tickOut, cy);
  ctx.strokeStyle = "#f8fafc";
  ctx.lineWidth = 2.4;
  ctx.lineCap = "round";
  ctx.stroke();

  ctx.beginPath();
  ctx.arc(cx, cy, 3.5, 0, Math.PI * 2);
  ctx.fillStyle = accent;
  ctx.fill();
  ctx.restore();
}

function drawMiniCrosshair(ctx, cx, cy, ch) {
  if (!ch) return;
  const color =
    ch.customColor && /^#[0-9a-fA-F]{6}$/.test(ch.customColor)
      ? ch.customColor
      : SWATCH_HEX[ch.colorIdx] || SWATCH_HEX[0];
  const scale = 2.6;
  const len = Math.max(0, Number(ch.length ?? 4)) * scale;
  const thick = Math.max(1.2, Number(ch.thickness ?? 1) * scale);
  const gap = Math.max(1, (Number(ch.gap ?? -2) + 4) * scale);
  const outline = Boolean(ch.outline ?? true);

  ctx.save();
  ctx.globalAlpha = Math.max(0.15, Math.min(1, Number(ch.alpha ?? 255) / 255));
  const drawArm = (x, y, w, h) => {
    if (outline) {
      ctx.fillStyle = "rgba(0,0,0,0.9)";
      ctx.fillRect(x - 1.5, y - 1.5, w + 3, h + 3);
    }
    ctx.fillStyle = color;
    ctx.fillRect(x, y, w, h);
  };
  if (len > 0.5) {
    drawArm(cx - gap - len, cy - thick / 2, len, thick); // Left
    drawArm(cx + gap, cy - thick / 2, len, thick); // Right
    drawArm(cx - thick / 2, cy + gap, thick, len); // Bottom
    if (!ch.tStyle) {
      drawArm(cx - thick / 2, cy - gap - len, thick, len); // Top
    }
  }
  if (ch.dot) {
    const ds = Math.max(2.5, (Number(ch.dotSize) || Number(ch.thickness) || 1.2) * scale);
    drawArm(cx - ds / 2, cy - ds / 2, ds, ds);
  }
  ctx.restore();
}

export function renderSetupCardCanvas(canvas, setup, shareCode) {
  const W = 1200;
  const H = 630;
  canvas.width = W;
  canvas.height = H;
  const ctx = canvas.getContext("2d");

  const cs = getComputedStyle(document.documentElement);
  const accent = cs.getPropertyValue("--accent").trim() || "#38bdf8";
  const accent2 = cs.getPropertyValue("--accent-secondary").trim() || "#818cf8";

  // Deep esports gradient background
  const bg = ctx.createLinearGradient(0, 0, W, H);
  bg.addColorStop(0, "#090d16");
  bg.addColorStop(0.55, "#0f172a");
  bg.addColorStop(1, "#0b1120");
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, W, H);

  // Accent radial glows
  const glow1 = ctx.createRadialGradient(180, 90, 20, 180, 90, 420);
  glow1.addColorStop(0, "rgba(56, 189, 248, 0.22)");
  glow1.addColorStop(1, "rgba(56, 189, 248, 0)");
  ctx.fillStyle = glow1;
  ctx.fillRect(0, 0, W, H);

  const glow2 = ctx.createRadialGradient(1040, 540, 20, 1040, 540, 440);
  glow2.addColorStop(0, "rgba(129, 140, 248, 0.20)");
  glow2.addColorStop(1, "rgba(129, 140, 248, 0)");
  ctx.fillStyle = glow2;
  ctx.fillRect(0, 0, W, H);

  // Subtle tactical grid
  ctx.strokeStyle = "rgba(148, 163, 184, 0.06)";
  ctx.lineWidth = 1;
  for (let x = 0; x < W; x += 48) {
    ctx.beginPath();
    ctx.moveTo(x, 0);
    ctx.lineTo(x, H);
    ctx.stroke();
  }
  for (let y = 0; y < H; y += 48) {
    ctx.beginPath();
    ctx.moveTo(0, y);
    ctx.lineTo(W, y);
    ctx.stroke();
  }

  // Outer framed border
  roundRectPath(ctx, 26, 26, W - 52, H - 52, 24);
  ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
  ctx.lineWidth = 1.5;
  ctx.stroke();

  // Top header: GameEdit logo + brand + game pill
  drawReticleLogo(ctx, 88, 86, 28, accent, accent2);
  ctx.fillStyle = "#f8fafc";
  ctx.font = "800 30px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText("GameEdit", 132, 84);
  ctx.fillStyle = "#94a3b8";
  ctx.font = "600 14px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText("ESPORTS AIM SETUP CARD", 132, 108);

  // Game pill on top right
  const gameText = String(setup.game_name || setup.game_id || "CS2").toUpperCase();
  ctx.font = "700 18px 'Segoe UI', system-ui, sans-serif";
  const pillW = Math.min(340, ctx.measureText(gameText).width + 44);
  roundRectPath(ctx, W - 64 - pillW, 60, pillW, 46, 23);
  const pillGrad = ctx.createLinearGradient(W - 64 - pillW, 60, W - 64, 106);
  pillGrad.addColorStop(0, accent);
  pillGrad.addColorStop(1, accent2);
  ctx.fillStyle = pillGrad;
  ctx.fill();
  ctx.fillStyle = "#08101c";
  ctx.textAlign = "center";
  ctx.fillText(gameText, W - 64 - pillW / 2, 90);
  ctx.textAlign = "left";

  // Player Name / Headline
  ctx.fillStyle = "#f8fafc";
  ctx.font = "800 44px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(String(setup.player || "Player").slice(0, 26), 64, 184);

  const subParts = [];
  if (setup.resolution) subParts.push(setup.resolution);
  if (setup.mouse) subParts.push(setup.mouse);
  if (setup.mousepad) subParts.push(setup.mousepad);
  ctx.fillStyle = "#94a3b8";
  ctx.font = "500 20px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(
    subParts.length ? subParts.join("  ·  ").slice(0, 74) : "Настроен в GameEdit · Киберспортивный профиль",
    64,
    218
  );

  // 4 Primary Metric Cards (Sens, DPI, eDPI, cm/360)
  const metrics = [
    { label: "SENSITIVITY", value: String(setup.sensitivity ?? "—"), highlight: true },
    { label: "MOUSE DPI", value: String(setup.dpi ?? "—") },
    { label: "eDPI", value: String(setup.edpi ?? "—") },
    { label: "cm / 360°", value: setup.cm_per_360 ? `${setup.cm_per_360} см` : "—" },
  ];
  const cardW = 212;
  const cardH = 132;
  const startX = 64;
  const cardY = 252;
  const gap = 18;

  metrics.forEach((m, i) => {
    const x = startX + i * (cardW + gap);
    roundRectPath(ctx, x, cardY, cardW, cardH, 18);
    ctx.fillStyle = m.highlight ? "rgba(56, 189, 248, 0.13)" : "rgba(15, 23, 42, 0.78)";
    ctx.fill();
    ctx.strokeStyle = m.highlight ? accent : "rgba(148, 163, 184, 0.22)";
    ctx.lineWidth = m.highlight ? 2 : 1.2;
    ctx.stroke();

    ctx.fillStyle = "#94a3b8";
    ctx.font = "700 14px 'Segoe UI', system-ui, sans-serif";
    ctx.fillText(m.label, x + 20, cardY + 36);

    ctx.fillStyle = m.highlight ? accent : "#f8fafc";
    ctx.font = "800 36px 'Segoe UI', system-ui, sans-serif";
    ctx.fillText(m.value, x + 20, cardY + 94);
  });

  // Mini Crosshair Box on the right
  const chX = startX + 4 * (cardW + gap);
  const chW = W - 64 - chX;
  roundRectPath(ctx, chX, cardY, chW, cardH, 18);
  ctx.fillStyle = "rgba(9, 13, 22, 0.9)";
  ctx.fill();
  ctx.strokeStyle = "rgba(148, 163, 184, 0.25)";
  ctx.lineWidth = 1.2;
  ctx.stroke();

  ctx.fillStyle = "#94a3b8";
  ctx.font = "700 12px 'Segoe UI', system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.fillText("CROSSHAIR", chX + chW / 2, cardY + 24);
  ctx.textAlign = "left";
  drawMiniCrosshair(ctx, chX + chW / 2, cardY + 78, setup.crosshair);

  // Notes / CS2 Crosshair Code Row
  const infoY = 414;
  roundRectPath(ctx, 64, infoY, W - 128, 86, 16);
  ctx.fillStyle = "rgba(15, 23, 42, 0.65)";
  ctx.fill();
  ctx.strokeStyle = "rgba(148, 163, 184, 0.16)";
  ctx.lineWidth = 1;
  ctx.stroke();

  ctx.fillStyle = "#94a3b8";
  ctx.font = "700 13px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText(setup.cs2_crosshair ? "CS2 CROSSHAIR CODE" : "ЗАМЕТКА", 86, infoY + 30);

  ctx.fillStyle = "#e2e8f0";
  ctx.font = "600 20px 'Consolas', 'Courier New', monospace";
  const lineText = setup.cs2_crosshair
    ? setup.cs2_crosshair
    : setup.notes || "Импортируйте этот сетап в GameEdit за 1 клик";
  ctx.fillText(String(lineText).slice(0, 72), 86, infoY + 62);

  // Footer with Share Code badge
  ctx.fillStyle = "#64748b";
  ctx.font = "600 14px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText("SHARE CODE (Вставьте в GameEdit → Импорт сетапа):", 64, 540);

  ctx.fillStyle = accent;
  ctx.font = "700 15px 'Consolas', 'Courier New', monospace";
  const truncatedCode =
    shareCode.length > 88 ? `${shareCode.slice(0, 84)}...` : shareCode;
  ctx.fillText(truncatedCode, 64, 568);

  ctx.fillStyle = "#64748b";
  ctx.textAlign = "right";
  ctx.font = "600 14px 'Segoe UI', system-ui, sans-serif";
  ctx.fillText("gameedit.app", W - 64, 568);
  ctx.textAlign = "left";
}

export async function openShareSetupCardModal(store, initialData = {}) {
  const activeAcc = store.activeAccount || {};
  const defaultPlayer =
    initialData.player ||
    (activeAcc.is_google && activeAcc.name ? activeAcc.name : activeAcc.tag || "Player");

  let cs2Code = initialData.cs2_crosshair || "";
  if (!cs2Code && store.crosshairSettings) {
    try {
      const encoded = await api.encodeCrosshairCodes(store.crosshairSettings);
      cs2Code = encoded.cs2_code || "";
    } catch {
      cs2Code = "";
    }
  }

  const draft = {
    player: defaultPlayer,
    game_id: initialData.game_id || store.currentAim?.gameId || "cs2",
    game_name: initialData.game_name || "Counter-Strike 2",
    sensitivity: Number(initialData.sensitivity ?? store.currentAim?.sensitivity ?? 1.25),
    dpi: Number(initialData.dpi ?? store.currentAim?.dpi ?? 800),
    cm_per_360: Number(initialData.cm_per_360 ?? store.currentAim?.cmPer360 ?? 41.56),
    edpi: Number(
      initialData.edpi ??
        Math.round(
          Number(initialData.sensitivity ?? store.currentAim?.sensitivity ?? 1.25) *
            Number(initialData.dpi ?? store.currentAim?.dpi ?? 800) *
            10
        ) / 10
    ),
    fov: initialData.fov ?? null,
    resolution: initialData.resolution || "1920×1080 (16:9)",
    mouse: initialData.mouse || "",
    mousepad: initialData.mousepad || "",
    notes: initialData.notes || "",
    cs2_crosshair: cs2Code,
    crosshair: store.crosshairSettings || null,
  };

  let currentCode = "";

  openModal(
    "Share-карточка сетапа (PNG + GESETUP)",
    `
      <div class="stack-md">
        <div class="share-card-preview-wrap">
          <canvas id="sc-canvas" width="1200" height="630" style="width:100%;height:auto;border-radius:12px;display:block;border:1px solid var(--border-subtle)"></canvas>
        </div>

        <div class="grid-3" style="gap:10px">
          <div class="field">
            <label class="field-label" for="sc-player">Никнейм</label>
            <input id="sc-player" class="input-box" type="text" maxlength="32" value="${escapeHtml(draft.player)}" />
          </div>
          <div class="field">
            <label class="field-label" for="sc-mouse">Мышь</label>
            <input id="sc-mouse" class="input-box" type="text" maxlength="48" placeholder="G Pro X Superlight 2" value="${escapeHtml(draft.mouse)}" />
          </div>
          <div class="field">
            <label class="field-label" for="sc-res">Разрешение</label>
            <input id="sc-res" class="input-box" type="text" maxlength="32" placeholder="1280×960 4:3" value="${escapeHtml(draft.resolution)}" />
          </div>
        </div>

        <div class="field">
          <label class="field-label" for="sc-code">Код сетапа (GESETUP-...)</label>
          <div class="btn-row">
            <input id="sc-code" class="input-box tabular" type="text" readonly style="flex:1;font-family:var(--font-mono);font-size:12px" />
            <button type="button" class="btn btn-ghost btn-sm" id="sc-copy-code">Копировать код</button>
          </div>
        </div>

        <div class="modal-actions">
          <button type="button" class="btn btn-ghost" id="sc-close">Закрыть</button>
          <button type="button" class="btn btn-primary" id="sc-download-png">Скачать PNG-карточку</button>
        </div>
      </div>
    `,
    (bodyEl, close) => {
      const canvas = bodyEl.querySelector("#sc-canvas");
      const playerInp = bodyEl.querySelector("#sc-player");
      const mouseInp = bodyEl.querySelector("#sc-mouse");
      const resInp = bodyEl.querySelector("#sc-res");
      const codeInp = bodyEl.querySelector("#sc-code");

      async function rebuildCard() {
        draft.player = playerInp.value.trim() || "Player";
        draft.mouse = mouseInp.value.trim();
        draft.resolution = resInp.value.trim();
        try {
          const res = await api.encodeSetupCard(draft);
          currentCode = res.code || "";
          codeInp.value = currentCode;
          renderSetupCardCanvas(canvas, res.setup, currentCode);
        } catch (err) {
          showToast(err.message);
        }
      }

      [playerInp, mouseInp, resInp].forEach((el) => el.addEventListener("input", rebuildCard));

      bodyEl.querySelector("#sc-copy-code").addEventListener("click", async () => {
        if (!currentCode) return;
        await copyToClipboard(currentCode);
        showToast("Код GESETUP-... скопирован в буфер обмена");
      });

      bodyEl.querySelector("#sc-download-png").addEventListener("click", async () => {
        try {
          const dataUrl = canvas.toDataURL("image/png");
          const safePlayer = (draft.player || "setup").replace(/[^a-zA-Z0-9_-]+/g, "_");
          const filename = `GameEdit_${safePlayer}_${draft.game_id}.png`;
          const res = await api.savePngFile(filename, dataUrl);
          if (res.saved) {
            showToast(`PNG-карточка сохранена: ${res.path}`);
          }
        } catch (err) {
          showToast(err.message);
        }
      });

      bodyEl.querySelector("#sc-close").addEventListener("click", close);
      rebuildCard();
    }
  );
}

export function openImportSetupCardModal(store, { navigate, onImported } = {}) {
  openModal(
    "Импорт сетапа (код GESETUP-...)",
    `
      <div class="stack-md">
        <div class="field">
          <label class="field-label" for="imp-setup-code">Вставьте код GESETUP-...</label>
          <textarea id="imp-setup-code" class="code-block" rows="3" placeholder="GESETUP-eJz..."></textarea>
        </div>
        <div id="imp-setup-preview" class="alert alert-info hidden"></div>
        <label class="toggle-label">
          <input type="checkbox" id="imp-apply-crosshair" checked />
          Также применить прицел из карточки (если встроен)
        </label>
        <div class="modal-actions">
          <button type="button" class="btn btn-ghost" id="imp-setup-cancel">Отмена</button>
          <button type="button" class="btn btn-primary" id="imp-setup-apply">Импортировать в Конвертер</button>
        </div>
      </div>
    `,
    (bodyEl, close) => {
      const textEl = bodyEl.querySelector("#imp-setup-code");
      const previewEl = bodyEl.querySelector("#imp-setup-preview");
      const applyChChk = bodyEl.querySelector("#imp-apply-crosshair");
      let parsedSetup = null;

      async function tryDecode() {
        const raw = textEl.value.trim();
        if (!raw) {
          parsedSetup = null;
          previewEl.classList.add("hidden");
          return;
        }
        try {
          const res = await api.decodeSetupCard(raw);
          parsedSetup = res.setup;
          previewEl.textContent = `${parsedSetup.player} · ${parsedSetup.game_name} · Sens ${parsedSetup.sensitivity} @ ${parsedSetup.dpi} DPI (${parsedSetup.cm_per_360 || "—"} см/360°)`;
          previewEl.classList.remove("hidden");
        } catch {
          parsedSetup = null;
          previewEl.classList.add("hidden");
        }
      }

      textEl.addEventListener("input", tryDecode);
      bodyEl.querySelector("#imp-setup-cancel").addEventListener("click", close);
      bodyEl.querySelector("#imp-setup-apply").addEventListener("click", async () => {
        try {
          const res = await api.decodeSetupCard(textEl.value.trim());
          const s = res.setup;
          if (applyChChk.checked && s.crosshair) {
            const updatedCh = await api.updateCrosshairSettings(s.crosshair);
            store.crosshairSettings = updatedCh;
          }
          close();
          if (typeof onImported === "function") {
            onImported(s);
          }
          if (typeof navigate === "function") {
            navigate("converter", {
              sourceGameId: s.game_id,
              sensitivity: s.sensitivity,
              dpi: s.dpi,
              fov: s.fov,
            });
          }
          showToast(`Сетап «${s.player}» (${s.game_name}) загружен!`);
        } catch (err) {
          showToast(err.message);
        }
      });
    }
  );
}
