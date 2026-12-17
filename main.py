"""GameEdit desktop application entry point.

Default mode launches a native Windows desktop window powered by PyWebView (Edge WebView2).
Pass `--web [port]` to run the exact same UI & API bridge in a local HTTP server for debugging.
"""

from __future__ import annotations

import argparse
import json
import sys
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.api.bridge import AppBridge
from app.config import CONFIG
from app.core.security import MAX_EXPORT_BYTES, atomic_write_text, sanitize_export_filename

MAX_HTTP_BODY_BYTES = MAX_EXPORT_BYTES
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


def run_desktop(debug: bool = False) -> None:
    import ctypes
    import webview

    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GameEdit.EsportsSuite")
        except Exception:
            pass

    window_ref: list[Any] = []

    def close_current_window() -> None:
        if window_ref:
            try:
                window_ref[0].destroy()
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

    bridge = AppBridge(
        on_close_request=close_current_window,
        save_dialog_handler=save_dialog,
        open_file_dialog_handler=open_config_dialog,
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
    win.events.closed += bridge.shutdown
    icon_path = str(CONFIG.icon_file) if CONFIG.icon_file.exists() else None
    try:
        webview.start(debug=debug, http_server=True, icon=icon_path)
    finally:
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
        "save_text_file": lambda body: bridge.save_text_file(body),
        "get_overlay_state": lambda _body: bridge.get_overlay_state(),
        "start_overlay": lambda body: bridge.start_overlay(body),
        "update_overlay": lambda body: bridge.update_overlay(body),
        "stop_overlay": lambda _body: bridge.stop_overlay(),
        "list_game_hubs": lambda _body: bridge.list_game_hubs(),
        "open_config_folder": lambda body: bridge.open_config_folder(body),
        "get_game_opt_status": lambda body: bridge.get_game_opt_status(body),
        "auto_optimize_game": lambda body: bridge.auto_optimize_game(body),
        "restore_game_optimization": lambda body: bridge.restore_game_optimization(body),
        "pick_and_optimize_game": lambda body: bridge.pick_and_optimize_game(body),
        "list_pro_players": lambda _body: bridge.list_pro_players(),
        "get_crosshair_settings": lambda _body: bridge.get_crosshair_settings(),
        "update_crosshair_settings": lambda body: bridge.update_crosshair_settings(body),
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
        "admin_save_config": lambda body: bridge.admin_save_config(body),
        "admin_mint_keys": lambda body: bridge.admin_mint_keys(body),
        "admin_grant_self_pro": lambda _body: bridge.admin_grant_self_pro(),
        "sync_remote_config": lambda _body: bridge.sync_remote_config(),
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
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GameEdit Desktop Application")
    parser.add_argument("--debug", action="store_true", help="Enable WebView DevTools")
    parser.add_argument("--web", action="store_true", help="Run as local web server instead of desktop window")
    parser.add_argument("--port", type=int, default=8765, help="Port for --web mode")
    args = parser.parse_args(argv)

    if args.web:
        run_web_server(port=args.port)
    else:
        run_desktop(debug=args.debug)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
