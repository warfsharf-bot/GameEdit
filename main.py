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
from app.core.single_instance import SingleInstanceGuard, focus_current_process_window
from app.core.tray_service import Win32TrayIcon

MAX_HTTP_BODY_BYTES = 12 * 1024 * 1024  # Allow up to 12 MB for PNG saves & FPS benchmark logs
WEB_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "frame-ancestors 'none'; "
    "form-action 'none'"
)


def _needs_admin_elevation() -> bool:
    if sys.platform != "win32":
        return False
    import ctypes
    from app.core.tweaks_engine import get_process_integrity_level

    return not (
        bool(ctypes.windll.shell32.IsUserAnAdmin())
        or get_process_integrity_level() in ("low", "untrusted")
    )


def _ensure_admin_elevation() -> bool:
    """Relaunch with Windows UAC elevation if not already running as Administrator.

    Returns True if an elevated child process was spawned and the caller should exit.
    """
    if not _needs_admin_elevation():
        return False
    import ctypes

    # Always pass --no-elevate to child so elevation can NEVER loop infinitely;
    # forward only strictly allowlisted CLI flags via subprocess.list2cmdline.
    raw_args = sys.argv[1:]
    child_args: list[str] = []
    idx = 0
    while idx < len(raw_args):
        arg = raw_args[idx]
        if arg in ("--debug", "--web", "--minimized"):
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


def run_desktop(debug: bool = False, *, no_elevate: bool = False, minimized: bool = False) -> None:
    import ctypes
    import webview

    # Prevent multiple simultaneous desktop instances: if GameEdit is already open
    # (including minimized to system tray), restore & focus it and exit silently.
    instance_guard = SingleInstanceGuard()
    if not instance_guard.acquire():
        instance_guard.signal_existing_instance(CONFIG.app_name)
        return

    if not no_elevate and _needs_admin_elevation():
        instance_guard.release()
        if _ensure_admin_elevation():
            return
        if not instance_guard.acquire():
            instance_guard.signal_existing_instance(CONFIG.app_name)
            return

    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GameEdit.EsportsSuite")
        except Exception:
            pass

    window_ref: list[Any] = []
    tray_ref: list[Win32TrayIcon] = []
    force_exit = [False]
    maximized_state = [False]
    saved_normal_rect: list[tuple[int, int, int, int] | None] = [None]

    def _get_hwnd() -> int:
        if not window_ref:
            return 0
        try:
            native = getattr(window_ref[0], "native", None)
            if native is not None and hasattr(native, "Handle"):
                return int(native.Handle.ToInt32())
        except Exception:
            pass
        return 0

    def _apply_dwm_corners() -> None:
        if sys.platform != "win32":
            return
        hwnd = _get_hwnd()
        if not hwnd:
            return
        try:
            # Windows 11 rounded corners (DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2)
            pref = ctypes.c_int(2)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    def _get_window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
        return None

    def _get_monitor_work_area(hwnd: int) -> tuple[int, int, int, int] | None:
        from ctypes import wintypes

        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32
        hmon = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        if not hmon:
            return None
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return None
        w = mi.rcWork
        return (w.left, w.top, w.right - w.left, w.bottom - w.top)

    def _set_window_pos_px(hwnd: int, x: int, y: int, w: int, h: int) -> None:
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        ctypes.windll.user32.SetWindowPos(hwnd, 0, int(x), int(y), int(w), int(h), SWP_NOZORDER | SWP_NOACTIVATE)

    def window_minimize() -> dict[str, Any]:
        if window_ref:
            try:
                window_ref[0].minimize()
            except Exception:
                pass
        return {"minimized": True}

    def window_toggle_maximize() -> dict[str, Any]:
        if not window_ref:
            return {"maximized": False}
        hwnd = _get_hwnd()
        if sys.platform == "win32" and hwnd:
            if not maximized_state[0]:
                cur = _get_window_rect(hwnd)
                if cur:
                    saved_normal_rect[0] = cur
                work = _get_monitor_work_area(hwnd)
                if work:
                    _set_window_pos_px(hwnd, *work)
                    maximized_state[0] = True
                    return {"maximized": True}
            else:
                target = saved_normal_rect[0]
                if target:
                    _set_window_pos_px(hwnd, *target)
                else:
                    try:
                        window_ref[0].restore()
                    except Exception:
                        pass
                maximized_state[0] = False
                return {"maximized": False}
        # Fallback for non-Win32
        try:
            if not maximized_state[0]:
                window_ref[0].maximize()
                maximized_state[0] = True
            else:
                window_ref[0].restore()
                maximized_state[0] = False
        except Exception:
            pass
        return {"maximized": maximized_state[0]}

    def window_get_state() -> dict[str, Any]:
        hwnd = _get_hwnd()
        rect = _get_window_rect(hwnd) if (sys.platform == "win32" and hwnd) else None
        return {
            "frameless": True,
            "maximized": maximized_state[0],
            "rect": list(rect) if rect else None,
        }

    def window_set_bounds(x: int, y: int, w: int, h: int) -> dict[str, Any]:
        hwnd = _get_hwnd()
        if sys.platform == "win32" and hwnd:
            min_w = CONFIG.min_width
            min_h = CONFIG.min_height
            try:
                dpi = ctypes.windll.user32.GetDpiForWindow(hwnd)
                scale = max(1.0, dpi / 96.0)
                min_w = int(CONFIG.min_width * scale)
                min_h = int(CONFIG.min_height * scale)
            except Exception:
                pass
            clamped_w = max(min_w, int(w))
            clamped_h = max(min_h, int(h))
            maximized_state[0] = False
            _set_window_pos_px(hwnd, int(x), int(y), clamped_w, clamped_h)
            return {"ok": True}
        return {"ok": False}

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

    def window_close() -> dict[str, Any]:
        if tray_ref and tray_ref[0].is_running and bridge.should_minimize_to_tray():
            hide_to_tray()
            return {"action": "tray"}
        close_current_window()
        return {"action": "closed"}

    def hide_to_tray() -> bool:
        if not window_ref:
            return False
        try:
            window_ref[0].hide()
            return True
        except Exception:
            return False

    def restore_from_tray() -> None:
        if window_ref:
            try:
                window_ref[0].show()
                window_ref[0].restore()
            except Exception:
                pass
        focus_current_process_window(CONFIG.app_name)

    instance_guard.start_activation_listener(restore_from_tray)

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
        window_minimize_handler=window_minimize,
        window_toggle_maximize_handler=window_toggle_maximize,
        window_close_handler=window_close,
        window_state_handler=window_get_state,
        window_set_bounds_handler=window_set_bounds,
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
        frameless=True,
        easy_drag=False,
        shadow=True,
        hidden=minimized,
    )
    window_ref.append(win)
    win.events.shown += _apply_dwm_corners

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
        instance_guard.release()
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
        "get_preflight_diagnostics": lambda _body: bridge.get_preflight_diagnostics(),
        "get_hardware_profile": lambda body: bridge.get_hardware_profile(body),
        "get_upgrade_advisor": lambda body: bridge.get_upgrade_advisor(body),
        "analyze_disk_space": lambda body: bridge.analyze_disk_space(body),
        "open_disk_path": lambda body: bridge.open_disk_path(body),
        "open_windows_storage": lambda _body: bridge.open_windows_storage(),
        "clean_app_caches": lambda _body: bridge.clean_app_caches(),
        "scan_shader_caches": lambda _body: bridge.scan_shader_caches(),
        "clean_shader_caches": lambda body: bridge.clean_shader_caches(body),
        "get_system_checklist": lambda body: bridge.get_system_checklist(body),
        "get_rollback_overview": lambda _body: bridge.get_rollback_overview(),
        "rollback_item": lambda body: bridge.rollback_item(body),
        "rollback_all": lambda _body: bridge.rollback_all(),
        "parse_fps_log": lambda body: bridge.parse_fps_log(body),
        "compare_fps_logs": lambda body: bridge.compare_fps_logs(body),
        "empty_recycle_bin": lambda body: bridge.empty_recycle_bin(body),
        "recycle_disk_item": lambda body: bridge.recycle_disk_item(body),
        "list_startup_items": lambda _body: bridge.list_startup_items(),
        "set_startup_item": lambda body: bridge.set_startup_item(body),
        "list_uwp_apps": lambda _body: bridge.list_uwp_apps(),
        "remove_uwp_apps": lambda body: bridge.remove_uwp_apps(body),
        "benchmark_dns": lambda _body: bridge.benchmark_dns(),
        "apply_dns_provider": lambda body: bridge.apply_dns_provider(body),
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
        "window_minimize": lambda _body: bridge.window_minimize(),
        "window_toggle_maximize": lambda _body: bridge.window_toggle_maximize(),
        "window_close": lambda _body: bridge.window_close(),
        "window_get_state": lambda _body: bridge.window_get_state(),
        "window_set_bounds": lambda body: bridge.window_set_bounds(body),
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
        "update_account": lambda body: bridge.update_account(body),
        "open_support_url": lambda body: bridge.open_support_url(body),
        "open_ad_url": lambda body: bridge.open_ad_url(body),
        "export_workspace": lambda _body: bridge.export_workspace(),
        "import_workspace": lambda body: bridge.import_workspace(body),
        "get_update_status": lambda _body: bridge.get_update_status(),
        "check_for_updates": lambda _body: bridge.check_for_updates(),
        "install_app_update": lambda _body: bridge.install_app_update(),
        "get_fps_overlay_state": lambda _body: bridge.get_fps_overlay_state(),
        "start_fps_overlay": lambda body: bridge.start_fps_overlay(body),
        "update_fps_overlay": lambda body: bridge.update_fps_overlay(body),
        "stop_fps_overlay": lambda _body: bridge.stop_fps_overlay(),
        "get_fps_telemetry": lambda body: bridge.get_fps_telemetry(body),
        "start_fps_recording": lambda _body: bridge.start_fps_recording(),
        "stop_fps_recording": lambda _body: bridge.stop_fps_recording(),
        "enable_fps_fullscreen_compat": lambda _body: bridge.enable_fps_fullscreen_compat(),
        "launch_rtss": lambda _body: bridge.launch_rtss(),
        "list_fps_attachable_apps": lambda _body: bridge.list_fps_attachable_apps(),
        "set_windows_autostart": lambda body: bridge.set_windows_autostart(body),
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
    parser.add_argument("--minimized", action="store_true", help="Start silently minimized to system tray")
    args = parser.parse_args(argv)

    if args.web:
        run_web_server(port=args.port)
    else:
        run_desktop(debug=args.debug, no_elevate=args.no_elevate, minimized=args.minimized)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
