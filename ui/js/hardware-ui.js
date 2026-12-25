/** Shared Hardware Specs, SMBIOS RAM/Timings & Per-PC Recommendations renderer. */

import { escapeHtml } from "./ui-helpers.js";

const SEV_META = {
  critical: { label: "Критично", cls: "sev-critical" },
  warn: { label: "Внимание", cls: "sev-warn" },
  info: { label: "Совет", cls: "sev-info" },
  ok: { label: "ОК", cls: "sev-ok" },
};

export function renderHardwareSpecsGrid(hw) {
  if (!hw) return "";
  const cpu = hw.cpu || {};
  const gpu = hw.gpu || {};
  const ram = hw.ram || {};
  const disp = hw.display || {};
  const mobo = hw.motherboard || {};
  const timer = hw.timer || {};

  const cpuGhz = cpu.current_mhz ? `${(cpu.current_mhz / 1000).toFixed(2)} ГГц` : "—";
  const cpuMeta = [
    cpu.cores ? `${cpu.cores}C / ${cpu.threads}T` : "",
    cpuGhz,
    cpu.l3_mb ? `L3 ${cpu.l3_mb} МБ` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const gpuMeta = [
    gpu.vram_gb ? `${gpu.vram_gb} ГБ VRAM` : "",
    gpu.vendor && gpu.vendor !== "Other" ? gpu.vendor : "",
    gpu.driver_version ? `Драйвер ${gpu.driver_version}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const ramFreq = ram.configured_mhz
    ? ram.rated_mhz && ram.rated_mhz > ram.configured_mhz + 100
      ? `${ram.configured_mhz} / ${ram.rated_mhz} MT/s`
      : `${ram.configured_mhz} MT/s`
    : "—";
  const ramTitle = `${ram.total_gb ? `${ram.total_gb} ГБ` : "—"} ${ram.ddr_type && ram.ddr_type !== "Unknown" ? ram.ddr_type : ""} · ${ramFreq}`;
  const ramMeta = [
    ram.channel_label || "",
    ram.stick_count && ram.total_slots ? `Слоты ${ram.stick_count}/${ram.total_slots}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const dispTitle = `${disp.width || 1920}×${disp.height || 1080} @ ${disp.current_hz || 60} Гц`;
  const dispMeta = [
    disp.max_hz && disp.max_hz > (disp.current_hz || 0) ? `Макс. ${disp.max_hz} Гц` : "Макс. частота",
    timer.current_ms ? `Таймер ${Number(timer.current_ms).toFixed(2)} мс` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  const sticks = Array.isArray(ram.sticks) ? ram.sticks : [];
  const sticksHtml = sticks.length
    ? `
      <div class="hw-sticks-strip">
        <div class="hw-sticks-title">
          <span>Модули ОЗУ (BIOS SMBIOS)</span>
          ${mobo.name && mobo.name !== "Не определена" ? `<span class="hw-mobo-meta no-i18n">${escapeHtml(mobo.name)}${mobo.bios_version ? ` · BIOS ${escapeHtml(mobo.bios_version)}` : ""}</span>` : ""}
        </div>
        <div class="hw-sticks-grid">
          ${sticks
            .map(
              (s) => `
            <div class="hw-stick-chip">
              <div class="hw-stick-top">
                <span class="hw-stick-slot no-i18n">${escapeHtml([s.bank, s.locator].filter(Boolean).join(" / ") || "DIMM")}</span>
                <strong class="tabular">${escapeHtml(String(s.size_gb || 0))} ГБ · ${escapeHtml(String(s.configured_mhz || s.rated_mhz || 0))} MT/s</strong>
              </div>
              <div class="hw-stick-part no-i18n">${escapeHtml([s.manufacturer, s.part_number].filter(Boolean).join(" ") || s.ddr_type || "DDR")}</div>
            </div>`
            )
            .join("")}
        </div>
      </div>`
    : "";

  return `
    <div class="hw-specs-grid">
      <div class="hw-spec-card">
        <div class="hw-spec-label">Процессор (CPU)</div>
        <div class="hw-spec-value no-i18n">${escapeHtml(cpu.name || "Не определён")}</div>
        <div class="hw-spec-sub tabular">${escapeHtml(cpuMeta || "—")}</div>
      </div>
      <div class="hw-spec-card">
        <div class="hw-spec-label">Видеокарта (GPU)</div>
        <div class="hw-spec-value no-i18n">${escapeHtml(gpu.name || "Не определена")}</div>
        <div class="hw-spec-sub tabular">${escapeHtml(gpuMeta || "—")}</div>
      </div>
      <div class="hw-spec-card">
        <div class="hw-spec-label">Оперативная память (RAM)</div>
        <div class="hw-spec-value tabular">${escapeHtml(ramTitle)}</div>
        <div class="hw-spec-sub">${escapeHtml(ramMeta || "—")}</div>
      </div>
      <div class="hw-spec-card">
        <div class="hw-spec-label">Монитор и таймер Windows</div>
        <div class="hw-spec-value tabular">${escapeHtml(dispTitle)}</div>
        <div class="hw-spec-sub tabular">${escapeHtml(dispMeta)}</div>
      </div>
    </div>
    ${sticksHtml}
  `;
}

export function renderHardwareRecsList(recs, { maxItems = 0 } = {}) {
  const list = Array.isArray(recs) ? recs : [];
  if (!list.length) return "";
  const items = maxItems > 0 ? list.slice(0, maxItems) : list;
  return `
    <div class="hw-rec-list">
      ${items
        .map((r) => {
          const meta = SEV_META[r.severity] || SEV_META.info;
          return `
            <div class="hw-rec-item ${meta.cls}">
              <div class="hw-rec-head">
                <div class="hw-rec-title-wrap">
                  <span class="hw-sev-pill ${meta.cls}">${escapeHtml(meta.label)}</span>
                  <span class="hw-cat-tag">${escapeHtml(r.category || "")}</span>
                  <strong class="hw-rec-title">${escapeHtml(r.title || "")}</strong>
                </div>
                ${r.measured ? `<span class="hw-rec-measured tabular">${escapeHtml(r.measured)}</span>` : ""}
              </div>
              <div class="hw-rec-detail">${escapeHtml(r.detail || "")}</div>
            </div>
          `;
        })
        .join("")}
    </div>
  `;
}

export function renderUpgradeAdvisorHtml(plan) {
  if (!plan) return "";
  const steps = Array.isArray(plan.steps) ? plan.steps : [];
  const platformLabel = plan.platform?.label || "";

  const stepsHtml = steps.length
    ? `
      <div class="hw-upgrade-list">
        ${steps
          .map((step) => {
            const meta = SEV_META[step.severity] || SEV_META.info;
            const opts = Array.isArray(step.options) ? step.options : [];
            return `
              <div class="hw-upgrade-card ${meta.cls}">
                <div class="hw-upgrade-head">
                  <div class="hw-rec-title-wrap">
                    <span class="hw-upgrade-num tabular">#${escapeHtml(String(step.priority || 1))}</span>
                    <strong class="hw-rec-title">${escapeHtml(step.component || "")}</strong>
                    <span class="hw-sev-pill ${meta.cls}">${escapeHtml(step.impact_label || meta.label)}</span>
                  </div>
                  ${step.current ? `<span class="hw-rec-measured no-i18n">${escapeHtml(step.current)}</span>` : ""}
                </div>
                <div class="hw-rec-detail">${escapeHtml(step.why || "")}</div>
                ${
                  opts.length
                    ? `
                      <ul class="hw-upgrade-opts">
                        ${opts.map((o) => `<li>${escapeHtml(o)}</li>`).join("")}
                      </ul>
                    `
                    : ""
                }
              </div>
            `;
          })
          .join("")}
      </div>
    `
    : `
      <div class="tweaks-banner admin-ok" style="margin-top:8px">
        <div class="tweaks-banner-left">
          <span class="status-dot ok"></span>
          <div>
            <div style="font-weight:700">${escapeHtml(plan.headline || "Срочный апгрейд не требуется")}</div>
            <div class="card-caption">Ваши текущие комплектующие хорошо сбалансированы для выбранной игры.</div>
          </div>
        </div>
      </div>
    `;

  return `
    <div class="hw-upgrade-wrap">
      ${
        plan.disclaimer
          ? `<div class="alert alert-info" style="margin-bottom:10px">${escapeHtml(plan.disclaimer)}</div>`
          : ""
      }
      <div class="hw-upgrade-summary">
        <strong>${escapeHtml(plan.headline || "")}</strong>
        ${platformLabel ? `<span class="tag-chip muted no-i18n">Платформа: ${escapeHtml(platformLabel)}</span>` : ""}
      </div>
      ${stepsHtml}
    </div>
  `;
}

export function renderFpsGainReportHtml(report, { isApplied = false, selectedTierId = null } = {}) {
  if (!report) return "";
  const tierInfo =
    !isApplied && selectedTierId && report.tier_fps && report.tier_fps[selectedTierId]
      ? report.tier_fps[selectedTierId]
      : null;

  const beforeAvg = Number(report.before_avg_fps || 0);
  const afterAvg = Number(tierInfo ? tierInfo.avg_fps : report.after_avg_fps || 0);
  const deltaFps = tierInfo ? Number(tierInfo.delta_fps || 0) : Number(report.delta_fps || 0);
  const deltaPct = tierInfo ? Number(tierInfo.delta_pct || 0) : Number(report.delta_pct || 0);

  const before1Low = Number(report.before_1low_fps || 0);
  const after1Low = Number(tierInfo ? tierInfo.low1_fps : report.after_1low_fps || 0);
  const delta1Low = after1Low - before1Low;

  const gainCls = deltaFps > 2 ? "is-gain" : deltaFps < -2 ? "is-drop" : "is-flat";
  const gainText =
    deltaFps > 0
      ? `+${deltaFps} FPS (+${deltaPct}%)`
      : deltaFps < 0
        ? `${deltaFps} FPS (${deltaPct}%)`
        : "+0 FPS (без изменений)";

  const low1Text =
    delta1Low > 0
      ? `+${delta1Low} FPS к 1% Low`
      : delta1Low < 0
        ? `${delta1Low} FPS к 1% Low`
        : "Стабильный 1% Low";

  const hasScoreJump =
    isApplied && report.score_before != null && report.score_after != null;
  const scoreVal = hasScoreJump
    ? `${report.score_before}% (${report.grade_before || "—"}) → ${report.score_after}% (${report.grade_after || "—"})`
    : report.input_lag_note || "—";

  const fixedItems = isApplied && Array.isArray(report.fixed_items) ? report.fixed_items : [];
  const fixedHtml = fixedItems.length
    ? `
      <div class="fps-fixed-strip">
        <div class="audit-section-title" style="margin-bottom:6px">Что изменено в конфиге (${report.fixed_count || fixedItems.length})</div>
        <div class="fps-fixed-chips">
          ${fixedItems
            .map(
              (it) => `
            <span class="fps-fixed-chip">
              <span class="fps-fixed-lbl">${escapeHtml(it.label)}:</span>
              <span class="fps-fixed-old">${escapeHtml(it.before)}</span>
              <span class="audit-arrow">→</span>
              <strong class="fps-fixed-new">${escapeHtml(it.after)}</strong>
            </span>`
            )
            .join("")}
        </div>
      </div>
    `
    : "";

  const monitorHz = Number(report.monitor_hz || 0);
  const monitorReach =
    monitorHz > 0
      ? afterAvg >= monitorHz
        ? `Раскрывает ${monitorHz} Гц (~${afterAvg} FPS)`
        : `До ${monitorHz} Гц не хватает ~${monitorHz - afterAvg} FPS`
      : report.monitor_status || "";

  return `
    <div class="fps-report-box ${isApplied ? "is-applied" : "is-preview"}">
      <div class="fps-report-top">
        <div class="fps-report-pc no-i18n">${escapeHtml(report.pc_label || "")}</div>
        <span class="fps-delta-badge ${gainCls} tabular">${escapeHtml(gainText)}</span>
      </div>

      <div class="fps-report-grid">
        <div class="fps-kpi-tile">
          <div class="fps-kpi-label">${isApplied ? "Средний FPS (До → После)" : "Прогноз среднего FPS"}</div>
          <div class="fps-kpi-val tabular">
            ${beforeAvg > 0 && beforeAvg !== afterAvg ? `<span class="fps-old">~${beforeAvg}</span><span class="audit-arrow">→</span>` : ""}
            <strong>~${afterAvg} FPS</strong>
          </div>
          <div class="fps-kpi-sub ${gainCls} tabular">${escapeHtml(gainText)}</div>
        </div>

        <div class="fps-kpi-tile">
          <div class="fps-kpi-label">Плавность (1% Low)</div>
          <div class="fps-kpi-val tabular">
            ${before1Low > 0 && before1Low !== after1Low ? `<span class="fps-old">~${before1Low}</span><span class="audit-arrow">→</span>` : ""}
            <strong>~${after1Low} FPS</strong>
          </div>
          <div class="fps-kpi-sub tabular">${escapeHtml(low1Text)}</div>
        </div>

        <div class="fps-kpi-tile">
          <div class="fps-kpi-label">${hasScoreJump ? "Оценка конфига и отклик" : "Отклик (Input Lag)"}</div>
          <div class="fps-kpi-val" style="font-size:13.5px">${escapeHtml(scoreVal)}</div>
          <div class="fps-kpi-sub">${escapeHtml(hasScoreJump ? (report.input_lag_note || "") : (report.limiting_factor || ""))}</div>
        </div>

        <div class="fps-kpi-tile">
          <div class="fps-kpi-label">Монитор и упор железа</div>
          <div class="fps-kpi-val tabular" style="font-size:13.5px">${escapeHtml(monitorReach)}</div>
          <div class="fps-kpi-sub">${escapeHtml(report.limiting_factor || "")}</div>
        </div>
      </div>

      ${fixedHtml}

      ${
        report.note
          ? `<div class="fps-report-note">${escapeHtml(report.note)}</div>`
          : ""
      }
    </div>
  `;
}
