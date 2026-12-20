# cli-anything-google-ads — Test Plan & Results

## Part 1 — Test Plan

### Test inventory
- `test_core.py` — ~45 unit tests (no network; HTTP mocked with `responses`)
- `test_full_e2e.py` — ~16 E2E tests: installed CLI subprocess + MCP stdio server,
  both against a local Google-Ads-shaped HTTP server; plus live tests against the
  real API gated by `GOOGLE_ADS_LIVE=1`.

### Unit plan
| Module | What is tested |
|---|---|
| `core/client.py` | customer-id normalisation, config merge (file + env, env wins), redaction, OAuth refresh exchange + caching, required headers (`developer-token`, `login-customer-id`), search pagination via `nextPageToken`, `limit`, mutate payload (`validateOnly`, `partialFailure`), Google error parsing (errorCode / fieldPath) |
| `core/queries.py` | date presets + custom ranges + bad input, status filters, numeric id guard (GAQL injection), micros conversion, flatten camelCase→snake, derived metrics (CTR/CPC/CPA/ROAS), margin → break-even ROAS / gross profit, totals |
| `core/operations.py` | status ops (update vs remove), budget op, CPC op, Search campaign + budget temp ids, bidding variants, EU political field, keyword syntax (`[exact]`, `"phrase"`, `:BROAD`), dedupe, negatives (campaign XOR ad group), RSA limits (3-15 / ≤30, 2-4 / ≤90, paths), raw-op validation |
| `core/service.py` | report shaping, budget guard (±50%), dry-run default, apply flag |
| `mcp_server.py` | 18 tools registered, `--read-only` registers 6, annotations (readOnly / destructive), error mapping |

### E2E plan / workflows
1. **Account audit** — `auth test` → `account list` → `report campaigns --margin 0.35` → verify totals, ROAS, break-even ROAS, profit flag.
2. **Search-term mining → negatives** — `report search-terms --min-cost 5` → `keyword negative ... ` dry run → verify the request reached the server with `validateOnly=true` and nothing applied.
3. **Launch a campaign safely** — `campaign create` (dry run, then `--apply`) → `adgroup create` → `keyword add` → `ad create-rsa` → verify operations, PAUSED defaults, temp resource names.
4. **Budget scaling guard** — `campaign budget 111 500` refused (>50%), `--force --apply` accepted, old/new budget reported.
5. **MCP agent session** — spawn `cli-anything-google-ads-mcp` over stdio, `list_tools`, call `report`, call `set_campaign_status` (dry run) and verify the server saw `validateOnly=true`.
6. **Sign in with Google**: `auth login` runs the real loopback flow. A fake browser launched through `$BROWSER` follows a fake consent endpoint; the token endpoint checks the PKCE verifier against the challenge. Then the saved login runs `account info` through a refresh, and `auth logout` revokes and deletes the token.
7. **Live (optional)** — with real credentials: `auth test`, `account info`, `report campaigns`, a validate-only pause.

## Part 2 — Test Results (2026-12-20)

Environment: Python 3.13, mcp 2.4.0, click 8.5. `CLI_ANYTHING_FORCE_INSTALLED=1`, so the installed console scripts were used.

```
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_dashes PASSED [  1%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_resource_name PASSED [  2%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[123] PASSED [  3%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[abc-def-ghij] PASSED [  5%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[12345678901] PASSED [  6%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[] PASSED [  7%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_env_overrides_file PASSED [  8%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_bad_json PASSED [ 10%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_redact PASSED [ 11%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_dev_token_optional PASSED [ 12%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_missing_oauth PASSED [ 13%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_oauth_refresh_and_headers PASSED [ 15%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_oauth_failure PASSED [ 16%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_search_pagination_and_limit PASSED [ 17%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_mutate_validate_only_default PASSED [ 18%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_mutate_apply_results PASSED [ 20%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_error_parsing PASSED [ 21%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_no_customer PASSED [ 22%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_preset PASSED [ 23%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_custom PASSED [ 25%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw0] PASSED [ 26%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw1] PASSED [ 27%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw2] PASSED [ 28%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw3] PASSED [ 30%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_campaign_query_excludes_removed PASSED [ 31%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_id_injection_guard PASSED [ 32%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_micros PASSED [ 33%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_flatten PASSED [ 35%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_derive_profit_first PASSED [ 36%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_derive_zero PASSED [ 37%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_bad_margin PASSED [ 38%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_gaql_must_select PASSED [ 40%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_pause_campaign PASSED [ 41%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_remove_campaign PASSED [ 42%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_bad_status PASSED [ 43%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_keyword_status_composite_rn PASSED [ 45%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_budget PASSED [ 46%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_create_campaign_defaults PASSED [ 47%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_create_campaign_target_roas PASSED [ 48%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_parse_keyword PASSED [ 50%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_add_keywords_dedupe PASSED [ 51%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_keyword_limits PASSED [ 52%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_negatives_xor PASSED [ 53%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_rsa_valid PASSED [ 55%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_rsa_problems PASSED [ 56%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_raw_ops PASSED [ 57%]
cli_anything/google_ads/tests/test_core.py::TestService::test_budget_guard_and_apply PASSED [ 58%]
cli_anything/google_ads/tests/test_core.py::TestService::test_report_campaigns PASSED [ 60%]
cli_anything/google_ads/tests/test_core.py::TestService::test_report_kind PASSED [ 61%]
cli_anything/google_ads/tests/test_core.py::TestMCP::test_all_tools PASSED [ 62%]
cli_anything/google_ads/tests/test_core.py::TestMCP::test_read_only PASSED [ 63%]
cli_anything/google_ads/tests/test_core.py::TestMCP::test_write_annotations_and_apply_default PASSED [ 65%]
cli_anything/google_ads/tests/test_core.py::TestOAuth::test_pkce PASSED [ 66%]
cli_anything/google_ads/tests/test_core.py::TestOAuth::test_auth_url PASSED [ 67%]
cli_anything/google_ads/tests/test_core.py::TestOAuth::test_parse_callback PASSED [ 68%]
cli_anything/google_ads/tests/test_core.py::TestOAuth::test_client_secrets_file PASSED [ 70%]
cli_anything/google_ads/tests/test_core.py::TestOAuth::test_exchange_requires_refresh_token PASSED [ 71%]
cli_anything/google_ads/tests/test_core.py::TestOAuth::test_loopback_login PASSED [ 72%]
cli_anything/google_ads/tests/test_core.py::TestOAuth::test_manual_login PASSED [ 73%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED [ 75%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_auth_test PASSED [ 76%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_account_audit PASSED [ 77%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_human_output PASSED [ 78%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_search_terms_to_negatives PASSED [ 80%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_launch_campaign PASSED [ 81%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_rsa_validation_is_local PASSED [ 82%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_budget_guard PASSED [ 83%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_pause_multiple PASSED [ 85%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_api_error_surfaces PASSED [ 86%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_raw_mutate PASSED [ 87%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_missing_creds PASSED [ 88%]
cli_anything/google_ads/tests/test_full_e2e.py::TestSignIn::test_login_then_use_then_logout PASSED [ 90%]
cli_anything/google_ads/tests/test_full_e2e.py::TestSignIn::test_login_needs_client PASSED [ 91%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_tools_listed PASSED [ 92%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_read_only_mode PASSED [ 93%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_agent_session PASSED [ 95%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_tool_error PASSED [ 96%]
cli_anything/google_ads/tests/test_full_e2e.py::TestLiveAPI::test_auth SKIPPED [ 97%]
cli_anything/google_ads/tests/test_full_e2e.py::TestLiveAPI::test_account_and_report SKIPPED [ 98%]
cli_anything/google_ads/tests/test_full_e2e.py::TestLiveAPI::test_validate_only_pause SKIPPED [100%]
======================== 77 passed, 3 skipped in 14.60s ========================
```

**Summary:** 77 passed, 3 skipped (live), 0 failed, about 15 s.

**Coverage notes**
- E2E tests drive the installed CLI, the MCP stdio server and the `auth login` browser flow against local servers that speak the Google Ads REST and OAuth wire formats.
- The real endpoint was probed without credentials: `v26` answers 401 UNAUTHENTICATED, so the version exists; `v19` answers 404 because it is sunset.
- `TestLiveAPI` needs a real signed-in account and `GOOGLE_ADS_LIVE=1`. It did not run here.

### Live API run (2026-12-20)
The two-step remote sign-in (`auth login --start` / `--finish`) was run against the
real Google OAuth server with a Cloud project at Explorer access and no developer token.
Then `GOOGLE_ADS_LIVE=1 pytest -k Live` ran against a real production account:

```
test_full_e2e.py::TestLiveAPI::test_auth PASSED
test_full_e2e.py::TestLiveAPI::test_account_and_report PASSED
test_full_e2e.py::TestLiveAPI::test_validate_only_pause PASSED
3 passed
```
Confirmed live: listAccessibleCustomers, GAQL search on the v26 REST API,
validate-only mutate, no `developer-token` header needed after the 2026-09-09 sunset.
