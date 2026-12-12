# perso.contest-hunter

Stateless MCP server (Streamable HTTP, JSON responses) that keeps track of online contests,
so the bot doesn't have to hold them in its context. Runs on Lambda behind API Gateway, state in DynamoDB.

| Endpoint | Tools |
|---|---|
| `https://contest-hunter.tonton.company/mcp` | full: `check_urls`, `add_contest`, `next_due`, `record_entry`, `record_entries`, `set_status`, `set_statuses`, `get_contest`, `update_contest`, `list_contests`, `log_event`, `delete_contest`, `stats` |
| `https://contest-hunter.tonton.company/mcp/lite` | lite: `check_urls`, `add_contest`, `next_due`, `record_entry`, `record_entries`, `set_status`, `set_statuses` (short descriptions, smaller tool list) |

Auth: `Authorization: Bearer <token>` (token in SSM `/contest-hunter/token`).

## Bot loop

1. `next_due` → contests to enter now, best first (priority, then value, then deadline), with `value`, `priority`, `status`,
   `last_entry_at` and notes cut to 160 chars (`full_notes: true` for all of it). Filters: `frequency`, `min_value`,
   `entries_max`, `deadline_before`; paginate with `offset`. Past-deadline contests are expired automatically.
2. Enter each one, then `record_entries` (up to 50 per call, items fail independently). The next entry is scheduled
   from `frequency` at midnight Europe/Zurich: daily → next midnight, weekly → midnight 7 days on, monthly → 30 days on.
3. Nothing due → sleep until `wake_at`.
4. New finds → `add_contest` (idempotent). `check_urls` (up to 50) returns only the unknown URLs; it normalizes scheme,
   `www.`, trailing slashes, fragments and tracking params, and dedupes. `mailto:address?subject=…` URLs are accepted
   for email entries (`entry_method` defaults to `email`).
5. Results → `set_statuses` `won` / `lost`, or `skipped` to stop entering. Blocked on a captcha, SMS or QR code →
   `needs_user` with the reason as `note`: it leaves the due list until a human enters it.

Statuses, in progress: `inbox` (found, not decided) · `active` (keep entering) · `needs_user` (blocked, `reason` says why) ·
`awaiting` (no more entries, waiting for the draw).
Cleared: `won` · `lost` · `skipped` (deliberately ignored) · `expired` (deadline passed while inbox/active/needs_user).

Draw dates: pass `draw_date` to `add_contest`, `record_entry(ies)` or `update_contest` when the rules say when the winner
is drawn. The dashboard's draw calendar shows them, and falls back to the deadline (marked as estimated) for contests
waiting for a draw without one.

Dashboard: `https://contest-hunter.tonton.company/state` (token required, read-only).

## Dev

```bash
uv run --python 3.13 pytest -q
```

Deployed by `../perso.infra` (`contest-hunter.tf`).
