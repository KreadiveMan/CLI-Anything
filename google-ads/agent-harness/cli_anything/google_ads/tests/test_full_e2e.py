"""E2E tests.

1. Installed CLI (subprocess) and MCP stdio server, both driven against a
   local HTTP server that speaks the Google Ads REST wire format. This proves
   the full stack (arg parsing → GAQL/mutate JSON → HTTP headers → output)
   end to end without spending money or needing credentials.
2. Live tests against the real Google Ads API. They run only with
   GOOGLE_ADS_LIVE=1 and real credentials in the environment; writes there are
   validate-only.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

CID = "1234567890"


def _resolve_cli(name):
    force = os.environ.get("CLI_ANYTHING_FORCE_INSTALLED", "").strip() == "1"
    path = shutil.which(name)
    if path:
        print(f"[_resolve_cli] Using installed command: {path}")
        return [path]
    if force:
        raise RuntimeError(f"{name} not found in PATH. Install with: pip install -e .")
    module = "cli_anything.google_ads.google_ads_cli"
    print(f"[_resolve_cli] Falling back to: {sys.executable} -m {module}")
    return [sys.executable, "-m", module]


# ── fake Google Ads REST endpoint ──────────────────────────────────────
CAMPAIGN_ROWS = [
    {"campaign": {"id": "111", "name": "Search | Brand", "status": "ENABLED",
                  "advertisingChannelType": "SEARCH",
                  "biddingStrategyType": "MAXIMIZE_CONVERSIONS"},
     "campaignBudget": {"amountMicros": "100000000",
                        "resourceName": f"customers/{CID}/campaignBudgets/9"},
     "metrics": {"impressions": "20000", "clicks": "800", "costMicros": "400000000",
                 "conversions": 40.0, "conversionsValue": 2000.0}},
    {"campaign": {"id": "222", "name": "Search | Generic", "status": "ENABLED",
                  "advertisingChannelType": "SEARCH",
                  "biddingStrategyType": "MANUAL_CPC"},
     "campaignBudget": {"amountMicros": "50000000"},
     "metrics": {"impressions": "10000", "clicks": "300", "costMicros": "300000000",
                 "conversions": 5.0, "conversionsValue": 600.0}},
]
SEARCH_TERM_ROWS = [
    {"searchTermView": {"searchTerm": "free running shoes", "status": "NONE"},
     "adGroup": {"id": "555", "name": "Shoes"}, "campaign": {"id": "222", "name": "Generic"},
     "metrics": {"impressions": "500", "clicks": "40", "costMicros": "60000000",
                 "conversions": 0.0, "conversionsValue": 0.0}},
]


class FakeAds:
    def __init__(self):
        self.requests: list[dict] = []
        self.oauth: dict = {}
        handler = self._handler()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def _handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _auth_ok(self):
                return (self.headers.get("Authorization") in ("Bearer test-token",
                                                              "Bearer from-refresh")
                        and self.headers.get("developer-token") == "test-dev")

            def do_GET(self):
                if self.path.startswith("/authorize?"):
                    from urllib.parse import parse_qs, urlparse
                    p = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
                    fake.oauth["challenge"] = p["code_challenge"]
                    fake.oauth["auth_params"] = p
                    self.send_response(302)
                    self.send_header("Location",
                                     f"{p['redirect_uri']}?state={p['state']}&code=auth-code-1")
                    self.end_headers()
                    return
                fake.requests.append({"method": "GET", "path": self.path,
                                      "headers": dict(self.headers)})
                if not self._auth_ok():
                    return self._send(401, {"error": {"code": 401, "message": "unauth"}})
                if self.path == "/v26/customers:listAccessibleCustomers":
                    return self._send(200, {"resourceNames": [f"customers/{CID}"]})
                self._send(404, {"error": {"code": 404, "message": "not found"}})

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(n) or b"{}"
                if self.path in ("/token", "/revoke"):
                    import base64
                    import hashlib
                    from urllib.parse import parse_qs
                    form = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
                    fake.oauth.setdefault("token_calls", []).append(form)
                    if self.path == "/revoke":
                        return self._send(200, {})
                    if form["grant_type"] == "refresh_token":
                        return self._send(200, {"access_token": "from-refresh",
                                                "expires_in": 3600})
                    chal = base64.urlsafe_b64encode(hashlib.sha256(
                        form["code_verifier"].encode()).digest()).rstrip(b"=").decode()
                    if form["code"] != "auth-code-1" or chal != fake.oauth.get("challenge"):
                        return self._send(400, {"error": "invalid_grant"})
                    return self._send(200, {
                        "access_token": "from-login", "refresh_token": "1//refresh-xyz",
                        "expires_in": 3599,
                        "scope": "https://www.googleapis.com/auth/adwords"})
                body = json.loads(raw)
                fake.requests.append({"method": "POST", "path": self.path, "body": body,
                                      "headers": dict(self.headers)})
                if not self._auth_ok():
                    return self._send(401, {"error": {"code": 401, "message": "unauth"}})
                if self.path == f"/v26/customers/{CID}/googleAds:search":
                    query = body["query"]
                    if "nme" in query:
                        return self._send(400, {"error": {
                            "code": 400, "message": "Request contains an invalid argument.",
                            "details": [{"errors": [{
                                "errorCode": {"queryError": "UNRECOGNIZED_FIELD"},
                                "message": "Unrecognized field in the query: 'campaign.nme'."
                            }]}]}})
                    if "FROM search_term_view" in query:
                        return self._send(200, {"results": SEARCH_TERM_ROWS})
                    if "FROM customer" in query and "customer_client" not in query:
                        return self._send(200, {"results": [{"customer": {
                            "id": CID, "descriptiveName": "Test Store EG",
                            "currencyCode": "EGP", "timeZone": "Africa/Cairo"}}]})
                    if "FROM campaign" in query:
                        rows = CAMPAIGN_ROWS
                        if "campaign.id = 111" in query:
                            rows = CAMPAIGN_ROWS[:1]
                        return self._send(200, {"results": rows})
                    return self._send(200, {"results": []})
                if self.path == f"/v26/customers/{CID}/googleAds:mutate":
                    if body.get("validateOnly"):
                        return self._send(200, {})
                    res = []
                    for i, op in enumerate(body["mutateOperations"]):
                        kind = next(iter(op)).replace("Operation", "")
                        res.append({f"{kind}Result": {
                            "resourceName": f"customers/{CID}/{kind}s/{9000 + i}"}})
                    return self._send(200, {"mutateOperationResponses": res})
                self._send(404, {"error": {"code": 404, "message": "not found"}})
        return H

    def mutates(self):
        return [r for r in self.requests if r["path"].endswith("googleAds:mutate")]

    def close(self):
        self.httpd.shutdown()


@pytest.fixture
def fake():
    f = FakeAds()
    yield f
    f.close()


def _env(fake: FakeAds, tmp_path) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GOOGLE_ADS_")}
    env.update({
        "GOOGLE_ADS_ENDPOINT": fake.url,
        "GOOGLE_ADS_DEVELOPER_TOKEN": "test-dev",
        "GOOGLE_ADS_ACCESS_TOKEN": "test-token",
        "GOOGLE_ADS_CUSTOMER_ID": "123-456-7890",
        "GOOGLE_ADS_LOGIN_CUSTOMER_ID": "999-888-7776",
        "GOOGLE_ADS_CONFIG": str(tmp_path / "none.json"),
    })
    return env


# ── CLI subprocess ─────────────────────────────────────────────────────
class TestCLISubprocess:
    CLI = _resolve_cli("cli-anything-google-ads")

    def run(self, args, env, check=True):
        r = subprocess.run(self.CLI + args, capture_output=True, text=True, env=env,
                           timeout=60)
        if check and r.returncode != 0:
            raise AssertionError(f"exit {r.returncode}\nstdout:{r.stdout}\nstderr:{r.stderr}")
        return r

    def test_help(self, fake, tmp_path):
        r = self.run(["--help"], _env(fake, tmp_path))
        for g in ("campaign", "keyword", "report", "gaql", "mcp"):
            assert g in r.stdout

    def test_auth_test(self, fake, tmp_path):
        r = self.run(["--json", "auth", "test"], _env(fake, tmp_path))
        assert json.loads(r.stdout)["accessible_customers"] == [CID]
        assert fake.requests[0]["headers"]["login-customer-id"] == "9998887776"

    def test_workflow_account_audit(self, fake, tmp_path):
        env = _env(fake, tmp_path)
        info = json.loads(self.run(["--json", "account", "info"], env).stdout)
        assert info["currency"] == "EGP"
        rep = json.loads(self.run(["--json", "report", "campaigns", "--margin", "0.35",
                                   "-d", "LAST_7_DAYS"], env).stdout)
        brand, generic = rep["rows"]
        assert brand["roas"] == 5.0 and brand["cpa"] == 10.0 and brand["profitable"] is True
        assert generic["roas"] == 2.0 and generic["profitable"] is False
        assert rep["totals"]["cost"] == 700.0 and rep["totals"]["breakeven_roas"] == 2.86
        assert rep["totals"]["gross_profit"] == round(2600 * 0.35 - 700, 2)
        assert "DURING LAST_7_DAYS" in fake.requests[-1]["body"]["query"]

    def test_human_output(self, fake, tmp_path):
        r = self.run(["campaign", "list"], _env(fake, tmp_path))
        assert "Search | Brand" in r.stdout and "row(s)" in r.stdout

    def test_workflow_search_terms_to_negatives(self, fake, tmp_path):
        env = _env(fake, tmp_path)
        st = json.loads(self.run(["--json", "report", "search-terms", "--min-cost", "5"],
                                 env).stdout)
        term = st["rows"][0]["search_term"]
        assert "metrics.cost_micros >= 5000000" in st["query"]
        res = json.loads(self.run(["--json", "keyword", "negative", "free",
                                   "--campaign-id", "222"], env).stdout)
        assert res["applied"] is False and res["mode"].startswith("VALIDATED")
        body = fake.mutates()[-1]["body"]
        assert body["validateOnly"] is True
        op = body["mutateOperations"][0]["campaignCriterionOperation"]["create"]
        assert op["negative"] is True and op["keyword"]["text"] in term

    def test_workflow_launch_campaign(self, fake, tmp_path):
        env = _env(fake, tmp_path)
        dry = json.loads(self.run(["--json", "campaign", "create", "--name", "Search | Test",
                                   "--daily-budget", "25", "--bidding", "TARGET_ROAS",
                                   "--target-roas", "4"], env).stdout)
        assert dry["applied"] is False
        real = json.loads(self.run(["--json", "campaign", "create", "--name", "Search | Test",
                                    "--daily-budget", "25", "--apply"], env).stdout)
        assert real["mode"] == "APPLIED" and len(real["results"]) == 2
        camp = fake.mutates()[-1]["body"]["mutateOperations"][1]["campaignOperation"]["create"]
        assert camp["status"] == "PAUSED"

        self.run(["--json", "adgroup", "create", "--campaign-id", "9001", "--name", "Shoes",
                  "--cpc", "2.5", "--apply"], env)
        kw_file = tmp_path / "kws.txt"
        kw_file.write_text("[running shoes]\n\"trail shoes\"\n# comment\nshoes sale\n")
        kws = json.loads(self.run(["--json", "keyword", "add", "9000", "-f", str(kw_file),
                                   "--apply"], env).stdout)
        assert kws["operations"] == 3
        rsa = json.loads(self.run(["--json", "ad", "create-rsa", "--ad-group-id", "9000",
                                   "--final-url", "https://shop.example/shoes",
                                   "-H", "Running Shoes Sale", "-H", "Free Delivery",
                                   "-H", "Shop Now", "-D", "Top brands, fast delivery.",
                                   "-D", "Order today.", "--apply"], env).stdout)
        assert rsa["results"][0]["type"] == "adGroupAd"
        ad = fake.mutates()[-1]["body"]["mutateOperations"][0]["adGroupAdOperation"]["create"]
        assert ad["status"] == "PAUSED"

    def test_rsa_validation_is_local(self, fake, tmp_path):
        r = self.run(["--json", "ad", "create-rsa", "--ad-group-id", "1", "--final-url",
                      "https://x.com", "-H", "x" * 31, "-D", "d"], _env(fake, tmp_path),
                     check=False)
        assert r.returncode == 1 and "headlines" in r.stderr
        assert not fake.mutates()

    def test_workflow_budget_guard(self, fake, tmp_path):
        env = _env(fake, tmp_path)
        r = self.run(["--json", "campaign", "budget", "111", "500"], env, check=False)
        assert r.returncode == 1 and "guard" in r.stderr
        ok = json.loads(self.run(["--json", "campaign", "budget", "111", "500", "--force",
                                  "--apply"], env).stdout)
        assert ok["old_daily_budget"] == 100.0 and ok["new_daily_budget"] == 500.0
        upd = fake.mutates()[-1]["body"]["mutateOperations"][0]["campaignBudgetOperation"]
        assert upd["update"]["amountMicros"] == "500000000"

    def test_pause_multiple(self, fake, tmp_path):
        res = json.loads(self.run(["--json", "campaign", "pause", "111", "222"],
                                  _env(fake, tmp_path)).stdout)
        assert len(res) == 2 and all(not x["applied"] for x in res)

    def test_api_error_surfaces(self, fake, tmp_path):
        r = self.run(["--json", "gaql", "SELECT campaign.nme FROM campaign"],
                     _env(fake, tmp_path), check=False)
        err = json.loads(r.stderr)
        assert r.returncode == 1 and "campaign.nme" in err["error"]

    def test_raw_mutate(self, fake, tmp_path):
        f = tmp_path / "ops.json"
        f.write_text(json.dumps([{"campaignOperation": {
            "update": {"resourceName": f"customers/{CID}/campaigns/111", "status": "PAUSED"},
            "updateMask": "status"}}]))
        res = json.loads(self.run(["--json", "mutate", "-f", str(f)],
                                  _env(fake, tmp_path)).stdout)
        assert res["operations"] == 1 and res["validate_only"] is True

    def test_missing_creds(self, tmp_path):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GOOGLE_ADS_")}
        env["GOOGLE_ADS_CONFIG"] = str(tmp_path / "none.json")
        r = self.run(["--json", "account", "list"], env, check=False)
        assert r.returncode == 1 and "REFRESH_TOKEN" in r.stderr


# ── Sign in with Google (auth login) ───────────────────────────────────
FAKE_BROWSER = """import sys, urllib.request
urllib.request.urlopen(sys.argv[1].replace('{auth}', '{fake}/authorize'), timeout=10).read()
"""


class TestSignIn:
    CLI = _resolve_cli("cli-anything-google-ads")

    def _env(self, fake, tmp_path):
        env = _env(fake, tmp_path)
        for k in ("GOOGLE_ADS_ACCESS_TOKEN", "GOOGLE_ADS_DEVELOPER_TOKEN"):
            env.pop(k)
        env["GOOGLE_ADS_AUTH_URL"] = "https://accounts.example/auth"
        env["GOOGLE_ADS_TOKEN_URL"] = fake.url + "/token"
        browser = tmp_path / "browser.py"
        browser.write_text(FAKE_BROWSER.replace("{auth}", env["GOOGLE_ADS_AUTH_URL"])
                           .replace("{fake}", fake.url))
        env["BROWSER"] = f"{sys.executable} {browser} %s"
        env["GOOGLE_ADS_CONFIG"] = str(tmp_path / "cfg.json")
        env.pop("GOOGLE_ADS_CUSTOMER_ID")
        return env

    def test_login_then_use_then_logout(self, fake, tmp_path):
        env = self._env(fake, tmp_path)
        secrets = tmp_path / "client_secret.json"
        secrets.write_text(json.dumps({"installed": {
            "client_id": "my-client.apps.googleusercontent.com", "client_secret": "shh"}}))
        r = subprocess.run(self.CLI + ["--json", "auth", "login", "--client-secrets",
                                       str(secrets), "--developer-token", "test-dev"],
                           capture_output=True, text=True, env=env, timeout=60)
        assert r.returncode == 0, r.stderr
        res = json.loads(r.stdout)
        assert res["signed_in"] and res["default_customer_id"] == CID
        p = fake.oauth["auth_params"]
        assert p["access_type"] == "offline" and p["redirect_uri"].startswith("http://127.0.0.1:")
        assert p["client_id"] == "my-client.apps.googleusercontent.com"

        cfg_path = tmp_path / "cfg.json"
        cfg = json.loads(cfg_path.read_text())
        assert cfg["refresh_token"] == "1//refresh-xyz" and cfg["customer_id"] == CID
        assert "access_token" not in cfg and "endpoint" not in cfg  # env values not persisted
        assert oct(cfg_path.stat().st_mode & 0o777) == "0o600"

        # The saved login now drives normal commands (refresh-token → access token).
        info = subprocess.run(self.CLI + ["--json", "account", "info"], capture_output=True,
                              text=True, env=env, timeout=60)
        assert info.returncode == 0, info.stderr
        assert json.loads(info.stdout)["currency"] == "EGP"

        out = subprocess.run(self.CLI + ["--json", "auth", "logout"], capture_output=True,
                             text=True, env=env, timeout=60)
        assert out.returncode == 0, out.stderr
        assert "refresh_token" not in json.loads(cfg_path.read_text())

    def test_remote_two_step_login(self, fake, tmp_path):
        """Cloud session: CLI prints URL, user's own browser approves, URL pasted back."""
        import urllib.request
        env = self._env(fake, tmp_path)
        secrets = tmp_path / "cs.json"
        secrets.write_text(json.dumps({"installed": {"client_id": "c", "client_secret": "s"}}))
        r1 = subprocess.run(self.CLI + ["--json", "auth", "login", "--client-secrets",
                                        str(secrets), "--start"],
                            capture_output=True, text=True, env=env, timeout=30)
        assert r1.returncode == 0, r1.stderr
        url = json.loads(r1.stdout)["sign_in_url"]
        assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A8765%2F" in url
        pending = tmp_path / "cfg.json.pending"
        assert oct(pending.stat().st_mode & 0o777) == "0o600"

        # The "user's browser": follow consent, capture where it lands (not loadable).
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        try:
            opener.open(url.replace(env["GOOGLE_ADS_AUTH_URL"], fake.url + "/authorize"))
            raise AssertionError("expected a redirect")
        except urllib.error.HTTPError as e:
            landed = e.headers["Location"]
        assert landed.startswith("http://127.0.0.1:8765/?state=")

        r2 = subprocess.run(self.CLI + ["--json", "auth", "login", "--finish", landed,
                                        "--developer-token", "test-dev"],
                            capture_output=True, text=True, env=env, timeout=30)
        assert r2.returncode == 0, r2.stderr
        assert json.loads(r2.stdout)["default_customer_id"] == CID
        assert not pending.exists()
        assert json.loads((tmp_path / "cfg.json").read_text())["refresh_token"] == "1//refresh-xyz"

        r3 = subprocess.run(self.CLI + ["--json", "auth", "login", "--finish", landed],
                            capture_output=True, text=True, env=env, timeout=30)
        assert r3.returncode == 1 and "--start" in r3.stderr

    def test_login_needs_client(self, fake, tmp_path):
        r = subprocess.run(self.CLI + ["--json", "auth", "login"], capture_output=True,
                           text=True, env=self._env(fake, tmp_path), timeout=30,
                           stdin=subprocess.DEVNULL)
        assert r.returncode == 1 and "Desktop" in r.stderr


# ── MCP stdio server ───────────────────────────────────────────────────
class TestMCPStdio:
    def _session(self, env, coro_fn, read_only=False):
        from mcp import ClientSession
        from mcp.client.stdio import StdioServerParameters, stdio_client

        exe = shutil.which("cli-anything-google-ads-mcp")
        cmd, args = (exe, []) if exe else (sys.executable,
                                           ["-m", "cli_anything.google_ads.mcp_server"])
        if read_only:
            args = args + ["--read-only"]

        async def go():
            params = StdioServerParameters(command=cmd, args=args, env=env)
            async with stdio_client(params) as (r, w):
                async with ClientSession(r, w) as s:
                    await s.initialize()
                    return await coro_fn(s)
        return asyncio.run(go())

    @staticmethod
    def _payload(result):
        assert not result.is_error, result
        sc = getattr(result, "structured_content", None)
        if sc is not None:
            return sc.get("result", sc) if isinstance(sc, dict) else sc
        return json.loads(result.content[0].text)

    def test_tools_listed(self, fake, tmp_path):
        async def f(s):
            return await s.list_tools()
        tools = self._session(_env(fake, tmp_path), f)
        assert len(tools.tools) == 18

    def test_read_only_mode(self, fake, tmp_path):
        async def f(s):
            return await s.list_tools()
        tools = self._session(_env(fake, tmp_path), f, read_only=True)
        assert {t.name for t in tools.tools} == {
            "list_accounts", "account_info", "child_accounts", "report", "run_gaql",
            "list_budgets"}

    def test_agent_session(self, fake, tmp_path):
        async def f(s):
            rep = await s.call_tool("report", {"kind": "campaigns", "margin": 0.35})
            pause = await s.call_tool("set_campaign_status",
                                      {"campaign_id": "222", "status": "PAUSED"})
            return rep, pause
        rep, pause = self._session(_env(fake, tmp_path), f)
        r = self._payload(rep)
        assert r["rows"][1]["profitable"] is False
        p = self._payload(pause)
        assert p["applied"] is False
        assert fake.mutates()[-1]["body"]["validateOnly"] is True

    def test_tool_error(self, fake, tmp_path):
        async def f(s):
            return await s.call_tool("run_gaql", {"query": "SELECT campaign.nme FROM campaign"})
        res = self._session(_env(fake, tmp_path), f)
        assert res.is_error and "UNRECOGNIZED_FIELD" in res.content[0].text


# ── live API (opt-in) ──────────────────────────────────────────────────
live = pytest.mark.skipif(os.environ.get("GOOGLE_ADS_LIVE") != "1",
                          reason="set GOOGLE_ADS_LIVE=1 with real credentials")


@live
class TestLiveAPI:
    CLI = _resolve_cli("cli-anything-google-ads")

    def _run(self, args):
        r = subprocess.run(self.CLI + ["--json"] + args, capture_output=True, text=True,
                           timeout=120)
        assert r.returncode == 0, r.stderr
        return json.loads(r.stdout)

    def test_auth(self):
        assert self._run(["auth", "test"])["accessible_customers"]

    def test_account_and_report(self):
        assert self._run(["account", "info"])["currency"]
        rep = self._run(["report", "campaigns", "-d", "LAST_7_DAYS", "--margin", "0.3"])
        print(f"\n  live campaigns: {len(rep['rows'])}, totals: {rep['totals']}")
        assert "totals" in rep

    def test_validate_only_pause(self):
        rows = self._run(["report", "campaigns", "--status", "ENABLED", "--limit", "1"])["rows"]
        if not rows:
            pytest.skip("no enabled campaign to validate against")
        res = self._run(["campaign", "pause", str(rows[0]["id"])])
        assert res["applied"] is False
