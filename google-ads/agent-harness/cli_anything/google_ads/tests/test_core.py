"""Unit tests — no network. HTTP is mocked with `responses`."""

from __future__ import annotations

import asyncio
import json

import pytest
import responses

from cli_anything.google_ads.core import operations as ops
from cli_anything.google_ads.core import queries as q
from cli_anything.google_ads.core import service as svc
from cli_anything.google_ads.core.client import (
    TOKEN_URL, GoogleAdsAuthError, GoogleAdsClient, GoogleAdsError, load_config,
    normalize_customer_id, redact_config,
)

CID = "1234567890"
BASE = "https://googleads.googleapis.com/v26"


@pytest.fixture
def client():
    return GoogleAdsClient(developer_token="devtok", access_token="at",
                           customer_id=CID, login_customer_id="9998887776")


# ── client ─────────────────────────────────────────────────────────────
class TestCustomerId:
    def test_dashes(self):
        assert normalize_customer_id("123-456-7890") == CID

    def test_resource_name(self):
        assert normalize_customer_id("customers/1234567890") == CID

    @pytest.mark.parametrize("bad", ["123", "abc-def-ghij", "12345678901", ""])
    def test_invalid(self, bad):
        with pytest.raises(ValueError):
            normalize_customer_id(bad)


class TestConfig:
    def test_env_overrides_file(self, tmp_path, monkeypatch):
        p = tmp_path / "c.json"
        p.write_text(json.dumps({"developer_token": "file", "client_id": "cid"}))
        monkeypatch.setenv("GOOGLE_ADS_DEVELOPER_TOKEN", "env")
        cfg = load_config(p)
        assert cfg["developer_token"] == "env" and cfg["client_id"] == "cid"
        assert cfg["api_version"] == "v26"

    def test_bad_json(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text("{nope")
        with pytest.raises(GoogleAdsAuthError):
            load_config(p)

    def test_redact(self):
        r = redact_config({"refresh_token": "1//abcdefghijkl", "customer_id": CID})
        assert "abcdefgh" not in r["refresh_token"] and r["customer_id"] == CID

    @responses.activate
    def test_dev_token_optional(self):
        responses.get(f"{BASE}/customers:listAccessibleCustomers", json={"resourceNames": []})
        c = GoogleAdsClient.from_config({"access_token": "at"})
        c.list_accessible_customers()
        assert "developer-token" not in responses.calls[0].request.headers

    def test_missing_oauth(self):
        with pytest.raises(GoogleAdsAuthError, match="REFRESH_TOKEN"):
            GoogleAdsClient.from_config({"developer_token": "x", "client_id": "a",
                                         "client_secret": "b"})


class TestTransport:
    @responses.activate
    def test_oauth_refresh_and_headers(self):
        responses.post(TOKEN_URL, json={"access_token": "fresh", "expires_in": 3600})
        responses.get(f"{BASE}/customers:listAccessibleCustomers",
                      json={"resourceNames": ["customers/1112223334"]})
        c = GoogleAdsClient(developer_token="dt", client_id="i", client_secret="s",
                            refresh_token="r", login_customer_id="999-888-7776")
        assert c.list_accessible_customers() == ["1112223334"]
        assert c.list_accessible_customers() == ["1112223334"]
        assert sum(1 for x in responses.calls if x.request.url == TOKEN_URL) == 1  # cached
        h = responses.calls[-1].request.headers
        assert h["Authorization"] == "Bearer fresh"
        assert h["developer-token"] == "dt"
        assert h["login-customer-id"] == "9998887776"

    @responses.activate
    def test_oauth_failure(self):
        responses.post(TOKEN_URL, status=400, json={"error": "invalid_grant"})
        c = GoogleAdsClient(developer_token="dt", client_id="i", client_secret="s",
                            refresh_token="r")
        with pytest.raises(GoogleAdsAuthError, match="invalid_grant"):
            c.list_accessible_customers()

    @responses.activate
    def test_search_pagination_and_limit(self, client):
        url = f"{BASE}/customers/{CID}/googleAds:search"
        responses.post(url, json={"results": [{"campaign": {"id": "1"}}],
                                  "nextPageToken": "p2"})
        responses.post(url, json={"results": [{"campaign": {"id": "2"}}]})
        rows = client.search("SELECT campaign.id FROM campaign")
        assert [r["campaign"]["id"] for r in rows] == ["1", "2"]
        assert json.loads(responses.calls[1].request.body)["pageToken"] == "p2"

    @responses.activate
    def test_mutate_validate_only_default(self, client):
        url = f"{BASE}/customers/{CID}/googleAds:mutate"
        responses.post(url, json={})
        res = client.mutate([{"campaignOperation": {"remove": "x"}}])
        body = json.loads(responses.calls[0].request.body)
        assert body["validateOnly"] is True and res["applied"] is False

    @responses.activate
    def test_mutate_apply_results(self, client):
        url = f"{BASE}/customers/{CID}/googleAds:mutate"
        responses.post(url, json={"mutateOperationResponses": [
            {"campaignResult": {"resourceName": f"customers/{CID}/campaigns/5"}}]})
        res = client.mutate([{"campaignOperation": {"remove": "x"}}], validate_only=False)
        assert res["applied"] and res["results"][0] == {
            "type": "campaign", "resource_name": f"customers/{CID}/campaigns/5"}

    @responses.activate
    def test_error_parsing(self, client):
        url = f"{BASE}/customers/{CID}/googleAds:search"
        responses.post(url, status=400, json={"error": {
            "code": 400, "message": "Request contains an invalid argument.",
            "details": [{"errors": [{
                "errorCode": {"queryError": "UNRECOGNIZED_FIELD"},
                "message": "Unrecognized field in the query: 'campaign.nme'.",
                "location": {"fieldPathElements": [{"fieldName": "query"}]}}]}]}})
        with pytest.raises(GoogleAdsError) as ei:
            client.search("SELECT campaign.nme FROM campaign")
        e = ei.value
        assert e.status == 400 and "campaign.nme" in e.message
        assert e.details[0]["code"] == {"queryError": "UNRECOGNIZED_FIELD"}
        assert e.details[0]["field"] == "query"

    def test_no_customer(self):
        c = GoogleAdsClient(developer_token="d", access_token="a")
        with pytest.raises(ValueError, match="customer id"):
            c.resolve_customer(None)


# ── queries ────────────────────────────────────────────────────────────
class TestQueries:
    def test_date_preset(self):
        assert q.date_clause("last_7_days") == "segments.date DURING LAST_7_DAYS"

    def test_date_custom(self):
        assert "BETWEEN '2026-01-01' AND '2026-01-31'" in q.date_clause(
            start="2026-01-01", end="2026-01-31")

    @pytest.mark.parametrize("kw", [dict(during="FOREVER"), dict(start="2026-01-01"),
                                    dict(start="2026-02-01", end="2026-01-01"),
                                    dict(start="2026-13-01", end="2026-12-01")])
    def test_date_invalid(self, kw):
        with pytest.raises(ValueError):
            q.date_clause(**kw)

    def test_campaign_query_excludes_removed(self):
        g = q.q_campaigns()
        assert "campaign.status != 'REMOVED'" in g and g.startswith("SELECT")

    def test_id_injection_guard(self):
        with pytest.raises(ValueError):
            q.q_campaigns(campaign_id="1 OR 1=1")

    def test_micros(self):
        assert q.to_micros(12.345) == 12_350_000
        assert q.from_micros("12350000") == 12.35
        with pytest.raises(ValueError):
            q.to_micros(-1)

    def test_flatten(self):
        f = q.flatten({"campaign": {"resourceName": "r", "biddingStrategyType": "X"},
                       "metrics": {"costMicros": "5"}})
        assert f == {"campaign.resource_name": "r",
                     "campaign.bidding_strategy_type": "X", "metrics.cost_micros": "5"}

    def test_derive_profit_first(self):
        m = {"metrics.impressions": "1000", "metrics.clicks": "50",
             "metrics.cost_micros": "100000000", "metrics.conversions": 4.0,
             "metrics.conversions_value": 350.0}
        d = q.derive(m, margin=0.25)
        assert d["cost"] == 100.0 and d["ctr"] == 5.0 and d["cpc"] == 2.0
        assert d["cpa"] == 25.0 and d["roas"] == 3.5
        assert d["breakeven_roas"] == 4.0
        assert d["gross_profit"] == -12.5 and d["profitable"] is False

    def test_derive_zero(self):
        d = q.derive({})
        assert d["cpa"] is None and d["roas"] is None and d["ctr"] == 0.0

    def test_bad_margin(self):
        with pytest.raises(ValueError):
            q.derive({}, margin=35)

    def test_gaql_must_select(self):
        with pytest.raises(ValueError):
            q.assert_gaql("DELETE campaign")


# ── operations ─────────────────────────────────────────────────────────
class TestOperations:
    def test_pause_campaign(self):
        o = ops.op_set_campaign_status(CID, 111, "paused")[0]["campaignOperation"]
        assert o["update"] == {"resourceName": f"customers/{CID}/campaigns/111",
                               "status": "PAUSED"}
        assert o["updateMask"] == "status"

    def test_remove_campaign(self):
        o = ops.op_set_campaign_status(CID, 111, "REMOVED")[0]
        assert o == {"campaignOperation": {"remove": f"customers/{CID}/campaigns/111"}}

    def test_bad_status(self):
        with pytest.raises(ValueError):
            ops.op_set_ad_group_status(CID, 1, "ARCHIVED")

    def test_keyword_status_composite_rn(self):
        o = ops.op_set_keyword_status(CID, 22, 33, "PAUSED")[0]
        assert o["adGroupCriterionOperation"]["update"]["resourceName"].endswith(
            "adGroupCriteria/22~33")

    def test_budget(self):
        o = ops.op_set_budget_amount(f"customers/{CID}/campaignBudgets/9", 75)[0]
        assert o["campaignBudgetOperation"]["update"]["amountMicros"] == "75000000"
        with pytest.raises(ValueError):
            ops.op_set_budget_amount(f"customers/{CID}/campaignBudgets/9", 0)

    def test_create_campaign_defaults(self):
        b, c = ops.op_create_search_campaign(CID, "Brand EG", 50)
        bud = b["campaignBudgetOperation"]["create"]
        camp = c["campaignOperation"]["create"]
        assert bud["resourceName"].endswith("/-1") and camp["campaignBudget"] == bud["resourceName"]
        assert camp["status"] == "PAUSED" and camp["advertisingChannelType"] == "SEARCH"
        assert camp["maximizeConversions"] == {}
        assert camp["containsEuPoliticalAdvertising"].startswith("DOES_NOT")
        assert camp["networkSettings"]["targetContentNetwork"] is False

    def test_create_campaign_target_roas(self):
        _, c = ops.op_create_search_campaign(CID, "X", 10, bidding="TARGET_ROAS",
                                             target_roas=4.5)
        assert c["campaignOperation"]["create"]["maximizeConversionValue"] == {"targetRoas": 4.5}
        with pytest.raises(ValueError):
            ops.op_create_search_campaign(CID, "X", 10, bidding="TARGET_ROAS")

    def test_parse_keyword(self):
        assert ops.parse_keyword("[running shoes]") == ("running shoes", "EXACT")
        assert ops.parse_keyword('"running shoes"') == ("running shoes", "PHRASE")
        assert ops.parse_keyword("running shoes:broad") == ("running shoes", "BROAD")
        assert ops.parse_keyword("time: 10am", "EXACT") == ("time: 10am", "EXACT")

    def test_add_keywords_dedupe(self):
        o = ops.op_add_keywords(CID, 5, ["shoes", "Shoes", "[shoes]", ""], cpc=1.2)
        assert len(o) == 2
        assert o[0]["adGroupCriterionOperation"]["create"]["cpcBidMicros"] == "1200000"

    def test_keyword_limits(self):
        with pytest.raises(ValueError):
            ops.op_add_keywords(CID, 5, ["a " * 11])
        with pytest.raises(ValueError):
            ops.op_add_keywords(CID, 5, [])

    def test_negatives_xor(self):
        with pytest.raises(ValueError):
            ops.op_add_negative_keywords(CID, ["free"])
        with pytest.raises(ValueError):
            ops.op_add_negative_keywords(CID, ["free"], campaign_id=1, ad_group_id=2)
        o = ops.op_add_negative_keywords(CID, ["free", "[jobs]"], campaign_id=1)
        c = o[1]["campaignCriterionOperation"]["create"]
        assert c["negative"] is True and c["keyword"] == {"text": "jobs", "matchType": "EXACT"}

    def test_rsa_valid(self):
        o = ops.op_create_rsa(CID, 7, "https://x.com", ["A", "B", "C"], ["D1", "D2"],
                              path1="shop")[0]["adGroupAdOperation"]["create"]
        assert o["status"] == "PAUSED"
        assert len(o["ad"]["responsiveSearchAd"]["headlines"]) == 3

    def test_rsa_problems(self):
        p = ops.validate_rsa(["A" * 31, "B"], ["D"], path2="x")
        assert any("3-15 headlines" in x for x in p)
        assert any("2-4 descriptions" in x for x in p)
        assert any("over 30" in x for x in p)
        assert any("path2 requires path1" in x for x in p)
        with pytest.raises(ValueError, match="final URL"):
            ops.op_create_rsa(CID, 7, "x.com", ["A", "B", "C"], ["D1", "D2"])

    def test_raw_ops(self):
        assert ops.check_raw_operations({"mutateOperations": [{"campaignOperation": {}}]})
        with pytest.raises(ValueError):
            ops.check_raw_operations([{"campaign": {}}])
        with pytest.raises(ValueError):
            ops.check_raw_operations([])


# ── service ────────────────────────────────────────────────────────────
class TestService:
    @responses.activate
    def test_budget_guard_and_apply(self, client):
        responses.post(f"{BASE}/customers/{CID}/googleAds:search", json={"results": [{
            "campaign": {"id": "111"},
            "campaignBudget": {"resourceName": f"customers/{CID}/campaignBudgets/9",
                               "amountMicros": "100000000", "explicitlyShared": False}}]})
        with pytest.raises(ValueError, match="guard"):
            svc.set_campaign_budget(client, 111, 300)
        responses.post(f"{BASE}/customers/{CID}/googleAds:mutate", json={})
        res = svc.set_campaign_budget(client, 111, 130)
        assert res["old_daily_budget"] == 100.0 and res["new_daily_budget"] == 130.0
        assert res["mode"].startswith("VALIDATED")
        res = svc.set_campaign_budget(client, 111, 300, apply=True, max_change_pct=None)
        assert res["mode"] == "APPLIED"
        assert json.loads(responses.calls[-1].request.body)["validateOnly"] is False

    @responses.activate
    def test_report_campaigns(self, client):
        responses.post(f"{BASE}/customers/{CID}/googleAds:search", json={"results": [
            {"campaign": {"id": "1", "name": "A", "status": "ENABLED"},
             "campaignBudget": {"amountMicros": "50000000"},
             "metrics": {"impressions": "100", "clicks": "10", "costMicros": "20000000",
                         "conversions": 2, "conversionsValue": 100}},
            {"campaign": {"id": "2", "name": "B", "status": "PAUSED"},
             "metrics": {"costMicros": "10000000"}}]})
        r = svc.report(client, "campaigns", margin=0.4)
        assert r["rows"][0]["daily_budget"] == 50.0 and r["rows"][0]["roas"] == 5.0
        assert r["totals"]["cost"] == 30.0 and r["totals"]["breakeven_roas"] == 2.5
        assert r["totals"]["gross_profit"] == 10.0

    def test_report_kind(self, client):
        with pytest.raises(ValueError):
            svc.report(client, "audiences")


# ── MCP server ─────────────────────────────────────────────────────────
class TestMCP:
    def _tools(self, read_only=False):
        from cli_anything.google_ads.mcp_server import build_server
        return asyncio.run(build_server(read_only).list_tools())

    def test_all_tools(self):
        names = {t.name for t in self._tools()}
        assert len(names) == 18
        assert {"report", "run_gaql", "set_campaign_budget", "add_negative_keywords",
                "create_responsive_search_ad", "mutate"} <= names

    def test_read_only(self):
        tools = self._tools(read_only=True)
        assert len(tools) == 6
        assert all(t.annotations.read_only_hint for t in tools)

    def test_write_annotations_and_apply_default(self):
        t = next(t for t in self._tools() if t.name == "set_campaign_status")
        assert t.annotations.destructive_hint is True
        assert t.input_schema["properties"]["apply"]["default"] is False


# ── OAuth sign-in ──────────────────────────────────────────────────────
class TestOAuth:
    def test_pkce(self):
        import base64
        import hashlib
        from cli_anything.google_ads.core import oauth
        v, c = oauth.pkce_pair()
        assert 43 <= len(v) <= 128
        assert c == base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()

    def test_auth_url(self):
        from urllib.parse import parse_qs, urlparse
        from cli_anything.google_ads.core import oauth
        u = oauth.build_auth_url("cid", "http://127.0.0.1:5/", "st", "ch", "me@x.com")
        p = {k: v[0] for k, v in parse_qs(urlparse(u).query).items()}
        assert p["scope"] == oauth.SCOPE and p["access_type"] == "offline"
        assert p["prompt"] == "consent" and p["code_challenge_method"] == "S256"
        assert p["login_hint"] == "me@x.com" and p["redirect_uri"] == "http://127.0.0.1:5/"

    def test_parse_callback(self):
        from cli_anything.google_ads.core import oauth
        assert oauth.parse_callback("http://127.0.0.1:5/?state=s&code=abc", "s") == "abc"
        with pytest.raises(oauth.OAuthError, match="state"):
            oauth.parse_callback("http://127.0.0.1:5/?state=x&code=abc", "s")
        with pytest.raises(oauth.OAuthError, match="access_denied"):
            oauth.parse_callback("?error=access_denied&state=s", "s")

    def test_client_secrets_file(self, tmp_path):
        from cli_anything.google_ads.core import oauth
        f = tmp_path / "cs.json"
        f.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
        assert oauth.load_client_secrets(f) == ("a", "b")
        f.write_text("{}")
        with pytest.raises(oauth.OAuthError):
            oauth.load_client_secrets(f)

    @responses.activate
    def test_exchange_requires_refresh_token(self):
        from cli_anything.google_ads.core import oauth
        responses.post(TOKEN_URL, json={"access_token": "a", "scope": oauth.SCOPE})
        with pytest.raises(oauth.OAuthError, match="refresh_token"):
            oauth.exchange_code("i", "s", "code", "v", "http://127.0.0.1:1/")

    def test_loopback_login(self):
        """Full loopback flow: a fake 'browser' hits the redirect URI."""
        import urllib.request
        from urllib.parse import parse_qs, urlparse
        from cli_anything.google_ads.core import oauth

        def browser(url):
            p = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
            cb = f"{p['redirect_uri']}?state={p['state']}&code=the-code"
            import threading
            threading.Thread(target=lambda: urllib.request.urlopen(cb, timeout=5).read(),
                             daemon=True).start()

        with responses.RequestsMock() as rm:
            rm.post(TOKEN_URL, json={"access_token": "a", "refresh_token": "1//r",
                                     "scope": oauth.SCOPE})
            tok = oauth.login("i", "s", open_browser=browser, notify=lambda m: None, timeout=10)
            body = rm.calls[0].request.body
        assert tok["refresh_token"] == "1//r"
        assert "code=the-code" in body and "code_verifier=" in body

    def test_manual_login(self):
        from urllib.parse import parse_qs, urlparse
        from cli_anything.google_ads.core import oauth
        seen = {}

        def notify(m):
            if "accounts.google.com" in m or "auth?" in m:
                seen["url"] = m.split()[-1] if "\n" not in m.strip() else m.strip().split()[-1]

        def prompt(_):
            p = {k: v[0] for k, v in parse_qs(urlparse(seen["url"]).query).items()}
            return f"{p['redirect_uri']}?state={p['state']}&code=c2"

        with responses.RequestsMock() as rm:
            rm.post(TOKEN_URL, json={"refresh_token": "1//m", "scope": oauth.SCOPE})
            tok = oauth.login("i", "s", manual=True, notify=notify, prompt=prompt)
            assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A8765%2F" in rm.calls[0].request.body
        assert tok["refresh_token"] == "1//m"
