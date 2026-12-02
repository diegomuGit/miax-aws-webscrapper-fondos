# Permisos que necesita GitHub Actions para aplicar este Terraform.
#
# El proveedor OIDC de GitHub (compartido con otros proyectos) y el rol de despliegue (exclusivo
# de este) se crean fuera de Terraform. Aquí solo se añade al rol una política con lo necesario
# para gestionar los recursos del pipeline. La primera vez se aplica en local con credenciales
# de administrador; a partir de ahí, el workflow ya tiene estos permisos.

data "aws_iam_role" "despliegue" {
  name = var.rol_despliegue
}

data "aws_iam_policy_document" "despliegue" {
  statement {
    sid       = "EstadoTerraformListar"
    actions   = ["s3:ListBucket"]
    resources = ["arn:aws:s3:::${var.bucket_estado}"]
  }

  statement {
    sid     = "EstadoTerraform"
    actions = ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
    resources = [
      "arn:aws:s3:::${var.bucket_estado}/pipeline-fondos/terraform.tfstate",
      "arn:aws:s3:::${var.bucket_estado}/pipeline-fondos/terraform.tfstate.tflock",
    ]
  }

  # Configuración del bucket de datos (no sus objetos)
  statement {
    sid       = "BucketDatos"
    actions   = ["s3:Get*", "s3:List*", "s3:PutBucket*", "s3:PutEncryptionConfiguration", "s3:PutLifecycleConfiguration"]
    resources = [aws_s3_bucket.datos.arn]
  }

  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken", "ecr:DescribeRepositories"]
    resources = ["*"]
  }

  # Solo repositorios pipeline-fondos-*: una etapa nueva debe usar ese prefijo para que el
  # workflow pueda crear su repositorio antes de que se actualice esta política
  statement {
    sid       = "EcrRepositorios"
    actions   = ["ecr:*"]
    resources = ["arn:aws:ecr:${var.region}:${local.cuenta}:repository/pipeline-fondos-*"]
  }

  statement {
    sid       = "Lambdas"
    actions   = ["lambda:*"]
    resources = ["arn:aws:lambda:${var.region}:${local.cuenta}:function:pipeline-fondos-*"]
  }

  statement {
    sid       = "LogsListar"
    actions   = ["logs:DescribeLogGroups"]
    resources = ["*"]
  }

  statement {
    sid     = "Logs"
    actions = ["logs:*"]
    resources = [
      "arn:aws:logs:${var.region}:${local.cuenta}:log-group:/aws/lambda/pipeline-fondos-*",
      "arn:aws:logs:${var.region}:${local.cuenta}:log-group:/aws/lambda/pipeline-fondos-*:*",
      "arn:aws:logs:${var.region}:${local.cuenta}:log-group:/ecs/pipeline-fondos-*",
      "arn:aws:logs:${var.region}:${local.cuenta}:log-group:/ecs/pipeline-fondos-*:*",
    ]
  }

  # Servicio de la aplicación web. El balanceador y los demás recursos que crea Express Mode los
  # gestiona el rol de infraestructura, no el de despliegue
  statement {
    sid = "EcsDashboard"
    actions = [
      "ecs:CreateCluster", "ecs:DescribeClusters",
      "ecs:CreateExpressGatewayService", "ecs:UpdateExpressGatewayService", "ecs:DeleteExpressGatewayService",
      "ecs:DescribeExpressGatewayService", "ecs:DescribeServices", "ecs:ListServiceDeployments",
      "ecs:DescribeServiceDeployments", "ecs:DescribeServiceRevisions", "ecs:RegisterTaskDefinition",
      "ecs:TagResource", "ecs:UntagResource", "ecs:ListTagsForResource",
    ]
    resources = [
      "arn:aws:ecs:${var.region}:${local.cuenta}:cluster/${aws_ecs_cluster.dashboard.name}",
      "arn:aws:ecs:${var.region}:${local.cuenta}:service*/${aws_ecs_cluster.dashboard.name}/*",
      "arn:aws:ecs:${var.region}:${local.cuenta}:task-definition/*pipeline-fondos-dashboard*",
    ]
  }

  # La referencia de permisos de AWS los indica como acciones dependientes al crear el servicio
  statement {
    sid       = "EcsGateway"
    actions   = ["ecs:CreateGateway", "ecs:AssociateGatewayWithCluster", "ecs:TagResource"]
    resources = ["arn:aws:ecs:${var.region}:${local.cuenta}:gateway/*"]
  }

  statement {
    sid       = "StepFunctions"
    actions   = ["states:*"]
    resources = ["arn:aws:states:${var.region}:${local.cuenta}:stateMachine:pipeline-fondos*"]
  }

  # Terraform valida la definición antes de cambiarla; este permiso no admite recursos concretos
  statement {
    sid       = "StepFunctionsValidar"
    actions   = ["states:ValidateStateMachineDefinition"]
    resources = ["*"]
  }

  # Consultas de RDS y de la red (solo lectura)
  statement {
    sid       = "BaseDatosLeer"
    actions   = ["rds:Describe*", "rds:ListTagsForResource", "ec2:Describe*"]
    resources = ["*"]
  }

  # Cambios en la base de datos. Crearla, borrarla o cambiar su grupo de seguridad se hace en
  # local. Aquí no se da permiso para leer la contraseña ni para ejecutar SQL.
  statement {
    sid     = "BaseDatos"
    actions = ["rds:ModifyDBCluster", "rds:ModifyDBInstance", "rds:ModifyDBSubnetGroup", "rds:AddTagsToResource", "rds:RemoveTagsFromResource"]
    resources = [
      "arn:aws:rds:${var.region}:${local.cuenta}:cluster:pipeline-fondos-*",
      "arn:aws:rds:${var.region}:${local.cuenta}:db:pipeline-fondos-*",
      "arn:aws:rds:${var.region}:${local.cuenta}:subgrp:pipeline-fondos-*",
    ]
  }

  # Terraform consulta el secreto de lectura en cada plan. No se da permiso para leer la
  # contraseña (GetSecretValue); crear, cambiar o borrar el secreto se hace en local.
  statement {
    sid       = "SecretoLecturaConsultar"
    actions   = ["secretsmanager:DescribeSecret", "secretsmanager:GetResourcePolicy"]
    resources = ["arn:aws:secretsmanager:${var.region}:${local.cuenta}:secret:pipeline-fondos-bd-lectura-*"]
  }

  statement {
    sid       = "Scheduler"
    actions   = ["scheduler:*"]
    resources = ["arn:aws:scheduler:${var.region}:${local.cuenta}:schedule/default/descarga-*-fondos"]
  }

  # Roles y políticas del pipeline (todos empiezan por pipeline-fondos-)
  statement {
    sid     = "IamPipeline"
    actions = ["iam:*"]
    resources = [
      "arn:aws:iam::${local.cuenta}:role/pipeline-fondos-*",
      "arn:aws:iam::${local.cuenta}:policy/pipeline-fondos-*",
    ]
  }

  # Para leer el rol de despliegue y mantener esta misma política asociada
  statement {
    sid       = "IamRolDespliegue"
    actions   = ["iam:GetRole", "iam:ListAttachedRolePolicies", "iam:ListRolePolicies", "iam:AttachRolePolicy"]
    resources = [data.aws_iam_role.despliegue.arn]
  }
}

resource "aws_iam_policy" "despliegue" {
  name        = "pipeline-fondos-despliegue"
  description = "Permisos de GitHub Actions para aplicar el Terraform de pipeline-fondos"
  policy      = data.aws_iam_policy_document.despliegue.json
}

resource "aws_iam_role_policy_attachment" "despliegue" {
  role       = data.aws_iam_role.despliegue.name
  policy_arn = aws_iam_policy.despliegue.arn
}
