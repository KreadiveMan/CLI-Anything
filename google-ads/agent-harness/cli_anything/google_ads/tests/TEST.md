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
6. **Live (optional)** — with real credentials: `auth test`, `account info`, `report campaigns`, a validate-only pause.

## Part 2 — Test Results (2026-12-20)

Environment: Python 3.13, mcp 2.4.0, click 8.5. `CLI_ANYTHING_FORCE_INSTALLED=1`, so the installed console scripts were used.

```
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_dashes PASSED [  1%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_resource_name PASSED [  2%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[123] PASSED [  4%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[abc-def-ghij] PASSED [  5%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[12345678901] PASSED [  7%]
cli_anything/google_ads/tests/test_core.py::TestCustomerId::test_invalid[] PASSED [  8%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_env_overrides_file PASSED [  9%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_bad_json PASSED [ 11%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_redact PASSED [ 12%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_missing_dev_token PASSED [ 14%]
cli_anything/google_ads/tests/test_core.py::TestConfig::test_missing_oauth PASSED [ 15%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_oauth_refresh_and_headers PASSED [ 16%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_oauth_failure PASSED [ 18%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_search_pagination_and_limit PASSED [ 19%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_mutate_validate_only_default PASSED [ 21%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_mutate_apply_results PASSED [ 22%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_error_parsing PASSED [ 23%]
cli_anything/google_ads/tests/test_core.py::TestTransport::test_no_customer PASSED [ 25%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_preset PASSED [ 26%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_custom PASSED [ 28%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw0] PASSED [ 29%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw1] PASSED [ 30%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw2] PASSED [ 32%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_date_invalid[kw3] PASSED [ 33%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_campaign_query_excludes_removed PASSED [ 35%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_id_injection_guard PASSED [ 36%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_micros PASSED [ 38%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_flatten PASSED [ 39%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_derive_profit_first PASSED [ 40%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_derive_zero PASSED [ 42%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_bad_margin PASSED [ 43%]
cli_anything/google_ads/tests/test_core.py::TestQueries::test_gaql_must_select PASSED [ 45%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_pause_campaign PASSED [ 46%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_remove_campaign PASSED [ 47%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_bad_status PASSED [ 49%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_keyword_status_composite_rn PASSED [ 50%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_budget PASSED [ 52%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_create_campaign_defaults PASSED [ 53%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_create_campaign_target_roas PASSED [ 54%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_parse_keyword PASSED [ 56%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_add_keywords_dedupe PASSED [ 57%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_keyword_limits PASSED [ 59%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_negatives_xor PASSED [ 60%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_rsa_valid PASSED [ 61%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_rsa_problems PASSED [ 63%]
cli_anything/google_ads/tests/test_core.py::TestOperations::test_raw_ops PASSED [ 64%]
cli_anything/google_ads/tests/test_core.py::TestService::test_budget_guard_and_apply PASSED [ 66%]
cli_anything/google_ads/tests/test_core.py::TestService::test_report_campaigns PASSED [ 67%]
cli_anything/google_ads/tests/test_core.py::TestService::test_report_kind PASSED [ 69%]
cli_anything/google_ads/tests/test_core.py::TestMCP::test_all_tools PASSED [ 70%]
cli_anything/google_ads/tests/test_core.py::TestMCP::test_read_only PASSED [ 71%]
cli_anything/google_ads/tests/test_core.py::TestMCP::test_write_annotations_and_apply_default PASSED [ 73%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_help PASSED [ 74%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_auth_test PASSED [ 76%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_account_audit PASSED [ 77%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_human_output PASSED [ 78%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_search_terms_to_negatives PASSED [ 80%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_launch_campaign PASSED [ 81%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_rsa_validation_is_local PASSED [ 83%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_workflow_budget_guard PASSED [ 84%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_pause_multiple PASSED [ 85%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_api_error_surfaces PASSED [ 87%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_raw_mutate PASSED [ 88%]
cli_anything/google_ads/tests/test_full_e2e.py::TestCLISubprocess::test_missing_creds PASSED [ 90%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_tools_listed PASSED [ 91%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_read_only_mode PASSED [ 92%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_agent_session PASSED [ 94%]
cli_anything/google_ads/tests/test_full_e2e.py::TestMCPStdio::test_tool_error PASSED [ 95%]
cli_anything/google_ads/tests/test_full_e2e.py::TestLiveAPI::test_auth SKIPPED [ 97%]
cli_anything/google_ads/tests/test_full_e2e.py::TestLiveAPI::test_account_and_report SKIPPED [ 98%]
cli_anything/google_ads/tests/test_full_e2e.py::TestLiveAPI::test_validate_only_pause SKIPPED [100%]
======================== 68 passed, 3 skipped in 12.23s ========================
```

**Summary:** 68 passed, 3 skipped (live), 0 failed, about 12 s.

**Coverage notes**
- E2E tests run the installed CLI and the MCP stdio server against a local HTTP server that speaks the Google Ads REST wire format: paths, headers, `validateOnly`, `mutateOperationResponses` and the error envelope. This exercises the full stack without spending money.
- The real endpoint was probed without credentials: `v26` answers 401 UNAUTHENTICATED, so the version exists; `v19` answers 404 because it is sunset.
- `TestLiveAPI` (3 tests) needs real credentials and `GOOGLE_ADS_LIVE=1`. It did **not** run here because no developer token was available. Its writes are validate-only.
- Not covered: PMax/Shopping creation (use raw `mutate`), the REPL beyond a smoke run.
