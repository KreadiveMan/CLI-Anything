# cli-anything-google-ads

A CLI and MCP server for the **Google Ads API** (REST, default `v26`), built with the
[CLI-Anything](https://github.com/HKUDS/CLI-Anything) methodology.

- **Read:** accounts, MCC children, campaigns, ad groups, keywords (with quality score),
  search terms, ads (with approval status), budgets, and any GAQL query.
- **Profit-first reports:** CTR, CPC, CPA and ROAS on every row. Add `--margin` to get
  break-even ROAS, gross profit and a profitable flag.
- **Guarded writes:** pause, enable or remove; budgets (±50% guard); CPC bids; new
  Search campaigns, ad groups, keywords, negatives and RSAs; raw mutate.
  **Every write is validate-only unless `--apply` is passed.**
- **MCP server:** `cli-anything-google-ads-mcp` serves 6 read tools and 12 write tools.
  Pass `--read-only` to serve the read tools only.

## Install

```bash
cd google-ads/agent-harness
pip install -e ".[mcp]"
```

## Sign in

```bash
cli-anything-google-ads auth login --client-secrets client_secret.json   # opens the browser
cli-anything-google-ads --json auth test
```

The command needs your own Desktop OAuth client from Google Cloud Console. Set its
consent screen to **In production**; while it stays in Testing, refresh tokens expire
after 7 days. On a headless machine, add `--manual`. `auth logout` revokes the token.
No developer token and no MCC are needed (developer tokens were sunset on 2026-09-09). Enable the
Google Ads API in your Cloud project and apply for **Explorer** access to reach real accounts.
See `skills/SKILL.md` for the step-by-step setup.

## Use

```bash
cli-anything-google-ads --json report campaigns -d LAST_30_DAYS --margin 0.35
cli-anything-google-ads --json report search-terms --min-cost 50
cli-anything-google-ads --json keyword negative free "[jobs]" --campaign-id 222          # dry run
cli-anything-google-ads --json keyword negative free "[jobs]" --campaign-id 222 --apply  # execute
cli-anything-google-ads --json campaign budget 111 130 --apply
cli-anything-google-ads                       # interactive REPL
```

## MCP

```bash
claude mcp add google-ads -- cli-anything-google-ads-mcp
```

See `skills/SKILL.md` for the full command and tool reference.

## Tests

```bash
pip install -e ".[dev]"
pytest cli_anything/google_ads/tests -v          # unit + E2E against a local Google Ads-shaped server
GOOGLE_ADS_LIVE=1 pytest -k Live -v              # real API with your credentials (writes are validate-only)
```
