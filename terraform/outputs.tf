output "repositorios" {
  description = "URL del repositorio de ECR de cada etapa, de la API y de la aplicación web (lo usa el workflow para subir las imágenes)."
  value       = { for etapa, repo in aws_ecr_repository.etapa : etapa => repo.repository_url }
}

output "funciones" {
  description = "Nombre de la función Lambda de cada etapa."
  value       = { for etapa, funcion in aws_lambda_function.etapa : etapa => funcion.function_name }
}

output "imagenes" {
  description = "Imagen desplegada en cada Lambda."
  value       = { for etapa, funcion in aws_lambda_function.etapa : etapa => funcion.image_uri }
}

output "maquina_estados" {
  description = "ARN de la máquina de estados que encadena las etapas."
  value       = aws_sfn_state_machine.pipeline.arn
}

output "bd_cluster_arn" {
  description = "ARN del clúster de Aurora (para la Data API)."
  value       = aws_rds_cluster.bd.arn
}

output "bd_secret_arn" {
  description = "ARN del secreto del administrador de la base de datos (no contiene la contraseña). La API no lo usa."
  value       = aws_rds_cluster.bd.master_user_secret[0].secret_arn
}

output "bd_lectura_secret_arn" {
  description = "ARN del secreto del usuario de solo lectura que usa la API (no contiene la contraseña)."
  value       = aws_secretsmanager_secret.bd_lectura.arn
}

output "api_url" {
  description = "URL de la API."
  value       = aws_lambda_function_url.api.function_url
}

output "dashboard_url" {
  description = "URL pública de la aplicación web (null si dashboard_activo es false)."
  value = try([
    for ruta in flatten(aws_ecs_express_gateway_service.dashboard[*].ingress_paths) :
    ruta.endpoint if ruta.access_type == "PUBLIC"
  ][0], null)
}
