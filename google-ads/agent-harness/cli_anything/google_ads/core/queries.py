"""GAQL query builders, row flattening and profit-first metric derivation."""

from __future__ import annotations

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

MICROS = 1_000_000

DATE_PRESETS = {
    "TODAY", "YESTERDAY", "LAST_7_DAYS", "LAST_14_DAYS", "LAST_30_DAYS",
    "LAST_BUSINESS_WEEK", "LAST_WEEK_SUN_SAT", "LAST_WEEK_MON_SUN",
    "THIS_WEEK_SUN_TODAY", "THIS_WEEK_MON_TODAY", "THIS_MONTH", "LAST_MONTH",
}

_METRICS = ("metrics.impressions, metrics.clicks, metrics.cost_micros, "
            "metrics.conversions, metrics.conversions_value")

_STATUS = {"ENABLED", "PAUSED", "REMOVED"}


# ── helpers ────────────────────────────────────────────────────────────
def to_micros(amount: float | str) -> int:
    """Currency units -> micros, rounded to the nearest 10,000 (1 cent)."""
    v = Decimal(str(amount))
    if v < 0:
        raise ValueError("amount must be >= 0")
    return int(v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) * 100) * 10_000


def from_micros(v: Any) -> float:
    return round(int(v or 0) / MICROS, 2)


def _quote(s: str) -> str:
    return "'" + str(s).replace("\\", "\\\\").replace("'", "\\'") + "'"


def date_clause(during: str | None = None, start: str | None = None,
                end: str | None = None) -> str:
    """Build a segments.date condition. Explicit start/end wins over preset."""
    if start or end:
        if not (start and end):
            raise ValueError("both --start and --end are required for a custom range")
        for d in (start, end):
            date.fromisoformat(d)  # raises ValueError if malformed
        if start > end:
            raise ValueError("--start must be on or before --end")
        return f"segments.date BETWEEN '{start}' AND '{end}'"
    preset = (during or "LAST_30_DAYS").upper()
    if preset not in DATE_PRESETS:
        raise ValueError(f"unknown date range {during!r}; use one of {sorted(DATE_PRESETS)}")
    return f"segments.date DURING {preset}"


def _where(*conds: str | None) -> str:
    c = [x for x in conds if x]
    return (" WHERE " + " AND ".join(c)) if c else ""


def _status_cond(field: str, status: str | None, include_removed: bool) -> str | None:
    if status:
        s = status.upper()
        if s not in _STATUS:
            raise ValueError(f"status must be one of {sorted(_STATUS)}")
        return f"{field} = '{s}'"
    return None if include_removed else f"{field} != 'REMOVED'"


def _id_cond(field: str, value: str | int | None) -> str | None:
    if value is None:
        return None
    v = str(value)
    if not v.isdigit():
        raise ValueError(f"{field} must be numeric, got {value!r}")
    return f"{field} = {v}"


# ── query builders ─────────────────────────────────────────────────────
def q_account() -> str:
    return ("SELECT customer.id, customer.descriptive_name, customer.currency_code, "
            "customer.time_zone, customer.manager, customer.test_account, "
            "customer.auto_tagging_enabled FROM customer")


def q_child_accounts() -> str:
    return ("SELECT customer_client.id, customer_client.descriptive_name, "
            "customer_client.currency_code, customer_client.manager, "
            "customer_client.status, customer_client.level FROM customer_client "
            "WHERE customer_client.level <= 1")


def q_campaigns(during=None, start=None, end=None, status=None,
                include_removed=False, campaign_id=None, order_by="metrics.cost_micros DESC") -> str:
    return (
        "SELECT campaign.id, campaign.name, campaign.status, "
        "campaign.advertising_channel_type, campaign.bidding_strategy_type, "
        "campaign_budget.amount_micros, campaign_budget.resource_name, " + _METRICS +
        " FROM campaign" +
        _where(date_clause(during, start, end),
               _status_cond("campaign.status", status, include_removed),
               _id_cond("campaign.id", campaign_id)) +
        (f" ORDER BY {order_by}" if order_by else ""))


def q_ad_groups(during=None, start=None, end=None, status=None,
                include_removed=False, campaign_id=None) -> str:
    return (
        "SELECT ad_group.id, ad_group.name, ad_group.status, ad_group.type, "
        "ad_group.cpc_bid_micros, campaign.id, campaign.name, " + _METRICS +
        " FROM ad_group" +
        _where(date_clause(during, start, end),
               _status_cond("ad_group.status", status, include_removed),
               _id_cond("campaign.id", campaign_id)) +
        " ORDER BY metrics.cost_micros DESC")


def q_keywords(during=None, start=None, end=None, status=None,
               include_removed=False, campaign_id=None, ad_group_id=None) -> str:
    return (
        "SELECT ad_group_criterion.criterion_id, ad_group_criterion.keyword.text, "
        "ad_group_criterion.keyword.match_type, ad_group_criterion.status, "
        "ad_group_criterion.quality_info.quality_score, ad_group.id, ad_group.name, "
        "campaign.id, campaign.name, " + _METRICS +
        " FROM keyword_view" +
        _where(date_clause(during, start, end),
               _status_cond("ad_group_criterion.status", status, include_removed),
               _id_cond("campaign.id", campaign_id),
               _id_cond("ad_group.id", ad_group_id)) +
        " ORDER BY metrics.cost_micros DESC")


def q_search_terms(during=None, start=None, end=None, campaign_id=None,
                   min_cost: float | None = None) -> str:
    return (
        "SELECT search_term_view.search_term, search_term_view.status, "
        "ad_group.id, ad_group.name, campaign.id, campaign.name, " + _METRICS +
        " FROM search_term_view" +
        _where(date_clause(during, start, end),
               _id_cond("campaign.id", campaign_id),
               f"metrics.cost_micros >= {to_micros(min_cost)}" if min_cost else None) +
        " ORDER BY metrics.cost_micros DESC")


def q_ads(during=None, start=None, end=None, status=None,
          include_removed=False, campaign_id=None, ad_group_id=None) -> str:
    return (
        "SELECT ad_group_ad.ad.id, ad_group_ad.ad.type, ad_group_ad.ad.final_urls, "
        "ad_group_ad.status, ad_group_ad.policy_summary.approval_status, "
        "ad_group.id, ad_group.name, campaign.id, campaign.name, " + _METRICS +
        " FROM ad_group_ad" +
        _where(date_clause(during, start, end),
               _status_cond("ad_group_ad.status", status, include_removed),
               _id_cond("campaign.id", campaign_id),
               _id_cond("ad_group.id", ad_group_id)) +
        " ORDER BY metrics.cost_micros DESC")


def q_budgets() -> str:
    return ("SELECT campaign_budget.id, campaign_budget.name, campaign_budget.amount_micros, "
            "campaign_budget.delivery_method, campaign_budget.explicitly_shared, "
            "campaign_budget.status, campaign_budget.reference_count FROM campaign_budget "
            "WHERE campaign_budget.status = 'ENABLED'")


def q_campaign_budget_of(campaign_id: str | int) -> str:
    return ("SELECT campaign.id, campaign.name, campaign_budget.resource_name, "
            "campaign_budget.amount_micros, campaign_budget.explicitly_shared "
            "FROM campaign" + _where(_id_cond("campaign.id", campaign_id)))


def q_daily(during=None, start=None, end=None, campaign_id=None) -> str:
    return ("SELECT segments.date, " + _METRICS + " FROM customer" if not campaign_id else
            "SELECT segments.date, campaign.id, " + _METRICS + " FROM campaign") + \
        _where(date_clause(during, start, end), _id_cond("campaign.id", campaign_id)) + \
        " ORDER BY segments.date"


_READONLY_RE = re.compile(r"^\s*SELECT\s", re.IGNORECASE)


def assert_gaql(query: str) -> str:
    """GAQL is read-only by design, but reject obvious non-queries early."""
    if not _READONLY_RE.match(query or ""):
        raise ValueError("GAQL query must start with SELECT")
    return query.strip()


# ── row shaping ────────────────────────────────────────────────────────
def _snake(s: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", s).lower()


def flatten(row: dict, prefix: str = "") -> dict:
    """{'campaign': {'name': 'x'}, 'metrics': {'costMicros': '5'}} ->
    {'campaign.name': 'x', 'metrics.cost_micros': '5'}"""
    out: dict[str, Any] = {}
    for k, v in row.items():
        if k == "resourceName" and prefix:
            key = f"{prefix}resource_name"
        else:
            key = f"{prefix}{_snake(k)}"
        if isinstance(v, dict):
            out.update(flatten(v, key + "."))
        else:
            out[key] = v
    return out


def derive(m: dict, margin: float | None = None) -> dict:
    """Profit-first metrics from flattened metrics.* fields.

    margin: gross margin as a fraction (0.35 = 35%). When given, adds
    break-even ROAS and gross profit after ad spend.
    """
    impressions = int(m.get("metrics.impressions") or 0)
    clicks = int(m.get("metrics.clicks") or 0)
    cost = from_micros(m.get("metrics.cost_micros"))
    conv = round(float(m.get("metrics.conversions") or 0), 2)
    value = round(float(m.get("metrics.conversions_value") or 0), 2)
    out = {
        "impressions": impressions,
        "clicks": clicks,
        "cost": cost,
        "conversions": conv,
        "conv_value": value,
        "ctr": round(clicks / impressions * 100, 2) if impressions else 0.0,
        "cpc": round(cost / clicks, 2) if clicks else 0.0,
        "cpa": round(cost / conv, 2) if conv else None,
        "roas": round(value / cost, 2) if cost else None,
    }
    if margin is not None:
        if not 0 < margin <= 1:
            raise ValueError("margin must be a fraction between 0 and 1 (e.g. 0.35)")
        be = round(1 / margin, 2)
        out["breakeven_roas"] = be
        out["gross_profit"] = round(value * margin - cost, 2)
        out["profitable"] = (out["roas"] or 0) >= be if cost else None
    return out


def shape(rows: list[dict], kind: str, margin: float | None = None) -> list[dict]:
    """Turn raw API rows into clean, agent-friendly records."""
    out = []
    for raw in rows:
        f = flatten(raw)
        rec: dict[str, Any]
        if kind == "campaigns":
            rec = {"id": f.get("campaign.id"), "name": f.get("campaign.name"),
                   "status": f.get("campaign.status"),
                   "channel": f.get("campaign.advertising_channel_type"),
                   "bidding": f.get("campaign.bidding_strategy_type"),
                   "daily_budget": from_micros(f.get("campaign_budget.amount_micros"))}
        elif kind == "ad_groups":
            rec = {"id": f.get("ad_group.id"), "name": f.get("ad_group.name"),
                   "status": f.get("ad_group.status"), "type": f.get("ad_group.type"),
                   "cpc_bid": from_micros(f.get("ad_group.cpc_bid_micros")),
                   "campaign_id": f.get("campaign.id"), "campaign": f.get("campaign.name")}
        elif kind == "keywords":
            rec = {"criterion_id": f.get("ad_group_criterion.criterion_id"),
                   "keyword": f.get("ad_group_criterion.keyword.text"),
                   "match": f.get("ad_group_criterion.keyword.match_type"),
                   "status": f.get("ad_group_criterion.status"),
                   "qs": f.get("ad_group_criterion.quality_info.quality_score"),
                   "ad_group_id": f.get("ad_group.id"), "ad_group": f.get("ad_group.name"),
                   "campaign": f.get("campaign.name")}
        elif kind == "search_terms":
            rec = {"search_term": f.get("search_term_view.search_term"),
                   "status": f.get("search_term_view.status"),
                   "ad_group_id": f.get("ad_group.id"), "ad_group": f.get("ad_group.name"),
                   "campaign_id": f.get("campaign.id"), "campaign": f.get("campaign.name")}
        elif kind == "ads":
            rec = {"ad_id": f.get("ad_group_ad.ad.id"), "type": f.get("ad_group_ad.ad.type"),
                   "status": f.get("ad_group_ad.status"),
                   "approval": f.get("ad_group_ad.policy_summary.approval_status"),
                   "final_urls": f.get("ad_group_ad.ad.final_urls"),
                   "ad_group_id": f.get("ad_group.id"), "ad_group": f.get("ad_group.name"),
                   "campaign": f.get("campaign.name")}
        elif kind == "daily":
            rec = {"date": f.get("segments.date")}
        else:
            out.append(f)
            continue
        if any(k.startswith("metrics.") for k in f):
            rec.update(derive(f, margin))
        out.append(rec)
    return out


def totals(records: list[dict], margin: float | None = None) -> dict:
    """Aggregate shaped records into an account-level summary."""
    agg = {"metrics.impressions": 0, "metrics.clicks": 0, "metrics.cost_micros": 0,
           "metrics.conversions": 0.0, "metrics.conversions_value": 0.0}
    for r in records:
        agg["metrics.impressions"] += r.get("impressions", 0)
        agg["metrics.clicks"] += r.get("clicks", 0)
        agg["metrics.cost_micros"] += int(round(r.get("cost", 0) * MICROS))
        agg["metrics.conversions"] += r.get("conversions", 0) or 0
        agg["metrics.conversions_value"] += r.get("conv_value", 0) or 0
    return derive(agg, margin)
