# Google Ads: Harness SOP

## Backend analysis
- **Backend:** the Google Ads API. This harness uses the REST transport at
  `https://googleads.googleapis.com/{version}/`. The default version is `v26`, the
  latest major release as of 2026-10. `v19` and older are sunset and return 404.
  Override the version with `GOOGLE_ADS_API_VERSION`.
- **Auth:** OAuth2 refresh token → access token (`oauth2.googleapis.com/token`). Every
  request also sends the `developer-token` header and, when access goes through a
  manager account, `login-customer-id`.
- **Read path:** `GoogleAdsService.Search`
  (`POST customers/{id}/googleAds:search`, paging with `nextPageToken`), plus
  `customers:listAccessibleCustomers`.
- **Write path:** `GoogleAdsService.Mutate`
  (`POST customers/{id}/googleAds:mutate`) with `mutateOperations`. Temporary negative
  resource IDs let one atomic request create a budget and the campaign that uses it.
- **Dry run:** the API's native `validateOnly=true`. Google runs full validation (policy,
  required fields, limits) and changes nothing. The harness sends this unless `--apply`
  is given.

## Data model
GAQL rows come back as nested camelCase JSON. Int64 values arrive as strings and money
as micros. `core/queries.py` flattens rows to `resource.field_name` keys, converts
micros to currency, and derives CTR, CPC, CPA and ROAS, plus profit metrics when a
margin is given.

## Layout
```
core/client.py      auth, transport, search pagination, mutate, error parsing
core/queries.py     GAQL builders (id/date/status guards), flatten, derive, totals
core/operations.py  pure mutate-operation builders + local validation (RSA, keywords)
core/service.py     high-level actions shared by CLI and MCP
google_ads_cli.py   Click CLI + REPL
mcp_server.py       MCP server (mcp SDK v1 FastMCP or v2 MCPServer)
```
