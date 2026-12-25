"""Zero-dependency Telegram Bot API HTTPS client (Python stdlib only)."""

from __future__ import annotations

import http.client
import json
import socket
import ssl
import urllib.error
import urllib.request
from typing import Any


def _create_ipv4_first_connection(
    address: tuple[str, int],
    timeout: float | None = socket._GLOBAL_DEFAULT_TIMEOUT,
    source_address: tuple[str, int] | None = None,
) -> socket.socket:
    """Connect trying IPv4 (AF_INET) addresses before IPv6 (AF_INET6).

    Avoids 20s per-request stalls on VPS hosts where DNS returns AAAA records
    for api.telegram.org but IPv6 egress is blackholed.
    """
    host, port = address
    infos = socket.getaddrinfo(host, port, 0, socket.SOCK_STREAM)
    if not infos:
        raise OSError(f"getaddrinfo returns an empty list for {host}:{port}")
    infos.sort(key=lambda item: 0 if item[0] == socket.AF_INET else 1)

    last_err: OSError | None = None
    for af, socktype, proto, _canonname, sa in infos:
        sock: socket.socket | None = None
        try:
            sock = socket.socket(af, socktype, proto)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(sa)
            return sock
        except OSError as exc:
            last_err = exc
            if sock is not None:
                sock.close()
    assert last_err is not None
    raise last_err


class _IPv4FirstHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._create_connection = _create_ipv4_first_connection  # type: ignore[assignment]


class _IPv4FirstHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req: urllib.request.Request) -> http.client.HTTPResponse:
        return self.do_open(
            _IPv4FirstHTTPSConnection,
            req,
            context=self._context,
        )


class TelegramAPIError(RuntimeError):
    """Raised when Telegram Bot API returns ok=False or an HTTP error."""

    def __init__(self, method: str, description: str, error_code: int = 0) -> None:
        self.method = method
        self.description = description
        self.error_code = error_code
        super().__init__(f"Telegram API {method} failed ({error_code}): {description}")


class TelegramBotAPI:
    """Thin JSON-over-HTTPS wrapper around api.telegram.org."""

    def __init__(self, token: str, *, base_url: str = "https://api.telegram.org") -> None:
        self._token = token
        self._base = f"{base_url.rstrip('/')}/bot{token}"
        self._ssl_ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(_IPv4FirstHTTPSHandler(context=self._ssl_ctx))

    def call(self, method: str, params: dict[str, Any] | None = None, *, timeout: float = 20.0) -> Any:
        payload = {k: v for k, v in (params or {}).items() if v is not None}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self._base}/{method}",
            data=body,
            method="POST",
            headers={
                "Content-Type": "application/json; charset=utf-8",
                "Accept": "application/json",
                "User-Agent": "GameEditProBot/1.0",
            },
        )
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
                data = json.loads(raw)
        except urllib.error.HTTPError as exc:
            desc = exc.reason
            code = exc.code
            try:
                err_body = json.loads(exc.read().decode("utf-8", errors="replace"))
                desc = str(err_body.get("description") or desc)
                code = int(err_body.get("error_code") or code)
            except Exception:
                pass
            raise TelegramAPIError(method, str(desc), code) from exc
        except urllib.error.URLError as exc:
            raise TelegramAPIError(method, f"Network error: {exc.reason}") from exc
        except OSError as exc:
            raise TelegramAPIError(method, f"Network error: {exc}") from exc

        if not isinstance(data, dict) or not data.get("ok"):
            raise TelegramAPIError(
                method,
                str(data.get("description") if isinstance(data, dict) else "Invalid response"),
                int(data.get("error_code", 0) if isinstance(data, dict) else 0),
            )
        return data.get("result")

    def get_me(self) -> dict[str, Any]:
        return self.call("getMe")

    def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout: int = 25,
        allowed_updates: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        result = self.call(
            "getUpdates",
            {
                "offset": offset,
                "timeout": timeout,
                "allowed_updates": allowed_updates or ["message", "callback_query", "pre_checkout_query"],
            },
            timeout=float(timeout) + 15.0,
        )
        return result if isinstance(result, list) else []

    def set_my_commands(self, commands: list[dict[str, str]]) -> bool:
        return bool(self.call("setMyCommands", {"commands": commands}))

    def send_message(
        self,
        chat_id: int,
        text: str,
        *,
        parse_mode: str = "HTML",
        reply_markup: dict[str, Any] | None = None,
        disable_web_page_preview: bool = True,
    ) -> dict[str, Any]:
        return self.call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text,
                "parse_mode": parse_mode,
                "reply_markup": reply_markup,
                "disable_web_page_preview": disable_web_page_preview,
            },
        )

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        parse_mode: str = "HTML",
        reply_markup: dict[str, Any] | None = None,
        disable_web_page_preview: bool = True,
    ) -> dict[str, Any]:
        return self.call(
            "editMessageText",
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "text": text,
                "parse_mode": parse_mode,
                "reply_markup": reply_markup,
                "disable_web_page_preview": disable_web_page_preview,
            },
        )

    def answer_callback_query(
        self,
        callback_query_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
    ) -> bool:
        return bool(
            self.call(
                "answerCallbackQuery",
                {
                    "callback_query_id": callback_query_id,
                    "text": text,
                    "show_alert": show_alert,
                },
            )
        )

    def send_invoice(
        self,
        *,
        chat_id: int,
        title: str,
        description: str,
        payload: str,
        provider_token: str,
        currency: str,
        prices: list[dict[str, Any]],
        start_parameter: str | None = None,
        provider_data: str | None = None,
        need_email: bool = False,
        send_email_to_provider: bool = False,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self.call(
            "sendInvoice",
            {
                "chat_id": chat_id,
                "title": title,
                "description": description,
                "payload": payload,
                "provider_token": provider_token,
                "currency": currency,
                "prices": prices,
                "start_parameter": start_parameter,
                "provider_data": provider_data,
                "need_email": need_email,
                "send_email_to_provider": send_email_to_provider,
                "reply_markup": reply_markup,
            },
        )

    def answer_pre_checkout_query(
        self,
        pre_checkout_query_id: str,
        *,
        ok: bool,
        error_message: str | None = None,
    ) -> bool:
        return bool(
            self.call(
                "answerPreCheckoutQuery",
                {
                    "pre_checkout_query_id": pre_checkout_query_id,
                    "ok": ok,
                    "error_message": error_message,
                },
            )
        )

    def copy_message(
        self,
        chat_id: int,
        from_chat_id: int,
        message_id: int,
        *,
        caption: str | None = None,
        parse_mode: str = "HTML",
    ) -> dict[str, Any]:
        return self.call(
            "copyMessage",
            {
                "chat_id": chat_id,
                "from_chat_id": from_chat_id,
                "message_id": message_id,
                "caption": caption,
                "parse_mode": parse_mode if caption is not None else None,
            },
        )
