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

## Configure

```bash
export GOOGLE_ADS_DEVELOPER_TOKEN=... GOOGLE_ADS_CLIENT_ID=... GOOGLE_ADS_CLIENT_SECRET=...
export GOOGLE_ADS_REFRESH_TOKEN=... GOOGLE_ADS_LOGIN_CUSTOMER_ID=... GOOGLE_ADS_CUSTOMER_ID=...
cli-anything-google-ads --json auth test
```

The alternative is `cli-anything-google-ads auth configure`, which writes
`~/.config/cli-anything/google-ads.json` with mode 0600.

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
