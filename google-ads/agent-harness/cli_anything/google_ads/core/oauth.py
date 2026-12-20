"""'Sign in with Google' for the CLI: OAuth2 installed-app flow (loopback + PKCE).

    cli-anything-google-ads auth login --client-secrets client_secret.json

1. Starts a one-shot HTTP listener on 127.0.0.1:<port>.
2. Opens the Google consent screen (scope: adwords, offline access, PKCE S256).
3. Receives the authorization code on the loopback redirect, checks `state`.
4. Exchanges code → refresh token and saves it to the 0600 config file.

Headless machines: ``--manual`` prints the URL. After consent, the browser
lands on a 127.0.0.1 page that fails to load; paste that full URL back.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlencode, urlparse

import requests

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
SCOPE = "https://www.googleapis.com/auth/adwords"


def auth_url() -> str:
    return os.environ.get("GOOGLE_ADS_AUTH_URL", AUTH_URL)


def token_url() -> str:
    from cli_anything.google_ads.core.client import TOKEN_URL
    return os.environ.get("GOOGLE_ADS_TOKEN_URL", TOKEN_URL)


class OAuthError(ValueError):
    pass


def load_client_secrets(path: str | os.PathLike) -> tuple[str, str]:
    """Read the JSON Google Cloud gives you for a Desktop OAuth client."""
    data = json.loads(Path(path).read_text())
    block = data.get("installed") or data.get("web") or data
    cid, secret = block.get("client_id"), block.get("client_secret")
    if not cid or not secret:
        raise OAuthError(f"{path}: no client_id/client_secret (download the Desktop client JSON)")
    return cid, secret


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def build_auth_url(client_id: str, redirect_uri: str, state: str, challenge: str,
                   login_hint: str | None = None) -> str:
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",      # → refresh token
        "prompt": "consent",           # always return a refresh token, even on re-login
        "include_granted_scopes": "true",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if login_hint:
        params["login_hint"] = login_hint
    return f"{auth_url()}?{urlencode(params)}"


def parse_callback(url_or_query: str, expected_state: str) -> str:
    """Extract the auth code from a redirect URL (or its query string)."""
    q = urlparse(url_or_query).query if "://" in url_or_query else url_or_query.lstrip("?")
    params = {k: v[0] for k, v in parse_qs(q).items()}
    if "error" in params:
        raise OAuthError(f"Google returned error: {params['error']}")
    if params.get("state") != expected_state:
        raise OAuthError("state mismatch: possible CSRF, or a URL from another login attempt")
    if not params.get("code"):
        raise OAuthError("no authorization code in the redirect URL")
    return params["code"]


def exchange_code(client_id: str, client_secret: str, code: str, verifier: str,
                  redirect_uri: str) -> dict:
    resp = requests.post(token_url(), data={
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "client_secret": client_secret,
        "redirect_uri": redirect_uri,
        "code_verifier": verifier,
    }, timeout=60)
    if not resp.ok:
        raise OAuthError(f"token exchange failed (HTTP {resp.status_code}): {resp.text[:300]}")
    tok = resp.json()
    if not tok.get("refresh_token"):
        raise OAuthError("Google returned no refresh_token. Remove the app's access at "
                         "myaccount.google.com/permissions and sign in again.")
    if SCOPE not in tok.get("scope", SCOPE):
        raise OAuthError("the AdWords scope was not granted: tick the Google Ads box on consent")
    return tok


def revoke(token: str) -> bool:
    try:
        r = requests.post(REVOKE_URL, data={"token": token}, timeout=30)
        return r.ok
    except requests.RequestException:
        return False


_SUCCESS_HTML = (b"<html><body style='font-family:sans-serif;text-align:center;padding:48px'>"
                 b"<h2>&#10003; Signed in to Google Ads</h2>"
                 b"<p>You can close this tab and return to the terminal.</p></body></html>")


def _listen(port: int) -> tuple[HTTPServer, dict]:
    box: dict = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if "code=" not in self.path and "error=" not in self.path:
                self.send_response(404)
                self.end_headers()
                return
            box["query"] = urlparse(self.path).query
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(_SUCCESS_HTML)
            box["event"].set()

    box["event"] = threading.Event()
    httpd = HTTPServer(("127.0.0.1", port), H)
    return httpd, box


def login(client_id: str, client_secret: str, *, port: int = 0, manual: bool = False,
          login_hint: str | None = None, timeout: int = 300,
          open_browser: Callable[[str], object] = webbrowser.open,
          prompt: Callable[[str], str] = input,
          notify: Callable[[str], None] = print) -> dict:
    """Run the sign-in flow and return the token response."""
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)

    if manual:
        redirect_uri = f"http://127.0.0.1:{port or 8765}/"
        url = build_auth_url(client_id, redirect_uri, state, challenge, login_hint)
        notify("Open this URL in any browser and sign in:\n\n  " + url + "\n")
        notify("Afterwards the browser shows a page that cannot load (127.0.0.1). "
               "Copy that page's full address from the address bar.")
        code = parse_callback(prompt("Paste the redirected URL: ").strip(), state)
        return exchange_code(client_id, client_secret, code, verifier, redirect_uri)

    httpd, box = _listen(port)
    redirect_uri = f"http://127.0.0.1:{httpd.server_address[1]}/"
    url = build_auth_url(client_id, redirect_uri, state, challenge, login_hint)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        notify("Opening your browser to sign in with Google…\n"
               f"If it does not open, visit:\n\n  {url}\n")
        try:
            open_browser(url)
        except Exception:  # noqa: BLE001 — the printed URL is the fallback
            pass
        if not box["event"].wait(timeout):
            raise OAuthError(f"no sign-in within {timeout}s (use --manual on headless machines)")
    finally:
        httpd.shutdown()
        httpd.server_close()
    code = parse_callback(box["query"], state)
    return exchange_code(client_id, client_secret, code, verifier, redirect_uri)


# ── two-step flow for remote / agent-driven machines ──────────────────
# The browser runs on the user's own device, the CLI on a remote box. Step 1
# prints the consent URL and keeps the PKCE verifier + state in a 0600 file;
# step 2 takes the URL the browser ended on and finishes the exchange.
DEFAULT_REMOTE_PORT = 8765


def start_remote(client_id: str, client_secret: str, login_hint: str | None = None,
                 port: int = DEFAULT_REMOTE_PORT) -> tuple[str, dict]:
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)
    redirect_uri = f"http://127.0.0.1:{port}/"
    url = build_auth_url(client_id, redirect_uri, state, challenge, login_hint)
    pending = {"client_id": client_id, "client_secret": client_secret,
               "verifier": verifier, "state": state, "redirect_uri": redirect_uri}
    return url, pending


def finish_remote(pending: dict, redirected_url: str) -> dict:
    code = parse_callback(redirected_url.strip(), pending["state"])
    return exchange_code(pending["client_id"], pending["client_secret"], code,
                         pending["verifier"], pending["redirect_uri"])
