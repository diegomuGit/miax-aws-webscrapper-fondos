variable "region" {
  description = "Región de AWS donde se despliega el pipeline."
  type        = string
  default     = "eu-west-3"
}

variable "bucket" {
  description = "Bucket de S3 donde leen y escriben todas las etapas (download/, markdown/, extraction/)."
  type        = string
  default     = "pipeline-fondos-datos-336154067472"
}

variable "etiquetas_imagen" {
  description = <<-EOT
    Etiqueta de la imagen de ECR que usan cada etapa, la API y la aplicación web (clave = carpeta con el Dockerfile).
    La genera terraform/etiquetas_imagen.sh: es el SHA del último commit que cambió la carpeta
    o common/, así que solo cambia (y solo se actualiza esa Lambda o la web) cuando cambia su código.
  EOT
  type        = map(string)

  validation {
    condition     = alltrue([for carpeta in keys(local.repositorios) : contains(keys(var.etiquetas_imagen), carpeta)])
    error_message = "Falta la etiqueta de imagen de alguna etapa, de la API o de la aplicación web. Genéralas con: bash terraform/etiquetas_imagen.sh > terraform/imagenes.auto.tfvars.json"
  }
}

variable "programacion" {
  description = "Expresión de EventBridge Scheduler con la que se lanza el pipeline completo."
  type        = string
  default     = "cron(0 9 15 * ? *)" # día 15 de cada mes a las 9:00
}

variable "zona_horaria" {
  description = "Zona horaria de la programación."
  type        = string
  default     = "Europe/Madrid"
}

variable "gestora" {
  description = "Prefijo (gestora) con el que se lanza el pipeline programado."
  type        = string
  default     = "bestinver"
}

variable "gestoras_adicionales" {
  description = "Otras gestoras programadas y la expresión con la que se lanza el pipeline de cada una."
  type        = map(string)
  default = {
    azvalor = "cron(30 9 15 * ? *)" # media hora después de Bestinver
  }
}

variable "version_postgres" {
  description = "Versión de Aurora PostgreSQL (compatible con Data API y pausa automática)."
  type        = string
  default     = "17.7"
}

variable "pdfs_en_paralelo" {
  description = "Número máximo de PDF que la etapa 2 convierte a la vez (invocaciones simultáneas de su Lambda)."
  type        = number
  default     = 5
}

variable "api_publica" {
  description = "Si es false, la URL de la API rechaza las peticiones sin firmar (la URL no cambia)."
  type        = bool
  default     = true
}

variable "dashboard_activo" {
  description = "Si es false, se borra el servicio de la aplicación web. Al volver a crearlo, su URL puede cambiar."
  type        = bool
  default     = true
}

variable "dias_retencion_logs" {
  description = "Días que se conservan en CloudWatch los logs de las Lambdas, de la aplicación web y de Step Functions."
  type        = number
  default     = 30
}


variable "rol_despliegue" {
  description = "Rol de IAM (creado fuera de este proyecto) que asume GitHub Actions por OIDC para aplicar Terraform."
  type        = string
  default     = "miax-github-deploy-fondos"
}

variable "bucket_estado" {
  description = "Bucket donde se guarda el estado de Terraform (el mismo que el del backend)."
  type        = string
  default     = "pipeline-fondos-estado-336154067472"
}
