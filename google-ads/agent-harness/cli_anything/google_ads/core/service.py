"""High-level read/write actions shared by the Click CLI and the MCP server.

Every function takes a ``GoogleAdsClient`` and returns plain JSON-able dicts.
Write actions default to ``apply=False`` → the request is sent with
``validateOnly=true``: Google validates it fully but changes nothing.
"""

from __future__ import annotations

from typing import Any

from cli_anything.google_ads.core import operations as ops
from cli_anything.google_ads.core import queries as q
from cli_anything.google_ads.core.client import GoogleAdsClient

REPORTS = ("campaigns", "ad_groups", "keywords", "search_terms", "ads", "daily")


# ── read ───────────────────────────────────────────────────────────────
def list_accounts(client: GoogleAdsClient, details: bool = False) -> list[dict]:
    ids = client.list_accessible_customers()
    if not details:
        return [{"customer_id": i} for i in ids]
    out = []
    for cid in ids:
        try:
            out.append(account_info(client, cid))
        except Exception as e:  # noqa: BLE001 — some accessible ids are not readable
            out.append({"customer_id": cid, "error": str(e)})
    return out


def account_info(client: GoogleAdsClient, customer_id: str | None = None) -> dict:
    rows = client.search(q.q_account(), customer_id)
    f = q.flatten(rows[0]) if rows else {}
    return {
        "customer_id": f.get("customer.id"),
        "name": f.get("customer.descriptive_name"),
        "currency": f.get("customer.currency_code"),
        "time_zone": f.get("customer.time_zone"),
        "manager": f.get("customer.manager", False),
        "test_account": f.get("customer.test_account", False),
        "auto_tagging": f.get("customer.auto_tagging_enabled", False),
    }


def child_accounts(client: GoogleAdsClient, customer_id: str | None = None) -> list[dict]:
    rows = client.search(q.q_child_accounts(), customer_id)
    return [{
        "customer_id": f.get("customer_client.id"),
        "name": f.get("customer_client.descriptive_name"),
        "currency": f.get("customer_client.currency_code"),
        "manager": f.get("customer_client.manager", False),
        "status": f.get("customer_client.status"),
        "level": f.get("customer_client.level"),
    } for f in map(q.flatten, rows)]


def report(client: GoogleAdsClient, kind: str, customer_id: str | None = None,
           during: str | None = None, start: str | None = None, end: str | None = None,
           status: str | None = None, include_removed: bool = False,
           campaign_id: str | None = None, ad_group_id: str | None = None,
           min_cost: float | None = None, margin: float | None = None,
           limit: int | None = None) -> dict:
    """Performance report with derived CTR/CPC/CPA/ROAS (+ profit if margin)."""
    if kind not in REPORTS:
        raise ValueError(f"report must be one of {REPORTS}")
    dr = dict(during=during, start=start, end=end)
    if kind == "campaigns":
        gaql = q.q_campaigns(**dr, status=status, include_removed=include_removed,
                             campaign_id=campaign_id)
    elif kind == "ad_groups":
        gaql = q.q_ad_groups(**dr, status=status, include_removed=include_removed,
                             campaign_id=campaign_id)
    elif kind == "keywords":
        gaql = q.q_keywords(**dr, status=status, include_removed=include_removed,
                            campaign_id=campaign_id, ad_group_id=ad_group_id)
    elif kind == "search_terms":
        gaql = q.q_search_terms(**dr, campaign_id=campaign_id, min_cost=min_cost)
    elif kind == "ads":
        gaql = q.q_ads(**dr, status=status, include_removed=include_removed,
                       campaign_id=campaign_id, ad_group_id=ad_group_id)
    else:
        gaql = q.q_daily(**dr, campaign_id=campaign_id)
    rows = client.search(gaql, customer_id, limit=limit)
    records = q.shape(rows, kind, margin)
    return {
        "customer_id": client.resolve_customer(customer_id),
        "report": kind,
        "date_range": q.date_clause(during, start, end),
        "margin": margin,
        "rows": records,
        "totals": q.totals(records, margin),
        "query": gaql,
    }


def run_gaql(client: GoogleAdsClient, query: str, customer_id: str | None = None,
             limit: int | None = None, raw: bool = False) -> dict:
    gaql = q.assert_gaql(query)
    rows = client.search(gaql, customer_id, limit=limit)
    return {"customer_id": client.resolve_customer(customer_id), "query": gaql,
            "count": len(rows), "rows": rows if raw else [q.flatten(r) for r in rows]}


def budgets(client: GoogleAdsClient, customer_id: str | None = None) -> list[dict]:
    rows = client.search(q.q_budgets(), customer_id)
    return [{
        "id": f.get("campaign_budget.id"),
        "name": f.get("campaign_budget.name"),
        "daily_amount": q.from_micros(f.get("campaign_budget.amount_micros")),
        "delivery": f.get("campaign_budget.delivery_method"),
        "shared": f.get("campaign_budget.explicitly_shared", False),
        "campaigns_using": f.get("campaign_budget.reference_count"),
        "resource_name": f.get("campaign_budget.resource_name"),
    } for f in map(q.flatten, rows)]


# ── write ──────────────────────────────────────────────────────────────
def _send(client: GoogleAdsClient, customer_id: str | None, operations: list[dict],
          apply: bool, action: str, extra: dict | None = None) -> dict:
    res = client.mutate(operations, customer_id, validate_only=not apply)
    res["action"] = action
    res["mode"] = "APPLIED" if apply else "VALIDATED (dry run — rerun with apply to execute)"
    if extra:
        res.update(extra)
    return res


def preview(operations: list[dict], action: str) -> dict:
    """Offline preview (no network): what would be sent."""
    return {"action": action, "mode": "PREVIEW (not sent)", "operations": operations}


def set_campaign_status(client, campaign_id, status, customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    return _send(client, cid, ops.op_set_campaign_status(cid, campaign_id, status), apply,
                 f"campaign {campaign_id} -> {status.upper()}")


def set_ad_group_status(client, ad_group_id, status, customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    return _send(client, cid, ops.op_set_ad_group_status(cid, ad_group_id, status), apply,
                 f"ad group {ad_group_id} -> {status.upper()}")


def set_ad_status(client, ad_group_id, ad_id, status, customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    return _send(client, cid, ops.op_set_ad_status(cid, ad_group_id, ad_id, status), apply,
                 f"ad {ad_group_id}~{ad_id} -> {status.upper()}")


def set_keyword_status(client, ad_group_id, criterion_id, status, customer_id=None,
                       apply=False):
    cid = client.resolve_customer(customer_id)
    return _send(client, cid,
                 ops.op_set_keyword_status(cid, ad_group_id, criterion_id, status), apply,
                 f"keyword {ad_group_id}~{criterion_id} -> {status.upper()}")


def set_ad_group_cpc(client, ad_group_id, cpc, customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    return _send(client, cid, ops.op_set_ad_group_cpc(cid, ad_group_id, cpc), apply,
                 f"ad group {ad_group_id} max CPC -> {cpc}")


def set_campaign_budget(client, campaign_id, amount, customer_id=None, apply=False,
                        max_change_pct: float | None = 50.0):
    """Change a campaign's daily budget. Looks up the budget first.

    max_change_pct guards against fat-finger changes (default ±50%).
    Pass None to disable the guard.
    """
    cid = client.resolve_customer(customer_id)
    rows = client.search(q.q_campaign_budget_of(campaign_id), cid)
    if not rows:
        raise ValueError(f"campaign {campaign_id} not found in {cid}")
    f = q.flatten(rows[0])
    budget_rn = f.get("campaign_budget.resource_name")
    old = q.from_micros(f.get("campaign_budget.amount_micros"))
    new = round(float(amount), 2)
    if max_change_pct is not None and old > 0:
        change = abs(new - old) / old * 100
        if change > max_change_pct:
            raise ValueError(
                f"budget change {old} -> {new} is {change:.0f}% (> {max_change_pct:.0f}% guard). "
                "Pass max_change_pct=None / --force to override.")
    extra = {"budget_resource_name": budget_rn, "old_daily_budget": old,
             "new_daily_budget": new,
             "shared_budget": bool(f.get("campaign_budget.explicitly_shared"))}
    return _send(client, cid, ops.op_set_budget_amount(budget_rn, new), apply,
                 f"campaign {campaign_id} daily budget {old} -> {new}", extra)


def create_search_campaign(client, name, daily_budget, customer_id=None, apply=False,
                           **kwargs):
    cid = client.resolve_customer(customer_id)
    return _send(client, cid, ops.op_create_search_campaign(cid, name, daily_budget, **kwargs),
                 apply, f"create Search campaign {name!r} ({kwargs.get('status', 'PAUSED')})")


def create_ad_group(client, campaign_id, name, cpc=None, customer_id=None, apply=False,
                    status="ENABLED"):
    cid = client.resolve_customer(customer_id)
    return _send(client, cid, ops.op_create_ad_group(cid, campaign_id, name, cpc, status),
                 apply, f"create ad group {name!r} in campaign {campaign_id}")


def add_keywords(client, ad_group_id, keywords, match="PHRASE", cpc=None,
                 customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    o = ops.op_add_keywords(cid, ad_group_id, keywords, match, cpc)
    return _send(client, cid, o, apply, f"add {len(o)} keyword(s) to ad group {ad_group_id}")


def add_negative_keywords(client, keywords, campaign_id=None, ad_group_id=None,
                          match="PHRASE", customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    o = ops.op_add_negative_keywords(cid, keywords, campaign_id, ad_group_id, match)
    target = f"campaign {campaign_id}" if campaign_id else f"ad group {ad_group_id}"
    return _send(client, cid, o, apply, f"add {len(o)} negative keyword(s) to {target}")


def create_rsa(client, ad_group_id, final_url, headlines, descriptions, path1=None,
               path2=None, status="PAUSED", customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    o = ops.op_create_rsa(cid, ad_group_id, final_url, headlines, descriptions,
                          path1, path2, status)
    return _send(client, cid, o, apply, f"create RSA in ad group {ad_group_id} ({status})")


def mutate_raw(client, operations: Any, customer_id=None, apply=False):
    cid = client.resolve_customer(customer_id)
    o = ops.check_raw_operations(operations)
    return _send(client, cid, o, apply, f"raw mutate ({len(o)} operation(s))")

