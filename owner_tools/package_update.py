"""Package dist/GameEdit into a portable no-setup update ZIP + Ed25519-signed update_manifest.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import __version__
from app.core.updater import (
    DEFAULT_GITHUB_REPO,
    UPDATE_MANIFEST_FILENAME,
    normalize_version_str,
    sign_update_manifest,
)


_FORBIDDEN_DIST_NAMES = frozenset(
    {
        "ed25519_private.key",
        "owner_private.key",
        "admin_emails.json",
        "google_oauth.json",
        "oauth.dat",
        ".env",
    }
)


def _assert_no_secrets_in_dist(dist_dir: Path) -> None:
    """Abort packaging if any owner secret or private key accidentally ended up in dist/."""
    for p in dist_dir.rglob("*"):
        name_l = p.name.lower()
        if name_l in _FORBIDDEN_DIST_NAMES or name_l.endswith(".key") or name_l.endswith(".pem"):
            raise PermissionError(f"Обнаружен секретный файл в dist/: {p}. Сборка прервана!")
        if "owner_tools" in {part.lower() for part in p.relative_to(dist_dir).parts}:
            raise PermissionError(f"Папка owner_tools не должна попадать в dist/: {p}")


def package_update(
    *,
    dist_dir: Path,
    out_dir: Path,
    version: str,
    repo: str = DEFAULT_GITHUB_REPO,
    download_url: str = "",
    release_notes: str = "",
    private_key_path: Path | None = None,
) -> dict[str, object]:
    """Create `GameEdit_Update_v{version}.zip`, `SHA256SUMS.txt`, and signed `update_manifest.json`."""
    exe_file = dist_dir / "GameEdit.exe"
    internal_dir = dist_dir / "_internal"
    if not exe_file.is_file() or not internal_dir.is_dir():
        raise FileNotFoundError(
            f"Не найдена собранная папка PyInstaller в {dist_dir} (нужны GameEdit.exe и _internal/). "
            "Сначала соберите приложение через build_exe.bat или build_update.bat."
        )
    _assert_no_secrets_in_dist(dist_dir)

    clean_ver = normalize_version_str(version)
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"GameEdit_Update_v{clean_ver}.zip"
    zip_path = out_dir / zip_name

    # Pack GameEdit.exe, GameEdit.exe.config (if present), and _internal/**
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(exe_file, arcname="GameEdit.exe")
        cfg_file = dist_dir / "GameEdit.exe.config"
        if cfg_file.is_file():
            zf.write(cfg_file, arcname="GameEdit.exe.config")
        for file_path in sorted(internal_dir.rglob("*")):
            if file_path.is_file():
                rel = file_path.relative_to(dist_dir).as_posix()
                zf.write(file_path, arcname=rel)

    hasher = hashlib.sha256()
    with zip_path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    sha256_hex = hasher.hexdigest()
    size_bytes = zip_path.stat().st_size

    checksums_path = out_dir / "SHA256SUMS.txt"
    checksums_path.write_text(f"{sha256_hex}  {zip_name}\n", encoding="utf-8")

    resolved_url = (
        download_url.strip()
        or f"https://github.com/{repo.strip()}/releases/download/v{clean_ver}/{zip_name}"
    )

    manifest_path: Path | None = None
    key_file = private_key_path or (ROOT_DIR / "owner_tools" / "ed25519_private.key")
    if key_file.is_file():
        seed = bytes.fromhex(key_file.read_text(encoding="utf-8").strip())
        envelope = sign_update_manifest(
            seed,
            {
                "version": clean_ver,
                "download_url": resolved_url,
                "sha256": sha256_hex,
                "size_bytes": size_bytes,
                "release_notes": release_notes.strip(),
            },
        )
        manifest_path = out_dir / UPDATE_MANIFEST_FILENAME
        manifest_path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "version": clean_ver,
        "zip_path": zip_path,
        "checksums_path": checksums_path,
        "manifest_path": manifest_path,
        "sha256": sha256_hex,
        "size_bytes": size_bytes,
        "download_url": resolved_url,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Package GameEdit portable update ZIP + Ed25519 manifest")
    parser.add_argument("--version", default=__version__, help="Release version (default: app.__version__)")
    parser.add_argument("--dist", default=str(ROOT_DIR / "dist" / "GameEdit"), help="PyInstaller dist/GameEdit dir")
    parser.add_argument("--out", default=str(ROOT_DIR / "dist" / "updates"), help="Output directory")
    parser.add_argument("--repo", default=DEFAULT_GITHUB_REPO, help="GitHub owner/repo")
    parser.add_argument("--download-url", default="", help="Override HTTPS download URL for manifest")
    parser.add_argument("--notes", default="", help="Release notes text")
    args = parser.parse_args(argv)

    res = package_update(
        dist_dir=Path(args.dist),
        out_dir=Path(args.out),
        version=args.version,
        repo=args.repo,
        download_url=args.download_url,
        release_notes=args.notes,
    )
    mb = res["size_bytes"] / (1024 * 1024)
    print(f"[GameEdit] Update package ready: {res['zip_path']} ({mb:.2f} MB)")
    print(f"[GameEdit] SHA-256: {res['sha256']}")
    if res["manifest_path"]:
        print(f"[GameEdit] Signed manifest (Ed25519): {res['manifest_path']}")
    else:
        print("[GameEdit] Note: ed25519_private.key not found — skipped signed update_manifest.json")
    print(
        f"[GameEdit] Upload to GitHub Release tag v{res['version']}: "
        f"{res['zip_path'].name}" + (f" + {UPDATE_MANIFEST_FILENAME}" if res["manifest_path"] else "")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
