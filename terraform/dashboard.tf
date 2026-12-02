# Aplicación web (Streamlit en ECS Express Mode).
#
# No es una etapa del pipeline, así que no está en local.etapas ni en Step Functions. Solo lee los
# datos de la API: no tiene rol de tarea, por lo que su código no tiene permisos de AWS.
#
# Express Mode crea y gestiona el balanceador, el certificado HTTPS, los grupos de seguridad, el
# autoescalado y la URL. Esos recursos no están en Terraform. Usa las subredes públicas de la VPC
# por defecto.

# No hay que cambiar el clúster del servicio una vez creado. El clúster vacío no tiene coste
resource "aws_ecs_cluster" "dashboard" {
  name = "pipeline-fondos"
}

# --- Rol de ejecución: lo usa ECS para descargar la imagen y escribir los logs --------------------

data "aws_iam_policy_document" "asumir_ecs_tareas" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs-tasks.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dashboard_ejecucion" {
  name               = "pipeline-fondos-dashboard-ejecucion"
  assume_role_policy = data.aws_iam_policy_document.asumir_ecs_tareas.json
}

# Los ARN se escriben sin referencias al repositorio ni al grupo de logs. Así, el apply local de los
# permisos (con -target) no los crea: de eso se encarga el workflow
data "aws_iam_policy_document" "dashboard_ejecucion" {
  statement {
    sid       = "EcrLogin"
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"] # no admite recursos concretos
  }

  statement {
    sid       = "DescargarImagen"
    actions   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
    resources = ["arn:aws:ecr:${var.region}:${local.cuenta}:repository/${local.repositorios["dashboard"]}"]
  }

  statement {
    sid       = "EscribirLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["arn:aws:logs:${var.region}:${local.cuenta}:log-group:/ecs/pipeline-fondos-dashboard:*"]
  }
}

resource "aws_iam_role_policy" "dashboard_ejecucion" {
  name   = "ejecucion-dashboard"
  role   = aws_iam_role.dashboard_ejecucion.id
  policy = data.aws_iam_policy_document.dashboard_ejecucion.json
}

# --- Rol de infraestructura: lo usa Express Mode para gestionar el balanceador y lo demás ---------

data "aws_iam_policy_document" "asumir_ecs" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["ecs.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "dashboard_infraestructura" {
  name               = "pipeline-fondos-dashboard-infraestructura"
  assume_role_policy = data.aws_iam_policy_document.asumir_ecs.json
}

resource "aws_iam_role_policy_attachment" "dashboard_infraestructura" {
  role       = aws_iam_role.dashboard_infraestructura.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices"
}

# --- Servicio --------------------------------------------------------------------------------------

resource "aws_cloudwatch_log_group" "dashboard" {
  name              = "/ecs/pipeline-fondos-dashboard"
  retention_in_days = var.dias_retencion_logs
}

# Si cambia el nombre o el rol de infraestructura, Terraform recrea el servicio y la URL puede cambiar
resource "aws_ecs_express_gateway_service" "dashboard" {
  count = var.dashboard_activo ? 1 : 0

  service_name            = "pipeline-fondos-dashboard"
  cluster                 = aws_ecs_cluster.dashboard.name
  execution_role_arn      = aws_iam_role.dashboard_ejecucion.arn
  infrastructure_role_arn = aws_iam_role.dashboard_infraestructura.arn
  cpu                     = "512"             # 0,5 vCPU
  memory                  = "1024"            # MB
  health_check_path       = "/_stcore/health" # la responde Streamlit, sin llamar a la API
  wait_for_steady_state   = true

  primary_container {
    image          = "${aws_ecr_repository.etapa["dashboard"].repository_url}:${var.etiquetas_imagen["dashboard"]}"
    container_port = 8501

    environment {
      name  = "API_URL"
      value = aws_lambda_function_url.api.function_url
    }

    aws_logs_configuration {
      log_group         = aws_cloudwatch_log_group.dashboard.name
      log_stream_prefix = "dashboard"
    }
  }

  # Una sola tarea: Streamlit guarda cada sesión en la memoria de su proceso. Se indican los cuatro
  # valores por un error abierto del proveedor (hashicorp/terraform-provider-aws, 49511)
  scaling_target {
    min_task_count            = 1
    max_task_count            = 1
    auto_scaling_metric       = "AVERAGE_CPU"
    auto_scaling_target_value = 60
  }

  # También al borrarlo: el servicio necesita los permisos hasta el final
  depends_on = [
    aws_iam_role_policy.dashboard_ejecucion,
    aws_iam_role_policy_attachment.dashboard_infraestructura,
  ]
}
