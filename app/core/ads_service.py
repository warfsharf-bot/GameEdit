"""Lightweight partner/ad banner configuration loader with strict URL validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.config import CONFIG


def _is_safe_http_url(url: str) -> bool:
    clean = str(url or "").strip()
    if not clean or len(clean) > 512:
        return False
    try:
        parsed = urlparse(clean)
    except ValueError:
        return False
    return parsed.scheme in ("https", "http") and bool(parsed.netloc)


def _sanitize_hex_color(raw: Any, fallback: str = "#38bdf8") -> str:
    clean = str(raw or "").strip()
    if len(clean) == 7 and clean.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in clean[1:]):
        return clean
    return fallback


class AdsService:
    """Serves sanitized partner ad slots from `app/data/ads.json` (plus optional local override)."""

    def __init__(self, data_path: Path | None = None, override_path: Path | None = None) -> None:
        self._data_path = data_path or (CONFIG.base_dir / "app" / "data" / "ads.json")
        self._override_path = override_path
        self._slots: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> None:
        raw_slots: list[dict[str, Any]] = []
        for path in (self._data_path, self._override_path):
            if path is None or not path.is_file():
                continue
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(payload, dict) and isinstance(payload.get("ad_slots"), list):
                raw_slots = payload["ad_slots"]

        clean_slots: dict[str, dict[str, Any]] = {}
        for item in raw_slots:
            if not isinstance(item, dict):
                continue
            slot_id = str(item.get("id") or "").strip()
            if not slot_id or len(slot_id) > 64:
                continue
            url = str(item.get("url") or "").strip()
            if not _is_safe_http_url(url):
                continue
            clean_slots[slot_id] = {
                "id": slot_id,
                "placement": str(item.get("placement") or "")[:80],
                "enabled": bool(item.get("enabled", True)),
                "badge": str(item.get("badge") or "Реклама")[:40],
                "title": str(item.get("title") or "")[:80],
                "subtitle": str(item.get("subtitle") or "")[:160],
                "cta_text": str(item.get("cta_text") or "Подробнее ↗")[:40],
                "url": url,
                "accent": _sanitize_hex_color(item.get("accent")),
            }
        self._slots = clean_slots

    def get_public_ads(self) -> dict[str, Any]:
        visible = {
            sid: {k: v for k, v in slot.items() if k != "url"}
            for sid, slot in self._slots.items()
            if slot.get("enabled")
        }
        return {"enabled": bool(visible), "slots": visible}

    def get_slot_url(self, slot_id: str) -> str:
        sid = str(slot_id or "").strip()
        slot = self._slots.get(sid)
        if not slot or not slot.get("enabled"):
            raise ValueError("Рекламный слот не найден или отключён.")
        url = str(slot.get("url") or "")
        if not _is_safe_http_url(url):
            raise ValueError("Некорректная ссылка рекламного слота.")
        return url
