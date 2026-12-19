"""Centralized security primitives for GameEdit:
- Atomic crash-safe file writes with optional current-user-only Windows NTFS ACLs
- Path traversal & filename sanitization
- Absolute System32 binary resolution (prevents PATH hijacking / CWD binary planting)
- Sealed bundled OAuth credential codec (avoids plaintext secrets in dist/_internal)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from typing import Any

# Safe text extensions for exports and user-picked game config files
ALLOWED_EXPORT_EXTENSIONS = frozenset({".cfg", ".txt", ".json", ".ini", ".cst"})
ALLOWED_CONFIG_EXTENSIONS = frozenset({".cfg", ".txt", ".ini", ".cst", ".vdf", ".vcfg", ".json"})

# Forbidden system directories for game config optimizer custom_file writes
_FORBIDDEN_SYSTEM_PREFIXES = (
    r"c:\windows",
    r"c:\program files\windowsapps",
    r"c:\programdata\microsoft",
)


def _get_forbidden_prefixes() -> tuple[str, ...]:
    """Dynamically compute forbidden OS and GameEdit internal directories (lowercase)."""
    prefixes: list[str] = list(_FORBIDDEN_SYSTEM_PREFIXES)
    if sys.platform == "win32":
        for env_key in ("SystemRoot", "WINDIR"):
            val = os.environ.get(env_key, "").strip()
            if val:
                prefixes.append(val.rstrip("\\/").lower())
        prog_data = os.environ.get("ProgramData", "").strip()
        if prog_data:
            prefixes.append(os.path.join(prog_data, "Microsoft").rstrip("\\/").lower())
        for pf_key in ("ProgramFiles", "ProgramFiles(x86)"):
            pf = os.environ.get(pf_key, "").strip()
            if pf:
                prefixes.append(os.path.join(pf, "WindowsApps").rstrip("\\/").lower())
                prefixes.append(os.path.join(pf, "GameEdit").rstrip("\\/").lower())
    try:
        from app.config import CONFIG, get_roaming_data_dir

        for protected_dir in (
            CONFIG.user_data_dir,
            get_roaming_data_dir(),
            CONFIG.base_dir / "app",
            CONFIG.base_dir / "ui",
            CONFIG.base_dir / "owner_tools",
        ):
            try:
                prefixes.append(str(protected_dir.resolve()).rstrip("\\/").lower())
            except OSError:
                prefixes.append(str(protected_dir).rstrip("\\/").lower())
    except Exception:
        pass
    # Deduplicate preserving order
    return tuple(dict.fromkeys(p for p in prefixes if p))


def _has_symlink_component(path: Path) -> bool:
    """Return True if path or any of its existing ancestor directories is a symlink/junction."""
    try:
        if path.is_symlink():
            return True
        for parent in path.parents:
            if parent.is_symlink():
                return True
    except OSError:
        return True
    return False

MAX_EXPORT_BYTES = 2 * 1024 * 1024  # 2 MB
MAX_IMPORT_BYTES = 1 * 1024 * 1024  # 1 MB
MAX_CONFIG_FILE_BYTES = 5 * 1024 * 1024  # 5 MB

# Application-derived key material for sealing bundled OAuth payload (defense-in-depth
# against casual inspection / automated secret scrapers scanning dist/ folders)
_SEAL_MAGIC = b"GEOA1"
_SEAL_PEPPER = b"GameEdit::EsportsSuite::OAuthSeal::v1::GScope"


def _keystream(salt: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(_SEAL_PEPPER + salt + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def seal_oauth_payload(client_id: str, client_secret: str) -> bytes:
    """Compress and mask OAuth client credentials into a compact binary blob."""
    raw = json.dumps(
        {"client_id": client_id.strip(), "client_secret": client_secret.strip()},
        separators=(",", ":"),
    ).encode("utf-8")
    compressed = zlib.compress(raw, level=9)
    salt = os.urandom(16)
    stream = _keystream(salt, len(compressed))
    masked = bytes(a ^ b for a, b in zip(compressed, stream))
    return _SEAL_MAGIC + salt + masked


def unseal_oauth_payload(blob: bytes) -> tuple[str, str]:
    """Decode a sealed bundled OAuth payload back into (client_id, client_secret)."""
    if not blob.startswith(_SEAL_MAGIC) or len(blob) <= len(_SEAL_MAGIC) + 16:
        raise ValueError("Некорректный формат защищённого файла OAuth.")
    salt = blob[len(_SEAL_MAGIC) : len(_SEAL_MAGIC) + 16]
    masked = blob[len(_SEAL_MAGIC) + 16 :]
    stream = _keystream(salt, len(masked))
    compressed = bytes(a ^ b for a, b in zip(masked, stream))
    raw = zlib.decompress(compressed)
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Повреждённые данные OAuth.")
    return str(data.get("client_id") or "").strip(), str(data.get("client_secret") or "").strip()


def resolve_system_binary(name: str) -> str:
    """Resolve a Windows system executable under %SystemRoot% to prevent PATH/CWD hijacking."""
    if sys.platform != "win32":
        return name
    sys_root = Path(os.environ.get("SystemRoot") or r"C:\Windows")
    lower = name.lower()
    if lower in ("explorer", "explorer.exe"):
        cand = sys_root / "explorer.exe"
        return str(cand) if cand.is_file() else name
    if lower in ("powershell", "powershell.exe"):
        cand = sys_root / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        return str(cand) if cand.is_file() else name
    exe = name if lower.endswith(".exe") else f"{name}.exe"
    cand = sys_root / "System32" / exe
    return str(cand) if cand.is_file() else name


_SECURED_PATHS: set[str] = set()


def restrict_file_to_current_user(path: Path) -> None:
    """Restrict sensitive file or directory permissions to the current Windows user (cached per path)."""
    if not path.exists():
        return
    key = str(path.resolve()).lower()
    if key in _SECURED_PATHS:
        return
    if sys.platform == "win32":
        try:
            from app.core.tweaks_engine import is_low_integrity_process

            if is_low_integrity_process():
                _SECURED_PATHS.add(key)
                return
            username = os.environ.get("USERNAME", "").strip()
            if not username:
                return
            userdomain = os.environ.get("USERDOMAIN", "").strip()
            principal = f"{userdomain}\\{username}" if userdomain and "\\" not in username else username
            icacls = resolve_system_binary("icacls.exe")
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            grant = f"{principal}:(OI)(CI)F" if path.is_dir() else f"{principal}:(R,W)"
            subprocess.run(
                [icacls, str(path), "/inheritance:r", "/grant:r", grant],
                capture_output=True,
                timeout=5,
                creationflags=creation_flags,
            )
            _SECURED_PATHS.add(key)
        except Exception:
            pass
    else:
        try:
            os.chmod(path, 0o700 if path.is_dir() else 0o600)
            _SECURED_PATHS.add(key)
        except OSError:
            pass


def atomic_write_text(
    path: Path,
    content: str,
    *,
    encoding: str = "utf-8",
    restrict_acl: bool = False,
) -> None:
    """Atomically write UTF-8 text via a sibling temporary file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if restrict_acl:
        # Lock down parent directory once so all files/temp files inherit user-only ACL with zero per-write overhead
        restrict_file_to_current_user(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_bytes(
    path: Path,
    content: bytes,
    *,
    restrict_acl: bool = False,
) -> None:
    """Atomically write binary bytes via a sibling temporary file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if restrict_acl:
        restrict_file_to_current_user(path.parent)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def sanitize_png_filename(raw_name: str, default_name: str = "gameedit-setup.png") -> str:
    """Strip directory traversal and enforce a safe .png filename for exported cards."""
    base = Path(str(raw_name or "")).name.strip()
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)
    base = base.lstrip(".")
    if not base:
        base = default_name
    stem = Path(base).stem[:80] or "gameedit-setup"
    return f"{stem}.png"


def sanitize_export_filename(raw_name: str, default_name: str = "export.txt") -> str:
    """Strip directory traversal and dangerous extensions from export filenames."""
    base = Path(str(raw_name or "")).name.strip()
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base)
    base = base.lstrip(".")
    if not base:
        base = default_name
    if len(base) > 96:
        stem = Path(base).stem[:80]
        ext = Path(base).suffix
        base = f"{stem}{ext}"
    ext_lower = Path(base).suffix.lower()
    if ext_lower not in ALLOWED_EXPORT_EXTENSIONS:
        base = f"{Path(base).stem or 'export'}.txt"
    return base


def validate_game_config_path(path: Path) -> Path:
    """Validate that a user-selected config file is safe to read/patch (no symlinks/system/app files)."""
    if _has_symlink_component(path):
        raise PermissionError("Символические ссылки не допускаются для редактирования конфигов.")
    resolved = path.resolve()
    ext = resolved.suffix.lower()
    if ext not in ALLOWED_CONFIG_EXTENSIONS:
        raise ValueError(
            f"Недопустимое расширение файла '{ext}'. Разрешены только: {', '.join(sorted(ALLOWED_CONFIG_EXTENSIONS))}."
        )
    norm_lower = str(resolved).lower()
    for prefix in _get_forbidden_prefixes():
        if norm_lower.startswith(prefix + "\\") or norm_lower.startswith(prefix + "/") or norm_lower == prefix:
            raise PermissionError("Редактирование системных файлов Windows и внутренних файлов GameEdit запрещено.")
    if resolved.exists():
        if not resolved.is_file():
            raise ValueError("Указанный путь не является обычным файлом.")
        if resolved.stat().st_size > MAX_CONFIG_FILE_BYTES:
            raise ValueError("Файл конфигурации слишком большой (> 5 МБ).")
    return resolved


def validate_game_config_dir(path: Path) -> Path:
    """Validate that a user-selected config directory is a real, non-system folder (no symlinks/drive roots)."""
    if _has_symlink_component(path):
        raise PermissionError("Символические ссылки не допускаются в качестве папки конфига.")
    resolved = path.resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise FileNotFoundError(f"Указанная папка не существует: {resolved}")
    if resolved == resolved.parent:
        raise PermissionError("Нельзя выбрать корневой диск целиком в качестве папки конфига.")
    norm_lower = str(resolved).lower()
    for prefix in _get_forbidden_prefixes():
        if norm_lower.startswith(prefix + "\\") or norm_lower.startswith(prefix + "/") or norm_lower == prefix:
            raise PermissionError("Системные каталоги Windows и внутренние папки GameEdit не допускаются.")
    return resolved


def validate_json_import_size(raw_json: str) -> None:
    """Guard against memory exhaustion from oversized JSON import payloads."""
    if not isinstance(raw_json, str) or not raw_json.strip():
        raise ValueError("Пустой JSON для импорта.")
    if len(raw_json.encode("utf-8", errors="ignore")) > MAX_IMPORT_BYTES:
        raise ValueError("Размер импортируемого файла превышает лимит 1 МБ.")
