"""Builders for GoogleAdsService.Mutate operations (REST JSON, camelCase).

Every builder is pure: it returns a list of ``mutateOperations`` entries
and never talks to the network. The client sends them with
``validateOnly=true`` unless the caller explicitly applies.
"""

from __future__ import annotations

from typing import Iterable

from cli_anything.google_ads.core.client import normalize_customer_id
from cli_anything.google_ads.core.queries import to_micros

STATUSES = ("ENABLED", "PAUSED", "REMOVED")
MATCH_TYPES = ("EXACT", "PHRASE", "BROAD")
BIDDING = ("MANUAL_CPC", "MAXIMIZE_CONVERSIONS", "MAXIMIZE_CONVERSION_VALUE",
           "TARGET_CPA", "TARGET_ROAS", "MAXIMIZE_CLICKS")

HEADLINE_MAX, DESCRIPTION_MAX, PATH_MAX = 30, 90, 15


# ── resource names ─────────────────────────────────────────────────────
def _num(v, what: str) -> str:
    s = str(v).strip()
    if not s.lstrip("-").isdigit():
        raise ValueError(f"{what} must be numeric, got {v!r}")
    return s


def rn_campaign(cid, campaign_id) -> str:
    return f"customers/{normalize_customer_id(cid)}/campaigns/{_num(campaign_id, 'campaign id')}"


def rn_ad_group(cid, ad_group_id) -> str:
    return f"customers/{normalize_customer_id(cid)}/adGroups/{_num(ad_group_id, 'ad group id')}"


def rn_budget(cid, budget_id) -> str:
    return f"customers/{normalize_customer_id(cid)}/campaignBudgets/{_num(budget_id, 'budget id')}"


def rn_ad_group_ad(cid, ad_group_id, ad_id) -> str:
    return (f"customers/{normalize_customer_id(cid)}/adGroupAds/"
            f"{_num(ad_group_id, 'ad group id')}~{_num(ad_id, 'ad id')}")


def rn_ad_group_criterion(cid, ad_group_id, criterion_id) -> str:
    return (f"customers/{normalize_customer_id(cid)}/adGroupCriteria/"
            f"{_num(ad_group_id, 'ad group id')}~{_num(criterion_id, 'criterion id')}")


def _status(s: str) -> str:
    s = (s or "").upper()
    if s not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}")
    return s


def _match(m: str) -> str:
    m = (m or "").upper()
    if m not in MATCH_TYPES:
        raise ValueError(f"match type must be one of {MATCH_TYPES}")
    return m


# ── status / bid / budget updates ──────────────────────────────────────
def op_set_campaign_status(cid, campaign_id, status) -> list[dict]:
    st = _status(status)
    if st == "REMOVED":
        return [{"campaignOperation": {"remove": rn_campaign(cid, campaign_id)}}]
    return [{"campaignOperation": {
        "update": {"resourceName": rn_campaign(cid, campaign_id), "status": st},
        "updateMask": "status"}}]


def op_set_ad_group_status(cid, ad_group_id, status) -> list[dict]:
    st = _status(status)
    if st == "REMOVED":
        return [{"adGroupOperation": {"remove": rn_ad_group(cid, ad_group_id)}}]
    return [{"adGroupOperation": {
        "update": {"resourceName": rn_ad_group(cid, ad_group_id), "status": st},
        "updateMask": "status"}}]


def op_set_ad_status(cid, ad_group_id, ad_id, status) -> list[dict]:
    st = _status(status)
    rn = rn_ad_group_ad(cid, ad_group_id, ad_id)
    if st == "REMOVED":
        return [{"adGroupAdOperation": {"remove": rn}}]
    return [{"adGroupAdOperation": {"update": {"resourceName": rn, "status": st},
                                    "updateMask": "status"}}]


def op_set_keyword_status(cid, ad_group_id, criterion_id, status) -> list[dict]:
    st = _status(status)
    rn = rn_ad_group_criterion(cid, ad_group_id, criterion_id)
    if st == "REMOVED":
        return [{"adGroupCriterionOperation": {"remove": rn}}]
    return [{"adGroupCriterionOperation": {"update": {"resourceName": rn, "status": st},
                                           "updateMask": "status"}}]


def op_set_ad_group_cpc(cid, ad_group_id, cpc: float) -> list[dict]:
    return [{"adGroupOperation": {
        "update": {"resourceName": rn_ad_group(cid, ad_group_id),
                   "cpcBidMicros": str(to_micros(cpc))},
        "updateMask": "cpcBidMicros"}}]


def op_set_budget_amount(budget_resource_name: str, amount: float) -> list[dict]:
    if not budget_resource_name.startswith("customers/"):
        raise ValueError("budget resource name must look like customers/<id>/campaignBudgets/<id>")
    micros = to_micros(amount)
    if micros <= 0:
        raise ValueError("budget amount must be > 0")
    return [{"campaignBudgetOperation": {
        "update": {"resourceName": budget_resource_name, "amountMicros": str(micros)},
        "updateMask": "amountMicros"}}]


# ── creation ───────────────────────────────────────────────────────────
def op_create_search_campaign(cid, name: str, daily_budget: float,
                              bidding: str = "MAXIMIZE_CONVERSIONS",
                              target_cpa: float | None = None,
                              target_roas: float | None = None,
                              status: str = "PAUSED",
                              search_partners: bool = False,
                              start_date: str | None = None,
                              end_date: str | None = None) -> list[dict]:
    """Budget + Search campaign in one atomic request via temporary IDs.

    Created PAUSED by default so nothing spends until a human enables it.
    """
    c = normalize_customer_id(cid)
    if not name or not name.strip():
        raise ValueError("campaign name is required")
    if to_micros(daily_budget) <= 0:
        raise ValueError("daily budget must be > 0")
    bidding = bidding.upper()
    if bidding not in BIDDING:
        raise ValueError(f"bidding must be one of {BIDDING}")
    st = _status(status)
    if st == "REMOVED":
        raise ValueError("cannot create a campaign as REMOVED")

    budget_rn = f"customers/{c}/campaignBudgets/-1"
    campaign_rn = f"customers/{c}/campaigns/-2"
    campaign: dict = {
        "resourceName": campaign_rn,
        "name": name.strip(),
        "status": st,
        "advertisingChannelType": "SEARCH",
        "campaignBudget": budget_rn,
        "networkSettings": {
            "targetGoogleSearch": True,
            "targetSearchNetwork": bool(search_partners),
            "targetContentNetwork": False,
            "targetPartnerSearchNetwork": False,
        },
        "containsEuPoliticalAdvertising": "DOES_NOT_CONTAIN_EU_POLITICAL_ADVERTISING",
    }
    if bidding == "MANUAL_CPC":
        campaign["manualCpc"] = {}
    elif bidding == "MAXIMIZE_CONVERSIONS":
        campaign["maximizeConversions"] = (
            {"targetCpaMicros": str(to_micros(target_cpa))} if target_cpa else {})
    elif bidding == "TARGET_CPA":
        if not target_cpa:
            raise ValueError("TARGET_CPA bidding needs --target-cpa")
        campaign["maximizeConversions"] = {"targetCpaMicros": str(to_micros(target_cpa))}
    elif bidding == "MAXIMIZE_CONVERSION_VALUE":
        campaign["maximizeConversionValue"] = (
            {"targetRoas": float(target_roas)} if target_roas else {})
    elif bidding == "TARGET_ROAS":
        if not target_roas:
            raise ValueError("TARGET_ROAS bidding needs --target-roas (e.g. 4.0 = 400%)")
        campaign["maximizeConversionValue"] = {"targetRoas": float(target_roas)}
    elif bidding == "MAXIMIZE_CLICKS":
        campaign["targetSpend"] = {}
    if start_date:
        campaign["startDate"] = start_date
    if end_date:
        campaign["endDate"] = end_date

    return [
        {"campaignBudgetOperation": {"create": {
            "resourceName": budget_rn,
            "name": f"{name.strip()} budget",
            "amountMicros": str(to_micros(daily_budget)),
            "deliveryMethod": "STANDARD",
            "explicitlyShared": False,
        }}},
        {"campaignOperation": {"create": campaign}},
    ]


def op_create_ad_group(cid, campaign_id, name: str, cpc: float | None = None,
                       status: str = "ENABLED") -> list[dict]:
    if not name or not name.strip():
        raise ValueError("ad group name is required")
    ag: dict = {"campaign": rn_campaign(cid, campaign_id), "name": name.strip(),
                "status": _status(status), "type": "SEARCH_STANDARD"}
    if cpc:
        ag["cpcBidMicros"] = str(to_micros(cpc))
    return [{"adGroupOperation": {"create": ag}}]


def parse_keyword(spec: str, default_match: str = "PHRASE") -> tuple[str, str]:
    """'[running shoes]' -> EXACT, '"running shoes"' -> PHRASE,
    'running shoes' -> default, 'running shoes:BROAD' -> BROAD."""
    s = spec.strip()
    if s.startswith("[") and s.endswith("]"):
        return s[1:-1].strip(), "EXACT"
    if len(s) > 1 and s[0] == s[-1] == '"':
        return s[1:-1].strip(), "PHRASE"
    if ":" in s:
        text, m = s.rsplit(":", 1)
        if m.upper() in MATCH_TYPES:
            return text.strip(), m.upper()
    return s, _match(default_match)


def _clean_keywords(keywords: Iterable[str], default_match: str) -> list[tuple[str, str]]:
    out, seen = [], set()
    for k in keywords:
        if not k or not k.strip():
            continue
        text, match = parse_keyword(k, default_match)
        if len(text) > 80:
            raise ValueError(f"keyword too long (>80 chars): {text!r}")
        if len(text.split()) > 10:
            raise ValueError(f"keyword has more than 10 words: {text!r}")
        key = (text.lower(), match)
        if key not in seen:
            seen.add(key)
            out.append((text, match))
    if not out:
        raise ValueError("no keywords given")
    return out


def op_add_keywords(cid, ad_group_id, keywords: Iterable[str],
                    default_match: str = "PHRASE", cpc: float | None = None) -> list[dict]:
    ops = []
    for text, match in _clean_keywords(keywords, default_match):
        crit: dict = {"adGroup": rn_ad_group(cid, ad_group_id), "status": "ENABLED",
                      "keyword": {"text": text, "matchType": match}}
        if cpc:
            crit["cpcBidMicros"] = str(to_micros(cpc))
        ops.append({"adGroupCriterionOperation": {"create": crit}})
    return ops


def op_add_negative_keywords(cid, keywords: Iterable[str], campaign_id=None,
                             ad_group_id=None, default_match: str = "PHRASE") -> list[dict]:
    if bool(campaign_id) == bool(ad_group_id):
        raise ValueError("give exactly one of campaign id or ad group id for negatives")
    ops = []
    for text, match in _clean_keywords(keywords, default_match):
        kw = {"text": text, "matchType": match}
        if campaign_id:
            ops.append({"campaignCriterionOperation": {"create": {
                "campaign": rn_campaign(cid, campaign_id), "negative": True, "keyword": kw}}})
        else:
            ops.append({"adGroupCriterionOperation": {"create": {
                "adGroup": rn_ad_group(cid, ad_group_id), "negative": True, "keyword": kw}}})
    return ops


def validate_rsa(headlines: list[str], descriptions: list[str],
                 path1: str | None = None, path2: str | None = None) -> list[str]:
    """Return a list of problems (empty = valid)."""
    problems = []
    h = [x.strip() for x in headlines if x and x.strip()]
    d = [x.strip() for x in descriptions if x and x.strip()]
    if not 3 <= len(h) <= 15:
        problems.append(f"need 3-15 headlines, got {len(h)}")
    if not 2 <= len(d) <= 4:
        problems.append(f"need 2-4 descriptions, got {len(d)}")
    for x in h:
        if len(x) > HEADLINE_MAX:
            problems.append(f"headline over {HEADLINE_MAX} chars ({len(x)}): {x!r}")
    for x in d:
        if len(x) > DESCRIPTION_MAX:
            problems.append(f"description over {DESCRIPTION_MAX} chars ({len(x)}): {x!r}")
    if len({x.lower() for x in h}) != len(h):
        problems.append("duplicate headlines")
    for p, label in ((path1, "path1"), (path2, "path2")):
        if p and len(p) > PATH_MAX:
            problems.append(f"{label} over {PATH_MAX} chars: {p!r}")
    if path2 and not path1:
        problems.append("path2 requires path1")
    return problems


def op_create_rsa(cid, ad_group_id, final_url: str, headlines: list[str],
                  descriptions: list[str], path1: str | None = None,
                  path2: str | None = None, status: str = "PAUSED") -> list[dict]:
    problems = validate_rsa(headlines, descriptions, path1, path2)
    if not final_url.startswith(("http://", "https://")):
        problems.append("final URL must start with http:// or https://")
    if problems:
        raise ValueError("; ".join(problems))
    rsa: dict = {"headlines": [{"text": x.strip()} for x in headlines if x.strip()],
                 "descriptions": [{"text": x.strip()} for x in descriptions if x.strip()]}
    if path1:
        rsa["path1"] = path1
    if path2:
        rsa["path2"] = path2
    return [{"adGroupAdOperation": {"create": {
        "adGroup": rn_ad_group(cid, ad_group_id),
        "status": _status(status),
        "ad": {"finalUrls": [final_url], "responsiveSearchAd": rsa},
    }}}]


def check_raw_operations(ops) -> list[dict]:
    """Sanity-check a user-supplied mutateOperations list."""
    if isinstance(ops, dict) and "mutateOperations" in ops:
        ops = ops["mutateOperations"]
    if not isinstance(ops, list) or not ops:
        raise ValueError("expected a non-empty JSON list of mutate operations")
    for i, op in enumerate(ops):
        if not isinstance(op, dict) or len(op) != 1:
            raise ValueError(f"operation {i}: must be an object with exactly one key")
        key = next(iter(op))
        if not key.endswith("Operation"):
            raise ValueError(f"operation {i}: unknown key {key!r}")
    return ops
