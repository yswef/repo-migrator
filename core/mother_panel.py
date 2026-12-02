# Developer: Yusuf Al-Hamzi (email not supplied)
"""Strict JSON-only client boundary for the Repo Migrator Mother Panel.

No database access, token persistence, guessed credentials, or offline cache lives here.
An app-token provider must be injected by a separately reviewed parent integration.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from urllib.parse import urlsplit
from dataclasses import dataclass
from typing import Callable

APP_ID = 14
API_PREFIX = "/api/v1/"
ROUTES = {
    "status": "status",
    "auth_register": "auth/register",
    "auth_login": "auth/login",
    "auth_session": "auth/session",
    "auth_logout": "auth/logout",
    "sync": "sync",
    "releases_check": "releases/check",
    "content": "content",
    "licenses_verify": "licenses/verify",
    "licenses_activate": "licenses/activate",
    "telemetry": "telemetry",
    "control": "control",
}
CONTROL_OPS = {"overview", "users", "devices", "releases", "settings", "requirements"}


class MotherPanelError(RuntimeError):
    """A configuration, transport, or JSON-contract error."""


@dataclass(frozen=True)
class MotherPanelConfig:
    base_url: str
    timeout_seconds: float = 15.0

    @classmethod
    def from_environment(cls):
        return cls((os.environ.get("REPO_MIGRATOR_MOTHER_API_BASE_URL") or "").strip())

    @property
    def ready(self):
        parsed = urlsplit(self.base_url)
        return bool(parsed.scheme.lower() == "https" and parsed.hostname and not parsed.username and
                    not parsed.password and not parsed.query and not parsed.fragment)


class MotherPanelClient:
    """API v1 transport. The token is retrieved only for the duration of one call."""

    def __init__(self, config: MotherPanelConfig, app_token_provider: Callable[[], str] | None = None,
                 opener=None):
        self.config = config
        self._app_token_provider = app_token_provider
        self._opener = opener or _no_redirect_opener()

    @property
    def configured(self):
        return bool(self.config.ready and callable(self._app_token_provider))

    def request(self, route: str, *, method="GET", payload=None, query=None, session_token=None):
        if route not in ROUTES:
            raise MotherPanelError("API route is not in the declared v1 allowlist")
        if not self.config.ready:
            raise MotherPanelError("Mother Panel HTTPS base URL is not configured")
        if not callable(self._app_token_provider):
            raise MotherPanelError("Mother Panel app-token provider has not been supplied by the parent panel")
        if route == "control":
            op = (query or {}).get("op")
            if op not in CONTROL_OPS:
                raise MotherPanelError("Unsupported control operation")
            if not session_token:
                raise MotherPanelError("Admin control requires a session token; the server must verify app_users.is_admin")
        app_token = self._app_token_provider()
        if not app_token or not isinstance(app_token, str):
            raise MotherPanelError("Mother Panel app token is unavailable")
        request_id = str(uuid.uuid4())
        params = dict(query or {})
        if "app_id" in params and str(params["app_id"]) != str(APP_ID):
            raise MotherPanelError("app_id must remain scoped to Repo Migrator (14)")
        params["app_id"] = APP_ID
        path = ROUTES[route]
        url = self.config.base_url.rstrip("/") + API_PREFIX + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        body = None
        if payload is not None:
            if not isinstance(payload, dict):
                raise MotherPanelError("Only JSON object payloads are supported")
            if "app_id" in payload and str(payload["app_id"]) != str(APP_ID):
                raise MotherPanelError("app_id must remain scoped to Repo Migrator (14)")
            body = json.dumps({**payload, "app_id": APP_ID}, ensure_ascii=False).encode("utf-8")
        headers = {"Accept": "application/json", "X-App-Token": app_token, "X-Request-ID": request_id}
        if body is not None:
            headers["Content-Type"] = "application/json; charset=utf-8"
        if session_token:
            headers["X-Session-Token"] = str(session_token)
        req = urllib.request.Request(url, data=body, headers=headers, method=method.upper())
        try:
            with self._opener.open(req, timeout=self.config.timeout_seconds) as response:
                content_type = response.headers.get("Content-Type", "").split(";", 1)[0].lower()
                if content_type != "application/json" and not content_type.endswith("+json"):
                    raise MotherPanelError("Mother Panel response was not JSON; HTML responses are rejected")
                value = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise MotherPanelError("Mother Panel returned HTTP %d" % exc.code) from exc
        except urllib.error.URLError as exc:
            raise MotherPanelError("Mother Panel connection failed") from exc
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MotherPanelError("Mother Panel returned invalid JSON") from exc
        if not isinstance(value, dict):
            raise MotherPanelError("Mother Panel JSON response must be an object")
        value.setdefault("req_id", request_id)
        return value

    def control(self, operation: str, *, session_token: str, query=None):
        if operation not in CONTROL_OPS:
            raise MotherPanelError("Unsupported control operation")
        params = {**(query or {}), "op": operation}
        return self.request("control", query=params, session_token=session_token)


def _no_redirect_opener():
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None
    return urllib.request.build_opener(NoRedirect())


def integration_status():
    config = MotherPanelConfig.from_environment()
    return {
        "app_id": APP_ID,
        "api_base_configured": config.ready,
        "app_token_provider_configured": False,
        "connected": False,
        "online_required": True,
        "state": "awaiting_parent_panel_contract_and_secure_token_provider",
        "api_prefix": API_PREFIX,
        "routes": dict(ROUTES),
        "message": "No request is sent until the parent panel supplies the HTTPS base URL, exact JSON schemas, and a non-persistent app-token provider.",
    }


# End developer signature: Yusuf Al-Hamzi (email not supplied)
