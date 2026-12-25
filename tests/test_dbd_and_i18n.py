"""Tests for Dead by Daylight integration and RU/EN i18n localization."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core.config_sens import ConfigSensitivityService
from app.core.game_watcher import WATCHED_GAME_PROCESSES, GameWatcherService
from app.core.models import ConversionRequest
from app.core.sensitivity import convert_sensitivity
from app.core.tweaks_engine import is_low_integrity_process
from app.data.registry import GameRegistry
from app.storage.store import VALID_LANGUAGES, LocalStore

CYR_RE = re.compile(r"[А-Яа-яЁё]")
RU_ONLY_RE = re.compile(r"[ыэъёЫЭЪЁ]")
PLACEHOLDER_RE = re.compile(r"\$\d+")


def test_dead_by_daylight_sensitivity_conversion_and_assets() -> None:
    reg = GameRegistry()
    dbd = reg.get("dbd")
    cs2 = reg.get("cs2")
    assert dbd.name == "Dead by Daylight"
    assert dbd.short_name == "DBD"
    assert dbd.min_sens == 0.0
    assert dbd.max_sens == 100.0
    assert len(reg.list_all()) == 21

    # Assets exist
    assert (CONFIG.ui_dir / "assets" / "game_icons" / "dbd.png").is_file()
    assert (CONFIG.ui_dir / "assets" / "games" / "dbd.jpg").is_file()

    res = convert_sensitivity(
        cs2,
        dbd,
        ConversionRequest(source_game_id="cs2", target_game_id="dbd", sensitivity=1.25, source_dpi=800, target_dpi=800),
    )
    assert res.target_game_id == "dbd"
    assert res.target_sensitivity == pytest.approx(25.0, abs=0.1)
    assert "KillerMouseSensitivity=25" in res.extras.get("hint", "")


def test_dead_by_daylight_config_sens_read_write_and_watcher(tmp_path: Path) -> None:
    ini = tmp_path / "GameUserSettings.ini"
    ini.write_text(
        "[/Script/DeadByDaylight.DBDGameUserSettings]\n"
        "KillerMouseSensitivity=45\n"
        "SurvivorMouseSensitivity=45\n",
        encoding="utf-8",
    )
    svc = ConfigSensitivityService(backup_root=tmp_path / "sens_bak")
    read_res = svc.read_sensitivity("dbd", custom_file=str(ini))
    assert read_res["sensitivity"] == 45.0

    write_res = svc.write_sensitivity("dbd", 32.4, custom_file=str(ini))
    assert write_res["has_backup"] is True
    updated = ini.read_text(encoding="utf-8")
    assert "KillerMouseSensitivity=32" in updated
    assert "SurvivorMouseSensitivity=32" in updated

    assert "dbd" in WATCHED_GAME_PROCESSES
    watcher = GameWatcherService(
        initial_config={"enabled": True, "rules": {"dbd": {"enabled": True, "auto_overlay": False}}},
        process_lister=lambda: {"DeadByDaylight-Win64-Shipping.exe"},
    )
    scan = watcher.scan_once(trigger_actions=True)
    assert scan["active_game"] == "dbd"


def test_language_preference_persistence_and_validation(tmp_path: Path) -> None:
    store = LocalStore(data_dir=tmp_path)
    assert store.get_preferences()["language"] == "ru"

    bridge = AppBridge(store=store)
    for lang in VALID_LANGUAGES:
        res = bridge.update_preferences({"language": lang})
        assert res["ok"] is True
        assert res["data"]["language"] == lang

    bad = bridge.update_preferences({"language": "xx_invalid"})
    assert bad["ok"] is False

    # Inactive language codes persisted in an older state.json must safely fall back to "ru"
    state_file = tmp_path / "state.json"
    raw_state = json.loads(state_file.read_text(encoding="utf-8"))
    raw_state["accounts"][0]["preferences"]["language"] = "uk"
    state_file.write_text(json.dumps(raw_state), encoding="utf-8")
    reloaded = LocalStore(data_dir=tmp_path)
    assert reloaded.get_preferences()["language"] == "ru"


def test_active_locale_files_integrity_and_double_checked_quality() -> None:
    locales_dir = CONFIG.ui_dir / "locales"
    assert VALID_LANGUAGES == ("ru", "en")
    target_langs = [l for l in VALID_LANGUAGES if l != "ru"]
    assert target_langs == ["en"]

    # Ensure UI i18n.js exposes the exact same active language codes
    i18n_js = (CONFIG.ui_dir / "js" / "i18n.js").read_text(encoding="utf-8")
    js_codes = tuple(re.findall(r'\{\s*code:\s*"([a-z]{2})"', i18n_js))
    assert js_codes == VALID_LANGUAGES

    # Validate active EN locale plus any preserved completed locales on disk
    preserved_complete = [l for l in ("uk", "pl", "zh", "ko") if (locales_dir / f"{l}.json").is_file()]
    check_langs = target_langs + preserved_complete

    key_sets: dict[str, set[str]] = {}
    for lang in check_langs:
        path = locales_dir / f"{lang}.json"
        assert path.is_file(), f"Missing locale file: {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["lang"] == lang
        strings = data["strings"]
        patterns = data["patterns"]
        assert isinstance(strings, dict) and len(strings) >= 2500
        assert isinstance(patterns, list) and len(patterns) >= 150
        key_sets[lang] = set(strings.keys())

        # Verify core critical keys exist & are translated cleanly
        for must_key in ("Оптимизация", "Настройки", "Конвертер сенсы", "Язык интерфейса", "Профили"):
            assert must_key in strings, f"[{lang}] missing core key {must_key!r}"
            val = strings[must_key]
            assert val and val.strip()
            if lang != "uk":
                assert not CYR_RE.search(val), f"[{lang}] Cyrillic leaked in {must_key!r}: {val!r}"
            else:
                assert not RU_ONLY_RE.search(val), f"[uk] Russian-only letter in {must_key!r}: {val!r}"

        # Verify zero leftover Russian Cyrillic across all strings
        for k, v in strings.items():
            assert isinstance(v, str) and v.strip(), f"[{lang}] empty translation for {k!r}"
            if lang != "uk":
                assert not CYR_RE.search(v), f"[{lang}] leftover Cyrillic for {k!r}: {v!r}"
            else:
                assert not RU_ONLY_RE.search(v), f"[uk] Russian-only letter for {k!r}: {v!r}"

        # Verify every pattern regex compiles and has valid replacement string
        for idx, entry in enumerate(patterns):
            assert isinstance(entry, list) and len(entry) == 2
            rx, tpl = entry
            re.compile(rx)
            assert isinstance(tpl, str) and tpl.strip()
            if lang != "uk":
                assert not CYR_RE.search(tpl), f"[{lang}] leftover Cyrillic in pattern #{idx}: {tpl!r}"
            else:
                assert not RU_ONLY_RE.search(tpl), f"[uk] Russian-only letter in pattern #{idx}: {tpl!r}"

    # Verify EN contains every key from preserved complete locales (superset)
    base_keys = key_sets["en"]
    for lang, keys in key_sets.items():
        if lang == "en":
            continue
        missing = keys - base_keys
        assert not missing, f"[en] missing {len(missing)} keys from {lang}: {list(missing)[:5]}"

    # Verify screenshot-reported keys & patterns exist in en.json
    en_data = json.loads((locales_dir / "en.json").read_text(encoding="utf-8"))
    for key in ("Горячие клавиши", "Текущая", "Новая", "--- Мышь и чувствительность ---"):
        assert key in en_data["strings"], f"Missing screenshot key in en.json: {key!r}"
    en_pattern_rx = [rx for rx, _ in en_data["patterns"]]
    assert any("Шары" in rx for rx in en_pattern_rx)
    assert any("У вас установлена актуальная версия" in rx for rx in en_pattern_rx)
    assert any("Что нового в v" in rx for rx in en_pattern_rx)


def test_low_integrity_mode_disabled() -> None:
    assert is_low_integrity_process() is False
