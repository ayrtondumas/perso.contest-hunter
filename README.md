# perso.contest-hunter

Stateless MCP server (Streamable HTTP, JSON responses) that keeps track of online contests,
so the bot doesn't have to hold them in its context. Runs on Lambda behind API Gateway, state in DynamoDB.

| Endpoint | Tools |
|---|---|
| `https://contest-hunter.tonton.company/mcp` | full: `check_urls`, `add_contest`, `next_due`, `record_entry`, `set_status`, `get_contest`, `update_contest`, `list_contests`, `log_event`, `delete_contest`, `stats` |
| `https://contest-hunter.tonton.company/mcp/lite` | lite: `check_urls`, `add_contest`, `next_due`, `record_entry`, `set_status` (short descriptions, smaller tool list) |

Auth: `Authorization: Bearer <token>` (token in SSM `/contest-hunter/token`).

## Bot loop

1. `next_due` → contests to enter now, best first (priority, then deadline). Past-deadline contests are expired automatically.
2. Enter each one, then `record_entry` (schedules the next entry from `frequency`: once/daily/weekly/monthly).
3. Nothing due → sleep until `wake_at`.
4. New finds → `check_urls` (batch, up to 50) → `add_contest` for unknown ones. Ids are derived from the normalized URL, so re-adding is harmless.
5. Results → `set_status` `won` / `lost`, or `skipped` to stop entering.

Statuses, in progress: `inbox` (found, not decided) · `active` (keep entering) · `awaiting` (no more entries, waiting for the draw).
Cleared: `won` · `lost` · `skipped` (deliberately ignored) · `expired` (deadline passed while inbox/active).

Dashboard: `https://contest-hunter.tonton.company/state` (token required, read-only).

## Dev

```bash
uv run --python 3.13 pytest -q
```

Deployed by `../perso.infra` (`contest-hunter.tf`).
