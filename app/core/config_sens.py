"""Automatic sensitivity reader & writer for real local game configuration files.

Reuses Steam/Windows config discovery from `game_optimizer` and strictly validates
all touched paths via `validate_game_config_path`, creating automatic `.bak` backups
with 1-click restore before modifying any game config file.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import stat
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import CONFIG
from app.core.game_optimizer import (
    GameAutoOptimizer,
    _dedupe_paths,
    _find_documents_dirs,
    _find_saved_games_dirs,
    _find_steam_install_locations,
    _find_steam_roots,
    patch_cod_cst_text,
    patch_colon_kv_text,
    patch_ini_text,
    patch_rust_cfg_text,
)
from app.core.security import (
    MAX_EXPORT_BYTES,
    atomic_write_text,
    validate_game_config_dir,
    validate_game_config_path,
)


def _decode_config_bytes(raw: bytes) -> str:
    """Decode config file bytes safely, stripping UTF-8 BOM and falling back to cp1251."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        try:
            return raw.decode("cp1251")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="replace").lstrip("\ufeff")


CLOUD_ONLY_REASONS: dict[str, str] = {
    "valorant": "VALORANT хранит чувствительность в облаке Riot — введите значение вручную в настройках игры.",
    "overwatch2": "Overwatch 2 хранит сенсу в облаке Battle.net (Settings_v0.ini содержит только графику).",
    "fortnite": "Fortnite хранит слайдер сенсы в облачном профиле Epic Games.",
    "marvel_rivals": "Marvel Rivals синхронизирует настройки мыши через серверный профиль.",
    "the_finals": "THE FINALS хранит чувствительность в облачном профиле Embark.",
    "destiny2": "Destiny 2 хранит чувствительность в облаке Bungie.",
    "halo_infinite": "Halo Infinite хранит настройки ввода в облачном профиле Xbox/Steam.",
    "kovaaks": "KovaaK's использует выбранную шкалу целевой игры прямо в меню настроек.",
    "aimlabs": "Aimlabs синхронизирует профили сенсы через облачный аккаунт.",
}

SUPPORTED_SENS_GAMES: dict[str, dict[str, str]] = {
    "cs2": {"label": "CS2 (autoexec.cfg / user_convars)", "key": "sensitivity"},
    "apex": {"label": "Apex Legends (settings.cfg)", "key": "mouse_sensitivity"},
    "rust": {"label": "Rust (client.cfg)", "key": "input.sensitivity"},
    "r6s": {"label": "Rainbow Six Siege (GameSettings.ini)", "key": "MouseYawSensitivity"},
    "pubg": {"label": "PUBG (GameUserSettings.ini)", "key": "Normal MouseSensitivity"},
    "warzone": {"label": "CoD: Warzone / BO6 (options.*.cst)", "key": "MouseHorizontalSensitivity"},
    "minecraft": {"label": "Minecraft Java (options.txt)", "key": "mouseSensitivity"},
    "tarkov": {"label": "Escape from Tarkov (Control.ini)", "key": "MouseSensitivity"},
    "deadlock": {"label": "Deadlock (autoexec.cfg / user_convars)", "key": "sensitivity"},
    "tf2": {"label": "Team Fortress 2 (config.cfg)", "key": "sensitivity"},
    "dbd": {"label": "Dead by Daylight (GameUserSettings.ini)", "key": "KillerMouseSensitivity"},
}


def _ensure_writable(path: Path) -> None:
    if path.exists():
        try:
            mode = path.stat().st_mode
            if not (mode & stat.S_IWRITE):
                os.chmod(path, mode | stat.S_IWRITE)
        except OSError:
            pass


# --- Format-specific sensitivity parsers & patchers ---


def _read_source_sens(content: str, key: str = "sensitivity") -> float | None:
    # Matches both KeyValues `"sensitivity" "1.25"` and console `sensitivity "1.25"` / `sensitivity 1.25`
    pattern = re.compile(
        rf'^\s*"?{re.escape(key)}"?\s+"?([0-9]+(?:\.[0-9]+)?)"?',
        re.IGNORECASE | re.MULTILINE,
    )
    matches = pattern.findall(content)
    if not matches:
        return None
    try:
        return float(matches[-1])
    except ValueError:
        return None


def _patch_source_sens(content: str, value: float, *, key: str = "sensitivity", is_vcfg: bool = False) -> str:
    eol = "\r\n" if "\r\n" in content else "\n"
    formatted = f"{value:.4f}".rstrip("0").rstrip(".")
    if "." not in formatted:
        formatted = f"{formatted}"
    lines = content.splitlines(keepends=True) if content else []
    pattern = re.compile(
        rf'^(\s*"?{re.escape(key)}"?\s+"?)([0-9]+(?:\.[0-9]+)?)("?.*)$',
        re.IGNORECASE,
    )
    replaced = False
    out: list[str] = []
    for line in lines:
        m = pattern.match(line)
        if m and not replaced:
            prefix, _old, suffix = m.groups()
            updated = f"{prefix}{formatted}{suffix}"
            if not updated.endswith(("\n", "\r")):
                updated += eol
            out.append(updated)
            replaced = True
            continue
        out.append(line)

    if not replaced:
        if is_vcfg:
            insert_idx = len(out)
            for idx in range(len(out) - 1, -1, -1):
                if out[idx].strip() == "}":
                    insert_idx = idx
                    break
            out.insert(insert_idx, f'\t\t"{key}"\t\t"{formatted}"{eol}')
        else:
            if out and not out[-1].endswith(("\n", "\r")):
                out[-1] += eol
            out.append(f'{key} "{formatted}"{eol}')
    return "".join(out)


def _read_r6s_sens(content: str) -> tuple[float | None, float]:
    yaw_m = re.search(r"^\s*MouseYawSensitivity\s*=\s*([0-9]+(?:\.[0-9]+)?)", content, re.IGNORECASE | re.MULTILINE)
    mult_m = re.search(
        r"^\s*MouseSensitivityMultiplierUnit\s*=\s*([0-9]+(?:\.[0-9]+)?)",
        content,
        re.IGNORECASE | re.MULTILINE,
    )
    mult = float(mult_m.group(1)) if mult_m else 0.02
    if not yaw_m:
        return None, mult
    raw_yaw = float(yaw_m.group(1))
    # Normalize to standard 0.02 multiplier if user customized MouseSensitivityMultiplierUnit
    normalized = raw_yaw * (mult / 0.02) if mult > 0 else raw_yaw
    return round(normalized, 3), mult


def _read_pubg_sens(content: str) -> float | None:
    m = re.search(
        r'MouseSensitiveName="Normal"[^)]*?MouseSensitivity=([0-9]+(?:\.[0-9]+)?)',
        content,
        re.IGNORECASE,
    )
    if m:
        return float(m.group(1))
    return None


def _patch_pubg_sens(content: str, sens_value: float) -> str:
    # PUBG LastConvertedMouseSensitivity formula (matches sensitivity.py): 0.02 * 10^((sens - 50) / 50)
    last_conv = 0.02 * (10.0 ** ((sens_value - 50.0) / 50.0))
    pattern = re.compile(
        r'(MouseSensitiveName="Normal"[^)]*?MouseSensitivity=)([0-9]+(?:\.[0-9]+)?)'
        r'(,\s*LastConvertedMouseSensitivity=)([0-9]+(?:\.[0-9]+)?)',
        re.IGNORECASE,
    )
    if pattern.search(content):
        return pattern.sub(
            lambda m: f"{m.group(1)}{sens_value:.6f}{m.group(3)}{last_conv:.6f}",
            content,
            count=1,
        )
    simple_pat = re.compile(
        r'(MouseSensitiveName="Normal"[^)]*?MouseSensitivity=)([0-9]+(?:\.[0-9]+)?)',
        re.IGNORECASE,
    )
    if simple_pat.search(content):
        return simple_pat.sub(lambda m: f"{m.group(1)}{sens_value:.6f}", content, count=1)
    raise ValueError("В файле GameUserSettings.ini не найдена секция MouseSensitiveName=\"Normal\".")


def _read_cod_sens(content: str) -> float | None:
    m = re.search(
        r'^\s*MouseHorizontalSensitivity(?::[0-9.]+)?\s*=\s*"?([0-9]+(?:\.[0-9]+)?)"?',
        content,
        re.IGNORECASE | re.MULTILINE,
    )
    return float(m.group(1)) if m else None


def _read_minecraft_sens(content: str) -> float | None:
    m = re.search(r"^\s*mouseSensitivity\s*:\s*([0-9]+(?:\.[0-9]+)?)", content, re.IGNORECASE | re.MULTILINE)
    if not m:
        return None
    # Minecraft options.txt and GameEdit Converter both use the raw 0.0..1.0 scale (0.5 = 100%)
    return round(max(0.0, min(1.0, float(m.group(1)))), 4)


def _read_tarkov_sens(content: str) -> float | None:
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        return None
    val = data.get("MouseSensitivity")
    if isinstance(val, (int, float)):
        return float(val)
    return None


def _patch_tarkov_sens(content: str, sens_value: float) -> str:
    data = json.loads(content) if content.strip() else {}
    if not isinstance(data, dict):
        data = {}
    data["MouseSensitivity"] = round(sens_value, 4)
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _read_dbd_sens(content: str) -> float | None:
    for key in ("KillerMouseSensitivity", "SurvivorMouseSensitivity"):
        m = re.search(rf"^\s*{key}\s*=\s*([0-9]+(?:\.[0-9]+)?)", content, re.IGNORECASE | re.MULTILINE)
        if m:
            return float(m.group(1))
    return None


class ConfigSensitivityService:
    """Discovers local game config files and reads/writes sensitivity with backups."""

    def __init__(
        self,
        *,
        optimizer: GameAutoOptimizer | None = None,
        backup_root: Path | None = None,
    ) -> None:
        self._optimizer = optimizer or GameAutoOptimizer()
        self._backup_root = (
            Path(backup_root) if backup_root else (CONFIG.user_data_dir / "sens_backups")
        )

    def _validate_backup_game_id(self, game_id: str) -> str:
        clean = str(game_id or "").strip()
        if clean not in SUPPORTED_SENS_GAMES and clean != "cs2_autoexec":
            raise PermissionError(f"Недопустимый идентификатор игры для резервной копии: {clean!r}")
        return clean

    def _backup_dir(self, game_id: str) -> Path:
        clean = self._validate_backup_game_id(game_id)
        root = self._backup_root.resolve()
        bdir = (root / clean).resolve()
        if not bdir.is_relative_to(root):
            raise PermissionError("Недопустимый путь резервной копии.")
        return bdir

    def _manifest_path(self, game_id: str) -> Path:
        return self._backup_dir(game_id) / "manifest.json"

    def _load_manifest(self, game_id: str) -> dict[str, Any] | None:
        p = self._manifest_path(game_id)
        if not p.is_file():
            return None
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    def _save_backup(self, game_id: str, target: Path) -> None:
        bdir = self._backup_dir(game_id)
        resolved_target = str(target.resolve())
        existing_manifest = self._load_manifest(game_id)
        if existing_manifest and existing_manifest.get("original_path") == resolved_target:
            # Preserve the original pre-GameEdit backup across repeated writes to the same file
            return
        bdir.mkdir(parents=True, exist_ok=True)
        existed = target.exists()
        bak_name = f"orig_{target.name}.bak"
        bak_path = bdir / bak_name
        if existed:
            shutil.copy2(target, bak_path)
        manifest = {
            "game_id": game_id,
            "original_path": resolved_target,
            "backup_file": bak_name if existed else None,
            "existed": existed,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        atomic_write_text(self._manifest_path(game_id), json.dumps(manifest, ensure_ascii=False, indent=2))

    def get_support_map(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for gid, meta in SUPPORTED_SENS_GAMES.items():
            manifest = self._load_manifest(gid)
            out[gid] = {
                "supported": True,
                "label": meta["label"],
                "key": meta["key"],
                "has_backup": manifest is not None,
            }
        for gid, reason in CLOUD_ONLY_REASONS.items():
            out[gid] = {
                "supported": False,
                "reason": reason,
                "has_backup": False,
            }
        return out

    def discover_sens_files(self, game_id: str) -> list[Path]:
        """Locate sensitivity config files for the given game_id."""
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        roaming_app = Path(os.environ.get("APPDATA", ""))
        docs_dirs = _find_documents_dirs()
        saved_dirs = _find_saved_games_dirs()
        found: list[Path] = []

        # Respect custom config folder if configured by the user
        custom_dir = self._optimizer.get_custom_config_dir(game_id)

        if game_id == "cs2":
            if custom_dir and custom_dir.is_dir():
                for name in ("autoexec.cfg", "cs2_user_convars_0_slot0.vcfg"):
                    cand = custom_dir / name
                    if cand.is_file():
                        found.append(cand)
            for inst in _find_steam_install_locations("cs2"):
                auto = inst / "game" / "csgo" / "cfg" / "autoexec.cfg"
                if auto.is_file():
                    found.append(auto)
            for root in _find_steam_roots():
                auto = root / "steamapps" / "common" / "Counter-Strike Global Offensive" / "game" / "csgo" / "cfg" / "autoexec.cfg"
                if auto.is_file():
                    found.append(auto)
                userdata = root / "userdata"
                if userdata.is_dir():
                    vcfgs = sorted(
                        (p for p in userdata.glob("*/730/local/cfg/cs2_user_convars_0_slot0.vcfg") if p.is_file()),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    )
                    found.extend(vcfgs)
            return _dedupe_paths(found)

        if game_id == "apex":
            if custom_dir and (custom_dir / "settings.cfg").is_file():
                found.append(custom_dir / "settings.cfg")
            for sg in saved_dirs:
                cand = sg / "Respawn" / "Apex" / "local" / "settings.cfg"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "rust":
            if custom_dir and (custom_dir / "client.cfg").is_file():
                found.append(custom_dir / "client.cfg")
            for inst in _find_steam_install_locations("rust"):
                cand = inst / "cfg" / "client.cfg"
                if cand.is_file():
                    found.append(cand)
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Rust" / "cfg" / "client.cfg"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "r6s":
            if custom_dir and (custom_dir / "GameSettings.ini").is_file():
                found.append(custom_dir / "GameSettings.ini")
            for docs in docs_dirs:
                r6_root = docs / "My Games" / "Rainbow Six - Siege"
                if r6_root.exists():
                    inis = sorted(
                        (p for p in r6_root.glob("*/GameSettings.ini") if p.is_file()),
                        key=lambda p: p.stat().st_mtime,
                        reverse=True,
                    )
                    found.extend(inis)
            return _dedupe_paths(found)

        if game_id == "pubg":
            if custom_dir and (custom_dir / "GameUserSettings.ini").is_file():
                found.append(custom_dir / "GameUserSettings.ini")
            cand = local_app / "TslGame" / "Saved" / "Config" / "WindowsNoEditor" / "GameUserSettings.ini"
            if cand.is_file():
                found.append(cand)
            return _dedupe_paths(found)

        if game_id == "warzone":
            csts: list[Path] = []
            if custom_dir and custom_dir.is_dir():
                csts.extend(p for p in custom_dir.glob("options.*.cst") if p.is_file())
            for docs in docs_dirs:
                players_dir = docs / "Call of Duty" / "players"
                if players_dir.exists():
                    csts.extend(p for p in players_dir.glob("options.*.cst") if p.is_file())
            csts.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            if csts:
                found.append(csts[0])
            return _dedupe_paths(found)

        if game_id == "minecraft":
            if custom_dir and (custom_dir / "options.txt").is_file():
                found.append(custom_dir / "options.txt")
            cand = roaming_app / ".minecraft" / "options.txt"
            if cand.is_file():
                found.append(cand)
            return _dedupe_paths(found)

        if game_id == "tarkov":
            if custom_dir and (custom_dir / "Control.ini").is_file():
                found.append(custom_dir / "Control.ini")
            cand = roaming_app / "Battlestate Games" / "Escape from Tarkov" / "Settings" / "Control.ini"
            if cand.is_file():
                found.append(cand)
            return _dedupe_paths(found)

        if game_id == "deadlock":
            if custom_dir and custom_dir.is_dir():
                for name in ("autoexec.cfg", "user_convars_0_slot0.vcfg"):
                    if (custom_dir / name).is_file():
                        found.append(custom_dir / name)
            for inst in _find_steam_install_locations("deadlock"):
                auto = inst / "game" / "citadel" / "cfg" / "autoexec.cfg"
                if auto.is_file():
                    found.append(auto)
            for root in _find_steam_roots():
                userdata = root / "userdata"
                if userdata.is_dir():
                    found.extend(p for p in userdata.glob("*/1422450/local/cfg/user_convars_0_slot0.vcfg") if p.is_file())
            return _dedupe_paths(found)

        if game_id == "tf2":
            for root in _find_steam_roots():
                cand = root / "steamapps" / "common" / "Team Fortress 2" / "tf" / "cfg" / "config.cfg"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        if game_id == "dbd":
            if custom_dir and (custom_dir / "GameUserSettings.ini").is_file():
                found.append(custom_dir / "GameUserSettings.ini")
            for sub in ("WindowsClient", "WindowsNoEditor", "EGS"):
                cand = local_app / "DeadByDaylight" / "Saved" / "Config" / sub / "GameUserSettings.ini"
                if cand.is_file():
                    found.append(cand)
            return _dedupe_paths(found)

        return found

    def read_sensitivity(
        self,
        game_id: str,
        *,
        custom_file: str | None = None,
    ) -> dict[str, Any]:
        if game_id not in SUPPORTED_SENS_GAMES:
            reason = CLOUD_ONLY_REASONS.get(
                game_id,
                f"Авто-чтение конфига для '{game_id}' пока не поддерживается.",
            )
            raise ValueError(reason)

        if custom_file:
            files = [validate_game_config_path(Path(custom_file))]
        else:
            files = self.discover_sens_files(game_id)

        if not files:
            raise FileNotFoundError(
                f"Файл конфига для {SUPPORTED_SENS_GAMES[game_id]['label']} не найден автоматически. "
                "Убедитесь, что игра установлена и запускалась хотя бы раз (или задайте папку конфига в разделе «Игры»)."
            )

        last_path: Path | None = None
        for path in files:
            last_path = path
            content = _decode_config_bytes(path.read_bytes())
            val: float | None = None
            note = ""

            if game_id in {"cs2", "deadlock", "tf2"}:
                val = _read_source_sens(content, "sensitivity")
            elif game_id == "apex":
                val = _read_source_sens(content, "mouse_sensitivity")
            elif game_id == "rust":
                val = _read_source_sens(content, "input.sensitivity")
            elif game_id == "r6s":
                val, mult = _read_r6s_sens(content)
                if abs(mult - 0.02) > 1e-6:
                    note = f"Учтён нестандартный MouseSensitivityMultiplierUnit = {mult}."
            elif game_id == "pubg":
                val = _read_pubg_sens(content)
            elif game_id == "warzone":
                val = _read_cod_sens(content)
            elif game_id == "minecraft":
                val = _read_minecraft_sens(content)
            elif game_id == "tarkov":
                val = _read_tarkov_sens(content)
            elif game_id == "dbd":
                val = _read_dbd_sens(content)

            if val is not None:
                return {
                    "game_id": game_id,
                    "sensitivity": val,
                    "file": str(path),
                    "note": note,
                    "has_backup": self._load_manifest(game_id) is not None,
                }

        raise ValueError(
            f"Конфиг найден ({last_path}), но строка чувствительности ({SUPPORTED_SENS_GAMES[game_id]['key']}) в нём не обнаружена."
        )

    def write_sensitivity(
        self,
        game_id: str,
        sensitivity: float,
        *,
        custom_file: str | None = None,
    ) -> dict[str, Any]:
        if game_id not in SUPPORTED_SENS_GAMES:
            reason = CLOUD_ONLY_REASONS.get(
                game_id,
                f"Авто-запись конфига для '{game_id}' пока не поддерживается.",
            )
            raise ValueError(reason)

        sens_val = float(sensitivity)
        if sens_val < 0 or sens_val > 10000:
            raise ValueError("Недопустимое значение чувствительности для записи в конфиг.")

        if custom_file:
            target = validate_game_config_path(Path(custom_file))
        else:
            files = self.discover_sens_files(game_id)
            if not files:
                raise FileNotFoundError(
                    f"Файл конфига для {SUPPORTED_SENS_GAMES[game_id]['label']} не найден автоматически. "
                    "Запустите игру один раз или укажите папку конфига в разделе «Игры»."
                )
            target = validate_game_config_path(files[0])

        content = _decode_config_bytes(target.read_bytes()) if target.exists() else ""

        if game_id in {"cs2", "deadlock", "tf2"}:
            new_text = _patch_source_sens(
                content,
                sens_val,
                key="sensitivity",
                is_vcfg=target.suffix.lower() == ".vcfg",
            )
        elif game_id == "apex":
            new_text = _patch_source_sens(content, sens_val, key="mouse_sensitivity", is_vcfg=False)
        elif game_id == "rust":
            new_text, _ = patch_rust_cfg_text(content, {"input.sensitivity": f"{sens_val:.4f}".rstrip("0").rstrip(".")})
        elif game_id == "r6s":
            _, mult = _read_r6s_sens(content)
            scaled = sens_val * (0.02 / mult) if mult > 0 else sens_val
            rounded = str(max(1, min(100, int(round(scaled)))))
            new_text, _ = patch_ini_text(
                content,
                {"INPUT": {"MouseYawSensitivity": rounded, "MousePitchSensitivity": rounded}},
            )
        elif game_id == "pubg":
            new_text = _patch_pubg_sens(content, sens_val)
        elif game_id == "warzone":
            new_text, _ = patch_cod_cst_text(content, {"MouseHorizontalSensitivity": f'"{sens_val:.4f}"'})
        elif game_id == "minecraft":
            mc_float = max(0.0, min(1.0, sens_val))
            new_text, _ = patch_colon_kv_text(content, {"mouseSensitivity": f"{mc_float:.6f}"})
        elif game_id == "tarkov":
            new_text = _patch_tarkov_sens(content, sens_val)
        elif game_id == "dbd":
            rounded = str(max(0, min(100, int(round(sens_val)))))
            new_text, _ = patch_ini_text(
                content,
                {
                    "/Script/DeadByDaylight.DBDGameUserSettings": {
                        "KillerMouseSensitivity": rounded,
                        "SurvivorMouseSensitivity": rounded,
                    }
                },
            )
        else:  # pragma: no cover
            raise ValueError(f"Формат для '{game_id}' не поддерживается.")

        self._save_backup(game_id, target)
        target.parent.mkdir(parents=True, exist_ok=True)
        _ensure_writable(target)
        target.write_bytes(new_text.encode("utf-8"))

        return {
            "game_id": game_id,
            "sensitivity": sens_val,
            "file": str(target),
            "has_backup": True,
        }

    def restore_sensitivity(self, game_id: str) -> dict[str, Any]:
        clean_gid = self._validate_backup_game_id(game_id)
        manifest = self._load_manifest(clean_gid)
        if not manifest:
            raise FileNotFoundError("Резервная копия конфига сенсы для этой игры не найдена.")

        orig = validate_game_config_path(Path(manifest["original_path"]))
        bdir = self._backup_dir(clean_gid)
        if manifest.get("existed") and manifest.get("backup_file"):
            bak = (bdir / str(manifest["backup_file"])).resolve()
            if not bak.is_relative_to(bdir):
                raise PermissionError("Недопустимый путь резервной копии.")
            if bak.exists():
                orig.parent.mkdir(parents=True, exist_ok=True)
                _ensure_writable(orig)
                shutil.copy2(bak, orig)
        elif not manifest.get("existed") and orig.exists():
            _ensure_writable(orig)
            orig.unlink()

        shutil.rmtree(bdir, ignore_errors=True)
        return {
            "game_id": clean_gid,
            "restored_file": str(orig),
            "has_backup": False,
        }

    def install_cs2_autoexec(self, content: str, *, custom_dir: str | None = None) -> dict[str, Any]:
        """Install generated autoexec.cfg directly into the CS2 `game/csgo/cfg` directory with backup."""
        if not content or not content.strip():
            raise ValueError("Содержимое autoexec.cfg не может быть пустым.")
        if len(content.encode("utf-8", errors="ignore")) > MAX_EXPORT_BYTES:
            raise ValueError("Размер файла autoexec.cfg превышает допустимый лимит (2 МБ).")

        cfg_dir: Path | None = None
        if custom_dir:
            cfg_dir = validate_game_config_dir(Path(custom_dir))
        else:
            opt_custom = self._optimizer.get_custom_config_dir("cs2")
            if opt_custom and opt_custom.is_dir():
                cfg_dir = opt_custom
            if cfg_dir is None:
                for inst in _find_steam_install_locations("cs2"):
                    cand = inst / "game" / "csgo" / "cfg"
                    if cand.is_dir():
                        cfg_dir = cand
                        break
            if cfg_dir is None:
                for root in _find_steam_roots():
                    cand = root / "steamapps" / "common" / "Counter-Strike Global Offensive" / "game" / "csgo" / "cfg"
                    if cand.is_dir():
                        cfg_dir = cand
                        break

        if cfg_dir is None or not cfg_dir.is_dir():
            raise FileNotFoundError(
                "Папка CS2 (game\\csgo\\cfg) не найдена автоматически. "
                "Используйте «Сохранить файл...» или укажите папку конфигов CS2 в разделе «Игры»."
            )

        target = validate_game_config_path(cfg_dir / "autoexec.cfg")
        self._save_backup("cs2_autoexec", target)
        _ensure_writable(target)
        target.write_bytes(content.encode("utf-8"))
        return {
            "file": str(target),
            "has_backup": True,
            "launch_option": "+exec autoexec.cfg",
        }
