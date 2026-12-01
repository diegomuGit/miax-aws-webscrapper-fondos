# API HTTP de consulta (FastAPI en Lambda con Function URL).
#
# No es una etapa del pipeline, así que no está en local.etapas ni en Step Functions. Solo comparte
# con las etapas el repositorio de ECR (local.repositorios) y la etiqueta de la imagen.

# Credenciales del usuario api_lectura, que solo puede leer la vista kids_actuales. Terraform crea el
# secreto vacío; la contraseña la guarda scripts/crear_usuario_lectura.py. No hay que añadir un
# aws_secretsmanager_secret_version con secret_string: la contraseña quedaría en el estado.
resource "aws_secretsmanager_secret" "bd_lectura" {
  name        = "pipeline-fondos-bd-lectura"
  description = "Usuario de solo lectura de la base de datos de pipeline-fondos (lo usa la API)"
}

resource "aws_iam_role" "api" {
  name               = "pipeline-fondos-api-lambda"
  assume_role_policy = data.aws_iam_policy_document.asumir_lambda.json
}

resource "aws_iam_role_policy_attachment" "api_logs" {
  role       = aws_iam_role.api.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
}

# Sin acceso al bucket, a Bedrock ni al secreto del administrador
data "aws_iam_policy_document" "api" {
  statement {
    sid       = "UsarBaseDatos"
    actions   = ["rds-data:ExecuteStatement"]
    resources = [aws_rds_cluster.bd.arn]
  }

  statement {
    sid       = "LeerSecretoLectura"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.bd_lectura.arn]
  }
}

resource "aws_iam_role_policy" "api" {
  name   = "acceso-api"
  role   = aws_iam_role.api.id
  policy = data.aws_iam_policy_document.api.json
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/lambda/pipeline-fondos-api"
  retention_in_days = var.dias_retencion_logs
}

resource "aws_lambda_function" "api" {
  function_name = "pipeline-fondos-api"
  description   = "API HTTP de solo lectura con los datos de los KID"
  package_type  = "Image"
  image_uri     = "${aws_ecr_repository.etapa["api"].repository_url}:${var.etiquetas_imagen["api"]}"
  architectures = ["x86_64"]
  role          = aws_iam_role.api.arn
  memory_size   = 512
  timeout       = 120 # la API espera hasta unos 60 segundos a que Aurora se reactive

  environment {
    variables = {
      BD_CLUSTER_ARN = aws_rds_cluster.bd.arn
      BD_SECRET_ARN  = aws_secretsmanager_secret.bd_lectura.arn
      BD_NOMBRE      = aws_rds_cluster.bd.database_name
    }
  }

  logging_config {
    log_format = "Text"
    log_group  = aws_cloudwatch_log_group.api.name
  }

  depends_on = [
    aws_iam_role_policy_attachment.api_logs,
    aws_iam_role_policy.api,
  ]
}

# Con NONE cualquiera puede llamar a la URL; con AWS_IAM, solo peticiones firmadas con permiso.
# El proveedor añade al crear la URL con NONE los dos permisos públicos que necesita
# (lambda:InvokeFunctionUrl y lambda:InvokeFunction). No hay que declararlos con
# aws_lambda_permission y no se borran al borrar la URL. El primero solo vale con NONE.
resource "aws_lambda_function_url" "api" {
  function_name      = aws_lambda_function.api.function_name
  authorization_type = var.api_publica ? "NONE" : "AWS_IAM"
}
