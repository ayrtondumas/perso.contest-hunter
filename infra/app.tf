data "aws_apigatewayv2_apis" "contest_hunter" {
  name = "contest-hunter"
}

data "aws_apigatewayv2_api" "contest_hunter" {
  api_id = local.api_id
}

locals {
  api_id            = coalesce(var.api_id, one(data.aws_apigatewayv2_apis.contest_hunter.ids))
  api_execution_arn = data.aws_apigatewayv2_api.contest_hunter.execution_arn
}

resource "aws_dynamodb_table" "contest_hunter" {
  name                        = "contest-hunter"
  billing_mode                = "PAY_PER_REQUEST"
  hash_key                    = "pk"
  range_key                   = "sk"
  deletion_protection_enabled = true

  attribute {
    name = "pk"
    type = "S"
  }

  attribute {
    name = "sk"
    type = "S"
  }

  point_in_time_recovery {
    enabled = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "aws_cloudwatch_log_group" "contest_hunter" {
  name              = "/aws/lambda/contest-hunter"
  retention_in_days = 14
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "contest_hunter" {
  statement {
    actions = [
      "dynamodb:GetItem",
      "dynamodb:PutItem",
      "dynamodb:DeleteItem",
      "dynamodb:Query",
      "dynamodb:Scan",
      "dynamodb:BatchWriteItem",
    ]
    resources = [aws_dynamodb_table.contest_hunter.arn]
  }

  statement {
    actions   = ["ssm:GetParameter"]
    resources = ["arn:aws:ssm:${var.region}:${var.account_id}:parameter${var.token_parameter}"]
  }

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.contest_hunter.arn}:*"]
  }
}

resource "aws_iam_role" "contest_hunter" {
  name                 = "contest-hunter-lambda"
  assume_role_policy   = data.aws_iam_policy_document.lambda_assume.json
  permissions_boundary = "arn:aws:iam::${var.account_id}:policy/contest-hunter-boundary"
}

resource "aws_iam_role_policy" "contest_hunter" {
  name   = "contest-hunter"
  role   = aws_iam_role.contest_hunter.id
  policy = data.aws_iam_policy_document.contest_hunter.json
}

data "archive_file" "contest_hunter" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  output_path = "${path.module}/build/contest-hunter.zip"
  excludes    = ["**/__pycache__/**", "**/*.pyc"]
}

resource "aws_lambda_function" "contest_hunter" {
  function_name                  = "contest-hunter"
  role                           = aws_iam_role.contest_hunter.arn
  runtime                        = "python3.13"
  architectures                  = ["arm64"]
  handler                        = "contest_hunter.handler.handler"
  filename                       = data.archive_file.contest_hunter.output_path
  source_code_hash               = data.archive_file.contest_hunter.output_base64sha256
  memory_size                    = 256
  timeout                        = 15
  reserved_concurrent_executions = -1

  environment {
    variables = {
      TABLE_NAME  = aws_dynamodb_table.contest_hunter.name
      TOKEN_PARAM = var.token_parameter
    }
  }

  depends_on = [aws_cloudwatch_log_group.contest_hunter, aws_iam_role_policy.contest_hunter]
}

resource "aws_lambda_permission" "contest_hunter" {
  statement_id  = "AllowApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.contest_hunter.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${local.api_execution_arn}/*/*"
}

resource "aws_apigatewayv2_integration" "contest_hunter" {
  api_id                 = local.api_id
  integration_type       = "AWS_PROXY"
  integration_method     = "POST"
  integration_uri        = aws_lambda_function.contest_hunter.invoke_arn
  payload_format_version = "2.0"
  timeout_milliseconds   = 29000
}

resource "aws_apigatewayv2_route" "contest_hunter" {
  api_id    = local.api_id
  route_key = "$default"
  target    = "integrations/${aws_apigatewayv2_integration.contest_hunter.id}"
}
