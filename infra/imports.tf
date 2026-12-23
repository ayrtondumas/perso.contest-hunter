# Static IDs: imported on the first plan/apply after `tofu init`.
# Dynamic API Gateway integration and route IDs are imported once with
# `tofu import`; see README.md.

import {
  to = aws_dynamodb_table.contest_hunter
  id = "contest-hunter"
}

import {
  to = aws_cloudwatch_log_group.contest_hunter
  id = "/aws/lambda/contest-hunter"
}

import {
  to = aws_iam_role.contest_hunter
  id = "contest-hunter-lambda"
}

import {
  to = aws_iam_role_policy.contest_hunter
  id = "contest-hunter-lambda:contest-hunter"
}

import {
  to = aws_lambda_function.contest_hunter
  id = "contest-hunter"
}

import {
  to = aws_lambda_permission.contest_hunter
  id = "contest-hunter/AllowApiGateway"
}
