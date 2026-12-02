# Etapas del pipeline. La clave es la carpeta del repo que contiene el Dockerfile de la etapa.
# Una etapa nueva se añade aquí y, si debe encadenarse, en step_functions.tf.
locals {
  etapas = {
    webscrapper = {
      repositorio = "pipeline-fondos-webscrapper"
      funcion     = "pipeline-fondos-descarga"
      descripcion = "Etapa 1: descarga los PDF de los fondos de Bestinver a download/"
      memoria     = 256
      timeout     = 300
      # Permisos sobre el bucket: carpetas que lee y carpeta en la que escribe
      lee     = []
      escribe = "download"
      usa_llm = false
    }
    pdf_markdown = {
      repositorio = "pipeline-fondos-pdf-to-markdown"
      funcion     = "pipeline-fondos-markdown"
      descripcion = "Etapa 2: convierte los PDF de download/ a Markdown en markdown/ (con OCR)"
      memoria     = 3008
      timeout     = 900
      lee         = ["download"]
      escribe     = "markdown"
      usa_llm     = false
    }
    structured_output = {
      repositorio = "pipeline-fondos-structured-output"
      funcion     = "pipeline-fondos-extraccion"
      descripcion = "Etapa 3: extrae con un LLM de Bedrock los datos de los KID de markdown/ a extraction/"
      memoria     = 512
      timeout     = 900
      lee         = ["markdown"]
      escribe     = "extraction"
      usa_llm     = true
    }
    carga_bd = {
      repositorio = "pipeline-fondos-carga-bd"
      funcion     = "pipeline-fondos-carga"
      descripcion = "Etapa 4: carga en PostgreSQL los datos de extraction/"
      memoria     = 256
      timeout     = 300
      lee         = ["extraction", "download"] # de download/, el PDF y sus metadatos
      escribe     = null                       # escribe en la base de datos, no en el bucket
      usa_llm     = false
    }
  }

  # Repositorios de ECR (clave = carpeta con el Dockerfile): los de las etapas, el de la API
  # (api.tf) y el de la aplicación web (dashboard.tf), que no son etapas del pipeline
  repositorios = merge(
    { for carpeta, etapa in local.etapas : carpeta => etapa.repositorio },
    { api = "pipeline-fondos-api" },
    { dashboard = "pipeline-fondos-dashboard" },
  )

  cuenta = data.aws_caller_identity.actual.account_id
}
