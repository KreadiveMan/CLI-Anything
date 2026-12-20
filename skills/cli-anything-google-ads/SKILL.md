---
name: "cli-anything-google-ads"
description: "Read and write Google Ads accounts through the Google Ads API (REST, v26), from a CLI or an MCP server. Covers accounts, campaigns, ad groups, keywords, search terms, ads, budgets and raw GAQL, with profit-first reports (CPA, ROAS, break-even ROAS, gross profit). Writes are guarded: pause/enable/remove, budgets, CPC bids, new Search campaigns, ad groups, keywords, negatives and responsive search ads are validated only (dry run) unless --apply / apply=true. Use when the user wants to audit, report on, or change Google Ads campaigns."
---

# cli-anything-google-ads

An agent-native CLI and MCP server for the **Google Ads API** (REST, default `v26`).
It calls the real API, `https://googleads.googleapis.com`, with no Google client
library: you sign in with your Google account once (OAuth2) and it keeps the refresh token.

## Prerequisites: sign in with Google

```bash
pip install "cli-anything-google-ads[mcp]"   # or: cd google-ads/agent-harness && pip install -e ".[mcp]"
cli-anything-google-ads auth login --client-secrets client_secret.json
```

`auth login` opens the browser to Google's consent screen (scope `adwords`, PKCE,
offline access) and catches the redirect on `127.0.0.1`. It saves the refresh token to
`~/.config/cli-anything/google-ads.json` with mode 0600, lists the accounts you can
reach, and sets the default account if there is only one. On a machine without a
browser, add `--manual` and paste the redirected URL back.

**Agents and cloud sessions** (the CLI runs on a remote box, the browser on the user's
device) use the two-step flow:

```bash
cli-anything-google-ads --json auth login --client-secrets client_secret.json --start
#   → give the user sign_in_url. They approve, and their browser ends on a
#     http://127.0.0.1:8765/?state=…&code=… page that does not load. They send you that address.
cli-anything-google-ads --json auth login --finish "<that address>"
```

The PKCE verifier waits in `<config>.pending` (0600) between the two steps. The code
expires after a few minutes, so finish promptly. `auth logout` revokes the
token at Google and deletes it locally.

One-time setup of `client_secret.json`, your own OAuth client in Google Cloud Console:
1. Create a project and enable **Google Ads API**, then apply for Explorer access (see below).
2. OAuth consent screen: user type External, then add your own Gmail as a test user.
3. Credentials → Create OAuth client ID → **Desktop app** → download the JSON.
4. Set the consent screen's publishing status to **In production**. While it stays in
   *Testing*, Google expires refresh tokens after 7 days. For personal use the app can
   stay unverified: on the warning screen, click Advanced → continue.

Access: no developer token and no manager (MCC) account are needed. Google sunset
developer tokens on 2026-09-09, and the access level now belongs to the Google Cloud
project that owns your OAuth client. Enabling the API grants **Test** access, which
reaches test accounts only (15,000 operations/day). For your real accounts, apply for
**Explorer** in Cloud Console → Google Ads API → Overview → Upgrade access level. Review
is automated and usually approved; the limit is 2,880 operations/day on production
accounts. Basic gives 15,000/day and Standard is unlimited.

Environment variables still work and override the file: `GOOGLE_ADS_CLIENT_ID`,
`GOOGLE_ADS_CLIENT_SECRET`, `GOOGLE_ADS_REFRESH_TOKEN`,
`GOOGLE_ADS_LOGIN_CUSTOMER_ID` (manager id), `GOOGLE_ADS_CUSTOMER_ID`,
`GOOGLE_ADS_ACCESS_TOKEN`, `GOOGLE_ADS_API_VERSION` (default v26).
Check the setup with `cli-anything-google-ads --json auth test`.

## Safety model (read this first)

- **Every write is a dry run by default.** The request goes to Google with
  `validateOnly=true`: it is fully validated and nothing changes. Add `--apply`
  (CLI) or `apply=true` (MCP) to execute it.
- New campaigns and RSAs are created **PAUSED** unless you say otherwise.
- A budget change over **±50%** is refused unless you pass `--force` (`force=true`).
- `mcp serve --read-only` exposes the 6 read tools only.
- Agent rule: dry-run first, show the user the planned change, and apply only
  after they confirm.

## Command groups

| Group | Commands |
|---|---|
| `auth` | `login [--client-secrets F] [--manual \| --start / --finish URL]`, `logout`, `status`, `test`, `configure` |
| `account` | `list [--details]`, `info`, `children` (MCC) |
| `report KIND` | `campaigns`, `ad-groups`, `keywords`, `search-terms`, `ads`, `daily` |
| `gaql "SELECT …"` | any read-only GAQL query (`--raw` for nested rows) |
| `campaign` | `list`, `pause ID…`, `enable ID…`, `remove ID…`, `budget ID AMOUNT`, `create` |
| `adgroup` | `list`, `pause`, `enable`, `remove`, `cpc ID AMOUNT`, `create` |
| `keyword` | `list`, `add AG_ID KW… / -f file`, `negative KW… --campaign-id/--ad-group-id`, `status AG_ID CRIT_ID STATUS` |
| `ad` | `list`, `create-rsa`, `status AG_ID AD_ID STATUS` |
| `budgets` | enabled campaign budgets |
| `mutate -f ops.json` | raw `GoogleAdsService.Mutate` operations (escape hatch) |
| `mcp` | `serve [--transport stdio\|streamable-http\|sse] [--read-only]`, `tools` |

Global flags: `--json` (always use it from agents), `-c/--customer-id`, `--config`.
Date flags on reports: `-d LAST_7_DAYS|LAST_30_DAYS|THIS_MONTH|LAST_MONTH|…` or `--start/--end YYYY-MM-DD`.
Money is in the account currency, not micros.

## Profit-first reporting

`--margin 0.35` (gross margin as a fraction) adds to every row and to the totals:
- `breakeven_roas` = 1 / margin
- `gross_profit` = conversion value × margin − cost
- `profitable` = ROAS ≥ break-even ROAS

Judge campaigns on `gross_profit` and `profitable`, not on ROAS alone.

## Examples

```bash
# Audit: which campaigns make money at a 35% margin?
cli-anything-google-ads --json report campaigns -d LAST_30_DAYS --margin 0.35

# Search terms that spent ≥ 50 with no conversions → negatives (dry run, then apply)
cli-anything-google-ads --json report search-terms --min-cost 50 -d LAST_30_DAYS
cli-anything-google-ads --json keyword negative "free" "[jobs]" --campaign-id 222
cli-anything-google-ads --json keyword negative "free" "[jobs]" --campaign-id 222 --apply

# Scale a winner by 30%
cli-anything-google-ads --json campaign budget 111 130 --apply

# Launch (everything PAUSED)
cli-anything-google-ads --json campaign create --name "Search | Shoes" --daily-budget 25 \
  --bidding TARGET_ROAS --target-roas 4 --apply
cli-anything-google-ads --json adgroup create --campaign-id <id> --name Shoes --apply
cli-anything-google-ads --json keyword add <ad_group_id> "[running shoes]" '"trail shoes"' --apply
cli-anything-google-ads --json ad create-rsa --ad-group-id <id> --final-url https://shop.example/shoes \
  -H "Running Shoes Sale" -H "Free Delivery" -H "Shop Now" \
  -D "Top brands, fast delivery." -D "Order today." --apply

# Any GAQL
cli-anything-google-ads --json gaql "SELECT campaign.name, metrics.cost_micros FROM campaign WHERE segments.date DURING YESTERDAY"
```

Keyword syntax: `[exact]`, `"phrase"`, `text:BROAD`, or plain text, which uses `--match` (default PHRASE).

## MCP server

```bash
claude mcp add google-ads -- cli-anything-google-ads-mcp            # read + write
claude mcp add google-ads-ro -- cli-anything-google-ads-mcp --read-only
```

Credentials come from the same env vars or config file. Tools:

- **Read:** `list_accounts`, `account_info`, `child_accounts`, `report`, `run_gaql`, `list_budgets`
- **Write** (all take `apply`, default false): `set_campaign_status`, `set_ad_group_status`,
  `set_ad_status`, `set_keyword_status`, `set_campaign_budget`, `set_ad_group_cpc`,
  `create_search_campaign`, `create_ad_group`, `add_keywords`, `add_negative_keywords`,
  `create_responsive_search_ad`, `mutate`

Write tools carry `destructiveHint=true`; read tools carry `readOnlyHint=true`.

## Output and errors

- `--json` success: the payload on stdout, exit 0. Write results contain `applied`,
  `validate_only`, `mode`, `operations`, `results[].resource_name`.
- Errors: `{"ok": false, "error": "...", "details": [...]}` on stderr, exit 1.
  API errors include Google's `errorCode` and field path. MCP tools return
  `isError` with the same JSON.

## Limits

- Campaign creation covers **Search** only. Use `mutate` for PMax, Shopping and others.
- Explorer access caps production use at 2,880 operations/day. Heavy automation needs Basic.
