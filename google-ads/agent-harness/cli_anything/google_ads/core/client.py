"""Google Ads API REST client (OAuth2 refresh-token auth, search + mutate).

This harness talks to the real Google Ads API over its REST interface
(``https://googleads.googleapis.com/<version>/...``). It needs no Google
client libraries: plain ``requests`` + OAuth2 refresh-token exchange.

Credentials (environment variables, or a JSON config file — see ``load_config``):

    GOOGLE_ADS_DEVELOPER_TOKEN   optional  developer token (sent when set; see README)
    GOOGLE_ADS_CLIENT_ID         required* OAuth2 client id
    GOOGLE_ADS_CLIENT_SECRET     required* OAuth2 client secret
    GOOGLE_ADS_REFRESH_TOKEN     required* OAuth2 refresh token (scope: adwords)
    GOOGLE_ADS_ACCESS_TOKEN      optional  pre-minted access token (skips refresh)
    GOOGLE_ADS_LOGIN_CUSTOMER_ID optional  manager (MCC) id used for access
    GOOGLE_ADS_CUSTOMER_ID       optional  default operating customer id
    GOOGLE_ADS_API_VERSION       optional  default: v26
    GOOGLE_ADS_ENDPOINT          optional  default: https://googleads.googleapis.com

    * not needed when GOOGLE_ADS_ACCESS_TOKEN is set.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

import requests

DEFAULT_API_VERSION = "v26"
DEFAULT_ENDPOINT = "https://googleads.googleapis.com"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DEFAULT_CONFIG_PATH = Path.home() / ".config" / "cli-anything" / "google-ads.json"
_TIMEOUT = 60

_ENV_MAP = {
    "developer_token": "GOOGLE_ADS_DEVELOPER_TOKEN",
    "client_id": "GOOGLE_ADS_CLIENT_ID",
    "client_secret": "GOOGLE_ADS_CLIENT_SECRET",
    "refresh_token": "GOOGLE_ADS_REFRESH_TOKEN",
    "access_token": "GOOGLE_ADS_ACCESS_TOKEN",
    "login_customer_id": "GOOGLE_ADS_LOGIN_CUSTOMER_ID",
    "customer_id": "GOOGLE_ADS_CUSTOMER_ID",
    "api_version": "GOOGLE_ADS_API_VERSION",
    "endpoint": "GOOGLE_ADS_ENDPOINT",
}

_SECRET_KEYS = {"developer_token", "client_secret", "refresh_token", "access_token"}


class GoogleAdsAuthError(Exception):
    """Missing or invalid credentials."""


class GoogleAdsError(Exception):
    """An error response from the Google Ads API."""

    def __init__(self, status: int, message: str, details: list | None = None,
                 raw: Any = None):
        self.status = status
        self.message = message
        self.details = details or []
        self.raw = raw
        super().__init__(f"HTTP {status}: {message}")

    def to_dict(self) -> dict:
        return {"status": self.status, "message": self.message,
                "errors": self.details}


def normalize_customer_id(cid: str | int | None) -> str:
    """'123-456-7890' -> '1234567890'. Raises ValueError on garbage."""
    if cid is None:
        raise ValueError("customer id is required")
    s = str(cid).replace("-", "").strip()
    if s.startswith("customers/"):
        s = s.split("/", 1)[1]
    if not s.isdigit() or len(s) != 10:
        raise ValueError(f"invalid customer id {cid!r}: expected 10 digits (e.g. 123-456-7890)")
    return s


def load_config(path: str | os.PathLike | None = None) -> dict:
    """Merge config file (if present) with env vars. Env vars win."""
    cfg: dict[str, Any] = {}
    p = Path(path or os.environ.get("GOOGLE_ADS_CONFIG", DEFAULT_CONFIG_PATH))
    if p.is_file():
        try:
            cfg.update(json.loads(p.read_text()))
        except json.JSONDecodeError as e:
            raise GoogleAdsAuthError(f"config file {p} is not valid JSON: {e}") from e
    for key, env in _ENV_MAP.items():
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    cfg.setdefault("api_version", DEFAULT_API_VERSION)
    cfg.setdefault("endpoint", DEFAULT_ENDPOINT)
    return cfg


def save_config(cfg: dict, path: str | os.PathLike | None = None) -> Path:
    p = Path(path or os.environ.get("GOOGLE_ADS_CONFIG", DEFAULT_CONFIG_PATH))
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2))
    os.chmod(p, 0o600)
    return p


def redact_config(cfg: dict) -> dict:
    out = {}
    for k, v in cfg.items():
        if k in _SECRET_KEYS and v:
            v = str(v)
            out[k] = v[:4] + "…" + v[-2:] if len(v) > 8 else "***"
        else:
            out[k] = v
    return out


@dataclass
class GoogleAdsClient:
    developer_token: str | None = None
    client_id: str | None = None
    client_secret: str | None = None
    refresh_token: str | None = None
    access_token: str | None = None
    login_customer_id: str | None = None
    customer_id: str | None = None
    api_version: str = DEFAULT_API_VERSION
    endpoint: str = DEFAULT_ENDPOINT
    session: requests.Session = field(default_factory=requests.Session, repr=False)
    _token_expiry: float = field(default=0.0, repr=False)

    # ── construction ──────────────────────────────────────────────────
    @classmethod
    def from_config(cls, cfg: dict | None = None) -> "GoogleAdsClient":
        cfg = cfg if cfg is not None else load_config()
        # The developer token is optional here: Google is moving API access levels
        # from developer tokens to the Google Cloud project that owns the OAuth
        # client. When set it is sent; when not, the API's own error says if needed.
        if not cfg.get("access_token"):
            missing = [_ENV_MAP[k] for k in ("client_id", "client_secret", "refresh_token")
                       if not cfg.get(k)]
            if missing:
                raise GoogleAdsAuthError(
                    "Missing OAuth credentials: " + ", ".join(missing) +
                    " (or set GOOGLE_ADS_ACCESS_TOKEN).")
        login = cfg.get("login_customer_id")
        cust = cfg.get("customer_id")
        return cls(
            developer_token=cfg.get("developer_token"),
            client_id=cfg.get("client_id"),
            client_secret=cfg.get("client_secret"),
            refresh_token=cfg.get("refresh_token"),
            access_token=cfg.get("access_token"),
            login_customer_id=normalize_customer_id(login) if login else None,
            customer_id=normalize_customer_id(cust) if cust else None,
            api_version=cfg.get("api_version") or DEFAULT_API_VERSION,
            endpoint=(cfg.get("endpoint") or DEFAULT_ENDPOINT).rstrip("/"),
        )

    # ── auth ──────────────────────────────────────────────────────────
    def _ensure_token(self) -> str:
        if not self.refresh_token:
            # Static access token mode (no refresh possible).
            if self.access_token:
                return self.access_token
            raise GoogleAdsAuthError("no refresh token or access token available")
        if self.access_token and time.time() < self._token_expiry - 60:
            return self.access_token
        resp = self.session.post(os.environ.get("GOOGLE_ADS_TOKEN_URL", TOKEN_URL), data={
            "grant_type": "refresh_token",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "refresh_token": self.refresh_token,
        }, timeout=_TIMEOUT)
        if not resp.ok:
            raise GoogleAdsAuthError(
                f"OAuth token refresh failed (HTTP {resp.status_code}): {resp.text[:300]}")
        body = resp.json()
        self.access_token = body["access_token"]
        self._token_expiry = time.time() + int(body.get("expires_in", 3600))
        return self.access_token

    def _headers(self, login_customer_id: str | None = None) -> dict:
        h = {
            "Authorization": f"Bearer {self._ensure_token()}",
            "Content-Type": "application/json",
            "User-Agent": "cli-anything-google-ads/0.1.0",
        }
        if self.developer_token:
            h["developer-token"] = self.developer_token
        login = login_customer_id or self.login_customer_id
        if login:
            h["login-customer-id"] = normalize_customer_id(login)
        return h

    # ── transport ─────────────────────────────────────────────────────
    def _url(self, path: str) -> str:
        return f"{self.endpoint}/{self.api_version}/{path.lstrip('/')}"

    def _request(self, method: str, path: str, body: dict | None = None) -> dict:
        resp = self.session.request(method, self._url(path), headers=self._headers(),
                                    json=body, timeout=_TIMEOUT)
        if resp.ok:
            return resp.json() if resp.content else {}
        raise _parse_error(resp)

    def resolve_customer(self, customer_id: str | None) -> str:
        cid = customer_id or self.customer_id
        if not cid:
            raise ValueError("no customer id: pass --customer-id or set GOOGLE_ADS_CUSTOMER_ID")
        return normalize_customer_id(cid)

    # ── read ──────────────────────────────────────────────────────────
    def list_accessible_customers(self) -> list[str]:
        body = self._request("GET", "customers:listAccessibleCustomers")
        return [r.split("/")[-1] for r in body.get("resourceNames", [])]

    def search_pages(self, query: str, customer_id: str | None = None) -> Iterator[dict]:
        cid = self.resolve_customer(customer_id)
        token = None
        while True:
            payload: dict[str, Any] = {"query": query}
            if token:
                payload["pageToken"] = token
            body = self._request("POST", f"customers/{cid}/googleAds:search", payload)
            yield body
            token = body.get("nextPageToken")
            if not token:
                return

    def search(self, query: str, customer_id: str | None = None,
               limit: int | None = None) -> list[dict]:
        """Run a GAQL query and return all result rows (camelCase JSON)."""
        rows: list[dict] = []
        for page in self.search_pages(query, customer_id):
            rows.extend(page.get("results", []))
            if limit and len(rows) >= limit:
                return rows[:limit]
        return rows

    # ── write ─────────────────────────────────────────────────────────
    def mutate(self, operations: list[dict], customer_id: str | None = None,
               validate_only: bool = True, partial_failure: bool = False) -> dict:
        """GoogleAdsService.Mutate. validate_only=True by default (dry run)."""
        if not operations:
            raise ValueError("no operations to send")
        cid = self.resolve_customer(customer_id)
        payload = {
            "mutateOperations": operations,
            "validateOnly": bool(validate_only),
            "partialFailure": bool(partial_failure),
        }
        body = self._request("POST", f"customers/{cid}/googleAds:mutate", payload)
        return {
            "customer_id": cid,
            "validate_only": bool(validate_only),
            "applied": not validate_only,
            "operations": len(operations),
            "results": [_flatten_mutate_result(r)
                        for r in body.get("mutateOperationResponses", [])],
            "partial_failure_error": body.get("partialFailureError"),
        }


def _flatten_mutate_result(r: dict) -> dict:
    # {"campaignResult": {"resourceName": "..."}} -> {"type": "campaign", "resource_name": ...}
    for k, v in r.items():
        if k.endswith("Result") and isinstance(v, dict):
            return {"type": k[:-len("Result")], "resource_name": v.get("resourceName")}
    return r


def _parse_error(resp: requests.Response) -> GoogleAdsError:
    try:
        body = resp.json()
    except ValueError:
        return GoogleAdsError(resp.status_code, resp.text[:500] or resp.reason)
    if isinstance(body, list) and body:  # searchStream style
        body = body[0]
    err = body.get("error", body) if isinstance(body, dict) else {}
    details: list[dict] = []
    for d in err.get("details", []) or []:
        for e in d.get("errors", []) or []:
            details.append({
                "code": e.get("errorCode"),
                "message": e.get("message"),
                "field": ".".join(
                    p.get("fieldName", "") + (f"[{p['index']}]" if "index" in p else "")
                    for p in (e.get("location", {}) or {}).get("fieldPathElements", [])
                ) or None,
            })
    msg = err.get("message") or resp.reason
    if details and details[0].get("message"):
        msg = f"{msg} — {details[0]['message']}"
    return GoogleAdsError(resp.status_code, msg, details, body)
