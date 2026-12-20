"""cli-anything-google-ads — agent-native CLI + MCP server for the Google Ads API.

Read: accounts, campaigns, ad groups, keywords, search terms, ads, budgets,
raw GAQL, profit-first reports (CPA / ROAS / break-even ROAS / gross profit).

Write: pause/enable/remove, budgets, CPC bids, new Search campaigns, ad groups,
keywords, negatives, responsive search ads, raw mutate operations.
Every write is a DRY RUN (validateOnly) unless --apply is passed.
"""

from __future__ import annotations

import functools
import json
import os
import shlex
import sys

import click

from cli_anything.google_ads import __version__
from cli_anything.google_ads.core import service as svc
from cli_anything.google_ads.core.client import (
    GoogleAdsAuthError, GoogleAdsClient, GoogleAdsError, load_config, redact_config,
    save_config,
)
from cli_anything.google_ads.core.queries import DATE_PRESETS
from cli_anything.google_ads.utils import output as out

STATUS_CHOICE = click.Choice(["ENABLED", "PAUSED", "REMOVED"], case_sensitive=False)
MATCH_CHOICE = click.Choice(["EXACT", "PHRASE", "BROAD"], case_sensitive=False)


# ── plumbing ───────────────────────────────────────────────────────────
class Ctx:
    def __init__(self, customer_id: str | None, config: str | None):
        self.customer_id = customer_id
        self.config_path = config
        self._client: GoogleAdsClient | None = None

    @property
    def client(self) -> GoogleAdsClient:
        if self._client is None:
            self._client = GoogleAdsClient.from_config(load_config(self.config_path))
        return self._client


def handle_errors(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except GoogleAdsError as e:
            out.error(f"Google Ads API: {e}", e.details or None)
        except GoogleAdsAuthError as e:
            out.error(f"auth: {e}")
        except (ValueError, FileNotFoundError, json.JSONDecodeError) as e:
            out.error(str(e))
    return wrapper


def date_options(fn):
    fn = click.option("--during", "-d", default="LAST_30_DAYS", show_default=True,
                      type=click.Choice(sorted(DATE_PRESETS), case_sensitive=False),
                      help="Preset date range.")(fn)
    fn = click.option("--start", default=None, help="Custom range start YYYY-MM-DD.")(fn)
    fn = click.option("--end", default=None, help="Custom range end YYYY-MM-DD.")(fn)
    return fn


def apply_option(fn):
    return click.option("--apply", is_flag=True, default=False,
                        help="Execute for real. Without it the change is only validated.")(fn)


def margin_option(fn):
    return click.option("--margin", type=float, default=None,
                        help="Gross margin fraction (0.35) → adds break-even ROAS + profit.")(fn)


def _read_file_config(path: str | None) -> dict:
    from cli_anything.google_ads.core.client import DEFAULT_CONFIG_PATH
    p = path or os.environ.get("GOOGLE_ADS_CONFIG") or DEFAULT_CONFIG_PATH
    try:
        with open(p, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}


def _pending_path(config_path: str | None) -> str:
    from cli_anything.google_ads.core.client import DEFAULT_CONFIG_PATH
    p = config_path or os.environ.get("GOOGLE_ADS_CONFIG") or str(DEFAULT_CONFIG_PATH)
    return str(p) + ".pending"


def _save_login(ctx, cfg, client_id, client_secret, tok, developer_token):
    # Persist only what was in the file plus the new login — never env-var values.
    stored = _read_file_config(ctx.config_path)
    stored.pop("access_token", None)
    stored.update(client_id=client_id, client_secret=client_secret,
                  refresh_token=tok["refresh_token"])
    if developer_token:
        stored["developer_token"] = developer_token
    result: dict = {"ok": True, "signed_in": True}

    # Prove the login works and pick a default account when there is only one.
    try:
        client = GoogleAdsClient.from_config({**cfg, **stored, "access_token": None})
        ids = client.list_accessible_customers()
        result["accessible_customers"] = ids
        if len(ids) == 1 and not stored.get("customer_id"):
            stored["customer_id"] = ids[0]
            result["default_customer_id"] = ids[0]
        elif len(ids) > 1:
            result["next"] = "pick one: cli-anything-google-ads -c <id> account info"
    except (GoogleAdsError, GoogleAdsAuthError) as e:
        result["warning"] = (f"signed in, but the API call failed: {e}. Check the Cloud "
                             "project's Google Ads API access level: Test only reaches test "
                             "accounts; apply for Explorer in Cloud Console → Google Ads API "
                             "→ Overview.")
    result["saved"] = str(save_config(stored, ctx.config_path))
    out.emit(result)


def _cid(ctx: Ctx, local: str | None) -> str | None:
    return local or ctx.customer_id


pass_ctx = click.make_pass_decorator(Ctx)


# ── root ───────────────────────────────────────────────────────────────
@click.group(invoke_without_command=True)
@click.option("--json", "use_json", is_flag=True, help="Machine-readable JSON output.")
@click.option("--customer-id", "-c", envvar="GOOGLE_ADS_CUSTOMER_ID",
              help="Operating customer id (123-456-7890).")
@click.option("--config", "config_path", envvar="GOOGLE_ADS_CONFIG", default=None,
              help="Credentials JSON (default ~/.config/cli-anything/google-ads.json).")
@click.version_option(__version__, prog_name="cli-anything-google-ads")
@click.pass_context
def cli(ctx: click.Context, use_json: bool, customer_id: str | None, config_path: str | None):
    """Google Ads API from the command line — read reports, make guarded changes.

    Writes are validated only (dry run) unless --apply is given.
    Run without a subcommand to enter the REPL.
    """
    out.USE_JSON = use_json
    if not isinstance(ctx.obj, Ctx):
        ctx.obj = Ctx(customer_id, config_path)
    else:  # REPL re-entry: keep client, allow overrides
        ctx.obj.customer_id = customer_id or ctx.obj.customer_id
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


# ── auth ───────────────────────────────────────────────────────────────
@cli.group()
def auth():
    """Credentials: configure, show status, test the connection."""


@auth.command("configure")
@click.option("--developer-token", default="", hidden=True,
              help="Legacy: sunset 2026-09-09, ignored by the API.")
@click.option("--client-id", prompt=True)
@click.option("--client-secret", prompt=True, hide_input=True)
@click.option("--refresh-token", prompt=True, hide_input=True)
@click.option("--login-customer-id", default="", prompt="Manager (MCC) id, blank if none")
@click.option("--default-customer-id", default="", prompt="Default customer id, blank if none")
@click.option("--api-version", default="v26", show_default=True)
@pass_ctx
@handle_errors
def auth_configure(ctx, developer_token, client_id, client_secret, refresh_token,
                   login_customer_id, default_customer_id, api_version):
    """Save credentials to a 0600 JSON config file."""
    cfg = {"client_id": client_id, "client_secret": client_secret,
           "refresh_token": refresh_token, "api_version": api_version}
    if developer_token:
        cfg["developer_token"] = developer_token
    if login_customer_id:
        cfg["login_customer_id"] = svc.ops.normalize_customer_id(login_customer_id)
    if default_customer_id:
        cfg["customer_id"] = svc.ops.normalize_customer_id(default_customer_id)
    path = save_config(cfg, ctx.config_path)
    out.emit({"ok": True, "saved": str(path), "config": redact_config(cfg)})


@auth.command("login")
@click.option("--client-secrets", type=click.Path(exists=True, dir_okay=False),
              help="client_secret_*.json downloaded for your Desktop OAuth client.")
@click.option("--client-id", default=None, help="Instead of --client-secrets.")
@click.option("--client-secret", default=None, help="Instead of --client-secrets.")
@click.option("--developer-token", default=None, hidden=True,
              help="Legacy: sunset 2026-09-09, ignored by the API.")
@click.option("--login-hint", default=None, help="Pre-select this Google account e-mail.")
@click.option("--manual", is_flag=True, help="Headless: print URL, paste the redirect back.")
@click.option("--start", "start_remote", is_flag=True,
              help="Remote step 1: print the sign-in URL and exit (for cloud/agent sessions).")
@click.option("--finish", "finish_url", default=None, metavar="URL",
              help="Remote step 2: the 127.0.0.1 URL the browser ended on.")
@click.option("--port", type=int, default=0, help="Loopback port (0 = any free port).")
@pass_ctx
@handle_errors
def auth_login(ctx, client_secrets, client_id, client_secret, developer_token, login_hint,
               manual, start_remote, finish_url, port):
    """Sign in with your Google account (browser) and save the refresh token.

    \b
    Local machine:   auth login --client-secrets client_secret.json
    Remote / cloud:  auth login --client-secrets client_secret.json --start
                     (open the URL on any device, approve, copy the 127.0.0.1 URL)
                     auth login --finish "http://127.0.0.1:8765/?state=...&code=..."
    """
    from cli_anything.google_ads.core import oauth

    cfg = load_config(ctx.config_path)
    pending_path = _pending_path(ctx.config_path)
    if finish_url:
        try:
            with open(pending_path, encoding="utf-8") as fh:
                pending = json.load(fh)
        except FileNotFoundError:
            raise ValueError("no sign-in in progress: run auth login --start first") from None
        try:
            tok = oauth.finish_remote(pending, finish_url)
        except oauth.OAuthError as e:
            raise ValueError(f"sign-in failed: {e}") from e
        os.remove(pending_path)
        return _save_login(ctx, cfg, pending["client_id"], pending["client_secret"],
                           tok, developer_token or cfg.get("developer_token"))
    if client_secrets:
        client_id, client_secret = oauth.load_client_secrets(client_secrets)
    client_id = client_id or cfg.get("client_id")
    client_secret = client_secret or cfg.get("client_secret")
    if not (client_id and client_secret):
        raise ValueError("need an OAuth Desktop client: --client-secrets client_secret.json "
                         "(Google Cloud → APIs & Services → Credentials → Desktop app)")
    developer_token = developer_token or cfg.get("developer_token")

    if start_remote:
        url, pending = oauth.start_remote(client_id, client_secret, login_hint,
                                          port or oauth.DEFAULT_REMOTE_PORT)
        save_config(pending, pending_path)
        out.emit({"ok": True, "step": "1 of 2", "sign_in_url": url,
                  "then": "Open sign_in_url on any device and approve. The browser ends on a "
                          "127.0.0.1 page that does not load; copy that full address and run: "
                          "auth login --finish \"<address>\""})
        return

    say = (lambda m: click.echo(m, err=True))
    try:
        tok = oauth.login(client_id, client_secret, port=port, manual=manual,
                          login_hint=login_hint, notify=say,
                          prompt=lambda p: click.prompt(p, err=True))
    except oauth.OAuthError as e:
        raise ValueError(f"sign-in failed: {e}") from e

    _save_login(ctx, cfg, client_id, client_secret, tok, developer_token)


@auth.command("logout")
@click.option("--keep-client", is_flag=True, help="Keep client id/secret and developer token.")
@pass_ctx
@handle_errors
def auth_logout(ctx, keep_client):
    """Revoke the refresh token at Google and remove it locally."""
    from cli_anything.google_ads.core import oauth

    stored = _read_file_config(ctx.config_path)
    token = stored.get("refresh_token")
    revoked = oauth.revoke(token) if token else False
    drop = {"refresh_token", "access_token"}
    if not keep_client:
        drop |= {"client_id", "client_secret", "developer_token"}
    stored = {k: v for k, v in stored.items() if k not in drop}
    save_config(stored, ctx.config_path)
    res = {"ok": True, "revoked_at_google": revoked, "removed": sorted(drop)}
    if any(k.startswith("GOOGLE_ADS_") and k != "GOOGLE_ADS_CONFIG" for k in os.environ):
        res["note"] = "GOOGLE_ADS_* environment variables are still set and still apply"
    out.emit(res)


@auth.command("status")
@pass_ctx
@handle_errors
def auth_status(ctx):
    """Show the effective (redacted) configuration."""
    cfg = load_config(ctx.config_path)
    if ctx.customer_id:
        cfg["customer_id"] = ctx.customer_id
    missing = []
    if not cfg.get("access_token"):
        missing += [k for k in ("client_id", "client_secret", "refresh_token") if not cfg.get(k)]
    res = {"ready": not missing, "missing": missing, "config": redact_config(cfg)}
    if not missing and not cfg.get("developer_token"):
        res["note"] = ("access level comes from the Google Cloud project that owns the OAuth "
                       "client (developer tokens were sunset 2026-09-09)")
    if missing and not cfg.get("access_token"):
        res["next"] = "cli-anything-google-ads auth login --client-secrets client_secret.json"
    out.emit(res)


@auth.command("test")
@pass_ctx
@handle_errors
def auth_test(ctx):
    """Call listAccessibleCustomers to prove the credentials work."""
    ids = ctx.client.list_accessible_customers()
    out.emit({"ok": True, "api_version": ctx.client.api_version,
              "accessible_customers": ids})


# ── account ────────────────────────────────────────────────────────────
@cli.group()
def account():
    """Accounts reachable with these credentials."""


@account.command("list")
@click.option("--details", is_flag=True, help="Fetch name/currency for each account.")
@pass_ctx
@handle_errors
def account_list(ctx, details):
    """List accessible customer ids."""
    out.emit(svc.list_accounts(ctx.client, details))


@account.command("info")
@click.option("--customer-id", "-c", "cid", default=None)
@pass_ctx
@handle_errors
def account_info(ctx, cid):
    """Name, currency, time zone, manager flag."""
    out.emit(svc.account_info(ctx.client, _cid(ctx, cid)))


@account.command("children")
@click.option("--customer-id", "-c", "cid", default=None, help="Manager (MCC) id.")
@pass_ctx
@handle_errors
def account_children(ctx, cid):
    """Direct child accounts of a manager account."""
    out.emit(svc.child_accounts(ctx.client, _cid(ctx, cid)))


# ── report ─────────────────────────────────────────────────────────────
@cli.command("report")
@click.argument("kind", type=click.Choice(
    ["campaigns", "ad-groups", "keywords", "search-terms", "ads", "daily"]))
@click.option("--customer-id", "-c", "cid", default=None)
@date_options
@margin_option
@click.option("--status", type=STATUS_CHOICE, default=None)
@click.option("--include-removed", is_flag=True)
@click.option("--campaign-id", default=None)
@click.option("--ad-group-id", default=None)
@click.option("--min-cost", type=float, default=None, help="search-terms: min spend filter.")
@click.option("--limit", type=int, default=None)
@pass_ctx
@handle_errors
def report_cmd(ctx, kind, cid, during, start, end, margin, status, include_removed,
               campaign_id, ad_group_id, min_cost, limit):
    """Performance report with CTR/CPC/CPA/ROAS (+ profit with --margin)."""
    out.emit(svc.report(ctx.client, kind.replace("-", "_"), _cid(ctx, cid), during, start, end,
                        status, include_removed, campaign_id, ad_group_id, min_cost,
                        margin, limit))


@cli.command("gaql")
@click.argument("query")
@click.option("--customer-id", "-c", "cid", default=None)
@click.option("--limit", type=int, default=None)
@click.option("--raw", is_flag=True, help="Return nested API rows instead of flattened.")
@pass_ctx
@handle_errors
def gaql_cmd(ctx, query, cid, limit, raw):
    """Run any GAQL SELECT query (read-only)."""
    out.emit(svc.run_gaql(ctx.client, query, _cid(ctx, cid), limit, raw))


# ── campaign ───────────────────────────────────────────────────────────
@cli.group()
def campaign():
    """Campaigns: list, status, budget, create."""


@campaign.command("list")
@click.option("--customer-id", "-c", "cid", default=None)
@date_options
@margin_option
@click.option("--status", type=STATUS_CHOICE, default=None)
@pass_ctx
@handle_errors
def campaign_list(ctx, cid, during, start, end, margin, status):
    """Campaigns with spend and results."""
    out.emit(svc.report(ctx.client, "campaigns", _cid(ctx, cid), during, start, end,
                        status, margin=margin))


def _status_cmd(group, name, status, target):
    @group.command(name)
    @click.argument("ids", nargs=-1, required=True)
    @click.option("--customer-id", "-c", "cid", default=None)
    @apply_option
    @pass_ctx
    @handle_errors
    def _cmd(ctx, ids, cid, apply):
        fn = {"campaign": svc.set_campaign_status,
              "ad_group": svc.set_ad_group_status}[target]
        results = [fn(ctx.client, i, status, _cid(ctx, cid), apply) for i in ids]
        out.emit(results[0] if len(results) == 1 else results)
    _cmd.__doc__ = f"Set {target.replace('_', ' ')}(s) to {status}."
    return _cmd


_status_cmd(campaign, "pause", "PAUSED", "campaign")
_status_cmd(campaign, "enable", "ENABLED", "campaign")
_status_cmd(campaign, "remove", "REMOVED", "campaign")


@campaign.command("budget")
@click.argument("campaign_id")
@click.argument("daily_amount", type=float)
@click.option("--customer-id", "-c", "cid", default=None)
@click.option("--force", is_flag=True, help="Allow changes larger than ±50%.")
@apply_option
@pass_ctx
@handle_errors
def campaign_budget(ctx, campaign_id, daily_amount, cid, force, apply):
    """Set a campaign's daily budget (account currency units)."""
    out.emit(svc.set_campaign_budget(ctx.client, campaign_id, daily_amount, _cid(ctx, cid),
                                     apply, None if force else 50.0))


@campaign.command("create")
@click.option("--name", required=True)
@click.option("--daily-budget", type=float, required=True)
@click.option("--bidding", default="MAXIMIZE_CONVERSIONS", show_default=True,
              type=click.Choice(list(svc.ops.BIDDING), case_sensitive=False))
@click.option("--target-cpa", type=float, default=None)
@click.option("--target-roas", type=float, default=None, help="4.0 = 400%.")
@click.option("--status", type=click.Choice(["PAUSED", "ENABLED"], case_sensitive=False),
              default="PAUSED", show_default=True)
@click.option("--search-partners", is_flag=True)
@click.option("--start-date", default=None)
@click.option("--end-date", default=None)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def campaign_create(ctx, name, daily_budget, bidding, target_cpa, target_roas, status,
                    search_partners, start_date, end_date, cid, apply):
    """Create a Search campaign + budget (PAUSED by default)."""
    out.emit(svc.create_search_campaign(
        ctx.client, name, daily_budget, _cid(ctx, cid), apply, bidding=bidding,
        target_cpa=target_cpa, target_roas=target_roas, status=status.upper(),
        search_partners=search_partners, start_date=start_date, end_date=end_date))


# ── ad group ───────────────────────────────────────────────────────────
@cli.group("adgroup")
def adgroup():
    """Ad groups: list, status, CPC, create."""


@adgroup.command("list")
@click.option("--customer-id", "-c", "cid", default=None)
@click.option("--campaign-id", default=None)
@date_options
@margin_option
@pass_ctx
@handle_errors
def adgroup_list(ctx, cid, campaign_id, during, start, end, margin):
    """Ad groups with spend and results."""
    out.emit(svc.report(ctx.client, "ad_groups", _cid(ctx, cid), during, start, end,
                        campaign_id=campaign_id, margin=margin))


_status_cmd(adgroup, "pause", "PAUSED", "ad_group")
_status_cmd(adgroup, "enable", "ENABLED", "ad_group")
_status_cmd(adgroup, "remove", "REMOVED", "ad_group")


@adgroup.command("cpc")
@click.argument("ad_group_id")
@click.argument("max_cpc", type=float)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def adgroup_cpc(ctx, ad_group_id, max_cpc, cid, apply):
    """Set the ad group default max CPC (manual CPC campaigns)."""
    out.emit(svc.set_ad_group_cpc(ctx.client, ad_group_id, max_cpc, _cid(ctx, cid), apply))


@adgroup.command("create")
@click.option("--campaign-id", required=True)
@click.option("--name", required=True)
@click.option("--cpc", type=float, default=None)
@click.option("--status", type=click.Choice(["ENABLED", "PAUSED"], case_sensitive=False),
              default="ENABLED", show_default=True)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def adgroup_create(ctx, campaign_id, name, cpc, status, cid, apply):
    """Create a standard Search ad group."""
    out.emit(svc.create_ad_group(ctx.client, campaign_id, name, cpc, _cid(ctx, cid), apply,
                                 status.upper()))


# ── keyword ────────────────────────────────────────────────────────────
@cli.group()
def keyword():
    """Keywords and negatives."""


@keyword.command("list")
@click.option("--customer-id", "-c", "cid", default=None)
@click.option("--campaign-id", default=None)
@click.option("--ad-group-id", default=None)
@date_options
@margin_option
@click.option("--limit", type=int, default=None)
@pass_ctx
@handle_errors
def keyword_list(ctx, cid, campaign_id, ad_group_id, during, start, end, margin, limit):
    """Keywords with quality score, spend and results."""
    out.emit(svc.report(ctx.client, "keywords", _cid(ctx, cid), during, start, end,
                        campaign_id=campaign_id, ad_group_id=ad_group_id, margin=margin,
                        limit=limit))


def _read_keywords(keywords, file):
    kws = list(keywords)
    if file:
        with open(file, encoding="utf-8") as fh:
            kws += [ln.strip() for ln in fh if ln.strip() and not ln.startswith("#")]
    return kws


@keyword.command("add")
@click.argument("ad_group_id")
@click.argument("keywords", nargs=-1)
@click.option("--file", "-f", type=click.Path(exists=True), help="One keyword per line.")
@click.option("--match", type=MATCH_CHOICE, default="PHRASE", show_default=True,
              help="Default match; [exact] and \"phrase\" syntax override it.")
@click.option("--cpc", type=float, default=None)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def keyword_add(ctx, ad_group_id, keywords, file, match, cpc, cid, apply):
    """Add keywords to an ad group."""
    out.emit(svc.add_keywords(ctx.client, ad_group_id, _read_keywords(keywords, file),
                              match.upper(), cpc, _cid(ctx, cid), apply))


@keyword.command("negative")
@click.argument("keywords", nargs=-1)
@click.option("--campaign-id", default=None)
@click.option("--ad-group-id", default=None)
@click.option("--file", "-f", type=click.Path(exists=True))
@click.option("--match", type=MATCH_CHOICE, default="PHRASE", show_default=True)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def keyword_negative(ctx, keywords, campaign_id, ad_group_id, file, match, cid, apply):
    """Add negative keywords at campaign or ad-group level."""
    out.emit(svc.add_negative_keywords(ctx.client, _read_keywords(keywords, file),
                                       campaign_id, ad_group_id, match.upper(),
                                       _cid(ctx, cid), apply))


@keyword.command("status")
@click.argument("ad_group_id")
@click.argument("criterion_id")
@click.argument("status", type=STATUS_CHOICE)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def keyword_status(ctx, ad_group_id, criterion_id, status, cid, apply):
    """Pause / enable / remove one keyword."""
    out.emit(svc.set_keyword_status(ctx.client, ad_group_id, criterion_id, status,
                                    _cid(ctx, cid), apply))


# ── ads ────────────────────────────────────────────────────────────────
@cli.group()
def ad():
    """Ads: list, responsive search ads, status."""


@ad.command("list")
@click.option("--customer-id", "-c", "cid", default=None)
@click.option("--campaign-id", default=None)
@click.option("--ad-group-id", default=None)
@date_options
@margin_option
@pass_ctx
@handle_errors
def ad_list(ctx, cid, campaign_id, ad_group_id, during, start, end, margin):
    """Ads with approval status and performance."""
    out.emit(svc.report(ctx.client, "ads", _cid(ctx, cid), during, start, end,
                        campaign_id=campaign_id, ad_group_id=ad_group_id, margin=margin))


@ad.command("create-rsa")
@click.option("--ad-group-id", required=True)
@click.option("--final-url", required=True)
@click.option("--headline", "-H", "headlines", multiple=True, required=True,
              help="Repeat 3-15 times, ≤30 chars each.")
@click.option("--description", "-D", "descriptions", multiple=True, required=True,
              help="Repeat 2-4 times, ≤90 chars each.")
@click.option("--path1", default=None)
@click.option("--path2", default=None)
@click.option("--status", type=click.Choice(["PAUSED", "ENABLED"], case_sensitive=False),
              default="PAUSED", show_default=True)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def ad_create_rsa(ctx, ad_group_id, final_url, headlines, descriptions, path1, path2,
                  status, cid, apply):
    """Create a responsive search ad (PAUSED by default)."""
    out.emit(svc.create_rsa(ctx.client, ad_group_id, final_url, list(headlines),
                            list(descriptions), path1, path2, status.upper(),
                            _cid(ctx, cid), apply))


@ad.command("status")
@click.argument("ad_group_id")
@click.argument("ad_id")
@click.argument("status", type=STATUS_CHOICE)
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def ad_status(ctx, ad_group_id, ad_id, status, cid, apply):
    """Pause / enable / remove an ad."""
    out.emit(svc.set_ad_status(ctx.client, ad_group_id, ad_id, status, _cid(ctx, cid), apply))


# ── budget / raw mutate ────────────────────────────────────────────────
@cli.command("budgets")
@click.option("--customer-id", "-c", "cid", default=None)
@pass_ctx
@handle_errors
def budgets_cmd(ctx, cid):
    """List enabled campaign budgets."""
    out.emit(svc.budgets(ctx.client, _cid(ctx, cid)))


@cli.command("mutate")
@click.option("--file", "-f", "file", type=click.Path(exists=True), required=True,
              help="JSON list of mutateOperations (REST camelCase).")
@click.option("--customer-id", "-c", "cid", default=None)
@apply_option
@pass_ctx
@handle_errors
def mutate_cmd(ctx, file, cid, apply):
    """Send raw GoogleAdsService.Mutate operations (escape hatch)."""
    with open(file, encoding="utf-8") as fh:
        operations = json.load(fh)
    out.emit(svc.mutate_raw(ctx.client, operations, _cid(ctx, cid), apply))


# ── MCP ────────────────────────────────────────────────────────────────
@cli.group()
def mcp():
    """Run as an MCP server (read + guarded write tools)."""


@mcp.command("serve")
@click.option("--transport", type=click.Choice(["stdio", "streamable-http", "sse"]),
              default="stdio", show_default=True)
@click.option("--read-only", is_flag=True, help="Register read tools only.")
@pass_ctx
def mcp_serve(ctx, transport, read_only):
    """Start the MCP server (stdio by default, for Claude Code / Desktop)."""
    from cli_anything.google_ads.mcp_server import run
    run(transport=transport, read_only=read_only, config_path=ctx.config_path,
        customer_id=ctx.customer_id)


@mcp.command("tools")
@click.option("--read-only", is_flag=True)
def mcp_tools(read_only):
    """List the MCP tools this server exposes."""
    from cli_anything.google_ads.mcp_server import tool_catalog
    out.emit(tool_catalog(read_only))


# ── REPL ───────────────────────────────────────────────────────────────
@cli.command(hidden=True)
@click.pass_context
def repl(ctx):
    """Interactive REPL."""
    from cli_anything.google_ads.utils.repl_skin import ReplSkin

    skin = ReplSkin("google_ads", version=__version__)
    skin.print_banner()
    session = skin.create_prompt_session()
    state: Ctx = ctx.obj
    while True:
        try:
            line = skin.get_input(session, project_name=state.customer_id or "no-customer")
        except (KeyboardInterrupt, EOFError):
            skin.print_goodbye()
            return
        line = (line or "").strip()
        if not line:
            continue
        if line in ("quit", "exit", "q"):
            skin.print_goodbye()
            return
        if line in ("help", "?"):
            skin.help({n: (c.help or "").split("\n")[0]
                       for n, c in cli.commands.items() if not c.hidden})
            continue
        try:
            cli.main(args=shlex.split(line), obj=state, standalone_mode=False)
        except SystemExit:
            pass
        except click.ClickException as e:
            skin.error(e.format_message())
        except Exception as e:  # noqa: BLE001
            skin.error(str(e))


def main() -> None:
    cli(prog_name="cli-anything-google-ads")


if __name__ == "__main__":
    main()
