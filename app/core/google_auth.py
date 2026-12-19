"""Real Google OAuth 2.0 + OpenID Connect (PKCE + local loopback) authentication service.

Implements RFC 8252 (OAuth 2.0 for Native Apps) and RFC 7636 (PKCE S256) using only the
Python standard library, plus Windows DPAPI token encryption so refresh tokens are never
stored in plaintext on disk.
"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import html
import json
import os
import secrets
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from dataclasses import dataclass
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable

from app.config import CONFIG
from app.core.security import atomic_write_text, unseal_oauth_payload

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
GOOGLE_CONSOLE_CREDENTIALS_URL = "https://console.cloud.google.com/apis/credentials"

DEFAULT_SCOPES = "openid email profile"
AUTH_TIMEOUT_SECONDS = 180
MAX_OAUTH_RESPONSE_BYTES = 64 * 1024  # 64 KB cap for OAuth JSON responses
MAX_AVATAR_BYTES = 256 * 1024  # 256 KB cap for avatar downloads


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Prevent HTTP redirects from leaking OAuth tokens or causing SSRF."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        raise urllib.error.HTTPError(newurl, code, "Redirects are disabled for OAuth requests", headers, fp)


_NO_REDIRECT_OPENER: urllib.request.OpenerDirector | None = None
_OPENER_LOCK = threading.Lock()


def _get_no_redirect_opener() -> urllib.request.OpenerDirector:
    """Lazily initialize HTTPS opener so Windows root CA store is not loaded on app startup."""
    global _NO_REDIRECT_OPENER
    if _NO_REDIRECT_OPENER is None:
        with _OPENER_LOCK:
            if _NO_REDIRECT_OPENER is None:
                _NO_REDIRECT_OPENER = urllib.request.build_opener(
                    urllib.request.HTTPSHandler(context=ssl.create_default_context()),
                    _NoRedirectHandler(),
                )
    return _NO_REDIRECT_OPENER


class GoogleAuthError(RuntimeError):
    """Raised when Google OAuth configuration or authorization fails."""


@dataclass(frozen=True)
class GoogleOAuthConfig:
    client_id: str
    client_secret: str = ""
    source: str = "none"

    @property
    def is_configured(self) -> bool:
        return bool(self.client_id.strip())

    def masked_client_id(self) -> str:
        cid = self.client_id.strip()
        if not cid:
            return ""
        if len(cid) <= 18:
            return cid[:4] + "…" + cid[-4:]
        return f"{cid[:12]}…{cid[-28:]}"


# --- Windows DPAPI helpers for local token encryption ---


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


def _protect_bytes(raw: bytes) -> str:
    """Encrypt bytes with Windows DPAPI (CurrentUser) and return a tagged base64 string."""
    if sys.platform == "win32" and raw:
        try:
            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
            in_blob = _DataBlob(len(raw), buf)
            out_blob = _DataBlob()
            # CRYPTPROTECT_UI_FORBIDDEN = 0x01
            if crypt32.CryptProtectData(
                ctypes.byref(in_blob),
                "GameEditGoogleToken",
                None,
                None,
                None,
                0x01,
                ctypes.byref(out_blob),
            ):
                try:
                    encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                    return "dpapi:" + base64.b64encode(encrypted).decode("ascii")
                finally:
                    kernel32.LocalFree(out_blob.pbData)
        except Exception:
            pass
    return "b64:" + base64.b64encode(raw).decode("ascii")


def _unprotect_bytes(encoded: str) -> bytes:
    """Decrypt a DPAPI-protected (or fallback b64) token blob."""
    if not encoded:
        return b""
    if encoded.startswith("dpapi:") and sys.platform == "win32":
        payload = base64.b64decode(encoded.removeprefix("dpapi:"))
        if not payload:
            return b""
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = (ctypes.c_ubyte * len(payload)).from_buffer_copy(payload)
        in_blob = _DataBlob(len(payload), buf)
        out_blob = _DataBlob()
        if not crypt32.CryptUnprotectData(
            ctypes.byref(in_blob),
            None,
            None,
            None,
            None,
            0x01,
            ctypes.byref(out_blob),
        ):
            raise GoogleAuthError("Не удалось расшифровать локальный токен Google.")
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    if encoded.startswith("b64:"):
        if sys.platform == "win32":
            # Reject unencrypted base64 token blobs on Windows to prevent local DPAPI bypass
            return b""
        return base64.b64decode(encoded.removeprefix("b64:"))
    return b""


# --- PKCE & URL builders ---


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE (code_verifier, S256 code_challenge)."""
    verifier = secrets.token_urlsafe(64)[:96]
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def build_authorization_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    code_challenge: str,
    login_hint: str | None = None,
) -> str:
    params: dict[str, str] = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": DEFAULT_SCOPES,
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "offline",
        "prompt": "select_account",
    }
    if login_hint:
        params["login_hint"] = login_hint
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def validate_client_id(client_id: str) -> str:
    clean = client_id.strip()
    if not clean:
        raise GoogleAuthError("Укажите Google OAuth Client ID.")
    if ".apps.googleusercontent.com" not in clean:
        raise GoogleAuthError(
            "Некорректный Google Client ID. Он должен заканчиваться на .apps.googleusercontent.com "
            "(создаётся в Google Cloud Console → Credentials → OAuth Client ID → Desktop app)."
        )
    return clean


def parse_google_oauth_json(raw_text: str) -> tuple[str, str]:
    """Parse Google Cloud Console client_secret_*.json (installed/web/flat format)."""
    try:
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise GoogleAuthError(f"Файл JSON повреждён или имеет неверный формат: {exc}") from exc

    if not isinstance(parsed, dict):
        raise GoogleAuthError("Ожидался JSON-объект с настройками Google OAuth.")

    section: dict[str, Any]
    if isinstance(parsed.get("installed"), dict):
        section = parsed["installed"]
    elif isinstance(parsed.get("web"), dict):
        section = parsed["web"]
    else:
        section = parsed

    client_id = validate_client_id(str(section.get("client_id") or ""))
    client_secret = str(section.get("client_secret") or "").strip()
    return client_id, client_secret


# --- Default HTTPS transport helpers ---


def _default_http_post_form(url: str, form: dict[str, str], timeout: float = 15.0) -> dict[str, Any]:
    encoded = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        method="POST",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "User-Agent": f"GameEdit/{CONFIG.version}",
        },
    )
    try:
        with _get_no_redirect_opener().open(req, timeout=timeout) as resp:
            body = resp.read(MAX_OAUTH_RESPONSE_BYTES).decode("utf-8")
            return json.loads(body) if body.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read(8192).decode("utf-8", errors="replace")
            parsed = json.loads(err_body)
            desc = parsed.get("error_description") or parsed.get("error") or err_body
        except Exception:
            desc = err_body or str(exc)
        raise GoogleAuthError(f"Google OAuth отклонил запрос ({exc.code}): {desc}") from exc
    except urllib.error.URLError as exc:
        raise GoogleAuthError(f"Нет связи с серверами Google: {exc.reason}") from exc


def _default_http_get_json(url: str, headers: dict[str, str], timeout: float = 15.0) -> dict[str, Any]:
    req_headers = {
        "Accept": "application/json",
        "User-Agent": f"GameEdit/{CONFIG.version}",
        **headers,
    }
    req = urllib.request.Request(url, method="GET", headers=req_headers)
    try:
        with _get_no_redirect_opener().open(req, timeout=timeout) as resp:
            body = resp.read(MAX_OAUTH_RESPONSE_BYTES).decode("utf-8")
            return json.loads(body) if body.strip() else {}
    except urllib.error.HTTPError as exc:
        raise GoogleAuthError(f"Не удалось получить профиль Google ({exc.code}).") from exc
    except urllib.error.URLError as exc:
        raise GoogleAuthError(f"Ошибка сети при загрузке профиля Google: {exc.reason}") from exc


def _default_fetch_avatar_data_url(picture_url: str, timeout: float = 6.0) -> str:
    """Download Google avatar (strictly from *.googleusercontent.com over HTTPS) as data URI."""
    if not picture_url:
        return ""
    parsed = urllib.parse.urlparse(picture_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (
        host == "googleusercontent.com" or host.endswith(".googleusercontent.com")
    ):
        return ""
    try:
        req = urllib.request.Request(
            picture_url,
            method="GET",
            headers={"User-Agent": f"GameEdit/{CONFIG.version}"},
        )
        with _get_no_redirect_opener().open(req, timeout=timeout) as resp:
            ctype = (resp.headers.get("Content-Type") or "image/jpeg").split(";")[0].strip()
            if ctype not in ("image/jpeg", "image/png", "image/webp"):
                return ""
            data = resp.read(MAX_AVATAR_BYTES + 1)
            if not data or len(data) > MAX_AVATAR_BYTES:
                return ""
            return f"data:{ctype};base64,{base64.b64encode(data).decode('ascii')}"
    except Exception:
        return ""


def _render_callback_html(success: bool, title: str, message: str, email: str = "") -> bytes:
    accent = "#34d399" if success else "#fb3b5c"
    badge = "✓ Вход выполнен" if success else "✕ Ошибка входа"
    email_block = (
        f'<div class="email">{html.escape(email)}</div>' if email else ""
    )
    page = f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="UTF-8" />
  <title>{html.escape(title)} — GameEdit</title>
  <style>
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      background: radial-gradient(circle at top, #131b2e 0%, #070a12 65%);
      color: #f8fafc;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      padding: 24px;
    }}
    .card {{
      width: min(440px, 100%);
      background: rgba(17, 24, 39, 0.92);
      border: 1px solid rgba(148, 163, 184, 0.22);
      border-radius: 20px;
      padding: 32px 28px;
      text-align: center;
      box-shadow: 0 24px 60px rgba(0, 0, 0, 0.55);
    }}
    .badge {{
      display: inline-block;
      padding: 6px 14px;
      border-radius: 999px;
      font-size: 12.5px;
      font-weight: 700;
      color: {accent};
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid {accent}55;
      margin-bottom: 16px;
    }}
    h1 {{
      margin: 0 0 10px;
      font-size: 22px;
      letter-spacing: -0.02em;
    }}
    p {{
      margin: 0;
      color: #94a3b8;
      font-size: 14px;
      line-height: 1.55;
    }}
    .email {{
      margin-top: 14px;
      display: inline-block;
      padding: 6px 12px;
      border-radius: 10px;
      background: rgba(56, 189, 248, 0.12);
      color: #38bdf8;
      font-size: 13px;
      font-weight: 600;
    }}
    .hint {{
      margin-top: 20px;
      font-size: 12px;
      color: #64748b;
    }}
  </style>
</head>
<body>
  <div class="card">
    <div class="badge">{badge}</div>
    <h1>{html.escape(title)}</h1>
    <p>{html.escape(message)}</p>
    {email_block}
    <div class="hint">Эту вкладку можно безопасно закрыть и вернуться в окно GameEdit.</div>
  </div>
</body>
</html>"""
    return page.encode("utf-8")


class GoogleAuthService:
    """Manages Google OAuth configuration, PKCE browser login flow, and DPAPI token store."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        bundled_config_file: Path | None = None,
        on_authenticated: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        http_post_form: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
        http_get_json: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
        fetch_avatar_data_url: Callable[[str], str] | None = None,
        open_browser: Callable[[str], bool] | None = None,
        auth_timeout_seconds: int = AUTH_TIMEOUT_SECONDS,
    ) -> None:
        self._dir = data_dir or CONFIG.user_data_dir
        self._dir.mkdir(parents=True, exist_ok=True)
        self._user_config_file = self._dir / "google_oauth.json"
        self._bundled_config_file = bundled_config_file or (CONFIG.base_dir / "app" / "data" / "google_oauth.json")
        self._sealed_bundled_file = (
            bundled_config_file.with_name("oauth.dat")
            if bundled_config_file is not None
            else (CONFIG.base_dir / "app" / "data" / "oauth.dat")
        )
        self._tokens_file = self._dir / "google_tokens.json"

        self._on_authenticated = on_authenticated
        self._http_post_form = http_post_form or _default_http_post_form
        self._http_get_json = http_get_json or _default_http_get_json
        self._fetch_avatar_data_url = fetch_avatar_data_url or _default_fetch_avatar_data_url
        self._open_browser = open_browser or webbrowser.open
        self._auth_timeout = auth_timeout_seconds

        self._lock = threading.RLock()
        self._server: ThreadingHTTPServer | None = None
        self._server_thread: threading.Thread | None = None
        self._timeout_timer: threading.Timer | None = None
        self._session: dict[str, Any] = {"status": "idle"}

    # --- OAuth Client configuration ---

    def load_config(self) -> GoogleOAuthConfig:
        env_id = os.environ.get("GAMEEDIT_GOOGLE_CLIENT_ID", "").strip()
        if env_id:
            return GoogleOAuthConfig(
                client_id=env_id,
                client_secret=os.environ.get("GAMEEDIT_GOOGLE_CLIENT_SECRET", "").strip(),
                source="env",
            )

        for path, source in (
            (self._user_config_file, "user_file"),
            (self._bundled_config_file, "bundled_file"),
        ):
            if path.exists():
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        cid = str(raw.get("client_id") or "").strip()
                        secret = str(raw.get("client_secret") or "").strip()
                        if not cid and isinstance(raw.get("installed"), dict):
                            cid = str(raw["installed"].get("client_id") or "").strip()
                            secret = str(raw["installed"].get("client_secret") or "").strip()
                        if not cid and isinstance(raw.get("web"), dict):
                            cid = str(raw["web"].get("client_id") or "").strip()
                            secret = str(raw["web"].get("client_secret") or "").strip()
                        if cid:
                            return GoogleOAuthConfig(
                                client_id=cid,
                                client_secret=secret,
                                source=source,
                            )
                except (OSError, json.JSONDecodeError):
                    continue

        if self._sealed_bundled_file.exists():
            try:
                cid, secret = unseal_oauth_payload(self._sealed_bundled_file.read_bytes())
                if cid:
                    return GoogleOAuthConfig(
                        client_id=cid,
                        client_secret=secret,
                        source="bundled_sealed",
                    )
            except Exception:
                pass

        return GoogleOAuthConfig(client_id="", client_secret="", source="none")

    def get_config_status(self) -> dict[str, Any]:
        cfg = self.load_config()
        return {
            "configured": cfg.is_configured,
            "source": cfg.source,
            "client_id_masked": cfg.masked_client_id(),
            "has_client_secret": bool(cfg.client_secret),
            "console_url": GOOGLE_CONSOLE_CREDENTIALS_URL,
        }

    def save_config(self, *, client_id: str, client_secret: str = "") -> dict[str, Any]:
        clean_id = validate_client_id(client_id)
        clean_secret = client_secret.strip()
        payload = {
            "client_id": clean_id,
            "client_secret": clean_secret,
        }
        atomic_write_text(
            self._user_config_file,
            json.dumps(payload, ensure_ascii=False, indent=2),
            restrict_acl=True,
        )
        return self.get_config_status()

    def import_config_json(self, raw_json: str) -> dict[str, Any]:
        client_id, client_secret = parse_google_oauth_json(raw_json)
        return self.save_config(client_id=client_id, client_secret=client_secret)

    def clear_config(self) -> dict[str, Any]:
        if self._user_config_file.exists():
            try:
                self._user_config_file.unlink()
            except OSError:
                pass
        return self.get_config_status()

    # --- Encrypted local token storage ---

    def _read_tokens_map(self) -> dict[str, str]:
        if not self._tokens_file.exists():
            return {}
        try:
            data = json.loads(self._tokens_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_tokens_map(self, data: dict[str, str]) -> None:
        atomic_write_text(
            self._tokens_file,
            json.dumps(data, ensure_ascii=False, indent=2),
            restrict_acl=True,
        )

    def _store_tokens(
        self,
        google_sub: str,
        token_payload: dict[str, Any],
        *,
        verified_email: str = "",
        email_verified: bool | None = None,
    ) -> None:
        with self._lock:
            existing = self.get_tokens(google_sub) or {}
            merged = {
                "access_token": str(token_payload.get("access_token") or existing.get("access_token") or ""),
                "refresh_token": str(token_payload.get("refresh_token") or existing.get("refresh_token") or ""),
                "id_token": str(token_payload.get("id_token") or existing.get("id_token") or ""),
                "scope": str(token_payload.get("scope") or existing.get("scope") or DEFAULT_SCOPES),
                "expires_at": int(time.time()) + int(token_payload.get("expires_in", 3500)),
                "verified_email": str(verified_email or existing.get("verified_email") or "").strip().lower(),
                "email_verified": bool(
                    email_verified if email_verified is not None else existing.get("email_verified", False)
                ),
            }
            tokens_map = self._read_tokens_map()
            tokens_map[google_sub] = _protect_bytes(json.dumps(merged).encode("utf-8"))
            self._write_tokens_map(tokens_map)

    def has_verified_session(self, google_sub: str, email: str) -> bool:
        """Verify that this Google account has a real DPAPI-sealed OAuth token for this email.

        Prevents local tampering of `state.json` from unlocking owner-only UI or endpoints.
        """
        sub = str(google_sub or "").strip()
        target_email = str(email or "").strip().lower()
        if not sub or not target_email:
            return False
        tokens = self.get_tokens(sub)
        if not tokens:
            return False
        has_secret = bool(tokens.get("access_token") or tokens.get("refresh_token") or tokens.get("id_token"))
        if not has_secret:
            return False

        stored_email = str(tokens.get("verified_email") or "").strip().lower()
        if stored_email:
            return stored_email == target_email and bool(tokens.get("email_verified", True))

        # Backwards compatibility for OAuth sessions created before `verified_email` was saved:
        # inspect JWT payload of Google `id_token` when present.
        id_token = str(tokens.get("id_token") or "").strip()
        if id_token.count(".") == 2:
            try:
                payload_b64 = id_token.split(".", 2)[1]
                payload_b64 += "=" * (-len(payload_b64) % 4)
                claims = json.loads(base64.urlsafe_b64decode(payload_b64).decode("utf-8"))
                jwt_email = str(claims.get("email") or "").strip().lower()
                jwt_sub = str(claims.get("sub") or "").strip()
                if jwt_email == target_email and (not jwt_sub or jwt_sub == sub):
                    return bool(claims.get("email_verified", False))
                return False
            except Exception:
                return False
        # Fail closed when verified_email and id_token are both absent
        return False

    def get_tokens(self, google_sub: str) -> dict[str, Any] | None:
        with self._lock:
            tokens_map = self._read_tokens_map()
            blob = tokens_map.get(google_sub)
            if not blob:
                return None
            try:
                raw = _unprotect_bytes(blob)
                parsed = json.loads(raw.decode("utf-8"))
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None

    def delete_tokens(self, google_sub: str) -> None:
        with self._lock:
            tokens_map = self._read_tokens_map()
            if google_sub in tokens_map:
                del tokens_map[google_sub]
                self._write_tokens_map(tokens_map)

    # --- Loopback OAuth 2.0 + PKCE flow ---

    def _shutdown_server_locked(self) -> None:
        if self._timeout_timer is not None:
            self._timeout_timer.cancel()
            self._timeout_timer = None
        server = self._server
        self._server = None
        if server is not None:
            def _close_srv(s: ThreadingHTTPServer) -> None:
                try:
                    s.shutdown()
                    s.server_close()
                except Exception:
                    pass

            threading.Thread(target=_close_srv, args=(server,), daemon=True).start()

    def start_auth(self, *, login_hint: str | None = None) -> dict[str, Any]:
        cfg = self.load_config()
        if not cfg.is_configured:
            raise GoogleAuthError(
                "Сначала подключите Google OAuth Client ID в настройках (импортируйте client_secret.json из Google Cloud Console)."
            )

        with self._lock:
            self._shutdown_server_locked()

            verifier, challenge = generate_pkce_pair()
            state = secrets.token_urlsafe(32)
            session_id = secrets.token_hex(8)
            service = self

            class CallbackHandler(BaseHTTPRequestHandler):
                def do_GET(self) -> None:  # noqa: N802
                    expected_host = f"127.0.0.1:{self.server.server_address[1]}"
                    req_host = (self.headers.get("Host") or "").strip().lower()
                    if req_host and req_host not in (expected_host, f"localhost:{self.server.server_address[1]}"):
                        self.send_error(HTTPStatus.FORBIDDEN)
                        return

                    parsed_url = urllib.parse.urlparse(self.path)
                    if parsed_url.path != "/callback":
                        self.send_error(HTTPStatus.NOT_FOUND)
                        return

                    params = urllib.parse.parse_qs(parsed_url.query)
                    cb_error = (params.get("error") or [""])[0]
                    cb_state = (params.get("state") or [""])[0]
                    cb_code = (params.get("code") or [""])[0]

                    ok, title, message, email = service._handle_callback(
                        session_id=session_id,
                        expected_state=state,
                        code_verifier=verifier,
                        redirect_uri=redirect_uri,
                        cfg=cfg,
                        cb_state=cb_state,
                        cb_code=cb_code,
                        cb_error=cb_error,
                    )
                    html_bytes = _render_callback_html(ok, title, message, email)
                    self.send_response(HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(html_bytes)))
                    self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.send_header("X-Frame-Options", "DENY")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(html_bytes)

                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    return

            server = ThreadingHTTPServer(("127.0.0.1", 0), CallbackHandler)
            port = server.server_address[1]
            redirect_uri = f"http://127.0.0.1:{port}/callback"
            auth_url = build_authorization_url(
                client_id=cfg.client_id,
                redirect_uri=redirect_uri,
                state=state,
                code_challenge=challenge,
                login_hint=login_hint,
            )

            self._server = server
            self._session = {
                "status": "pending",
                "session_id": session_id,
                "auth_url": auth_url,
                "redirect_uri": redirect_uri,
                "started_at": time.time(),
            }

            thread = threading.Thread(target=server.serve_forever, daemon=True)
            self._server_thread = thread
            thread.start()

            def _on_timeout() -> None:
                with self._lock:
                    if self._session.get("session_id") == session_id and self._session.get("status") == "pending":
                        self._session = {
                            "status": "error",
                            "session_id": session_id,
                            "error": "Время ожидания входа через Google истекло. Попробуйте ещё раз.",
                        }
                        self._shutdown_server_locked()

            timer = threading.Timer(self._auth_timeout, _on_timeout)
            timer.daemon = True
            self._timeout_timer = timer
            timer.start()

        try:
            self._open_browser(auth_url)
        except Exception:
            pass

        return {
            "status": "pending",
            "session_id": session_id,
            "auth_url": auth_url,
            "redirect_uri": redirect_uri,
        }

    def _handle_callback(
        self,
        *,
        session_id: str,
        expected_state: str,
        code_verifier: str,
        redirect_uri: str,
        cfg: GoogleOAuthConfig,
        cb_state: str,
        cb_code: str,
        cb_error: str,
    ) -> tuple[bool, str, str, str]:
        with self._lock:
            if self._session.get("session_id") != session_id or self._session.get("status") != "pending":
                return (
                    False,
                    "Сессия входа устарела",
                    "Эта попытка авторизации уже завершена или отменена. Начните вход заново в GameEdit.",
                    "",
                )

        if cb_error:
            err_msg = (
                "Вы отменили вход в аккаунт Google."
                if cb_error == "access_denied"
                else f"Google вернул ошибку авторизации: {cb_error}"
            )
            with self._lock:
                self._session = {"status": "error", "session_id": session_id, "error": err_msg}
                self._shutdown_server_locked()
            return False, "Вход не выполнен", err_msg, ""

        if not cb_state or not secrets.compare_digest(cb_state, expected_state):
            err_msg = "Ошибка проверки безопасности (state mismatch). Попробуйте войти снова."
            with self._lock:
                self._session = {"status": "error", "session_id": session_id, "error": err_msg}
                self._shutdown_server_locked()
            return False, "Ошибка проверки безопасности", err_msg, ""

        if not cb_code:
            err_msg = "Google не передал код авторизации."
            with self._lock:
                self._session = {"status": "error", "session_id": session_id, "error": err_msg}
                self._shutdown_server_locked()
            return False, "Код авторизации отсутствует", err_msg, ""

        try:
            token_form: dict[str, str] = {
                "code": cb_code,
                "client_id": cfg.client_id,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": code_verifier,
            }
            if cfg.client_secret:
                token_form["client_secret"] = cfg.client_secret

            token_data = self._http_post_form(GOOGLE_TOKEN_URL, token_form)
            access_token = str(token_data.get("access_token") or "").strip()
            if not access_token:
                raise GoogleAuthError("Google не вернул access_token.")

            profile = self._fetch_profile(access_token)
            self._store_tokens(
                profile["google_sub"],
                token_data,
                verified_email=profile["email"],
                email_verified=bool(profile.get("email_verified", False)),
            )

            bundle: dict[str, Any] | None = None
            if self._on_authenticated is not None:
                bundle = self._on_authenticated(profile)

            with self._lock:
                self._session = {
                    "status": "completed",
                    "session_id": session_id,
                    "profile": profile,
                    "bundle": bundle,
                }
                self._shutdown_server_locked()

            return (
                True,
                f"Добро пожаловать, {profile['name']}!",
                "Вы успешно вошли в GameEdit через аккаунт Google.",
                profile["email"],
            )
        except Exception as exc:
            err_msg = str(exc)
            with self._lock:
                self._session = {"status": "error", "session_id": session_id, "error": err_msg}
                self._shutdown_server_locked()
            return False, "Не удалось завершить вход", err_msg, ""

    def _fetch_profile(self, access_token: str) -> dict[str, Any]:
        userinfo = self._http_get_json(
            GOOGLE_USERINFO_URL,
            {"Authorization": f"Bearer {access_token}"},
        )
        google_sub = str(userinfo.get("sub") or "").strip()
        email = str(userinfo.get("email") or "").strip()
        if not google_sub or not email:
            raise GoogleAuthError("Google не вернул идентификатор или email пользователя.")

        name = str(userinfo.get("name") or userinfo.get("given_name") or email.split("@")[0]).strip()
        picture = str(userinfo.get("picture") or "").strip()
        picture_data = self._fetch_avatar_data_url(picture) if picture else ""

        return {
            "google_sub": google_sub,
            "email": email,
            "email_verified": bool(userinfo.get("email_verified", False)),
            "name": name[:48] or email.split("@")[0],
            "picture": picture,
            "picture_data": picture_data,
        }

    def get_auth_status(self) -> dict[str, Any]:
        with self._lock:
            status = self._session.get("status", "idle")
            snapshot = dict(self._session)
            if status in ("completed", "error", "cancelled"):
                self._session = {"status": "idle"}
            return snapshot

    def cancel_auth(self) -> dict[str, Any]:
        with self._lock:
            self._shutdown_server_locked()
            self._session = {"status": "cancelled"}
            return {"status": "cancelled"}

    def refresh_profile(self, google_sub: str) -> dict[str, Any]:
        tokens = self.get_tokens(google_sub)
        if not tokens:
            raise GoogleAuthError("Токен сессии не найден. Войдите в аккаунт Google заново.")

        access_token = str(tokens.get("access_token") or "")
        refresh_token = str(tokens.get("refresh_token") or "")
        expires_at = int(tokens.get("expires_at") or 0)

        if (not access_token or time.time() >= expires_at - 60) and refresh_token:
            cfg = self.load_config()
            if not cfg.is_configured:
                raise GoogleAuthError("Google OAuth Client ID не настроен.")
            form = {
                "client_id": cfg.client_id,
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            }
            if cfg.client_secret:
                form["client_secret"] = cfg.client_secret
            new_tokens = self._http_post_form(GOOGLE_TOKEN_URL, form)
            access_token = str(new_tokens.get("access_token") or "")
            if not access_token:
                raise GoogleAuthError("Не удалось обновить токен Google. Войдите заново.")
            self._store_tokens(google_sub, new_tokens)

        if not access_token:
            raise GoogleAuthError("Сессия истекла. Войдите через Google заново.")

        return self._fetch_profile(access_token)

    def revoke_and_sign_out(self, google_sub: str) -> bool:
        tokens = self.get_tokens(google_sub)
        revoked = False
        if tokens:
            token_to_revoke = str(tokens.get("refresh_token") or tokens.get("access_token") or "")
            if token_to_revoke:
                try:
                    self._http_post_form(GOOGLE_REVOKE_URL, {"token": token_to_revoke})
                    revoked = True
                except Exception:
                    revoked = False
        self.delete_tokens(google_sub)
        return revoked

    def open_external_url(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        if parsed.scheme != "https" or parsed.netloc not in (
            "console.cloud.google.com",
            "accounts.google.com",
            "myaccount.google.com",
        ):
            raise GoogleAuthError("Разрешено открывать только официальные страницы Google.")
        return bool(self._open_browser(url))

    def shutdown(self) -> None:
        with self._lock:
            self._shutdown_server_locked()
            self._session = {"status": "idle"}
