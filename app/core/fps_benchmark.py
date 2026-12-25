"""Real FPS & Frametime log parser and Before/After comparator.

Supports standard anti-cheat-safe benchmark captures without injecting into games:
- Intel PresentMon CSV (`msBetweenPresents` / `MsBetweenPresents` / `FrameTime`)
- CapFrameX JSON (`Runs[].CaptureData.MsBetweenPresents`) and CSV exports
- MSI Afterburner / RivaTuner CSV/HML (`Frametime` / `Framerate`)
- Simple newline-separated frametime (ms) or FPS lists
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from app.core.security import MAX_BENCHMARK_LOG_BYTES

_FRAMETIME_HEADERS = (
    "msbetweenpresents",
    "frametime",
    "frame_time",
    "frametime_ms",
    "frametime (ms)",
    "frame time",
    "msbetweendisplaychange",
)

_FPS_HEADERS = (
    "framerate",
    "fps",
    "frame_rate",
    "framerate (fps)",
)


def _clean_float(raw: Any) -> float | None:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", ".")
    if not s:
        return None
    try:
        val = float(s)
    except ValueError:
        return None
    if val != val or val <= 0.0 or val > 100_000.0:
        return None
    return val


def _extract_capframex_json(text: str) -> tuple[str, list[float]] | None:
    stripped = text.lstrip("\ufeff").strip()
    if not stripped.startswith("{"):
        return None
    try:
        data = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None

    frametimes: list[float] = []
    runs = data.get("Runs")
    if isinstance(runs, list):
        for run in runs:
            if not isinstance(run, dict):
                continue
            cap = run.get("CaptureData")
            if isinstance(cap, dict):
                arr = cap.get("MsBetweenPresents") or cap.get("Frametimes") or cap.get("FrameTimes")
                if isinstance(arr, list):
                    for item in arr:
                        val = _clean_float(item)
                        if val is not None and 0.2 <= val <= 2000.0:
                            frametimes.append(val)
    if not frametimes:
        arr = data.get("MsBetweenPresents") or data.get("frametimes")
        if isinstance(arr, list):
            for item in arr:
                val = _clean_float(item)
                if val is not None and 0.2 <= val <= 2000.0:
                    frametimes.append(val)
    if frametimes:
        return "CapFrameX JSON", frametimes
    return None


def _extract_csv_frametimes(text: str) -> tuple[str, list[float]] | None:
    cleaned = text.lstrip("\ufeff")
    lines = [ln for ln in cleaned.splitlines() if ln.strip()]
    if not lines:
        return None

    # MSI Afterburner .hml files have metadata lines before the actual header row;
    # find the first row containing a known frametime/FPS header.
    header_idx = -1
    delimiter = ","
    for idx, ln in enumerate(lines[:30]):
        low = ln.lower()
        if any(tok in low for tok in ("msbetweenpresents", "frametime", "frame_time", "framerate", ",fps", ";fps")):
            header_idx = idx
            delimiter = ";" if ln.count(";") > ln.count(",") else ","
            break

    if header_idx >= 0:
        body = "\n".join(lines[header_idx:])
        reader = csv.reader(io.StringIO(body), delimiter=delimiter)
        try:
            headers = [h.strip().lower() for h in next(reader)]
        except StopIteration:
            return None

        ft_col = next((i for i, h in enumerate(headers) if h in _FRAMETIME_HEADERS or "msbetweenpresents" in h or "frametime" in h), -1)
        fps_col = next((i for i, h in enumerate(headers) if h in _FPS_HEADERS or "framerate" in h), -1)

        if ft_col >= 0:
            fmt = "PresentMon CSV" if "msbetweenpresents" in headers[ft_col] else "Frametime CSV"
            fts: list[float] = []
            for row in reader:
                if ft_col < len(row):
                    val = _clean_float(row[ft_col])
                    if val is not None and 0.2 <= val <= 2000.0:
                        fts.append(val)
            if fts:
                return fmt, fts

        if fps_col >= 0:
            fts = []
            for row in reader:
                if fps_col < len(row):
                    fps = _clean_float(row[fps_col])
                    if fps is not None and 1.0 <= fps <= 2000.0:
                        fts.append(1000.0 / fps)
            if fts:
                return "FPS CSV", fts

    # Fallback: plain numeric lines (heuristic: median <= 50 looks like frametime ms if decimal or > 30? Wait:
    # 60..500 is clearly FPS; values <= 40 with decimals or headerless small values could be frametimes,
    # treat values > 45 as FPS and <= 45 as frametime ms unless mixed)
    nums: list[float] = []
    for ln in lines:
        first = ln.split(",")[0].split(";")[0].strip()
        val = _clean_float(first)
        if val is not None:
            nums.append(val)
    if len(nums) >= 5:
        sorted_n = sorted(nums)
        med = sorted_n[len(sorted_n) // 2]
        if med > 45.0:
            return "FPS List", [1000.0 / v for v in nums if 1.0 <= v <= 2000.0]
        return "Frametime List (ms)", [v for v in nums if 0.2 <= v <= 2000.0]
    return None


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * max(0.0, min(1.0, pct / 100.0))
    lo = int(pos)
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _downsample_fps(frametimes_ms: list[float], buckets: int = 48) -> list[float]:
    n = len(frametimes_ms)
    if n == 0:
        return []
    if n <= buckets:
        return [round(1000.0 / ft, 1) for ft in frametimes_ms]
    step = n / buckets
    out: list[float] = []
    for i in range(buckets):
        start = int(i * step)
        end = max(start + 1, int((i + 1) * step))
        chunk = frametimes_ms[start:end]
        avg_ft = sum(chunk) / len(chunk)
        out.append(round(1000.0 / max(avg_ft, 0.2), 1))
    return out


def parse_fps_log(content: str, *, filename: str = "") -> dict[str, Any]:
    """Parse a PresentMon / CapFrameX / Afterburner frametime capture and compute FPS metrics."""
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Файл лога пустой.")
    if len(content.encode("utf-8", errors="ignore")) > MAX_BENCHMARK_LOG_BYTES:
        raise ValueError("Размер лога превышает лимит 10 МБ.")

    parsed = _extract_capframex_json(content) or _extract_csv_frametimes(content)
    if not parsed:
        raise ValueError(
            "Не удалось распознать формат лога. Поддерживаются CSV из Intel PresentMon, "
            "CapFrameX (JSON/CSV) и MSI Afterburner (Frametime/Framerate)."
        )
    fmt, frametimes = parsed
    if len(frametimes) < 5:
        raise ValueError("В логе слишком мало кадров для анализа (нужно минимум 5 записей).")

    total_ms = sum(frametimes)
    n = len(frametimes)
    avg_ms = total_ms / n
    avg_fps = 1000.0 / avg_ms

    sorted_ft = sorted(frametimes)
    median_ms = _percentile(sorted_ft, 50.0)
    median_fps = 1000.0 / median_ms
    p95_ms = _percentile(sorted_ft, 95.0)
    p99_ms = _percentile(sorted_ft, 99.0)

    # Industry standard 1% Low / 0.1% Low = average FPS of the slowest 1% / 0.1% frames
    slow_1_cnt = max(1, int(round(n * 0.01)))
    slow_01_cnt = max(1, int(round(n * 0.001)))
    p1_low_ms = sum(sorted_ft[-slow_1_cnt:]) / slow_1_cnt
    p01_low_ms = sum(sorted_ft[-slow_01_cnt:]) / slow_01_cnt

    p1_low_fps = 1000.0 / p1_low_ms
    p01_low_fps = 1000.0 / p01_low_ms
    min_fps = 1000.0 / sorted_ft[-1]
    max_fps = 1000.0 / sorted_ft[0]

    # Stutter threshold: frametime > max(33.3 ms [30 FPS], 2.0 * median frametime)
    stutter_thresh_ms = max(33.3, median_ms * 2.0)
    stutter_count = sum(1 for ft in frametimes if ft > stutter_thresh_ms)
    stutter_pct = (stutter_count / n) * 100.0

    return {
        "filename": str(filename or "").strip()[:120],
        "format": fmt,
        "sample_count": n,
        "duration_sec": round(total_ms / 1000.0, 1),
        "avg_fps": round(avg_fps, 1),
        "median_fps": round(median_fps, 1),
        "p1_low_fps": round(p1_low_fps, 1),
        "p01_low_fps": round(p01_low_fps, 1),
        "min_fps": round(min_fps, 1),
        "max_fps": round(max_fps, 1),
        "avg_ms": round(avg_ms, 2),
        "p95_ms": round(p95_ms, 2),
        "p99_ms": round(p99_ms, 2),
        "stutter_count": stutter_count,
        "stutter_pct": round(stutter_pct, 2),
        "sparkline": _downsample_fps(frametimes, 48),
    }


def compare_fps_logs(
    before_content: str,
    after_content: str,
    *,
    before_name: str = "До настройки",
    after_name: str = "После настройки",
) -> dict[str, Any]:
    """Compare two real FPS capture logs (Before vs After optimization)."""
    before = parse_fps_log(before_content, filename=before_name)
    after = parse_fps_log(after_content, filename=after_name)

    avg_diff = round(after["avg_fps"] - before["avg_fps"], 1)
    avg_pct = round((avg_diff / max(before["avg_fps"], 0.1)) * 100.0, 1)
    p1_diff = round(after["p1_low_fps"] - before["p1_low_fps"], 1)
    p1_pct = round((p1_diff / max(before["p1_low_fps"], 0.1)) * 100.0, 1)
    p01_diff = round(after["p01_low_fps"] - before["p01_low_fps"], 1)
    stutter_diff = after["stutter_count"] - before["stutter_count"]
    p99_ms_diff = round(after["p99_ms"] - before["p99_ms"], 2)

    if avg_pct >= 5.0 or p1_pct >= 8.0:
        verdict = "improved"
        summary = (
            f"Реальный прирост подтверждён: средний FPS {avg_diff:+.1f} ({avg_pct:+.1f}%), "
            f"1% Low {p1_diff:+.1f} FPS ({p1_pct:+.1f}%)."
        )
    elif avg_pct <= -4.0 and p1_pct <= -4.0:
        verdict = "regressed"
        summary = (
            f"Средний FPS снизился на {abs(avg_diff):.1f} ({avg_pct:+.1f}%). "
            "Проверьте фоновую нагрузку, температуру или откатите настройки в «Центре откатов»."
        )
    else:
        verdict = "neutral"
        summary = (
            f"Разница в пределах погрешности сцены ({avg_diff:+.1f} FPS / {avg_pct:+.1f}%, "
            f"1% Low {p1_diff:+.1f} FPS). Вероятно, упор в видеокарту или процессор — см. «Апгрейд ПК»."
        )

    return {
        "before": before,
        "after": after,
        "delta": {
            "avg_fps_diff": avg_diff,
            "avg_fps_pct": avg_pct,
            "p1_low_diff": p1_diff,
            "p1_low_pct": p1_pct,
            "p01_low_diff": p01_diff,
            "p99_ms_diff": p99_ms_diff,
            "stutter_diff": stutter_diff,
            "verdict": verdict,
            "summary": summary,
        },
    }
