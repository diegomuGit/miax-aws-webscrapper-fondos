# CLAUDE.md

Guía para Claude Code en este repositorio.

## Proyecto

Pipeline para descargar y extraer información de los KID (Documento de Datos Fundamentales) y fichas de fondos de inversión. Proyecto del curso MIAX 2026. Ver `README.md` para el detalle de cada etapa.

## Entorno

- Windows, Python 3.14, entorno virtual en `.venv/` (no se versiona).
- Dependencias en `requirements.txt`. Si añades una librería, añádela ahí.
- Ejecutar scripts desde la raíz del repo: `python <carpeta>/<script>.py`. Los scripts añaden la raíz al `sys.path` para importar `common`.

## Estructura

- `common/almacenamiento_s3.py`: código compartido (rutas del bucket, lectura/escritura en S3). Todo acceso a S3 pasa por aquí.
- `webscrapper/scraping.py`: código común de los scrapers de la etapa 1 (HTTP, `normalizar`, `subir_documentos`, `ejecutar_main`).
- `webscrapper/descargar_kids_<gestora>.py`: etapa 1, un script por gestora (`bestinver`, `azvalor`) con su URL, XPath y `DOCUMENTOS_OBJETIVO`; el KID se guarda siempre con el tipo `datos_fundamentales` y la ficha con `ficha_fondo`.
- `pdf_markdown/pdf_a_markdown.py`: etapa 2, conversión de PDF a Markdown.
- `structured_output/extractor_kid.py`: etapa 3, extracción de datos del KID con un LLM.
- `carga_bd/cargar_kids.py`: etapa 4, carga en Aurora PostgreSQL (tabla `kids` y vista `kids_actuales`) con la RDS Data API. La clave es el SHA-256 del PDF, para no duplicar documentos. La Data API solo admite una sentencia por llamada.
- `api/`: API HTTP de solo lectura (FastAPI + Mangum, Lambda con Function URL pública). **No es una etapa**: no está en `local.etapas` ni en Step Functions y no usa `common/`; su infraestructura está en `terraform/api.tf`. Lee solo la vista `kids_actuales` con el usuario `api_lectura`, nunca con el secreto del administrador. Las consultas van en `consultas.py`, con el SQL fijo y los valores como parámetros. Cada coste se devuelve junto a su evidencia, porque puede depender de una condición: no añadir filtros por costes de entrada o salida. `/salud` y `/docs` no deben consultar la base de datos (reactivarían Aurora).
- `dashboard/`: aplicación web (Streamlit en ECS Express Mode). **No es una etapa** y no usa `common/`; su infraestructura está en `terraform/dashboard.tf`. Lee los datos **solo de la API** (`cliente_api.py`, con `API_URL`, que Terraform toma de la Function URL) y no tiene rol de tarea: no darle acceso a la base de datos, a S3 ni a Secrets Manager. Cada coste se muestra junto a su evidencia; los de entrada y salida, solo en el detalle: no calcular costes ni filtrar u ordenar por los de entrada o salida. Todos los fondos muestran el aviso general y la URL de origen del KID (con enlace, si es `https`), y no se ocultan por su verificación: no decir que una evidencia está completa ni añadir excepciones para fondos concretos. Los textos extraídos se muestran con componentes que no interpretan Markdown ni HTML. La comprobación de estado no debe llamar a la API. La caché dura una hora, no guarda errores y las peticiones fallidas solo se repiten con el botón «Reintentar». Solo hay una tarea, porque las sesiones están en memoria. No cambiar el nombre, el clúster ni el rol de infraestructura del servicio (al recrearlo, la URL puede cambiar). Para apagar la web se usa `dashboard_activo = false`, no la consola.
- `scripts/crear_usuario_lectura.py`: crea o renueva en local el usuario `api_lectura` y guarda su contraseña en el secreto `pipeline-fondos-bd-lectura`. La contraseña no debe aparecer en el repo, en el estado de Terraform ni en los registros: no usar `secret_string` en Terraform. Si se borra la vista `kids_actuales`, hay que volver a ejecutarlo.
- Lambda: cada carpeta de etapa tiene `Dockerfile` (se construye desde la raíz: `docker build -f <carpeta>/Dockerfile .`), `requirements.txt` propio y `app.py` con el `handler`, que llama directamente a la función de la etapa (`descargar_documentos`, `convertir_pdfs`, `extraer_kids`, `cargar_kids`). En la etapa 1 el handler elige el scraper con la clave `gestora` del evento (registro `GESTORAS` en `webscrapper/app.py`; una invocación = una gestora). Cada script mantiene esa lógica en una función con parámetros que devuelve un resumen (dict serializable a JSON), y `main()` solo hace el argparse y la llama. Los errores que paran una etapa se lanzan como `alm.ErrorEtapa` (no `SystemExit`). Las etapas se encadenan: el resumen siempre incluye `bucket`, `prefijo`, `fecha`, `claves` (claves de S3 que deja listas para la siguiente) y `fallos`, cada etapa acepta `claves` de la anterior como entrada, y el `handler` lee el evento con `alm.evento_lambda(event)`. Si una etapa añade un parámetro, añádelo a la función, al argparse y al `handler`; si añade una librería, también al `requirements.txt` de la etapa.
- Infraestructura: **toda** la infraestructura de AWS se gestiona con Terraform en `terraform/` (no crear ni cambiar recursos a mano ni con la CLI). Las etapas están en `local.etapas` (`terraform/etapas.tf`, clave = carpeta de la etapa); la máquina de Step Functions que las encadena, en `terraform/step_functions.tf`. Una etapa nueva se añade en ambos. Los repositorios de ECR salen de `local.repositorios` (las etapas, la API y la aplicación web); todos son `aws_ecr_repository.etapa`, porque el workflow los crea con ese `-target`. La base de datos está en `terraform/aurora.tf`; el rol de despliegue puede consultarla y modificarla, pero no crear ni borrar la base de datos ni cambiar su grupo de seguridad: eso se aplica en local. Tampoco puede leer la contraseña del secreto de la API ni crear, cambiar o borrar ese secreto; solo consultarlo. No declarar `aws_lambda_permission` para la URL de la API: el proveedor crea los dos permisos públicos. Si un cambio necesita permisos nuevos en `despliegue.tf`, aplicarlos en local antes del push a `main`. Los roles y políticas se nombran `pipeline-fondos-*` (el rol de despliegue solo tiene permisos IAM sobre ese prefijo). Los repositorios ECR también deben empezar por `pipeline-fondos-` (el rol de despliegue solo puede gestionar los de ese prefijo). La etiqueta de cada imagen la genera `terraform/etiquetas_imagen.sh` (SHA del último commit que cambió la carpeta de la imagen o `common/`). El workflow `.github/workflows/deploy.yaml` crea los repositorios ECR, construye las imágenes que faltan y hace `terraform apply`. Comprobar los cambios con `terraform fmt`, `terraform validate` y `terraform plan`; no hacer `apply` salvo que se pida.
- **Cuenta de AWS**: este repo es un fork de `Ardark27/pipeline-fondos` (remoto `upstream`), pero `terraform/` y `deploy.yaml` apuntan a nuestra cuenta (`336154067472`, región `eu-west-3`, perfil local `curso-miax`). El bucket de estado (`pipeline-fondos-estado-336154067472`) y el rol `miax-github-deploy-fondos` se crean fuera de Terraform, que solo añade permisos al rol. No modificar el rol `miax-github-deploy` (es de `miax-pipelines`) ni el proveedor OIDC de GitHub (es compartido). Antes de usar Terraform con el estado remoto o comandos de AWS, comprobar que la cuenta es `336154067472`. No hacer `apply` ni cambiar, importar o borrar recursos de AWS salvo que se pida.
- Almacenamiento: los PDFs se suben a S3, bucket `pipeline-fondos-datos-336154067472`, con claves `download/<gestora>/<AAAAMMDD>/<slug>_<tipo>.pdf`; los Markdown van a `markdown/...` (`.md`) y los JSON extraídos a `extraction/...` (`.json`), con la misma ruta (`boto3`, credenciales estándar de AWS). `descargas/` queda en `.gitignore` por si se guarda algo en local.

## Convenciones

- Código, comentarios, mensajes de consola y documentación en **español**.
- Scraping: `requests` + `lxml` con XPath mientras las webs sean HTML estático. Solo usar Selenium/Playwright si la página necesita JavaScript.
- Cada scraper:
  - usa los XPath encontrados en la web como selector principal, con un selector más general de respaldo que avisa por consola;
  - identifica los documentos por el texto del enlace normalizado (minúsculas, sin acentos);
  - deja una pausa entre peticiones (`--delay`) y envía un User-Agent de navegador;
  - sube los ficheros a S3 y acepta `--bucket`, `--prefijo` (por defecto, la gestora) y `--fecha` (AAAAMMDD, por defecto hoy);
  - nombra los ficheros `<slug-del-fondo>_<tipo>.pdf`;
  - termina con un resumen de subidas y fallos.
- Una nueva gestora va en su propio script `webscrapper/descargar_kids_<gestora>.py` (solo lo específico de su web; lo común se reutiliza de `scraping.py`), se registra en `GESTORAS` de `webscrapper/app.py` y se documenta en el README como una sección nueva.

## Al terminar un cambio

- Actualizar `README.md` si cambia el uso, la salida o se añade una etapa.
- No hacer commit salvo que se pida.
