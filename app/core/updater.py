"""In-place Windows application updater for GameEdit (no Setup wizard required).

How it works:
1. Checks for newer releases via GitHub Releases API (default: warfsharf-bot/GameEdit)
   or a configured HTTPS manifest URL (`GAMEEDIT_UPDATE_URL`).
2. If the release includes an Ed25519-signed `update_manifest.json`, verifies its
   cryptographic signature against GameEdit's embedded public key (`PRO_PUBLIC_KEY_HEX`)
   and enforces the signed SHA-256 digest.
3. Downloads the portable `GameEdit_Update_vX.Y.Z.zip` archive with live progress
   reporting, verifies SHA-256 (when provided), enforces strict archive size & zip-slip
   guards, and extracts it into a staging directory under `%LOCALAPPDATA%\\GameEdit\\updates`.
4. Spawns a detached, self-deleting PowerShell helper that waits for `GameEdit.exe` to
   exit, atomically swaps `GameEdit.exe`, `GameEdit.exe.config`, and `_internal/` with
   automatic rollback on error, updates Windows Uninstall DisplayVersion, and relaunches
   the updated `GameEdit.exe` — keeping all `%APPDATA%\\GameEdit` user data untouched.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from app.config import CONFIG
from app.core import ed25519
from app.core.security import atomic_write_text, resolve_system_binary, restrict_file_to_current_user
from app.core.tweaks_engine import is_low_integrity_process

# Embedded 32-byte Ed25519 PUBLIC key for verifying signed release manifests (safe to publish).
UPDATE_PUBLIC_KEY_HEX = "b001f0db0e22d17700ceadc992b713f2b87b8a0a9fa1a8a8af91bc722aaddf83"
PRO_PUBLIC_KEY_HEX = UPDATE_PUBLIC_KEY_HEX

DEFAULT_GITHUB_REPO = "warfsharf-bot/GameEdit"
UPDATE_MANIFEST_FILENAME = "update_manifest.json"
INNO_APP_ID = "{8C5E9F1A-4D2B-4F81-9E3A-7B2C5D8A1F40}"

MAX_MANIFEST_BYTES = 256 * 1024  # 256 KB
MAX_ARCHIVE_BYTES = 250 * 1024 * 1024  # 250 MB
MAX_EXTRACTED_BYTES = 700 * 1024 * 1024  # 700 MB
MAX_ARCHIVE_FILES = 15_000
DOWNLOAD_CHUNK_BYTES = 64 * 1024

TRUSTED_GITHUB_HOSTS = frozenset(
    {
        "github.com",
        "api.github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
        "github-releases.githubusercontent.com",
        "raw.githubusercontent.com",
        "gist.githubusercontent.com",
        "codeload.github.com",
    }
)

_SHA256_RE = re.compile(r"\b([0-9a-fA-F]{64})\b")
_SHA256_TAG_RE = re.compile(r"sha256[:\s=]+([0-9a-fA-F]{64})", re.IGNORECASE)
_STRICT_VERSION_RE = re.compile(r"^[0-9]{1,4}(?:\.[0-9]{1,4}){1,3}(?:-[0-9A-Za-z.-]{1,32})?$")


class UpdateError(RuntimeError):
    """Raised when an update check, download, verification, or swap fails."""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _canonical_json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _parse_prerelease_key(pre_part: str) -> tuple[tuple[int, int | str], ...]:
    """Compare prerelease identifiers per SemVer (numeric identifiers compared numerically)."""
    if not pre_part:
        return ()
    tokens: list[tuple[int, int | str]] = []
    for seg in pre_part.lower().split("."):
        if seg.isdigit():
            tokens.append((0, int(seg)))
        else:
            tokens.append((1, seg))
    return tuple(tokens)


def parse_version(version_str: str) -> tuple[tuple[int, ...], int, tuple[tuple[int, int | str], ...]]:
    """Parse semver-like version strings for reliable comparison.

    Returns `(numeric_tuple, release_rank, prerelease_key)` where final releases have
    `release_rank = 1` and pre-releases (e.g. `1.2.0-beta.1`) have `release_rank = 0`.
    """
    cleaned = str(version_str or "").strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:]
    if not cleaned:
        return ((0, 0, 0), 1, ())
    main_part, _, pre_part = cleaned.partition("-")
    main_part = main_part.split("+", 1)[0]
    nums: list[int] = []
    for seg in main_part.split("."):
        match = re.match(r"^(\d+)", seg.strip())
        if match:
            nums.append(int(match.group(1)))
        else:
            nums.append(0)
    while len(nums) < 3:
        nums.append(0)
    rank = 0 if pre_part else 1
    return (tuple(nums), rank, _parse_prerelease_key(pre_part))


def is_newer_version(candidate: str, current: str) -> bool:
    """Return True strictly when `candidate` is newer than `current`."""
    c_nums, c_rank, c_pre = parse_version(candidate)
    cur_nums, cur_rank, cur_pre = parse_version(current)
    max_len = max(len(c_nums), len(cur_nums))
    c_padded = c_nums + (0,) * (max_len - len(c_nums))
    cur_padded = cur_nums + (0,) * (max_len - len(cur_nums))
    if c_padded != cur_padded:
        return c_padded > cur_padded
    if c_rank != cur_rank:
        return c_rank > cur_rank
    return c_pre > cur_pre


def normalize_version_str(version_str: str) -> str:
    cleaned = str(version_str or "").strip()
    if cleaned.lower().startswith("v"):
        cleaned = cleaned[1:]
    return cleaned or "0.0.0"


def validate_version_str(version_str: str) -> str:
    """Validate and normalize a strict SemVer string (prevents path traversal via version tags)."""
    cleaned = normalize_version_str(version_str)
    if not _STRICT_VERSION_RE.fullmatch(cleaned):
        raise UpdateError(f"Некорректный формат версии обновления: {cleaned!r}")
    return cleaned


def _validate_https_url(url: str, *, allowed_hosts: frozenset[str] | None = None) -> str:
    clean = str(url or "").strip()
    parsed = urllib.parse.urlparse(clean)
    if parsed.scheme != "https" or not parsed.netloc:
        raise UpdateError("URL обновления должен использовать защищённый протокол HTTPS.")
    host = (parsed.hostname or "").lower()
    if allowed_hosts is not None and host not in allowed_hosts:
        raise UpdateError(f"Недоверенный хост для загрузки обновления: {host}")
    return clean


def sign_update_manifest(private_seed: bytes, payload: dict[str, Any]) -> dict[str, Any]:
    """Create an Ed25519-signed update manifest envelope."""
    version = validate_version_str(str(payload.get("version") or ""))
    download_url = _validate_https_url(str(payload.get("download_url") or ""))
    sha256 = str(payload.get("sha256") or "").strip().lower()
    if len(sha256) != 64 or not all(ch in "0123456789abcdef" for ch in sha256):
        raise ValueError("Поле sha256 должно содержать 64 hex-символа.")
    clean_payload = {
        "version": version,
        "download_url": download_url,
        "sha256": sha256,
        "size_bytes": max(0, int(payload.get("size_bytes") or 0)),
        "published_at": str(payload.get("published_at") or datetime.now(timezone.utc).isoformat()),
        "release_notes": str(payload.get("release_notes") or "").strip()[:4000],
    }
    raw = _canonical_json_bytes(clean_payload)
    sig = ed25519.sign(private_seed, raw)
    return {
        "app": "GameEdit",
        "format": "signed_app_update_v1",
        "payload": clean_payload,
        "signature": _b64url_encode(sig),
    }


def verify_update_manifest(envelope: dict[str, Any], *, public_key: bytes) -> dict[str, Any]:
    """Verify Ed25519 signature of an update manifest envelope and sanitize fields."""
    if not isinstance(envelope, dict):
        raise UpdateError("Некорректный формат манифеста обновления.")
    payload = envelope.get("payload")
    sig_b64 = str(envelope.get("signature") or "").strip()
    if not isinstance(payload, dict) or not sig_b64:
        raise UpdateError("В манифесте обновления отсутствует цифровая подпись Ed25519.")
    try:
        sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise UpdateError("Повреждённая подпись манифеста обновления.") from exc

    raw = _canonical_json_bytes(payload)
    if not ed25519.verify(public_key, raw, sig):
        raise PermissionError("Подпись манифеста обновления Ed25519 недействительна — загрузка отменена.")

    version = validate_version_str(str(payload.get("version") or ""))
    download_url = _validate_https_url(str(payload.get("download_url") or ""))
    sha256 = str(payload.get("sha256") or "").strip().lower()
    if len(sha256) != 64 or not all(ch in "0123456789abcdef" for ch in sha256):
        raise UpdateError("В подписанном манифесте отсутствует корректный SHA-256.")

    return {
        "version": version,
        "download_url": download_url,
        "sha256": sha256,
        "size_bytes": max(0, int(payload.get("size_bytes") or 0)),
        "published_at": str(payload.get("published_at") or ""),
        "release_notes": str(payload.get("release_notes") or "").strip()[:4000],
        "verified_signature": True,
    }


def _default_http_get_text(url: str, timeout: float = 10.0) -> str:
    _validate_https_url(url)
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/vnd.github+json, application/json;q=0.9, text/plain;q=0.8",
            "Cache-Control": "no-cache",
            "User-Agent": f"GameEdit/{CONFIG.version}",
        },
    )
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        final_parsed = urllib.parse.urlparse(resp.geturl())
        if final_parsed.scheme != "https":
            raise PermissionError("Редирект на небезопасный HTTP запрещён.")
        raw = resp.read(MAX_MANIFEST_BYTES + 1)
        if len(raw) > MAX_MANIFEST_BYTES:
            raise UpdateError("Ответ сервера обновлений превышает лимит 256 КБ.")
        return raw.decode("utf-8")


def _default_http_download(
    url: str,
    dest_path: Path,
    progress_cb: Callable[[int, int], None] | None = None,
    *,
    allowed_hosts: frozenset[str] | None = None,
    timeout: float = 30.0,
) -> tuple[int, str]:
    """Stream-download an HTTPS file to `dest_path`, returning `(total_bytes, sha256_hex)`."""
    _validate_https_url(url, allowed_hosts=allowed_hosts)
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/octet-stream",
            "User-Agent": f"GameEdit/{CONFIG.version}",
        },
    )
    ctx = ssl.create_default_context()
    hasher = hashlib.sha256()
    downloaded = 0

    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        final_url = resp.geturl()
        _validate_https_url(final_url, allowed_hosts=allowed_hosts)
        content_len_raw = resp.headers.get("Content-Length") or "0"
        try:
            total_expected = max(0, int(content_len_raw))
        except ValueError:
            total_expected = 0
        if total_expected > MAX_ARCHIVE_BYTES:
            raise UpdateError("Архив обновления превышает допустимый лимит (250 МБ).")

        dest_path.parent.mkdir(parents=True, exist_ok=True)
        with dest_path.open("wb") as handle:
            while True:
                chunk = resp.read(DOWNLOAD_CHUNK_BYTES)
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > MAX_ARCHIVE_BYTES:
                    raise UpdateError("Архив обновления превысил допустимый лимит (250 МБ).")
                handle.write(chunk)
                hasher.update(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total_expected)

    return downloaded, hasher.hexdigest()


def _pick_zip_asset(assets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Select the portable update ZIP asset from a GitHub Release asset list."""
    zip_assets = [
        a
        for a in assets
        if isinstance(a, dict)
        and str(a.get("name") or "").lower().endswith(".zip")
        and str(a.get("browser_download_url") or "").startswith("https://")
    ]
    if not zip_assets:
        return None
    # Prefer assets explicitly named like GameEdit_Update_*.zip or *portable*.zip
    for asset in zip_assets:
        name = str(asset.get("name") or "").lower()
        if "update" in name or "portable" in name:
            return asset
    for asset in zip_assets:
        name = str(asset.get("name") or "").lower()
        if "gameedit" in name and "setup" not in name:
            return asset
    return zip_assets[0]


def _extract_sha256_from_release(
    asset: dict[str, Any],
    all_assets: list[dict[str, Any]],
    release_body: str,
    http_get_text: Callable[[str], str],
) -> str:
    # 1. GitHub native asset digest ("sha256:<hex>")
    digest = str(asset.get("digest") or "").strip()
    if digest.lower().startswith("sha256:"):
        candidate = digest.split(":", 1)[1].strip().lower()
        if len(candidate) == 64 and all(ch in "0123456789abcdef" for ch in candidate):
            return candidate

    # 2. Check for SHA256SUMS.txt or <asset>.sha256 in release assets
    asset_name = str(asset.get("name") or "").lower()
    for extra in all_assets:
        if not isinstance(extra, dict):
            continue
        ename = str(extra.get("name") or "").lower()
        eurl = str(extra.get("browser_download_url") or "").strip()
        if not eurl.startswith("https://"):
            continue
        if ename in {"sha256sums.txt", "checksums.txt", f"{asset_name}.sha256"}:
            try:
                text = http_get_text(eurl)
                for line in text.splitlines():
                    low = line.lower()
                    if asset_name in low or ename == f"{asset_name}.sha256":
                        m = _SHA256_RE.search(line)
                        if m:
                            return m.group(1).lower()
            except Exception:
                pass

    # 3. Check release body for "SHA256: <hex>"
    m = _SHA256_TAG_RE.search(release_body or "")
    if m:
        return m.group(1).lower()
    return ""


def safe_extract_update_zip(zip_path: Path, extract_dir: Path) -> Path:
    """Safely extract an update archive with Zip-Slip, symlink, and zip-bomb protection.

    Returns the resolved directory containing `GameEdit.exe` and `_internal/`.
    """
    extract_dir.mkdir(parents=True, exist_ok=True)
    root_resolved = extract_dir.resolve()
    total_extracted = 0

    with zipfile.ZipFile(zip_path, "r") as zf:
        infos = zf.infolist()
        if not infos:
            raise UpdateError("Архив обновления пуст.")
        if len(infos) > MAX_ARCHIVE_FILES:
            raise UpdateError("Архив обновления содержит слишком много файлов.")

        for info in infos:
            raw_name = info.filename.replace("\\", "/")
            if not raw_name or raw_name.startswith("/") or re.match(r"^[A-Za-z]:", raw_name):
                raise PermissionError(f"Небезопасный путь в архиве обновления: {info.filename}")
            parts = [p for p in raw_name.split("/") if p not in ("", ".")]
            if any(p == ".." for p in parts):
                raise PermissionError(f"Обнаружена попытка выхода за пределы каталога (Zip-Slip): {info.filename}")
            # Reject Unix symlinks packed inside ZIP
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise PermissionError(f"Символические ссылки в архиве обновления запрещены: {info.filename}")

            target_path = (root_resolved / Path(*parts)).resolve() if parts else root_resolved
            if target_path != root_resolved and not target_path.is_relative_to(root_resolved):
                raise PermissionError(f"Путь выходит за пределы каталога распаковки: {info.filename}")

            if info.is_dir():
                target_path.mkdir(parents=True, exist_ok=True)
                continue

            target_path.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, target_path.open("wb") as dst:
                while True:
                    chunk = src.read(DOWNLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    total_extracted += len(chunk)
                    if total_extracted > MAX_EXTRACTED_BYTES:
                        raise UpdateError("Распакованный архив превышает допустимый лимит (700 МБ).")
                    dst.write(chunk)

    # Support both flat archives (GameEdit.exe at root) and single-folder archives (GameEdit/GameEdit.exe)
    if (root_resolved / "GameEdit.exe").is_file() and (root_resolved / "_internal").is_dir():
        return root_resolved

    sub_dirs = [p for p in root_resolved.iterdir() if p.is_dir()]
    if len(sub_dirs) == 1:
        nested = sub_dirs[0]
        if (nested / "GameEdit.exe").is_file() and (nested / "_internal").is_dir():
            return nested

    raise UpdateError(
        "Архив обновления имеет неверную структуру (не найдены GameEdit.exe и папка _internal)."
    )


def _get_updates_root(fallback_dir: Path | None = None) -> Path:
    candidates: list[Path] = []
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(Path(local_app) / CONFIG.app_name / "updates")
    if fallback_dir is not None:
        candidates.append(fallback_dir / "updates")
    candidates.append(CONFIG.user_data_dir / "updates")
    candidates.append(Path(tempfile.gettempdir()) / f"{CONFIG.app_name}_updates")

    for cand in candidates:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            return cand
        except OSError:
            continue
    return candidates[-1]


def _is_dir_writable(path: Path) -> bool:
    if not path.is_dir():
        return False
    probe = path / f".gameedit_update_probe_{uuid.uuid4().hex[:8]}.tmp"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def build_swap_script(
    *,
    parent_pid: int,
    install_dir: Path,
    payload_dir: Path,
    staging_dir: Path,
    new_version: str,
    log_path: Path,
    expected_exe_sha256: str = "",
) -> str:
    """Build a self-contained PowerShell script that performs an atomic in-place swap & relaunch."""

    def _ps_quote(value: str) -> str:
        return "'" + value.replace("'", "''") + "'"

    safe_ver = validate_version_str(new_version)
    safe_exe_sha = str(expected_exe_sha256 or "").strip().lower()
    if safe_exe_sha and (len(safe_exe_sha) != 64 or not all(ch in "0123456789abcdef" for ch in safe_exe_sha)):
        raise UpdateError("Некорректный SHA-256 исполняемого файла для скрипта обновления.")

    return f"""$ErrorActionPreference = 'Stop'
$ParentPid = {int(parent_pid)}
$InstallDir = {_ps_quote(str(install_dir))}
$PayloadDir = {_ps_quote(str(payload_dir))}
$StagingDir = {_ps_quote(str(staging_dir))}
$NewVersion = {_ps_quote(safe_ver)}
$LogPath = {_ps_quote(str(log_path))}
$ExpectedExeSha256 = {_ps_quote(safe_exe_sha)}
$AppExe = Join-Path $InstallDir 'GameEdit.exe'

function Write-Log([string]$Msg) {{
    try {{
        $ts = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
        Add-Content -Path $LogPath -Value "[$ts] $Msg" -Encoding UTF8
    }} catch {{}}
}}

function Move-WithRetry([string]$Src, [string]$Dst, [int]$Attempts = 12) {{
    for ($n = 1; $n -le $Attempts; $n++) {{
        try {{
            Move-Item -LiteralPath $Src -Destination $Dst -Force
            return
        }} catch {{
            if ($n -ge $Attempts) {{ throw }}
            Start-Sleep -Milliseconds 500
        }}
    }}
}}

Write-Log "Starting GameEdit in-place update to v$NewVersion (PID=$ParentPid, Dir=$InstallDir)"

# 1. Wait for current GameEdit process to exit cleanly (up to 35 seconds)
for ($i = 0; $i -lt 70; $i++) {{
    $proc = Get-Process -Id $ParentPid -ErrorAction SilentlyContinue
    if (-not $proc) {{ break }}
    Start-Sleep -Milliseconds 500
}}

# Also wait briefly for any other GameEdit.exe inside the same install directory
for ($i = 0; $i -lt 20; $i++) {{
    $others = Get-Process -Name 'GameEdit' -ErrorAction SilentlyContinue | Where-Object {{
        try {{ $_.Path -eq $AppExe }} catch {{ $false }}
    }}
    if (-not $others) {{ break }}
    Start-Sleep -Milliseconds 500
}}

# 1b. Re-verify staged GameEdit.exe SHA-256 right before privileged swap (prevents TOCTOU tampering)
$StagedExe = Join-Path $PayloadDir 'GameEdit.exe'
if ($ExpectedExeSha256) {{
    $ActualHash = (Get-FileHash -LiteralPath $StagedExe -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($ActualHash -ne $ExpectedExeSha256) {{
        throw "Staged GameEdit.exe SHA-256 mismatch (expected $ExpectedExeSha256, got $ActualHash)."
    }}
}}

$ExePath = Join-Path $InstallDir 'GameEdit.exe'
$CfgPath = Join-Path $InstallDir 'GameEdit.exe.config'
$IntPath = Join-Path $InstallDir '_internal'

$ExeBak = Join-Path $InstallDir 'GameEdit.exe.ge_bak'
$CfgBak = Join-Path $InstallDir 'GameEdit.exe.config.ge_bak'
$IntBak = Join-Path $InstallDir '_internal.ge_bak'

$MovedExe = $false
$MovedCfg = $false
$MovedInt = $false

try {{
    # Clean any stale backup artifacts
    if (Test-Path $ExeBak) {{ Remove-Item -LiteralPath $ExeBak -Force -ErrorAction SilentlyContinue }}
    if (Test-Path $CfgBak) {{ Remove-Item -LiteralPath $CfgBak -Force -ErrorAction SilentlyContinue }}
    if (Test-Path $IntBak) {{ Remove-Item -LiteralPath $IntBak -Recurse -Force -ErrorAction SilentlyContinue }}

    # 2. Move current binaries to sibling .ge_bak (with retry for transient WebView2/AV locks)
    if (Test-Path $ExePath) {{
        Move-WithRetry $ExePath $ExeBak
        $MovedExe = $true
    }}
    if (Test-Path $CfgPath) {{
        Move-WithRetry $CfgPath $CfgBak
        $MovedCfg = $true
    }}
    if (Test-Path $IntPath) {{
        Move-WithRetry $IntPath $IntBak
        $MovedInt = $true
    }}

    # 3. Copy staged update files into InstallDir
    Copy-Item -LiteralPath $StagedExe -Destination $ExePath -Force
    $StagedCfg = Join-Path $PayloadDir 'GameEdit.exe.config'
    if (Test-Path $StagedCfg) {{
        Copy-Item -LiteralPath $StagedCfg -Destination $CfgPath -Force
    }}
    Copy-Item -LiteralPath (Join-Path $PayloadDir '_internal') -Destination $IntPath -Recurse -Force

    if (-not (Test-Path $ExePath) -or -not (Test-Path $IntPath)) {{
        throw 'Verification failed after copying update payload.'
    }}
    if ($ExpectedExeSha256) {{
        $InstalledHash = (Get-FileHash -LiteralPath $ExePath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($InstalledHash -ne $ExpectedExeSha256) {{
            throw 'Installed GameEdit.exe SHA-256 verification failed.'
        }}
    }}

    # 4. Success — remove backups
    if (Test-Path $ExeBak) {{ Remove-Item -LiteralPath $ExeBak -Force -ErrorAction SilentlyContinue }}
    if (Test-Path $CfgBak) {{ Remove-Item -LiteralPath $CfgBak -Force -ErrorAction SilentlyContinue }}
    if (Test-Path $IntBak) {{ Remove-Item -LiteralPath $IntBak -Recurse -Force -ErrorAction SilentlyContinue }}

    # 5. Best-effort update of Windows Uninstall DisplayVersion so Apps & Features stays accurate
    $UninstPaths = @(
        'HKLM:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{INNO_APP_ID}_is1',
        'HKLM:\\SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{INNO_APP_ID}_is1',
        'HKCU:\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\{INNO_APP_ID}_is1'
    )
    foreach ($regPath in $UninstPaths) {{
        if (Test-Path $regPath) {{
            try {{
                Set-ItemProperty -Path $regPath -Name 'DisplayVersion' -Value $NewVersion -ErrorAction SilentlyContinue
            }} catch {{}}
        }}
    }}

    Write-Log "Swap complete. Launching updated GameEdit v$NewVersion..."
    Start-Process -FilePath $ExePath -WorkingDirectory $InstallDir
}} catch {{
    Write-Log "ERROR during update swap: $($_.Exception.Message). Rolling back..."
    try {{
        if ($MovedExe -and (Test-Path $ExeBak)) {{
            Remove-Item -LiteralPath $ExePath -Force -ErrorAction SilentlyContinue
            Move-Item -LiteralPath $ExeBak -Destination $ExePath -Force
        }}
        if ($MovedCfg -and (Test-Path $CfgBak)) {{
            Remove-Item -LiteralPath $CfgPath -Force -ErrorAction SilentlyContinue
            Move-Item -LiteralPath $CfgBak -Destination $CfgPath -Force
        }}
        if ($MovedInt -and (Test-Path $IntBak)) {{
            Remove-Item -LiteralPath $IntPath -Recurse -Force -ErrorAction SilentlyContinue
            Move-Item -LiteralPath $IntBak -Destination $IntPath -Force
        }}
        Write-Log 'Rollback completed.'
    }} catch {{
        Write-Log "Rollback warning: $($_.Exception.Message)"
    }}
    if (Test-Path $ExePath) {{
        Start-Process -FilePath $ExePath -WorkingDirectory $InstallDir
    }}
}} finally {{
    try {{
        Start-Sleep -Seconds 2
        if (Test-Path $StagingDir) {{
            Remove-Item -LiteralPath $StagingDir -Recurse -Force -ErrorAction SilentlyContinue
        }}
    }} catch {{}}
}}
"""


class AppUpdaterService:
    """Checks, downloads, verifies, and applies in-place GameEdit updates without Setup."""

    def __init__(
        self,
        *,
        current_version: str = CONFIG.version,
        github_repo: str | None = None,
        manifest_url: str | None = None,
        public_key_hex: str = PRO_PUBLIC_KEY_HEX,
        updates_dir: Path | None = None,
        install_dir: Path | None = None,
        is_frozen: bool | None = None,
        http_get_text: Callable[[str], str] | None = None,
        http_download: Callable[[str, Path, Callable[[int, int], None] | None, frozenset[str] | None], tuple[int, str]] | None = None,
        spawn_helper: Callable[[Path, bool], bool] | None = None,
        require_signature: bool = True,
    ) -> None:
        self._current_version = normalize_version_str(current_version)
        self._require_signature = bool(require_signature) and not (
            not bool(getattr(sys, "frozen", False))
            and os.environ.get("GAMEEDIT_ALLOW_UNSIGNED_UPDATES", "").strip() == "1"
        )
        self._github_repo = (
            (github_repo if github_repo is not None else os.environ.get("GAMEEDIT_UPDATE_REPO", ""))
            .strip()
            or DEFAULT_GITHUB_REPO
        )
        self._manifest_url = (
            manifest_url if manifest_url is not None else os.environ.get("GAMEEDIT_UPDATE_URL", "")
        ).strip()
        self._public_key = bytes.fromhex(public_key_hex)
        self._updates_dir = updates_dir or _get_updates_root()
        self._is_frozen = bool(getattr(sys, "frozen", False)) if is_frozen is None else bool(is_frozen)
        if install_dir is not None:
            self._install_dir = install_dir
        elif self._is_frozen:
            self._install_dir = Path(sys.executable).resolve().parent
        else:
            self._install_dir = Path(__file__).resolve().parent.parent.parent
        self._http_get_text = http_get_text or _default_http_get_text
        self._http_download = http_download or (
            lambda url, dest, cb, hosts: _default_http_download(url, dest, cb, allowed_hosts=hosts)
        )
        self._spawn_helper = spawn_helper or self._default_spawn_helper

        self._lock = threading.RLock()
        self._worker_thread: threading.Thread | None = None
        self._last_release: dict[str, Any] | None = None
        self._state: dict[str, Any] = {
            "status": "idle",
            "current_version": self._current_version,
            "latest_version": self._current_version,
            "update_available": False,
            "can_self_update": self._is_frozen,
            "is_low_integrity": is_low_integrity_process() if sys.platform == "win32" else False,
            "install_dir": str(self._install_dir),
            "release_notes": "",
            "published_at": "",
            "asset_name": "",
            "size_bytes": 0,
            "downloaded_bytes": 0,
            "total_bytes": 0,
            "progress_pct": 0,
            "verified_signature": False,
            "has_checksum": False,
            "checked_at": "",
            "message": "",
            "error": "",
        }
        self._cleanup_stale_staging()

    def _cleanup_stale_staging(self) -> None:
        """Remove old temporary staging directories left behind by previous update attempts."""
        try:
            if not self._updates_dir.is_dir():
                return
            cutoff = time.time() - 3600
            for entry in self._updates_dir.iterdir():
                if entry.is_dir() and entry.name.startswith("stage_"):
                    try:
                        if entry.stat().st_mtime < cutoff:
                            shutil.rmtree(entry, ignore_errors=True)
                    except OSError:
                        pass
        except OSError:
            pass

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._state)

    def _set_state(self, **updates: Any) -> dict[str, Any]:
        with self._lock:
            self._state.update(updates)
            return dict(self._state)

    def _fetch_latest_release(self) -> dict[str, Any] | None:
        """Fetch release metadata from custom manifest URL or GitHub Releases API."""
        # 1. Explicit manifest URL (must be Ed25519 signed!)
        if self._manifest_url:
            raw_text = self._http_get_text(self._manifest_url)
            envelope = json.loads(raw_text)
            verified = verify_update_manifest(envelope, public_key=self._public_key)
            return {
                **verified,
                "asset_name": Path(urllib.parse.urlparse(verified["download_url"]).path).name or "GameEdit_Update.zip",
                "source": "signed_manifest",
                "allowed_hosts": None,  # Signed by owner's Ed25519 private key
            }

        # 2. GitHub Releases API
        api_url = f"https://api.github.com/repos/{self._github_repo}/releases/latest"
        try:
            raw_text = self._http_get_text(api_url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return None  # No releases published yet
            if exc.code == 403:
                raise UpdateError("Превышен лимит запросов GitHub API. Попробуйте проверить обновления позже.") from exc
            raise UpdateError(f"Сервер обновлений вернул ошибку HTTP {exc.code}.") from exc
        except urllib.error.URLError as exc:
            raise UpdateError(f"Нет подключения к серверу обновлений: {exc.reason}") from exc

        release = json.loads(raw_text)
        if not isinstance(release, dict):
            raise UpdateError("Некорректный ответ сервера обновлений.")
        if release.get("draft") or release.get("prerelease"):
            return None

        assets = release.get("assets") or []
        if not isinstance(assets, list):
            assets = []

        # Prefer Ed25519-signed update_manifest.json if attached to the GitHub Release
        manifest_asset = next(
            (
                a
                for a in assets
                if isinstance(a, dict)
                and str(a.get("name") or "").lower() == UPDATE_MANIFEST_FILENAME
                and str(a.get("browser_download_url") or "").startswith("https://")
            ),
            None,
        )
        if manifest_asset is not None:
            manifest_url = _validate_https_url(
                str(manifest_asset["browser_download_url"]),
                allowed_hosts=TRUSTED_GITHUB_HOSTS,
            )
            manifest_raw = self._http_get_text(manifest_url)
            envelope = json.loads(manifest_raw)
            verified = verify_update_manifest(envelope, public_key=self._public_key)
            return {
                **verified,
                "asset_name": Path(urllib.parse.urlparse(verified["download_url"]).path).name
                or f"GameEdit_Update_v{verified['version']}.zip",
                "source": "github_signed_manifest",
                "allowed_hosts": None,
            }

        # Fallback: portable ZIP asset directly attached to the GitHub Release
        zip_asset = _pick_zip_asset(assets)
        if zip_asset is None:
            return {
                "version": normalize_version_str(str(release.get("tag_name") or release.get("name") or "")),
                "download_url": "",
                "sha256": "",
                "size_bytes": 0,
                "published_at": str(release.get("published_at") or ""),
                "release_notes": str(release.get("body") or "").strip()[:4000],
                "asset_name": "",
                "verified_signature": False,
                "source": "github_no_zip",
                "allowed_hosts": TRUSTED_GITHUB_HOSTS,
            }

        download_url = _validate_https_url(
            str(zip_asset.get("browser_download_url") or ""),
            allowed_hosts=TRUSTED_GITHUB_HOSTS,
        )
        release_body = str(release.get("body") or "").strip()
        sha256 = _extract_sha256_from_release(zip_asset, assets, release_body, self._http_get_text)
        return {
            "version": validate_version_str(str(release.get("tag_name") or release.get("name") or "")),
            "download_url": download_url,
            "sha256": sha256,
            "size_bytes": max(0, int(zip_asset.get("size") or 0)),
            "published_at": str(release.get("published_at") or ""),
            "release_notes": release_body[:4000],
            "asset_name": str(zip_asset.get("name") or "GameEdit_Update.zip"),
            "verified_signature": False,
            "source": "github_release",
            "allowed_hosts": TRUSTED_GITHUB_HOSTS,
        }

    def check_for_updates(self) -> dict[str, Any]:
        """Synchronously check for a newer GameEdit version."""
        with self._lock:
            if self._state["status"] in ("downloading", "verifying", "extracting", "applying"):
                return dict(self._state)
            self._state["status"] = "checking"
            self._state["error"] = ""
            self._state["message"] = "Проверка обновлений..."

        checked_at = datetime.now(timezone.utc).isoformat()
        try:
            release = self._fetch_latest_release()
        except Exception as exc:
            return self._set_state(
                status="error",
                checked_at=checked_at,
                error=str(exc),
                message="",
            )

        if release is None:
            with self._lock:
                self._last_release = None
            return self._set_state(
                status="up_to_date",
                latest_version=self._current_version,
                update_available=False,
                release_notes="",
                published_at="",
                asset_name="",
                size_bytes=0,
                verified_signature=False,
                has_checksum=False,
                checked_at=checked_at,
                message="У вас установлена последняя версия GameEdit.",
                error="",
            )

        latest_ver = release["version"]
        newer = is_newer_version(latest_ver, self._current_version)
        has_zip = bool(release.get("download_url"))

        with self._lock:
            self._last_release = release if (newer and has_zip) else None

        if newer and not has_zip:
            return self._set_state(
                status="up_to_date",
                latest_version=latest_ver,
                update_available=False,
                release_notes=release.get("release_notes", ""),
                published_at=release.get("published_at", ""),
                asset_name="",
                size_bytes=0,
                verified_signature=False,
                has_checksum=False,
                checked_at=checked_at,
                message=f"Вышла версия v{latest_ver}, но архив быстрого обновления (.zip) ещё не прикреплён к релизу.",
                error="",
            )

        if newer:
            return self._set_state(
                status="available",
                latest_version=latest_ver,
                update_available=True,
                release_notes=release.get("release_notes", ""),
                published_at=release.get("published_at", ""),
                asset_name=release.get("asset_name", ""),
                size_bytes=int(release.get("size_bytes") or 0),
                downloaded_bytes=0,
                total_bytes=int(release.get("size_bytes") or 0),
                progress_pct=0,
                verified_signature=bool(release.get("verified_signature")),
                has_checksum=bool(release.get("sha256")),
                checked_at=checked_at,
                message=f"Доступно обновление GameEdit v{latest_ver} — установка в 1 клик без сетапа.",
                error="",
            )

        current_is_ahead = bool(latest_ver and is_newer_version(self._current_version, latest_ver))

        return self._set_state(
            status="up_to_date",
            latest_version=self._current_version if current_is_ahead else (latest_ver or self._current_version),
            update_available=False,
            release_notes="" if current_is_ahead else release.get("release_notes", ""),
            published_at="" if current_is_ahead else release.get("published_at", ""),
            asset_name="",
            size_bytes=0,
            verified_signature=False if current_is_ahead else bool(release.get("verified_signature")),
            has_checksum=False if current_is_ahead else bool(release.get("sha256")),
            checked_at=checked_at,
            message=f"У вас установлена актуальная версия GameEdit v{self._current_version}.",
            error="",
        )

    def _default_spawn_helper(self, script_path: Path, need_elevation: bool) -> bool:
        if sys.platform != "win32":
            return False
        ps_exe = resolve_system_binary("powershell.exe")
        args_list = [
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script_path),
        ]
        if need_elevation:
            params = subprocess.list2cmdline(args_list)
            rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", ps_exe, params, None, 0)
            return rc > 32

        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0)
            | getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        )
        subprocess.Popen(
            [ps_exe, *args_list],
            creationflags=flags,
            close_fds=True,
        )
        return True

    def start_update(
        self,
        *,
        on_ready_to_restart: Callable[[], None] | None = None,
        sync: bool = False,
    ) -> dict[str, Any]:
        """Download, verify, stage, and apply the latest update without running Setup."""
        with self._lock:
            if self._state["status"] in ("downloading", "verifying", "extracting", "applying"):
                return dict(self._state)

        if not self._is_frozen:
            raise UpdateError(
                "Авто-обновление без установщика работает в собранной версии GameEdit.exe "
                "(сейчас запущен режим разработки python main.py)."
            )

        if sys.platform == "win32" and is_low_integrity_process() and not _is_dir_writable(self._install_dir):
            raise PermissionError(
                "Папка приложения защищена режимом Windows Low Integrity. "
                "Установите GameEdit в C:\\Program Files\\GameEdit, чтобы авто-обновление работало без ограничений."
            )

        with self._lock:
            release = dict(self._last_release) if self._last_release else None

        if release is None:
            st = self.check_for_updates()
            if st.get("status") == "error":
                raise UpdateError(st.get("error") or "Не удалось проверить обновления.")
            if not st.get("update_available"):
                return st
            with self._lock:
                release = dict(self._last_release) if self._last_release else None

        if not release or not release.get("download_url"):
            raise UpdateError("Нет доступного пакета обновления для загрузки.")

        if self._require_signature and not release.get("verified_signature"):
            raise PermissionError(
                "Релиз не содержит подписанный Ed25519 манифест update_manifest.json — "
                "автоматическая установка неподписанных обновлений заблокирована."
            )
        expected_sha = str(release.get("sha256") or "").strip().lower()
        if len(expected_sha) != 64 or not all(ch in "0123456789abcdef" for ch in expected_sha):
            raise PermissionError(
                "В релизе отсутствует валидная контрольная сумма SHA-256 — установка отменена."
            )

        self._set_state(
            status="downloading",
            downloaded_bytes=0,
            total_bytes=int(release.get("size_bytes") or 0),
            progress_pct=0,
            message=f"Скачиваем GameEdit v{release['version']}...",
            error="",
        )

        if sync:
            self._run_update_pipeline(release, on_ready_to_restart=on_ready_to_restart)
            return self.get_status()

        worker = threading.Thread(
            target=self._run_update_pipeline,
            args=(release,),
            kwargs={"on_ready_to_restart": on_ready_to_restart},
            name="gameedit-updater",
            daemon=True,
        )
        with self._lock:
            self._worker_thread = worker
        worker.start()
        return self.get_status()

    def _run_update_pipeline(
        self,
        release: dict[str, Any],
        *,
        on_ready_to_restart: Callable[[], None] | None = None,
    ) -> None:
        clean_ver = validate_version_str(str(release.get("version") or ""))
        safe_stage_tag = re.sub(r"[^0-9A-Za-z._-]", "_", clean_ver)
        updates_root = self._updates_dir.resolve()
        updates_root.mkdir(parents=True, exist_ok=True)
        restrict_file_to_current_user(updates_root)
        staging_dir = (updates_root / f"stage_{safe_stage_tag}_{uuid.uuid4().hex[:8]}").resolve()
        if not staging_dir.is_relative_to(updates_root):
            raise PermissionError("Обнаружена попытка выхода staging-папки за пределы каталога обновлений.")
        staging_dir.mkdir(parents=True, exist_ok=True)
        restrict_file_to_current_user(staging_dir)
        zip_path = staging_dir / "update.zip"
        extract_dir = staging_dir / "extracted"
        log_path = updates_root / "last_update.log"

        try:
            expected_total = int(release.get("size_bytes") or 0)

            def _on_progress(downloaded: int, total: int) -> None:
                denom = total or expected_total
                pct = min(99, int((downloaded * 100) / denom)) if denom > 0 else 0
                self._set_state(
                    status="downloading",
                    downloaded_bytes=downloaded,
                    total_bytes=denom,
                    progress_pct=pct,
                    message=f"Скачиваем GameEdit v{clean_ver} ({pct}%)...",
                )

            downloaded_bytes, actual_sha256 = self._http_download(
                release["download_url"],
                zip_path,
                _on_progress,
                release.get("allowed_hosts"),
            )

            self._set_state(
                status="verifying",
                downloaded_bytes=downloaded_bytes,
                total_bytes=downloaded_bytes,
                progress_pct=100,
                message="Проверяем целостность архива (SHA-256)...",
            )

            expected_sha = str(release.get("sha256") or "").strip().lower()
            if len(expected_sha) != 64 or actual_sha256.lower() != expected_sha:
                raise PermissionError(
                    "Контрольная сумма SHA-256 архива обновления не совпала — установка отменена из соображений безопасности."
                )

            self._set_state(
                status="extracting",
                message="Распаковываем обновление...",
            )
            payload_dir = safe_extract_update_zip(zip_path, extract_dir)

            # Hash extracted GameEdit.exe so the elevated swap script re-verifies it after app exit
            exe_hasher = hashlib.sha256()
            with (payload_dir / "GameEdit.exe").open("rb") as exe_handle:
                for chunk in iter(lambda: exe_handle.read(256 * 1024), b""):
                    exe_hasher.update(chunk)
            staged_exe_sha256 = exe_hasher.hexdigest()

            # Remove downloaded zip now that payload is unpacked to keep staging clean
            try:
                zip_path.unlink(missing_ok=True)
            except OSError:
                pass

            need_elevation = not _is_dir_writable(self._install_dir)
            script_path = staging_dir / "apply_update.ps1"
            script_content = build_swap_script(
                parent_pid=os.getpid(),
                install_dir=self._install_dir,
                payload_dir=payload_dir,
                staging_dir=staging_dir,
                new_version=clean_ver,
                log_path=log_path,
                expected_exe_sha256=staged_exe_sha256,
            )
            atomic_write_text(script_path, script_content, encoding="utf-8-sig", restrict_acl=True)

            self._set_state(
                status="applying",
                message=f"Устанавливаем GameEdit v{clean_ver} и перезапускаем приложение...",
            )

            launched = self._spawn_helper(script_path, need_elevation)
            if not launched:
                raise UpdateError(
                    "Не удалось запустить службу применения обновления (возможно, отменён запрос UAC)."
                )

            if on_ready_to_restart is not None:
                threading.Timer(0.45, on_ready_to_restart).start()

        except Exception as exc:
            try:
                shutil.rmtree(staging_dir, ignore_errors=True)
            except OSError:
                pass
            self._set_state(
                status="error",
                error=str(exc),
                message="",
            )
