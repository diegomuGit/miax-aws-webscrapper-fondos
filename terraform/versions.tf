terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # AVISO (fork): este backend es el del repositorio original (cuenta del profesor). No hacer
  # init/plan/apply con credenciales propias sin cambiarlo; ver el aviso del README.
  # El estado vive en S3 (bucket creado fuera de este proyecto). use_lockfile bloquea el
  # estado con un objeto .tflock en el mismo bucket, sin necesidad de DynamoDB.
  backend "s3" {
    bucket       = "miax-adrian-pascua-wrkogph098767812"
    key          = "pipeline-fondos/terraform.tfstate"
    region       = "eu-west-3"
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region

  default_tags {
    tags = {
      Proyecto      = "pipeline-fondos"
      GestionadoPor = "terraform"
    }
  }
}

data "aws_caller_identity" "actual" {}
