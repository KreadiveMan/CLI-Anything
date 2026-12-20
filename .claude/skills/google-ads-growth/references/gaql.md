# Verified GAQL cookbook (Google Ads API v26)

All queries were run live on a production account on 2026-12-20.
Run them with `cli-anything-google-ads --json -c <customer_id> gaql "<query>"`.
Money fields ending in `_micros` are millionths of the account currency.

## Campaign status & end dates (why is an ENABLED campaign not spending?)
```sql
SELECT campaign.name, campaign.status, campaign.start_date_time, campaign.end_date_time,
       campaign.primary_status, campaign.primary_status_reasons,
       campaign.bidding_strategy_type, campaign.maximize_conversion_value.target_roas
FROM campaign WHERE campaign.status = 'ENABLED'
```

## Conversion actions (tracking health)
```sql
SELECT conversion_action.name, conversion_action.status, conversion_action.category,
       conversion_action.primary_for_goal, conversion_action.counting_type
FROM conversion_action WHERE conversion_action.status = 'ENABLED'
```

## Impression share (Search headroom)
```sql
SELECT campaign.name, metrics.search_impression_share,
       metrics.search_budget_lost_impression_share, metrics.search_rank_lost_impression_share
FROM campaign
WHERE segments.date DURING LAST_30_DAYS AND campaign.advertising_channel_type = 'SEARCH'
```

## Product P&L (Shopping + PMax)
```sql
SELECT segments.product_item_id, segments.product_title, metrics.cost_micros,
       metrics.conversions, metrics.conversions_value
FROM shopping_performance_view
WHERE segments.date DURING LAST_30_DAYS ORDER BY metrics.cost_micros DESC
```

## Search terms incl. PMax / Shopping (campaign level)
```sql
SELECT campaign_search_term_view.search_term, metrics.impressions, metrics.clicks,
       metrics.cost_micros, metrics.conversions
FROM campaign_search_term_view
WHERE segments.date DURING LAST_30_DAYS ORDER BY metrics.cost_micros DESC
```
For Search campaigns with ad-group detail, use `report search-terms` (search_term_view).

## PMax asset groups
```sql
SELECT asset_group.name, asset_group.status, campaign.name, metrics.cost_micros,
       metrics.conversions_value
FROM asset_group WHERE segments.date DURING LAST_30_DAYS
```

## Device split
```sql
SELECT segments.device, metrics.cost_micros, metrics.conversions_value
FROM campaign WHERE segments.date DURING LAST_30_DAYS
```

## Change history (who changed what, last 14 days)
```sql
SELECT change_event.change_date_time, change_event.change_resource_type,
       change_event.resource_change_operation, change_event.user_email, campaign.name
FROM change_event
WHERE change_event.change_date_time DURING LAST_14_DAYS
ORDER BY change_event.change_date_time DESC LIMIT 20
```
`change_event` requires a LIMIT and covers at most the last 30 days.
