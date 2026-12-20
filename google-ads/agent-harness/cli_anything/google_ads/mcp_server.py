"""MCP server for the Google Ads harness (read + guarded write).

Start it with either:

    cli-anything-google-ads mcp serve            # stdio
    cli-anything-google-ads-mcp                  # same, dedicated entry point

Safety model (same as the CLI):
  * every write tool takes ``apply`` (default False) → Google validates the
    change with validateOnly=true and NOTHING changes;
  * new campaigns and ads are created PAUSED by default;
  * budget changes larger than ±50% are refused unless ``force=True``;
  * ``--read-only`` registers the read tools only.

Works with the ``mcp`` Python SDK v1 (FastMCP) and v2 (MCPServer).
"""

from __future__ import annotations

import functools
import json
from typing import Any, Callable

from cli_anything.google_ads import __version__
from cli_anything.google_ads.core import service as svc
from cli_anything.google_ads.core.client import (
    GoogleAdsAuthError, GoogleAdsClient, GoogleAdsError, load_config,
)

INSTRUCTIONS = """Google Ads read/write tools (REST API, profit-first reporting).
Workflow: list_accounts → account_info → report(kind=campaigns) → drill down
(ad_groups, keywords, search_terms, ads). Pass margin (e.g. 0.35) to get
break-even ROAS and gross profit: judge results on profit, not ROAS alone.
Writes: call once with apply=false (validation only, nothing changes), show the
user the planned change, and call again with apply=true only after they agree.
Money values are in the account currency (not micros). Customer ids: 10 digits."""

_state: dict[str, Any] = {"client": None, "config_path": None, "customer_id": None}


def _client() -> GoogleAdsClient:
    if _state["client"] is None:
        cfg = load_config(_state["config_path"])
        if _state["customer_id"]:
            cfg["customer_id"] = _state["customer_id"]
        _state["client"] = GoogleAdsClient.from_config(cfg)
    return _state["client"]


def _tool_error_class() -> type[Exception]:
    """The SDK's ToolError: its message reaches the model (others are hidden)."""
    for mod in ("mcp.server.mcpserver.exceptions", "mcp.server.fastmcp.exceptions"):
        try:
            return __import__(mod, fromlist=["ToolError"]).ToolError
        except ImportError:
            continue
    return RuntimeError


def _safe(fn: Callable) -> Callable:
    ToolError = _tool_error_class()

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except GoogleAdsError as e:
            raise ToolError(json.dumps({"google_ads_error": e.to_dict()},
                                       ensure_ascii=False)) from e
        except GoogleAdsAuthError as e:
            raise ToolError(f"auth: {e}") from e
        except ValueError as e:  # local validation: bad ids, RSA limits, budget guard
            raise ToolError(f"invalid request: {e}") from e
    return wrapper


# ── read tools ─────────────────────────────────────────────────────────
def list_accounts(details: bool = False) -> list[dict]:
    """List Google Ads customer ids these credentials can access.
    details=true also fetches name, currency and time zone for each."""
    return svc.list_accounts(_client(), details)


def account_info(customer_id: str | None = None) -> dict:
    """Account name, currency, time zone, manager flag, auto-tagging."""
    return svc.account_info(_client(), customer_id)


def child_accounts(customer_id: str | None = None) -> list[dict]:
    """Direct child accounts of a manager (MCC) account."""
    return svc.child_accounts(_client(), customer_id)


def report(kind: str = "campaigns", customer_id: str | None = None,
           during: str = "LAST_30_DAYS", start: str | None = None, end: str | None = None,
           status: str | None = None, campaign_id: str | None = None,
           ad_group_id: str | None = None, min_cost: float | None = None,
           margin: float | None = None, limit: int | None = 200) -> dict:
    """Performance report. kind: campaigns | ad_groups | keywords | search_terms | ads | daily.
    during: LAST_7_DAYS, LAST_30_DAYS, THIS_MONTH, LAST_MONTH, ... or start/end YYYY-MM-DD.
    Returns cost, conversions, conv_value, CTR, CPC, CPA, ROAS per row plus totals.
    margin (gross margin fraction, e.g. 0.35) adds breakeven_roas, gross_profit, profitable."""
    return svc.report(_client(), kind, customer_id, during, start, end, status, False,
                      campaign_id, ad_group_id, min_cost, margin, limit)


def run_gaql(query: str, customer_id: str | None = None, limit: int | None = 500) -> dict:
    """Run any read-only GAQL SELECT query; rows are flattened (resource.field keys).
    Money fields ending in _micros are millionths of the account currency."""
    return svc.run_gaql(_client(), query, customer_id, limit)


def list_budgets(customer_id: str | None = None) -> list[dict]:
    """Enabled campaign budgets with daily amount and how many campaigns share each."""
    return svc.budgets(_client(), customer_id)


# ── write tools (dry run unless apply=True) ────────────────────────────
def set_campaign_status(campaign_id: str, status: str, customer_id: str | None = None,
                        apply: bool = False) -> dict:
    """Set a campaign to ENABLED, PAUSED or REMOVED. apply=false only validates."""
    return svc.set_campaign_status(_client(), campaign_id, status, customer_id, apply)


def set_ad_group_status(ad_group_id: str, status: str, customer_id: str | None = None,
                        apply: bool = False) -> dict:
    """Set an ad group to ENABLED, PAUSED or REMOVED. apply=false only validates."""
    return svc.set_ad_group_status(_client(), ad_group_id, status, customer_id, apply)


def set_ad_status(ad_group_id: str, ad_id: str, status: str,
                  customer_id: str | None = None, apply: bool = False) -> dict:
    """Set an ad to ENABLED, PAUSED or REMOVED. apply=false only validates."""
    return svc.set_ad_status(_client(), ad_group_id, ad_id, status, customer_id, apply)


def set_keyword_status(ad_group_id: str, criterion_id: str, status: str,
                       customer_id: str | None = None, apply: bool = False) -> dict:
    """Set a keyword to ENABLED, PAUSED or REMOVED. apply=false only validates."""
    return svc.set_keyword_status(_client(), ad_group_id, criterion_id, status,
                                  customer_id, apply)


def set_campaign_budget(campaign_id: str, daily_amount: float,
                        customer_id: str | None = None, apply: bool = False,
                        force: bool = False) -> dict:
    """Change a campaign's daily budget (account currency). Changes over ±50% need
    force=true. Warns via shared_budget=true when other campaigns share the budget."""
    return svc.set_campaign_budget(_client(), campaign_id, daily_amount, customer_id,
                                   apply, None if force else 50.0)


def set_ad_group_cpc(ad_group_id: str, max_cpc: float, customer_id: str | None = None,
                     apply: bool = False) -> dict:
    """Set an ad group's default max CPC (manual CPC campaigns)."""
    return svc.set_ad_group_cpc(_client(), ad_group_id, max_cpc, customer_id, apply)


def create_search_campaign(name: str, daily_budget: float,
                           bidding: str = "MAXIMIZE_CONVERSIONS",
                           target_cpa: float | None = None,
                           target_roas: float | None = None, status: str = "PAUSED",
                           search_partners: bool = False, start_date: str | None = None,
                           end_date: str | None = None, customer_id: str | None = None,
                           apply: bool = False) -> dict:
    """Create a Search campaign with its own daily budget (created PAUSED by default).
    bidding: MANUAL_CPC | MAXIMIZE_CONVERSIONS | MAXIMIZE_CONVERSION_VALUE | TARGET_CPA |
    TARGET_ROAS | MAXIMIZE_CLICKS. target_roas 4.0 = 400%."""
    return svc.create_search_campaign(
        _client(), name, daily_budget, customer_id, apply, bidding=bidding,
        target_cpa=target_cpa, target_roas=target_roas, status=status,
        search_partners=search_partners, start_date=start_date, end_date=end_date)


def create_ad_group(campaign_id: str, name: str, cpc: float | None = None,
                    status: str = "ENABLED", customer_id: str | None = None,
                    apply: bool = False) -> dict:
    """Create a standard Search ad group inside a campaign."""
    return svc.create_ad_group(_client(), campaign_id, name, cpc, customer_id, apply, status)


def add_keywords(ad_group_id: str, keywords: list[str], match: str = "PHRASE",
                 cpc: float | None = None, customer_id: str | None = None,
                 apply: bool = False) -> dict:
    """Add keywords to an ad group. Syntax per keyword: [exact], "phrase", text:BROAD,
    or plain text (uses match)."""
    return svc.add_keywords(_client(), ad_group_id, keywords, match, cpc, customer_id, apply)


def add_negative_keywords(keywords: list[str], campaign_id: str | None = None,
                          ad_group_id: str | None = None, match: str = "PHRASE",
                          customer_id: str | None = None, apply: bool = False) -> dict:
    """Add negative keywords to ONE campaign or ONE ad group (give exactly one id)."""
    return svc.add_negative_keywords(_client(), keywords, campaign_id, ad_group_id, match,
                                     customer_id, apply)


def create_responsive_search_ad(ad_group_id: str, final_url: str, headlines: list[str],
                                descriptions: list[str], path1: str | None = None,
                                path2: str | None = None, status: str = "PAUSED",
                                customer_id: str | None = None, apply: bool = False) -> dict:
    """Create an RSA: 3-15 headlines (≤30 chars), 2-4 descriptions (≤90 chars),
    optional display paths (≤15 chars). Created PAUSED by default."""
    return svc.create_rsa(_client(), ad_group_id, final_url, headlines, descriptions,
                          path1, path2, status, customer_id, apply)


def mutate(operations: list[dict], customer_id: str | None = None,
           apply: bool = False) -> dict:
    """Escape hatch: raw GoogleAdsService.Mutate operations in REST JSON (camelCase),
    e.g. [{"campaignOperation": {"update": {...}, "updateMask": "status"}}]."""
    return svc.mutate_raw(_client(), operations, customer_id, apply)


READ_TOOLS = [list_accounts, account_info, child_accounts, report, run_gaql, list_budgets]
WRITE_TOOLS = [set_campaign_status, set_ad_group_status, set_ad_status, set_keyword_status,
               set_campaign_budget, set_ad_group_cpc, create_search_campaign,
               create_ad_group, add_keywords, add_negative_keywords,
               create_responsive_search_ad, mutate]


def tool_catalog(read_only: bool = False) -> list[dict]:
    tools = READ_TOOLS + ([] if read_only else WRITE_TOOLS)
    return [{"name": t.__name__, "kind": "read" if t in READ_TOOLS else "write",
             "description": (t.__doc__ or "").split("\n")[0]} for t in tools]


def _server_class():
    try:  # mcp >= 2
        from mcp.server.mcpserver import MCPServer
        return MCPServer
    except ImportError:
        try:  # mcp 1.x
            from mcp.server.fastmcp import FastMCP
            return FastMCP
        except ImportError as e:
            raise RuntimeError(
                "The MCP server needs the 'mcp' package: "
                "pip install 'cli-anything-google-ads[mcp]'") from e


def build_server(read_only: bool = False):
    Server = _server_class()
    server = Server(name="google-ads", instructions=INSTRUCTIONS)
    try:
        from mcp.types import ToolAnnotations
    except ImportError:  # pragma: no cover
        ToolAnnotations = None  # type: ignore[assignment]
    for fn in READ_TOOLS + ([] if read_only else WRITE_TOOLS):
        is_read = fn in READ_TOOLS
        kw: dict[str, Any] = {"name": fn.__name__, "description": fn.__doc__}
        if ToolAnnotations is not None:
            kw["annotations"] = ToolAnnotations(
                readOnlyHint=is_read,
                destructiveHint=not is_read,
                idempotentHint=is_read,
                openWorldHint=True,
            )
        server.tool(**kw)(_safe(fn))
    return server


def run(transport: str = "stdio", read_only: bool = False,
        config_path: str | None = None, customer_id: str | None = None) -> None:
    _state.update(config_path=config_path, customer_id=customer_id, client=None)
    build_server(read_only).run(transport=transport)


def main() -> None:
    import argparse
    p = argparse.ArgumentParser(prog="cli-anything-google-ads-mcp",
                                description=f"Google Ads MCP server v{__version__}")
    p.add_argument("--transport", default="stdio",
                   choices=["stdio", "streamable-http", "sse"])
    p.add_argument("--read-only", action="store_true")
    p.add_argument("--config", default=None)
    p.add_argument("--customer-id", default=None)
    a = p.parse_args()
    run(a.transport, a.read_only, a.config, a.customer_id)


if __name__ == "__main__":
    main()
