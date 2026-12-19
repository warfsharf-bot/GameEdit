"""GameEdit desktop application entry point.

Default mode launches a native Windows desktop window powered by PyWebView (Edge WebView2).
Pass `--web [port]` to run the exact same UI & API bridge in a local HTTP server for debugging.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core.security import (
    MAX_EXPORT_BYTES,
    atomic_write_bytes,
    atomic_write_text,
    sanitize_export_filename,
    sanitize_png_filename,
)
from app.core.tray_service import Win32TrayIcon

MAX_HTTP_BODY_BYTES = 8 * 1024 * 1024  # Allow up to 8 MB for base64 PNG card saves
WEB_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: https://*.googleusercontent.com; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'none'"
)


def _ensure_admin_elevation() -> bool:
    """Relaunch with Windows UAC elevation if not already running as Administrator.

    Returns True if an elevated child process was spawned and the caller should exit.
    """
    if sys.platform != "win32":
        return False
    import ctypes
    from app.core.tweaks_engine import is_low_integrity_process

    # Never relaunch if already an admin token or forced into Low Integrity (relaunch cannot escape folder MIC)
    if bool(ctypes.windll.shell32.IsUserAnAdmin()) or is_low_integrity_process():
        return False

    # Always pass --no-elevate to child so elevation can NEVER loop infinitely;
    # forward only strictly allowlisted CLI flags via subprocess.list2cmdline.
    raw_args = sys.argv[1:]
    child_args: list[str] = []
    idx = 0
    while idx < len(raw_args):
        arg = raw_args[idx]
        if arg in ("--debug", "--web"):
            child_args.append(arg)
        elif arg == "--port" and idx + 1 < len(raw_args):
            port_val = raw_args[idx + 1]
            if port_val.isdigit():
                child_args.extend(["--port", port_val])
            idx += 1
        idx += 1
    child_args.append("--no-elevate")

    if getattr(sys, "frozen", False):
        executable = sys.executable
        params = subprocess.list2cmdline(child_args)
    else:
        exe_path = Path(sys.executable)
        pythonw = exe_path.with_name("pythonw.exe")
        executable = str(pythonw if pythonw.exists() else exe_path)
        script = str(Path(__file__).resolve())
        params = subprocess.list2cmdline([script, *child_args])

    rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", executable, params, None, 1)
    return rc > 32


def run_desktop(debug: bool = False, *, no_elevate: bool = False) -> None:
    import ctypes
    import webview

    if not no_elevate and _ensure_admin_elevation():
        return

    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GameEdit.EsportsSuite")
        except Exception:
            pass

    window_ref: list[Any] = []
    tray_ref: list[Win32TrayIcon] = []
    force_exit = [False]

    def close_current_window() -> None:
        force_exit[0] = True
        if tray_ref:
            try:
                tray_ref[0].stop()
            except Exception:
                pass
        if window_ref:
            try:
                window_ref[0].destroy()
            except Exception:
                pass

    def hide_to_tray() -> bool:
        if not window_ref:
            return False
        try:
            window_ref[0].hide()
            return True
        except Exception:
            return False

    def restore_from_tray() -> None:
        if not window_ref:
            return
        try:
            window_ref[0].show()
            window_ref[0].restore()
        except Exception:
            pass

    def save_dialog(filename: str, content: str) -> str | None:
        if not window_ref:
            return None
        safe_name = sanitize_export_filename(filename)
        dialog_type = getattr(webview, "FileDialog", None)
        save_mode = dialog_type.SAVE if dialog_type is not None else webview.SAVE_DIALOG
        selected = window_ref[0].create_file_dialog(save_mode, save_filename=safe_name)
        if not selected:
            return None
        target_path = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
        atomic_write_text(Path(target_path), content)
        return target_path

    def save_png_dialog(filename: str, content_bytes: bytes) -> str | None:
        if not window_ref:
            return None
        safe_name = sanitize_png_filename(filename)
        dialog_type = getattr(webview, "FileDialog", None)
        save_mode = dialog_type.SAVE if dialog_type is not None else webview.SAVE_DIALOG
        selected = window_ref[0].create_file_dialog(
            save_mode,
            save_filename=safe_name,
            file_types=("PNG Images (*.png)", "All files (*.*)"),
        )
        if not selected:
            return None
        target_path = selected[0] if isinstance(selected, (list, tuple)) else str(selected)
        atomic_write_bytes(Path(target_path), content_bytes)
        return target_path

    def open_config_dialog() -> str | None:
        if not window_ref:
            return None
        dialog_type = getattr(webview, "FileDialog", None)
        open_mode = dialog_type.OPEN if dialog_type is not None else webview.OPEN_DIALOG
        selected = window_ref[0].create_file_dialog(
            open_mode,
            allow_multiple=False,
            file_types=("Config files (*.ini;*.txt;*.cfg;*.cst)", "All files (*.*)"),
        )
        if not selected:
            return None
        return selected[0] if isinstance(selected, (list, tuple)) else str(selected)

    def open_folder_dialog(initial_dir: str = "") -> str | None:
        if not window_ref:
            return None
        dialog_type = getattr(webview, "FileDialog", None)
        folder_mode = dialog_type.FOLDER if dialog_type is not None else webview.FOLDER_DIALOG
        start_dir = ""
        if initial_dir:
            cand = Path(initial_dir)
            if cand.is_dir():
                start_dir = str(cand)
            elif cand.parent.is_dir():
                start_dir = str(cand.parent)
        selected = window_ref[0].create_file_dialog(folder_mode, directory=start_dir)
        if not selected:
            return None
        return selected[0] if isinstance(selected, (list, tuple)) else str(selected)

    bridge = AppBridge(
        on_close_request=close_current_window,
        save_dialog_handler=save_dialog,
        save_png_dialog_handler=save_png_dialog,
        open_file_dialog_handler=open_config_dialog,
        open_folder_dialog_handler=open_folder_dialog,
        hide_to_tray_handler=hide_to_tray,
    )
    index_path = CONFIG.ui_dir / "index.html"

    win = webview.create_window(
        title=CONFIG.window_title,
        url=str(index_path),
        js_api=bridge,
        width=CONFIG.window_width,
        height=CONFIG.window_height,
        min_size=(CONFIG.min_width, CONFIG.min_height),
        background_color="#0b0e14",
        text_select=False,
    )
    window_ref.append(win)

    tray = Win32TrayIcon(
        tooltip=f"{CONFIG.app_name} v{CONFIG.version}",
        icon_path=CONFIG.icon_file if CONFIG.icon_file.exists() else None,
        on_open=restore_from_tray,
        on_toggle_overlay=lambda: bridge.toggle_overlay_from_tray(),
        is_overlay_active=lambda: bool(bridge._utilities._overlay.is_active),
        on_exit=close_current_window,
    )
    tray_ref.append(tray)
    tray.start()

    def on_window_closing() -> bool:
        if not force_exit[0] and tray.is_running and bridge.should_minimize_to_tray():
            hide_to_tray()
            return False
        return True

    win.events.closing += on_window_closing
    win.events.closed += bridge.shutdown
    icon_path = str(CONFIG.icon_file) if CONFIG.icon_file.exists() else None
    wv_storage = CONFIG.user_data_dir / "webview2"
    try:
        wv_storage.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    try:
        webview.start(
            debug=debug,
            http_server=True,
            icon=icon_path,
            private_mode=False,
            storage_path=str(wv_storage),
        )
    finally:
        tray.stop()
        bridge.shutdown()


def run_web_server(port: int = 8765) -> None:
    """Optional browser debug mode serving ui/ and routing POST /api/<method> to AppBridge."""
    bridge = AppBridge()
    ui_dir = str(CONFIG.ui_dir)

    allowed_methods: dict[str, Any] = {
        "get_bootstrap": lambda _body: bridge.get_bootstrap(),
        "convert": lambda body: bridge.convert(body),
        "convert_to_all": lambda body: bridge.convert_to_all(body),
        "save_preset": lambda body: bridge.save_preset(body),
        "list_presets": lambda _body: bridge.list_presets(),
        "delete_preset": lambda body: bridge.delete_preset(body.get("id", "")),
        "list_history": lambda _body: bridge.list_history(),
        "clear_history": lambda _body: bridge.clear_history(),
        "update_preferences": lambda body: bridge.update_preferences(body),
        "get_tweaks_state": lambda _body: bridge.get_tweaks_state(),
        "set_tweak": lambda body: bridge.set_tweak(body),
        "apply_gaming_tweaks": lambda _body: bridge.apply_gaming_tweaks(),
        "revert_all_tweaks": lambda _body: bridge.revert_all_tweaks(),
        "run_tweak_action": lambda body: bridge.run_tweak_action(body),
        "export_presets": lambda _body: bridge.export_presets(),
        "import_presets": lambda body: bridge.import_presets(body),
        "calculate_ads": lambda body: bridge.calculate_ads(body),
        "calculate_stretch": lambda body: bridge.calculate_stretch(body),
        "generate_autoexec": lambda body: bridge.generate_autoexec(body),
        "calculate_psa": lambda body: bridge.calculate_psa(body),
        "encode_crosshair_codes": lambda body: bridge.encode_crosshair_codes(body),
        "decode_crosshair_code": lambda body: bridge.decode_crosshair_code(body),
        "encode_setup_card": lambda body: bridge.encode_setup_card(body),
        "decode_setup_card": lambda body: bridge.decode_setup_card(body),
        "save_png_file": lambda body: bridge.save_png_file(body),
        "ping_game_servers": lambda body: bridge.ping_game_servers(body),
        "list_boostable_processes": lambda _body: bridge.list_boostable_processes(),
        "run_game_boost": lambda body: bridge.run_game_boost(body),
        "hide_to_tray": lambda _body: bridge.hide_to_tray(),
        "get_config_sens_support": lambda _body: bridge.get_config_sens_support(),
        "read_game_sensitivity": lambda body: bridge.read_game_sensitivity(body),
        "write_game_sensitivity": lambda body: bridge.write_game_sensitivity(body),
        "restore_game_sensitivity": lambda body: bridge.restore_game_sensitivity(body),
        "install_cs2_autoexec": lambda body: bridge.install_cs2_autoexec(body),
        "get_watcher_status": lambda _body: bridge.get_watcher_status(),
        "scan_running_games": lambda _body: bridge.scan_running_games(),
        "update_watcher_config": lambda body: bridge.update_watcher_config(body),
        "set_watcher_rule": lambda body: bridge.set_watcher_rule(body),
        "delete_watcher_rule": lambda body: bridge.delete_watcher_rule(body),
        "save_text_file": lambda body: bridge.save_text_file(body),
        "get_overlay_state": lambda _body: bridge.get_overlay_state(),
        "start_overlay": lambda body: bridge.start_overlay(body),
        "update_overlay": lambda body: bridge.update_overlay(body),
        "stop_overlay": lambda _body: bridge.stop_overlay(),
        "list_game_hubs": lambda _body: bridge.list_game_hubs(),
        "open_config_folder": lambda body: bridge.open_config_folder(body),
        "get_game_opt_status": lambda body: bridge.get_game_opt_status(body),
        "pick_game_config_folder": lambda body: bridge.pick_game_config_folder(body),
        "set_game_config_folder": lambda body: bridge.set_game_config_folder(body),
        "reset_game_config_folder": lambda body: bridge.reset_game_config_folder(body),
        "auto_optimize_game": lambda body: bridge.auto_optimize_game(body),
        "restore_game_optimization": lambda body: bridge.restore_game_optimization(body),
        "pick_and_optimize_game": lambda body: bridge.pick_and_optimize_game(body),
        "get_config_builder_schema": lambda body: bridge.get_config_builder_schema(body),
        "build_game_config": lambda body: bridge.build_game_config(body),
        "install_game_config": lambda body: bridge.install_game_config(body),
        "restore_game_config": lambda body: bridge.restore_game_config(body),
        "list_pro_players": lambda _body: bridge.list_pro_players(),
        "get_crosshair_settings": lambda _body: bridge.get_crosshair_settings(),
        "update_crosshair_settings": lambda body: bridge.update_crosshair_settings(body),
        "get_crosshair_hotkeys": lambda _body: bridge.get_crosshair_hotkeys(),
        "update_crosshair_hotkeys": lambda body: bridge.update_crosshair_hotkeys(body),
        "set_hotkeys_paused": lambda body: bridge.set_hotkeys_paused(body),
        "start_hotkey_capture": lambda _body: bridge.start_hotkey_capture(),
        "poll_hotkey_capture": lambda _body: bridge.poll_hotkey_capture(),
        "stop_hotkey_capture": lambda _body: bridge.stop_hotkey_capture(),
        "get_hotkeys_status": lambda _body: bridge.get_hotkeys_status(),
        "list_saved_crosshairs": lambda _body: bridge.list_saved_crosshairs(),
        "save_crosshair": lambda body: bridge.save_crosshair(body),
        "delete_saved_crosshair": lambda body: bridge.delete_saved_crosshair(body),
        "export_crosshairs": lambda _body: bridge.export_crosshairs(),
        "import_crosshairs": lambda body: bridge.import_crosshairs(body),
        "list_crosshair_catalog": lambda _body: bridge.list_crosshair_catalog(),
        "list_accounts": lambda _body: bridge.list_accounts(),
        "get_google_auth_config": lambda _body: bridge.get_google_auth_config(),
        "save_google_oauth_config": lambda body: bridge.save_google_oauth_config(body),
        "clear_google_oauth_config": lambda _body: bridge.clear_google_oauth_config(),
        "start_google_auth": lambda body: bridge.start_google_auth(body),
        "get_google_auth_status": lambda _body: bridge.get_google_auth_status(),
        "cancel_google_auth": lambda _body: bridge.cancel_google_auth(),
        "refresh_google_account": lambda body: bridge.refresh_google_account(body),
        "sign_out_google_account": lambda body: bridge.sign_out_google_account(body),
        "open_google_url": lambda body: bridge.open_google_url(body),
        "switch_account": lambda body: bridge.switch_account(body),
        "update_account": lambda body: bridge.update_account(body),
        "get_license_status": lambda _body: bridge.get_license_status(),
        "activate_license": lambda body: bridge.activate_license(body),
        "deactivate_license": lambda _body: bridge.deactivate_license(),
        "open_pro_payment": lambda body: bridge.open_pro_payment(body),
        "open_ad_url": lambda body: bridge.open_ad_url(body),
        "get_admin_dashboard": lambda _body: bridge.get_admin_dashboard(),
        "admin_import_owner_key": lambda body: bridge.admin_import_owner_key(body),
        "admin_clear_owner_key": lambda _body: bridge.admin_clear_owner_key(),
        "admin_save_config": lambda body: bridge.admin_save_config(body),
        "admin_mint_keys": lambda body: bridge.admin_mint_keys(body),
        "admin_delete_issued_key": lambda body: bridge.admin_delete_issued_key(body),
        "admin_clear_issued_keys": lambda _body: bridge.admin_clear_issued_keys(),
        "admin_grant_self_pro": lambda _body: bridge.admin_grant_self_pro(),
        "sync_remote_config": lambda _body: bridge.sync_remote_config(),
        "get_update_status": lambda _body: bridge.get_update_status(),
        "check_for_updates": lambda _body: bridge.check_for_updates(),
        "install_app_update": lambda _body: bridge.install_app_update(),
        "admin_export_signed_config": lambda _body: bridge.admin_export_signed_config(),
        "admin_publish_gist": lambda body: bridge.admin_publish_gist(body),
    }

    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, directory=ui_dir, **kwargs)

        def _is_valid_host(self) -> bool:
            host = (self.headers.get("Host") or "").strip().lower()
            return host in allowed_hosts

        def end_headers(self) -> None:
            self.send_header("Content-Security-Policy", WEB_CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            super().end_headers()

        def do_GET(self) -> None:
            if not self._is_valid_host():
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            super().do_GET()

        def do_POST(self) -> None:
            if not self._is_valid_host():
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            origin = (self.headers.get("Origin") or "").strip().lower()
            sec_fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
            if origin and origin not in allowed_origins:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            if not self.path.startswith("/api/"):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            method_name = self.path.removeprefix("/api/").strip("/")
            handler_fn = allowed_methods.get(method_name)
            if handler_fn is None:
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            if length < 0 or length > MAX_HTTP_BODY_BYTES:
                self.send_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                return
            raw = self.rfile.read(length).decode("utf-8", errors="replace") if length > 0 else "{}"
            try:
                body = json.loads(raw) if raw.strip() else {}
            except json.JSONDecodeError:
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            if not isinstance(body, dict):
                self.send_error(HTTPStatus.BAD_REQUEST)
                return
            result = handler_fn(body)
            encoded = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"[GameEdit] Web preview running at http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        bridge.shutdown()
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GameEdit Desktop Application")
    parser.add_argument("--debug", action="store_true", help="Enable WebView DevTools")
    parser.add_argument("--web", action="store_true", help="Run as local web server instead of desktop window")
    parser.add_argument("--port", type=int, default=8765, help="Port for --web mode")
    parser.add_argument("--no-elevate", action="store_true", help="Skip automatic Windows UAC elevation")
    args = parser.parse_args(argv)

    if args.web:
        run_web_server(port=args.port)
    else:
        run_desktop(debug=args.debug, no_elevate=args.no_elevate)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
