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
uv run --locked pytest -q
tofu -chdir=infra fmt -check
tofu -chdir=infra init -backend=false
tofu -chdir=infra validate
```

Pull requests run the tests and OpenTofu checks. A merge to `main` deploys `infra/` with OpenTofu, using a short-lived AWS role.

## Infra

`infra/` is an independent OpenTofu stack. Remote state lives in the shared S3 bucket
`jobs-tfstate-<account_id>` under key `contest-hunter/terraform.tfstate` (`eu-north-1`, lockfile).
Pass the bucket at init:

```bash
export TF_VAR_account_id=...   # never commit the account id
tofu -chdir=infra init -input=false -backend-config="bucket=jobs-tfstate-${TF_VAR_account_id}"
tofu -chdir=infra plan
tofu -chdir=infra apply
```

This stack manages the Lambda, DynamoDB table, IAM role, log group, API Gateway integration,
`$default` route, and Lambda invoke permission. The HTTP API, stage, custom domain, certificate,
and DNS stay in `perso.infra`. The API id is looked up by name (`contest-hunter`); set
`TF_VAR_api_id` only to override that lookup.

GitHub Actions deploy assumes `arn:aws:iam::<account>:role/github-contest-hunter-deploy` through OIDC
and needs the repository secret `AWS_ACCOUNT_ID`.

## One-time import from perso.infra

The live resources already exist. Import them into this stack **before** the first deploy on `main`,
otherwise apply will try to create objects that already exist. Do not commit account ids, API ids,
tokens, or state files.

1. Create the GitHub OIDC role `github-contest-hunter-deploy` and set `AWS_ACCOUNT_ID`.
2. Init the remote backend and import. `infra/imports.tf` covers the statically named resources:

```bash
export TF_VAR_account_id=...
tofu -chdir=infra init -input=false -backend-config="bucket=jobs-tfstate-${TF_VAR_account_id}"
```

   | Resource | Import id |
   |---|---|
   | `aws_dynamodb_table.contest_hunter` | `contest-hunter` |
   | `aws_cloudwatch_log_group.contest_hunter` | `/aws/lambda/contest-hunter` |
   | `aws_iam_role.contest_hunter` | `contest-hunter-lambda` |
   | `aws_iam_role_policy.contest_hunter` | `contest-hunter-lambda:contest-hunter` |
   | `aws_lambda_function.contest_hunter` | `contest-hunter` |
   | `aws_lambda_permission.contest_hunter` | `contest-hunter/AllowApiGateway` |

3. Look up the HTTP API, then the integration and `$default` route ids (these are generated, so they
   are not in `imports.tf`):

```bash
API_ID=$(aws apigatewayv2 get-apis --region eu-north-1 \
  --query "Items[?Name=='contest-hunter'].ApiId | [0]" --output text)

aws apigatewayv2 get-integrations --api-id "$API_ID" --region eu-north-1
aws apigatewayv2 get-routes --api-id "$API_ID" --region eu-north-1
```

   From `get-integrations`, take the `IntegrationId` of the `AWS_PROXY` integration whose
   `IntegrationUri` points at the `contest-hunter` Lambda. From `get-routes`, take the `RouteId`
   of `$default`. Then import:

```bash
tofu -chdir=infra import aws_apigatewayv2_integration.contest_hunter "${API_ID}/${INTEGRATION_ID}"
tofu -chdir=infra import aws_apigatewayv2_route.contest_hunter "${API_ID}/${ROUTE_ID}"
```

4. Run `tofu -chdir=infra plan`. The first plan after a complete import must show **zero destroys
   and zero recreations**. A Lambda zip hash update is expected if `src/` changed since the last
   `perso.infra` apply.
5. In `perso.infra`, remove the eight moved resources from state **without destroying them**, then
   drop those resource blocks from `contest-hunter.tf` (keep the API, stage, domain, and DNS).
   Point the budget kill-switch Lambda at a data source for the function if it still references
   `aws_lambda_function.contest_hunter`. Example state removals:

```bash
tofu state rm aws_dynamodb_table.contest_hunter
tofu state rm aws_cloudwatch_log_group.contest_hunter
tofu state rm aws_iam_role.contest_hunter
tofu state rm aws_iam_role_policy.contest_hunter
tofu state rm aws_lambda_function.contest_hunter
tofu state rm aws_lambda_permission.contest_hunter
tofu state rm aws_apigatewayv2_integration.contest_hunter
tofu state rm aws_apigatewayv2_route.contest_hunter
```

6. Merge to `main` only after the import plan is clean. Subsequent merges deploy this stack.
