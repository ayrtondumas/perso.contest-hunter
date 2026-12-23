terraform {
  required_version = ">= 1.10"

  backend "s3" {
    key          = "contest-hunter/terraform.tfstate"
    region       = "eu-north-1"
    use_lockfile = true
  }

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }
}

provider "aws" {
  region              = var.region
  allowed_account_ids = [var.account_id]

  default_tags {
    tags = {
      project    = "perso"
      managed-by = "opentofu"
    }
  }
}

variable "region" {
  type    = string
  default = "eu-north-1"
}

variable "account_id" {
  type = string
}

variable "token_parameter" {
  type    = string
  default = "/contest-hunter/token"
}

variable "api_id" {
  type     = string
  default  = null
  nullable = true
}
