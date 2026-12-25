"""Fast, read-only Windows disk space analyzer for Optimization ("What's taking up space?").

Scans a selected drive (defaults to SystemDrive, e.g. C:) with reparse-point/junction
protection, parallel directory traversal, and a strict time budget so it finishes in
a few seconds without hanging on huge system trees.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import heapq
import os
import shutil
import stat
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from app.core.security import resolve_system_binary

FILE_ATTRIBUTE_REPARSE_POINT = 0x0400
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3

# Win32 Shell constants for Recycle Bin operations
_FO_DELETE = 3
_FOF_SILENT = 0x0004
_FOF_NOCONFIRMATION = 0x0010
_FOF_ALLOWUNDO = 0x0040
_FOF_NOERRORUI = 0x0400
_SHERB_NOCONFIRMATION = 0x00000001
_SHERB_NOPROGRESSUI = 0x00000002
_SHERB_NOSOUND = 0x00000004

_PROTECTED_TOP_DIRS = frozenset(
    {
        "windows",
        "windows.old",
        "program files",
        "program files (x86)",
        "programdata",
        "$recycle.bin",
        "recovery",
        "system volume information",
        "boot",
        "perflogs",
        "msocache",
    }
)

_PROTECTED_USER_SUBDIRS = frozenset(
    {
        "appdata",
        "desktop",
        "documents",
        "downloads",
        "pictures",
        "videos",
        "music",
        "favorites",
        "contacts",
        "links",
        "saved games",
        "searches",
        "onedrive",
    }
)

# Top-level directories that are more useful when broken down one level deeper
_DRILL_TOP_LEVEL = frozenset(
    {
        "users",
        "program files",
        "program files (x86)",
        "programdata",
        "games",
        "xboxgames",
        "steamlibrary",
    }
)

# Inside Users\<name>, drill into AppData\Local & AppData\Roaming and show profile folders directly
_USER_CONTAINER_NAMES = frozenset({"appdata"})
_APPDATA_SUBDIRS = frozenset({"local", "locallow", "roaming"})

_GAME_DIR_MARKERS = (
    "steam",
    "epic games",
    "riot games",
    "ubisoft",
    "ea games",
    "electronic arts",
    "origin games",
    "battle.net",
    "blizzard",
    "gog galaxy",
    "xboxgames",
    "games",
    "steamlibrary",
    "wargaming",
    "lesta",
    "hoyoverse",
    "mihoyo",
    "rockstar games",
    "call of duty",
)

_SYSTEM_ROOT_FILES = frozenset(
    {
        "hiberfil.sys",
        "pagefile.sys",
        "swapfile.sys",
        "dumpstack.log.tmp",
    }
)


def _is_reparse_or_link(entry: os.DirEntry[str]) -> bool:
    try:
        if entry.is_symlink():
            return True
        if sys.platform == "win32":
            st = entry.stat(follow_symlinks=False)
            attrs = getattr(st, "st_file_attributes", 0)
            if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
                return True
    except OSError:
        return True
    return False


def _is_path_reparse_or_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        if sys.platform == "win32":
            st = os.lstat(path)
            attrs = getattr(st, "st_file_attributes", 0)
            if attrs & FILE_ATTRIBUTE_REPARSE_POINT:
                return True
    except OSError:
        return True
    return False


def _normalize_drive(raw_drive: str | None) -> str:
    sys_drive = (os.environ.get("SystemDrive") or "C:").strip().rstrip("\\/").upper()
    if not sys_drive.endswith(":"):
        sys_drive = f"{sys_drive[:1]}:" if sys_drive else "C:"
    if not raw_drive:
        return sys_drive
    cleaned = str(raw_drive).strip().rstrip("\\/").upper()
    if len(cleaned) == 1 and cleaned.isalpha():
        return f"{cleaned}:"
    if len(cleaned) == 2 and cleaned[0].isalpha() and cleaned[1] == ":":
        return cleaned
    return sys_drive


def list_available_drives() -> list[dict[str, Any]]:
    """Return fixed/removable local drives with total, used, and free space."""
    sys_drive = _normalize_drive(None)
    drives: list[dict[str, Any]] = []

    if sys.platform == "win32":
        try:
            k32 = ctypes.windll.kernel32
            bitmask = int(k32.GetLogicalDrives())
        except Exception:
            bitmask = 0
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            letter = chr(ord("A") + idx)
            root = f"{letter}:\\"
            try:
                dtype = int(k32.GetDriveTypeW(root))
            except Exception:
                dtype = DRIVE_FIXED
            if dtype not in (DRIVE_FIXED, DRIVE_REMOVABLE):
                continue
            try:
                usage = shutil.disk_usage(root)
            except OSError:
                continue
            if usage.total <= 0:
                continue
            used = max(0, usage.total - usage.free)
            drives.append(
                {
                    "drive": f"{letter}:",
                    "root": root,
                    "is_system": f"{letter}:" == sys_drive,
                    "total_bytes": usage.total,
                    "used_bytes": used,
                    "free_bytes": usage.free,
                    "total_gb": round(usage.total / (1024**3), 1),
                    "used_gb": round(used / (1024**3), 1),
                    "free_gb": round(usage.free / (1024**3), 1),
                    "used_pct": round((used / usage.total) * 100, 1),
                    "free_pct": round((usage.free / usage.total) * 100, 1),
                }
            )
    else:
        usage = shutil.disk_usage("/")
        used = max(0, usage.total - usage.free)
        drives.append(
            {
                "drive": "/",
                "root": "/",
                "is_system": True,
                "total_bytes": usage.total,
                "used_bytes": used,
                "free_bytes": usage.free,
                "total_gb": round(usage.total / (1024**3), 1),
                "used_gb": round(used / (1024**3), 1),
                "free_gb": round(usage.free / (1024**3), 1),
                "used_pct": round((used / usage.total) * 100, 1) if usage.total else 0.0,
                "free_pct": round((usage.free / usage.total) * 100, 1) if usage.total else 0.0,
            }
        )

    drives.sort(key=lambda d: (0 if d["is_system"] else 1, d["drive"]))
    return drives


def _scan_tree_size(
    path: Path,
    *,
    deadline: float,
    min_large_file_bytes: int,
    large_files_out: list[tuple[int, str]],
    max_large_collect: int = 24,
) -> tuple[int, bool]:
    """Recursively measure directory size using iterative os.scandir with deadline."""
    total = 0
    timed_out = False
    stack: list[str] = [str(path)]
    iters = 0

    while stack:
        iters += 1
        if (iters & 63) == 0 and time.monotonic() >= deadline:
            timed_out = True
            break
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if _is_reparse_or_link(entry):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            sz = entry.stat(follow_symlinks=False).st_size
                            total += sz
                            if sz >= min_large_file_bytes:
                                if len(large_files_out) < max_large_collect:
                                    heapq.heappush(large_files_out, (sz, entry.path))
                                elif sz > large_files_out[0][0]:
                                    heapq.heapreplace(large_files_out, (sz, entry.path))
                    except OSError:
                        continue
        except OSError:
            continue

    return total, timed_out


def _classify_folder(path: Path, root: Path) -> tuple[str, str]:
    """Return `(category_id, category_label)` for a scanned folder."""
    try:
        rel_parts = [p.lower() for p in path.relative_to(root).parts]
    except ValueError:
        rel_parts = [p.lower() for p in path.parts]

    joined = "/".join(rel_parts)
    leaf = rel_parts[-1] if rel_parts else ""

    if any(marker in joined for marker in _GAME_DIR_MARKERS):
        return "games", "Игры"
    if "downloads" in rel_parts:
        return "downloads", "Загрузки"
    if leaf in ("temp", "dxcache", "glcache", "d3dscache", "shadercache", "nv_cache"):
        return "temp_cache", "Кэш / TEMP"
    if "appdata" in rel_parts or (rel_parts and rel_parts[0] == "programdata"):
        return "appdata", "Кэш / AppData"
    if rel_parts and rel_parts[0] in ("windows", "windows.old", "$recycle.bin", "recovery"):
        return "system", "Система"
    if rel_parts and rel_parts[0] in ("program files", "program files (x86)"):
        return "programs", "Программы"
    if rel_parts and rel_parts[0] == "users":
        return "user", "Файлы пользователя"
    return "other", "Папка"


def _friendly_folder_name(path: Path, root: Path) -> str:
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return path.name or str(path)
    if not parts:
        return str(root)
    if len(parts) == 1:
        return parts[0]
    if parts[0].lower() == "users" and len(parts) >= 3:
        if len(parts) >= 5 and parts[2].lower() == "appdata":
            return f"AppData\\{parts[3]}\\{parts[4]}"
        return f"{parts[1]}\\{parts[2]}"
    return f"{parts[-2]}\\{parts[-1]}"


def _collect_scan_targets(root: Path) -> tuple[list[Path], list[tuple[int, str]]]:
    """Build a list of meaningful folder buckets to scan in parallel plus root-level files."""
    targets: list[Path] = []
    root_files: list[tuple[int, str]] = []

    try:
        entries = list(os.scandir(root))
    except OSError:
        return targets, root_files

    for entry in entries:
        try:
            if _is_reparse_or_link(entry):
                continue
            if entry.is_file(follow_symlinks=False):
                sz = entry.stat(follow_symlinks=False).st_size
                root_files.append((sz, entry.path))
                continue
            if not entry.is_dir(follow_symlinks=False):
                continue
        except OSError:
            continue

        name_l = entry.name.lower()
        p = Path(entry.path)
        if name_l in ("system volume information",):
            continue

        if name_l == "users":
            # Drill into Users\<user>\<subfolders> and AppData\<Local|Roaming>\<app>
            try:
                user_dirs = list(os.scandir(p))
            except OSError:
                targets.append(p)
                continue
            added_child = False
            for u_ent in user_dirs:
                try:
                    if _is_reparse_or_link(u_ent) or not u_ent.is_dir(follow_symlinks=False):
                        continue
                    if u_ent.name.lower() in ("all users", "default user"):
                        continue
                    with os.scandir(u_ent.path) as sub_it:
                        for sub in sub_it:
                            if _is_reparse_or_link(sub) or not sub.is_dir(follow_symlinks=False):
                                continue
                            if sub.name.lower() in _USER_CONTAINER_NAMES:
                                # Drill into AppData\Local / Roaming / LocalLow -> app folders
                                try:
                                    with os.scandir(sub.path) as ad_it:
                                        for ad in ad_it:
                                            if _is_reparse_or_link(ad) or not ad.is_dir(follow_symlinks=False):
                                                continue
                                            if ad.name.lower() in _APPDATA_SUBDIRS:
                                                try:
                                                    with os.scandir(ad.path) as app_it:
                                                        for app_dir in app_it:
                                                            if not _is_reparse_or_link(app_dir) and app_dir.is_dir(
                                                                follow_symlinks=False
                                                            ):
                                                                targets.append(Path(app_dir.path))
                                                                added_child = True
                                                except OSError:
                                                    targets.append(Path(ad.path))
                                                    added_child = True
                                            else:
                                                targets.append(Path(ad.path))
                                                added_child = True
                                except OSError:
                                    targets.append(Path(sub.path))
                                    added_child = True
                            else:
                                targets.append(Path(sub.path))
                                added_child = True
                except OSError:
                    continue
            if not added_child:
                targets.append(p)
        elif name_l in _DRILL_TOP_LEVEL:
            added_child = False
            try:
                with os.scandir(p) as sub_it:
                    for sub in sub_it:
                        if _is_reparse_or_link(sub) or not sub.is_dir(follow_symlinks=False):
                            continue
                        targets.append(Path(sub.path))
                        added_child = True
            except OSError:
                pass
            if not added_child:
                targets.append(p)
        else:
            targets.append(p)

    return targets, root_files


def _build_quick_categories(
    *,
    root: Path,
    is_system_drive: bool,
    folder_results: list[tuple[Path, int]],
    root_files: list[tuple[int, str]],
    used_bytes: int,
) -> list[dict[str, Any]]:
    """Aggregate scanned targets into clear, actionable categories."""
    totals: dict[str, int] = {
        "games": 0,
        "downloads": 0,
        "user": 0,
        "appdata": 0,
        "temp_cache": 0,
        "programs": 0,
        "system": 0,
        "other": 0,
    }
    top_path_for_cat: dict[str, tuple[int, str]] = {}

    for path, size in folder_results:
        cat_id, _ = _classify_folder(path, root)
        totals[cat_id] = totals.get(cat_id, 0) + size
        prev = top_path_for_cat.get(cat_id)
        if prev is None or size > prev[0]:
            top_path_for_cat[cat_id] = (size, str(path))

    # Add root system files (hiberfil.sys, pagefile.sys, swapfile.sys) to system bucket
    for sz, fpath in root_files:
        fname = Path(fpath).name.lower()
        if fname in _SYSTEM_ROOT_FILES:
            totals["system"] += sz
            if "system" not in top_path_for_cat:
                top_path_for_cat["system"] = (sz, str(root))
        else:
            totals["other"] += sz

    cat_meta: list[tuple[str, str, str, str | None]] = [
        ("games", "Игры и лаунчеры", "Steam, Epic Games, Riot, Xbox и папки игр", "open_folder"),
        ("downloads", "Загрузки (Downloads)", "Скачанные установщики, архивы и видео", "open_folder"),
        ("user", "Файлы пользователя", "Рабочий стол, Документы, Видео и Фото", "open_folder"),
        ("appdata", "Кэш и AppData", "Данные браузеров, Discord, кэши программ", "clean_app_caches" if is_system_drive else "open_folder"),
        ("temp_cache", "Временные файлы и шейдеры", "TEMP и кэш шейдеров видеокарты", "clean_temp" if is_system_drive else "open_folder"),
        ("programs", "Установленные программы", "Program Files и Program Files (x86)", "open_folder"),
        ("system", "Windows и системные файлы", "ОС, файл подкачки, гибернация, Корзина", "open_storage" if is_system_drive else "open_folder"),
        ("other", "Прочие папки", "Другие каталоги на выбранном диске", "open_folder"),
    ]

    denom = max(used_bytes, 1)
    categories: list[dict[str, Any]] = []
    for cat_id, title, hint, action in cat_meta:
        size = totals.get(cat_id, 0)
        if size < 1024 * 1024:  # Hide tiny <1 MB categories
            continue
        best_path = top_path_for_cat.get(cat_id, (0, str(root)))[1]
        categories.append(
            {
                "id": cat_id,
                "title": title,
                "hint": hint,
                "size_bytes": size,
                "size_mb": round(size / (1024 * 1024), 1),
                "size_gb": round(size / (1024**3), 2),
                "pct_of_used": min(100.0, round((size / denom) * 100, 1)),
                "path": best_path,
                "action": action,
            }
        )

    categories.sort(key=lambda item: item["size_bytes"], reverse=True)
    return categories


def analyze_disk_space(
    drive: str | None = None,
    *,
    root_path: Path | None = None,
    time_budget_sec: float = 7.5,
    max_folders: int = 12,
    max_files: int = 10,
    min_large_file_bytes: int = 50 * 1024 * 1024,
) -> dict[str, Any]:
    """Scan a drive (or custom root_path for tests) and report what takes up space."""
    t0 = time.monotonic()
    deadline = t0 + max(1.0, float(time_budget_sec))

    if root_path is not None:
        root = Path(root_path).resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"Папка или диск не найдены: {root}")
        drive_label = root.drive or str(root)
        is_system = False
        drives = []
    else:
        drive_label = _normalize_drive(drive)
        root = Path(f"{drive_label}\\") if sys.platform == "win32" else Path("/")
        if not root.exists():
            raise FileNotFoundError(f"Диск {drive_label} недоступен.")
        sys_drive = _normalize_drive(None)
        is_system = drive_label == sys_drive
        drives = list_available_drives()

    usage = shutil.disk_usage(root)
    total_bytes = usage.total
    free_bytes = usage.free
    used_bytes = max(0, total_bytes - free_bytes)

    targets, root_files = _collect_scan_targets(root)

    folder_results: list[tuple[Path, int]] = []
    all_large_files: list[tuple[int, str]] = []
    for sz, fpath in root_files:
        if sz >= min_large_file_bytes:
            all_large_files.append((sz, fpath))

    timed_out = False

    if targets:
        workers = min(6, max(2, os.cpu_count() or 4), len(targets))

        def _worker(target: Path) -> tuple[Path, int, list[tuple[int, str]], bool]:
            local_files: list[tuple[int, str]] = []
            sz, to = _scan_tree_size(
                target,
                deadline=deadline,
                min_large_file_bytes=min_large_file_bytes,
                large_files_out=local_files,
            )
            return target, sz, local_files, to

        with ThreadPoolExecutor(max_workers=workers) as pool:
            for target, sz, local_files, to in pool.map(_worker, targets):
                if sz > 0:
                    folder_results.append((target, sz))
                if local_files:
                    all_large_files.extend(local_files)
                if to:
                    timed_out = True

    folder_results.sort(key=lambda item: item[1], reverse=True)
    scanned_bytes = sum(sz for _, sz in folder_results) + sum(sz for sz, _ in root_files)
    denom = max(used_bytes if root_path is None else scanned_bytes, 1)

    top_folders: list[dict[str, Any]] = []
    for path, sz in folder_results[:max_folders]:
        cat_id, cat_label = _classify_folder(path, root)
        top_folders.append(
            {
                "name": _friendly_folder_name(path, root),
                "path": str(path),
                "category_id": cat_id,
                "category": cat_label,
                "size_bytes": sz,
                "size_mb": round(sz / (1024 * 1024), 1),
                "size_gb": round(sz / (1024**3), 2),
                "pct_of_used": min(100.0, round((sz / denom) * 100, 1)),
                "can_delete": is_safe_to_recycle(path, scan_root=root if root_path is not None else None),
            }
        )

    # Deduplicate and pick top largest files
    seen_files: set[str] = set()
    unique_large: list[tuple[int, str]] = []
    for sz, fpath in sorted(all_large_files, key=lambda x: x[0], reverse=True):
        key = fpath.lower()
        if key in seen_files:
            continue
        seen_files.add(key)
        unique_large.append((sz, fpath))
        if len(unique_large) >= max_files:
            break

    largest_files: list[dict[str, Any]] = []
    for sz, fpath in unique_large:
        p = Path(fpath)
        largest_files.append(
            {
                "name": p.name,
                "path": str(p),
                "parent_dir": str(p.parent),
                "is_system": p.name.lower() in _SYSTEM_ROOT_FILES,
                "size_bytes": sz,
                "size_mb": round(sz / (1024 * 1024), 1),
                "size_gb": round(sz / (1024**3), 2),
                "pct_of_used": min(100.0, round((sz / denom) * 100, 1)),
                "can_delete": is_safe_to_recycle(p, scan_root=root if root_path is not None else None),
            }
        )

    categories = _build_quick_categories(
        root=root,
        is_system_drive=is_system,
        folder_results=folder_results,
        root_files=root_files,
        used_bytes=denom,
    )

    scan_ms = int((time.monotonic() - t0) * 1000)

    return {
        "drive": drive_label,
        "root": str(root),
        "is_system": is_system,
        "total_bytes": total_bytes,
        "used_bytes": used_bytes,
        "free_bytes": free_bytes,
        "scanned_bytes": scanned_bytes,
        "total_gb": round(total_bytes / (1024**3), 1),
        "used_gb": round(used_bytes / (1024**3), 1),
        "free_gb": round(free_bytes / (1024**3), 1),
        "used_pct": round((used_bytes / total_bytes) * 100, 1) if total_bytes else 0.0,
        "free_pct": round((free_bytes / total_bytes) * 100, 1) if total_bytes else 0.0,
        "timed_out": timed_out,
        "scan_ms": scan_ms,
        "drives": drives,
        "categories": categories,
        "top_folders": top_folders,
        "largest_files": largest_files,
    }


def open_disk_path(raw_path: str) -> dict[str, Any]:
    """Safely reveal a local file or folder in Windows Explorer (no shell invocation)."""
    cleaned = str(raw_path or "").strip()
    if not cleaned:
        raise ValueError("Не указан путь.")
    if any(ch in cleaned for ch in ("\x00", "\r", "\n")):
        raise ValueError("Некорректные символы в пути.")
    if cleaned.startswith("\\\\") or cleaned.startswith("//") or "://" in cleaned:
        raise PermissionError("Открытие сетевых путей и URL запрещено.")

    target = Path(cleaned)
    if not target.is_absolute():
        raise ValueError("Ожидается абсолютный локальный путь.")
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Путь не найден: {target}") from exc
    if target.is_symlink() or (
        sys.platform == "win32" and (getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)
    ):
        raise PermissionError("Открытие символических ссылок запрещено.")
    resolved = target.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Путь не найден: {resolved}")

    if sys.platform == "win32":
        explorer = resolve_system_binary("explorer.exe")
        if resolved.is_file():
            subprocess.Popen([explorer, "/select,", str(resolved)])
        else:
            subprocess.Popen([explorer, str(resolved)])

    return {"opened": str(resolved), "is_file": resolved.is_file()}


def open_windows_storage_settings() -> dict[str, Any]:
    """Open Windows Storage Settings (ms-settings:storagesense)."""
    if sys.platform == "win32":
        os.startfile("ms-settings:storagesense")  # type: ignore[attr-defined]
    return {"opened": True, "message": "Открыты параметры хранилища Windows."}


def _protected_app_paths() -> list[Path]:
    paths: list[Path] = []
    for cand in (
        Path.cwd(),
        Path(__file__).resolve().parent.parent.parent,
        Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else None,
        Path(getattr(sys, "_MEIPASS", "")) if getattr(sys, "_MEIPASS", None) else None,
    ):
        if cand is not None:
            try:
                paths.append(cand.resolve())
            except OSError:
                pass
    return paths


def is_safe_to_recycle(path: Path, *, scan_root: Path | None = None) -> bool:
    """Return True only if `path` is a non-system user file/folder safe to move to Recycle Bin."""
    try:
        resolved = path.resolve()
    except OSError:
        return False

    if scan_root is not None:
        try:
            rel_parts = [p.lower() for p in resolved.relative_to(scan_root.resolve()).parts]
        except ValueError:
            rel_parts = [p.lower() for p in resolved.parts[1:]]
    else:
        if len(resolved.parts) <= 1:
            return False
        rel_parts = [p.lower() for p in resolved.parts[1:]]

    if not rel_parts:
        return False

    # Never allow deleting system root files or protected OS / Program trees
    if resolved.name.lower() in _SYSTEM_ROOT_FILES:
        return False
    if rel_parts[0] in _PROTECTED_TOP_DIRS:
        return False

    # Protect Users, Users\<name>, Known Folders themselves, and AppData trees
    if rel_parts[0] == "users":
        if len(rel_parts) <= 2:
            return False
        if len(rel_parts) == 3 and rel_parts[2] in _PROTECTED_USER_SUBDIRS:
            return False
        if len(rel_parts) >= 3 and rel_parts[2] == "appdata":
            # Never bulk-delete AppData profile folders (use clean_app_caches for safe cache cleaning)
            if resolved.is_dir():
                return False
            # Individual huge files inside AppData\Local\Temp or Downloads are fine, otherwise protect config/db
            if len(rel_parts) < 5 or rel_parts[4] not in ("temp", "crashdumps"):
                return False

    # Never allow deleting GameEdit's own app directory or parents of it
    if scan_root is None:
        for app_dir in _protected_app_paths():
            if resolved == app_dir or app_dir.is_relative_to(resolved) or resolved.is_relative_to(app_dir):
                return False

    return True


def _sh_recycle_win32(path: Path) -> None:
    """Move a file or directory to the Windows Recycle Bin using SHFileOperationW."""

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", wintypes.WORD),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    op = _SHFILEOPSTRUCTW()
    op.hwnd = None
    op.wFunc = _FO_DELETE
    op.pFrom = f"{path}\0\0"
    op.pTo = None
    op.fFlags = _FOF_ALLOWUNDO | _FOF_NOCONFIRMATION | _FOF_SILENT | _FOF_NOERRORUI
    op.fAnyOperationsAborted = False
    op.hNameMappings = None
    op.lpszProgressTitle = None

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.SHFileOperationW.argtypes = [ctypes.POINTER(_SHFILEOPSTRUCTW)]
    shell32.SHFileOperationW.restype = ctypes.c_int

    rc = int(shell32.SHFileOperationW(ctypes.byref(op)))
    if rc != 0:
        raise PermissionError(
            f"Windows не смогла переместить «{path.name}» в Корзину (код {rc}). Возможно, файл открыт в другой программе."
        )
    if op.fAnyOperationsAborted:
        raise RuntimeError("Операция удаления была отменена.")


def recycle_disk_item(
    raw_path: str,
    *,
    scan_root: Path | None = None,
    _recycle_fn: Callable[[Path], None] | None = None,
) -> dict[str, Any]:
    """Safely move a non-system file or folder to the Windows Recycle Bin."""
    cleaned = str(raw_path or "").strip()
    if not cleaned:
        raise ValueError("Не указан путь.")
    if any(ch in cleaned for ch in ("\x00", "\r", "\n")):
        raise ValueError("Некорректные символы в пути.")
    if cleaned.startswith("\\\\") or cleaned.startswith("//") or "://" in cleaned:
        raise PermissionError("Удаление сетевых путей и URL запрещено.")

    target = Path(cleaned)
    if not target.is_absolute():
        raise ValueError("Ожидается абсолютный локальный путь.")
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"Путь не найден: {target}") from exc
    if target.is_symlink() or (
        sys.platform == "win32" and (getattr(st, "st_file_attributes", 0) & FILE_ATTRIBUTE_REPARSE_POINT)
    ):
        raise PermissionError("Удаление символических ссылок запрещено.")

    resolved = target.resolve()
    if not resolved.exists():
        raise FileNotFoundError(f"Путь не найден: {resolved}")
    if not is_safe_to_recycle(resolved, scan_root=scan_root):
        raise PermissionError("Этот системный или защищённый объект нельзя удалить через анализатор диска.")

    if resolved.is_file():
        size_bytes = st.st_size
    else:
        size_bytes, _ = _scan_tree_size(
            resolved,
            deadline=time.monotonic() + 2.0,
            min_large_file_bytes=1 << 60,
            large_files_out=[],
        )

    if _recycle_fn is not None:
        _recycle_fn(resolved)
    elif sys.platform == "win32":
        _sh_recycle_win32(resolved)
    else:
        if resolved.is_dir():
            shutil.rmtree(resolved)
        else:
            resolved.unlink()

    freed_mb = round(size_bytes / (1024 * 1024), 1)
    return {
        "recycled": str(resolved),
        "name": resolved.name,
        "freed_mb": freed_mb,
        "message": f"Перемещено в Корзину: {resolved.name} ({freed_mb} МБ)",
    }


def empty_recycle_bin(drive: str | None = None) -> dict[str, Any]:
    """Empty the Windows Recycle Bin (for a specific drive or all drives)."""
    if sys.platform != "win32":
        return {"emptied": False, "message": "Очистка Корзины доступна только в Windows."}

    root_arg: str | None = None
    if drive:
        norm = _normalize_drive(drive)
        root_arg = f"{norm}\\"

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.SHEmptyRecycleBinW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.DWORD]
    shell32.SHEmptyRecycleBinW.restype = ctypes.c_long

    flags = _SHERB_NOCONFIRMATION | _SHERB_NOPROGRESSUI | _SHERB_NOSOUND
    hr = int(shell32.SHEmptyRecycleBinW(None, root_arg, flags))
    # 0 = S_OK; -2147418113 (0x8000FFFF) is returned by Windows when Recycle Bin is already empty
    if hr == 0:
        return {"emptied": True, "message": "Корзина Windows успешно очищена."}
    if hr in (-2147418113, 0x8000FFFF):
        return {"emptied": False, "message": "Корзина уже пуста."}
    raise RuntimeError(f"Не удалось очистить Корзину (код {hr}).")


def _discover_safe_app_cache_dirs() -> list[Path]:
    """Collect strictly regeneratable app/browser cache folders (never profiles, cookies, or saves)."""
    local = os.environ.get("LOCALAPPDATA", "")
    roaming = os.environ.get("APPDATA", "")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
    dirs: list[Path] = []

    if local:
        lp = Path(local)
        # Chromium-based browsers: ONLY Cache / Code Cache / GPUCache / ShaderCache / Crashpad reports
        chromium_roots = [
            lp / "Google" / "Chrome" / "User Data",
            lp / "Microsoft" / "Edge" / "User Data",
            lp / "BraveSoftware" / "Brave-Browser" / "User Data",
            lp / "Vivaldi" / "User Data",
            lp / "Yandex" / "YandexBrowser" / "User Data",
        ]
        for ud in chromium_roots:
            if not ud.is_dir():
                continue
            dirs.append(ud / "GrShaderCache")
            dirs.append(ud / "ShaderCache")
            dirs.append(ud / "Crashpad" / "reports")
            try:
                for prof in ud.iterdir():
                    if not prof.is_dir() or _is_path_reparse_or_link(prof):
                        continue
                    pname = prof.name.lower()
                    if pname == "default" or pname.startswith("profile "):
                        dirs.extend(
                            [
                                prof / "Cache" / "Cache_Data",
                                prof / "Code Cache",
                                prof / "GPUCache",
                                prof / "Service Worker" / "CacheStorage",
                            ]
                        )
            except OSError:
                pass

        # Firefox cache2
        ff_profiles = lp / "Mozilla" / "Firefox" / "Profiles"
        if ff_profiles.is_dir():
            try:
                for prof in ff_profiles.iterdir():
                    if prof.is_dir() and not _is_path_reparse_or_link(prof):
                        dirs.append(prof / "cache2")
            except OSError:
                pass

        # Opera / Opera GX cache
        for opera in ("Opera Software\\Opera Stable", "Opera Software\\Opera GX Stable"):
            op_dir = lp / opera
            if op_dir.is_dir():
                dirs.extend([op_dir / "Cache" / "Cache_Data", op_dir / "System Cache"])

        # Spotify / Epic / Windows CrashDumps / WER / pip / npm caches
        dirs.extend(
            [
                lp / "Spotify" / "Storage",
                lp / "Spotify" / "Data",
                lp / "CrashDumps",
                lp / "Microsoft" / "Windows" / "WER" / "ReportArchive",
                lp / "Microsoft" / "Windows" / "WER" / "ReportQueue",
                lp / "pip" / "cache",
                lp / "npm-cache",
            ]
        )
        epic_saved = lp / "EpicGamesLauncher" / "Saved"
        if epic_saved.is_dir():
            dirs.extend([epic_saved / "Logs", epic_saved / "Crashes"])
            try:
                for child in epic_saved.iterdir():
                    if child.is_dir() and child.name.lower().startswith("webcache"):
                        dirs.append(child)
            except OSError:
                pass

    if roaming:
        rp = Path(roaming)
        for disc in ("discord", "discordptb", "discordcanary"):
            dd = rp / disc
            if dd.is_dir():
                dirs.extend(
                    [
                        dd / "Cache" / "Cache_Data",
                        dd / "Code Cache",
                        dd / "GPUCache",
                        dd / "Crashpad" / "reports",
                    ]
                )

    # Steam web/http cache & logs (never touches steamapps or userdata!)
    steam_dir = Path(pf86) / "Steam"
    if steam_dir.is_dir():
        dirs.extend(
            [
                steam_dir / "appcache" / "httpcache",
                steam_dir / "dumps",
                steam_dir / "logs",
            ]
        )
    if local:
        dirs.append(Path(local) / "Steam" / "htmlcache" / "Cache")

    unique: list[Path] = []
    seen: set[str] = set()
    for d in dirs:
        try:
            if not d.is_dir() or _is_path_reparse_or_link(d):
                continue
            key = str(d.resolve()).lower()
            if key not in seen:
                seen.add(key)
                unique.append(d.resolve())
        except OSError:
            continue
    return unique


def _clear_cache_dir(directory: Path) -> tuple[int, int, int]:
    """Safely delete files inside a cache directory; returns `(freed_bytes, removed, skipped)`."""
    freed = 0
    removed = 0
    skipped = 0
    try:
        entries = list(directory.iterdir())
    except OSError:
        return 0, 0, 1

    for entry in entries:
        try:
            if _is_path_reparse_or_link(entry):
                continue
            if entry.is_dir():
                sub_f, sub_r, sub_s = _clear_cache_dir(entry)
                freed += sub_f
                removed += sub_r
                skipped += sub_s
                try:
                    entry.rmdir()
                except OSError:
                    pass
            else:
                sz = entry.stat().st_size
                try:
                    entry.unlink()
                except PermissionError:
                    try:
                        os.chmod(entry, stat.S_IWRITE | stat.S_IREAD)
                        entry.unlink()
                    except OSError:
                        skipped += 1
                        continue
                except OSError:
                    skipped += 1
                    continue
                freed += sz
                removed += 1
        except OSError:
            skipped += 1
    return freed, removed, skipped


def clean_app_caches(*, cache_dirs: list[Path] | None = None) -> dict[str, Any]:
    """Safely clean browser, Discord, Steam, Epic, Spotify, and crash dump caches."""
    targets = cache_dirs if cache_dirs is not None else _discover_safe_app_cache_dirs()
    protected = _protected_app_paths() if cache_dirs is None else []

    total_freed = 0
    total_removed = 0
    total_skipped = 0
    cleaned_targets = 0

    for d in targets:
        try:
            resolved = d.resolve()
        except OSError:
            continue
        if not resolved.is_dir() or _is_path_reparse_or_link(resolved):
            continue
        if any(resolved == p or p.is_relative_to(resolved) for p in protected):
            continue
        freed, removed, skipped = _clear_cache_dir(resolved)
        if removed > 0:
            cleaned_targets += 1
        total_freed += freed
        total_removed += removed
        total_skipped += skipped

    freed_mb = round(total_freed / (1024 * 1024), 1)
    if total_removed == 0:
        if total_skipped > 0:
            msg = f"Кэш приложений сейчас используется открытыми программами (пропущено: {total_skipped})."
        else:
            msg = "Кэш браузеров и приложений уже чист."
    elif total_skipped > 0:
        msg = f"Кэш приложений очищен: {freed_mb} МБ (удалено файлов: {total_removed}) · занято программами: {total_skipped}"
    else:
        msg = f"Кэш приложений очищен: {freed_mb} МБ (удалено файлов: {total_removed})"

    return {
        "freed_mb": freed_mb,
        "removed_items": total_removed,
        "skipped_locked": total_skipped,
        "cleaned_targets": cleaned_targets,
        "message": msg,
    }


def _discover_shader_cache_groups() -> list[dict[str, Any]]:
    """Collect strictly regeneratable GPU & game shader cache folders (never configs or saves)."""
    local = os.environ.get("LOCALAPPDATA", "")
    userprofile = os.environ.get("USERPROFILE", "")
    pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")

    raw_groups: list[tuple[str, str, str, list[Path]]] = []
    if local:
        lp = Path(local)
        locallow = Path(userprofile) / "AppData" / "LocalLow" if userprofile else None
        nv_dirs = [
            lp / "NVIDIA" / "DXCache",
            lp / "NVIDIA" / "GLCache",
            lp / "NVIDIA Corporation" / "NV_Cache",
        ]
        if locallow is not None:
            nv_dirs.extend(
                [
                    locallow / "NVIDIA" / "PerDriverVersion" / "DXCache",
                    locallow / "NVIDIA" / "DXCache",
                    locallow / "NVIDIA" / "GLCache",
                ]
            )
        raw_groups.append(
            (
                "nvidia",
                "NVIDIA Shader Cache",
                "DXCache / GLCache / NV_Cache — пересобирается драйвером автоматически.",
                nv_dirs,
            )
        )
        raw_groups.append(
            (
                "amd",
                "AMD Shader Cache",
                "DxCache / GLCache / VkCache — помогает убрать статтеры после обновления Adrenalin.",
                [
                    lp / "AMD" / "DxCache",
                    lp / "AMD" / "GLCache",
                    lp / "AMD" / "VkCache",
                    lp / "AMD" / "DxcCache",
                ],
            )
        )
        raw_groups.append(
            (
                "directx",
                "DirectX Shader Cache (Windows)",
                "Системный кэш D3DSCache для DirectX 11/12.",
                [lp / "D3DSCache"],
            )
        )
        intel_dirs = [lp / "Intel" / "ShaderCache"]
        if locallow is not None:
            intel_dirs.append(locallow / "Intel" / "ShaderCache")
        raw_groups.append(
            (
                "intel",
                "Intel Shader Cache",
                "Кэш шейдеров встроенной и дискретной графики Intel.",
                intel_dirs,
            )
        )

    steam_dirs: list[Path] = [Path(pf86) / "Steam" / "steamapps" / "shadercache"]
    for drive in ("C:", "D:", "E:", "F:", "G:"):
        steam_dirs.append(Path(f"{drive}\\SteamLibrary\\steamapps\\shadercache"))
    raw_groups.append(
        (
            "steam",
            "Steam Shader Pre-Caching",
            "Только папка steamapps\\shadercache (сейвы и файлы игр не затрагиваются).",
            steam_dirs,
        )
    )

    result: list[dict[str, Any]] = []
    for gid, name, desc, candidates in raw_groups:
        existing: list[Path] = []
        seen: set[str] = set()
        for c in candidates:
            try:
                if not c.is_dir() or _is_path_reparse_or_link(c):
                    continue
                res = c.resolve()
                key = str(res).lower()
                if key not in seen:
                    seen.add(key)
                    existing.append(res)
            except OSError:
                continue
        result.append(
            {
                "id": gid,
                "name": name,
                "description": desc,
                "paths": existing,
            }
        )
    return result


def _measure_dir_stats(directory: Path) -> tuple[int, int]:
    """Return `(total_bytes, file_count)` without following symlinks/reparse points."""
    total_bytes = 0
    file_count = 0
    stack = [directory]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if not _is_path_reparse_or_link(Path(entry.path)):
                                stack.append(Path(entry.path))
                        else:
                            total_bytes += entry.stat(follow_symlinks=False).st_size
                            file_count += 1
                    except OSError:
                        continue
        except OSError:
            continue
    return total_bytes, file_count


def scan_shader_caches(*, cache_groups: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Inspect regeneratable GPU & Steam shader cache directories and report exact sizes."""
    groups_raw = cache_groups if cache_groups is not None else _discover_shader_cache_groups()
    groups: list[dict[str, Any]] = []
    total_bytes = 0
    total_files = 0

    for grp in groups_raw:
        paths = [Path(p) for p in grp.get("paths") or []]
        g_bytes = 0
        g_files = 0
        valid_paths: list[str] = []
        for p in paths:
            try:
                if not p.is_dir() or _is_path_reparse_or_link(p):
                    continue
                resolved = p.resolve()
                b, f = _measure_dir_stats(resolved)
                g_bytes += b
                g_files += f
                valid_paths.append(str(resolved))
            except OSError:
                continue
        total_bytes += g_bytes
        total_files += g_files
        groups.append(
            {
                "id": str(grp["id"]),
                "name": str(grp["name"]),
                "description": str(grp.get("description") or ""),
                "present": bool(valid_paths),
                "paths": valid_paths,
                "size_bytes": g_bytes,
                "size_mb": round(g_bytes / (1024 * 1024), 1),
                "file_count": g_files,
            }
        )

    return {
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 1),
        "total_files": total_files,
        "groups": groups,
        "note": (
            "Очистка кэша шейдеров безопасна: при следующем запуске игры драйвер заново соберёт "
            "свежие шейдеры за 10–30 секунд. Это часто убирает микрофризы после обновлений игр и драйверов."
        ),
    }


def clean_shader_caches(
    group_ids: list[str] | None = None,
    *,
    cache_groups: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Safely clean selected GPU/DirectX/Steam shader cache groups."""
    groups_raw = cache_groups if cache_groups is not None else _discover_shader_cache_groups()
    protected = _protected_app_paths() if cache_groups is None else []
    wanted = {str(g).strip().lower() for g in group_ids} if group_ids else None

    total_freed = 0
    total_removed = 0
    total_skipped = 0
    cleaned_groups: list[str] = []

    for grp in groups_raw:
        gid = str(grp["id"]).strip().lower()
        if wanted is not None and gid not in wanted:
            continue
        group_removed = 0
        for p in grp.get("paths") or []:
            try:
                resolved = Path(p).resolve()
            except OSError:
                continue
            if not resolved.is_dir() or _is_path_reparse_or_link(resolved):
                continue
            if any(resolved == pr or pr.is_relative_to(resolved) for pr in protected):
                continue
            freed, removed, skipped = _clear_cache_dir(resolved)
            total_freed += freed
            total_removed += removed
            total_skipped += skipped
            group_removed += removed
        if group_removed > 0:
            cleaned_groups.append(str(grp["name"]))

    freed_mb = round(total_freed / (1024 * 1024), 1)
    if total_removed == 0:
        if total_skipped > 0:
            msg = f"Файлы Shader Cache сейчас заняты системой/драйвером (пропущено: {total_skipped})."
        else:
            msg = "Кэш шейдеров уже чист."
    elif total_skipped > 0:
        msg = f"Shader Cache очищен: {freed_mb} МБ (файлов: {total_removed}) · занято драйвером: {total_skipped}"
    else:
        msg = f"Shader Cache очищен: {freed_mb} МБ (файлов: {total_removed})"

    return {
        "freed_mb": freed_mb,
        "removed_items": total_removed,
        "skipped_locked": total_skipped,
        "cleaned_groups": cleaned_groups,
        "message": msg,
        "scan": scan_shader_caches(cache_groups=groups_raw),
    }
