# pipeline-fondos

Proyecto para extraer información de los KID (Documento de Datos Fundamentales) y fichas de fondos de inversión.

El pipeline tiene cuatro etapas. Las tres primeras guardan sus resultados en **Amazon S3** (bucket `pipeline-fondos-datos-336154067472`) y la última, en **Aurora PostgreSQL**:

1. Descarga, mediante web scraping, los documentos de los fondos de **Bestinver** y **Azvalor** (PDF).
2. Convierte los PDF a Markdown.
3. Extrae los datos del KID con un LLM y los guarda en JSON.
4. Carga los datos en PostgreSQL sin duplicar documentos.

Una [**API HTTP**](#api-http) de solo lectura permite consultar los datos y una [**aplicación web**](#aplicación-web) permite explorarlos.

| | URL |
|---|---|
| **Aplicación web** | https://pi-134288de5955416c9cf76d3d45b43d88.ecs.eu-west-3.on.aws |
| **API** (documentación en `/docs`) | https://h2fqmxkeellxlbij3ulhwzwfou0tzyvs.lambda-url.eu-west-3.on.aws/ |

> [!WARNING]
> **La infraestructura de AWS se dio de baja el 3/12/2026**, después de la presentación, así que estas URL ya no responden. Para volver a desplegarla, ver [Retomar tras la baja](#retomar-tras-la-baja).

La base de datos se pausa cuando no se usa, así que la primera consulta puede tardar hasta un par de minutos. Las URL son las salidas `dashboard_url` y `api_url` de Terraform. La de la web la genera AWS y puede cambiar si se vuelve a crear el servicio.

> [!IMPORTANT]
> **Este repositorio es un fork de [`Ardark27/pipeline-fondos`](https://github.com/Ardark27/pipeline-fondos)**, configurado para desplegarse en nuestra cuenta de AWS (`336154067472`, región `eu-west-3`).
>
> - El bucket de estado y el rol `miax-github-deploy-fondos` se crean fuera de Terraform.
> - El primer despliegue se hace en local con credenciales de administrador, **antes de fusionar en `main`**. Después, cada push a `main` lanza el workflow `Deploy`.
> - El rol `miax-github-deploy` pertenece a otro proyecto y el proveedor OIDC es compartido: no deben modificarse desde este repositorio.

### Estructura del bucket

Cada etapa tiene su carpeta raíz y dentro mantiene la misma ruta `<gestora>/<AAAAMMDD>/<slug>_<tipo>`:

```
s3://pipeline-fondos-datos-336154067472/
├── download/                                    # etapa 1: PDF descargados
│   ├── bestinver/20261119/bestinfond_datos_fundamentales.pdf
│   └── azvalor/20261127/azvalor-internacional_datos_fundamentales.pdf
├── markdown/                                    # etapa 2: PDF convertidos a Markdown
│   └── bestinver/20261119/bestinfond_datos_fundamentales.md
└── extraction/                                  # etapa 3: datos extraídos del KID
    └── bestinver/20261119/bestinfond_datos_fundamentales.json
```

### Estructura del repositorio

```
common/almacenamiento_s3.py          # código compartido: rutas del bucket y lectura/escritura en S3
webscrapper/scraping.py              # etapa 1: código común de los scrapers (HTTP, normalización, subida a S3)
webscrapper/descargar_kids_bestinver.py   # etapa 1: descarga de Bestinver
webscrapper/descargar_kids_azvalor.py     # etapa 1: descarga de Azvalor
pdf_markdown/pdf_a_markdown.py       # etapa 2: PDF -> Markdown
structured_output/extractor_kid.py   # etapa 3: extracción del KID
carga_bd/cargar_kids.py              # etapa 4: carga en PostgreSQL
api/app.py                           # API HTTP: rutas y respuestas (FastAPI)
api/consultas.py                     # API HTTP: consultas con la Data API
dashboard/app.py                     # aplicación web: página (Streamlit)
dashboard/cliente_api.py             # aplicación web: llamadas a la API
scripts/crear_usuario_lectura.py     # crea el usuario de solo lectura de la API (se ejecuta a mano)
terraform/                           # infraestructura de AWS (S3, ECR, Lambda, Aurora, Secrets Manager, ECS, Step Functions, Scheduler, IAM)
.github/workflows/deploy.yaml        # despliegue: imágenes a ECR + terraform apply
```

Cada gestora tiene su propio script `descargar_kids_<gestora>.py` con lo que depende de su web (URL, XPath y textos de los enlaces); lo demás está en `webscrapper/scraping.py`.

Todas las etapas (la API y la aplicación web no) importan `common` (cada script añade la raíz del repo al `sys.path`, así que se pueden ejecutar directamente con `python <carpeta>/<script>.py`).

## Arquitectura

```mermaid
flowchart TB
    webs["Webs de Bestinver y Azvalor"]
    programacion["EventBridge Scheduler<br/>día 15 de cada mes"]
    s3[("Amazon S3<br/>download/ markdown/ extraction/")]
    bedrock["Amazon Bedrock<br/>salida estructurada"]
    bd[("Aurora PostgreSQL Serverless v2<br/>tabla kids y vista kids_actuales")]
    api["API: FastAPI en Lambda<br/>Function URL"]
    web["Aplicación web: Streamlit<br/>ECS Express Mode"]
    usuario(("Usuario"))

    subgraph sfn["Step Functions: pipeline-fondos (una Lambda por etapa)"]
        direction LR
        e1["1. Descarga"] --> e2["2. PDF a Markdown<br/>un PDF por invocación"] --> e3["3. Extracción"] --> e4["4. Carga"]
    end

    programacion --> e1
    webs -- PDF --> e1
    sfn <-- "PDF, Markdown y JSON" --> s3
    e3 <--> bedrock
    e4 -- "Data API" --> bd
    bd -- "solo lectura" --> api
    api --> web
    usuario --> web
    usuario --> api
```

1. **Captura:** una Lambda por invocación descarga, con `requests` y `lxml`, el KID y la ficha de cada fondo de una gestora. Los guarda en S3 con su URL de origen y la fecha de descarga.
2. **Conversión:** cada PDF se convierte a Markdown con PyMuPDF (`pymupdf4llm`), con OCR solo en las páginas que lo necesitan.
3. **Extracción:** un modelo de Bedrock (`global.moonshotai.kimi-k3.1`, con la Converse API) devuelve los campos del Anexo A con un esquema JSON (Pydantic). Cada campo lleva su **evidencia**, el texto del KID del que sale, y el código comprueba que esa evidencia aparece en el documento.
4. **Carga:** los datos se guardan en Aurora PostgreSQL con la RDS Data API, usando el SHA-256 del PDF como clave para no duplicar documentos.
5. **Consulta:** la API lee la vista `kids_actuales` con un usuario de solo lectura, y la aplicación web lee los datos solo de la API.

Toda la infraestructura se define con **Terraform** y se despliega con **GitHub Actions** (OIDC, sin claves de AWS en el repositorio), en la región `eu-west-3`.

## Requisitos del enunciado

| Requisito | Cómo se cumple |
|---|---|
| Al menos 2 fuentes y 15 documentos, con su origen y fecha de descarga | Bestinver y Azvalor: 27 KID (22 y 5), además de sus fichas. Cada PDF guarda en S3 su URL de origen y la fecha de descarga, y la base de datos, la primera y la última descarga. |
| PDF en Amazon S3 | Bucket `pipeline-fondos-datos-336154067472`, sin acceso público. |
| Extracción con Bedrock y salidas estructuradas | Etapa 3: `with_structured_output(..., method="json_schema")` de `langchain-aws` sobre la Converse API, con el modelo Pydantic `DatosKID` (campos del Anexo A y una evidencia para cada uno). |
| PostgreSQL en AWS sin duplicados | Aurora PostgreSQL Serverless v2. La clave es el SHA-256 del PDF: procesar otra vez el mismo documento actualiza su fila. |
| API HTTP | FastAPI en Lambda con Function URL: `/fondos` (con filtros) y `/fondos/{isin}`. |
| Aplicación web | Streamlit en ECS Express Mode, con filtros, gráficos, tabla y detalle de cada fondo. |
| Infraestructura como código | Terraform (estado en S3) y GitHub Actions con OIDC. Cada push a `main` construye las imágenes que han cambiado y aplica Terraform. |
| Sin credenciales en el repositorio | Las contraseñas de la base de datos están en Secrets Manager, y GitHub usa OIDC en lugar de claves. |
| Datos accesibles solo por la API y la aplicación | El bucket bloquea el acceso público y Aurora no acepta conexiones de red: solo la Data API. |

## Decisiones principales

| Tema | Decisión | Motivo | Detalle |
|---|---|---|---|
| Captura | `requests` + `lxml` con XPath y un selector de respaldo | Las webs son HTML estático, así que no hace falta un navegador | [Etapa 1](#etapa-1-descarga-de-documentos-de-bestinver) |
| Conversión | PyMuPDF con OCR solo donde hace falta | Conserva las tablas de costes en Markdown y no necesita programas del sistema | [Etapa 2](#etapa-2-transformación-de-pdf-a-markdown) |
| Extracción | Salida estructurada con una evidencia por campo y su verificación | Permite comprobar cada dato en el KID. Que la evidencia aparezca no garantiza que esté completa | [Etapa 3](#etapa-3-extracción-de-datos-del-kid) |
| Base de datos | Aurora Serverless v2 con pausa automática y Data API | No tiene coste de cómputo mientras está en pausa y no hace falta una VPC para conectarse | [Etapa 4](#etapa-4-carga-en-postgresql) |
| Duplicados | Clave: SHA-256 del PDF | No depende de lo que extraiga el modelo y conserva las versiones de cada KID | [Etapa 4](#etapa-4-carga-en-postgresql) |
| Orquestación | Step Functions y EventBridge Scheduler | Encadena las etapas y procesa los PDF en paralelo, sin acercarse al límite de 15 minutos de Lambda | [Encadenamiento](#encadenamiento-de-etapas) |
| API | Lambda con Function URL en lugar de API Gateway | API Gateway corta a los 30 s, y reactivar Aurora puede tardar más | [API HTTP](#api-http) |
| Costes con condiciones | Cada coste va con su evidencia y no se filtra por costes de entrada o salida | Un porcentaje puede depender de una fecha o de un plazo | [API HTTP](#api-http) |
| Aplicación web | Streamlit en ECS Express Mode, con una tarea y sin permisos de AWS | Streamlit necesita un proceso en marcha (WebSocket). Express crea el balanceador y el HTTPS | [Aplicación web](#aplicación-web) |
| Despliegue | Etiqueta de imagen = SHA del último commit que cambió su carpeta | Solo se reconstruye y actualiza lo que ha cambiado | [Etiquetas de imagen](#etiquetas-de-imagen) |

## Instalación

```bash
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate     # Linux / macOS
pip install -r requirements.txt
```

Dependencias principales: `requests` (peticiones HTTP), `lxml` (parseo HTML y XPath), `boto3[crt]` (subida a S3; el extra `crt` es necesario si las credenciales se obtienen con `aws login`), `pymupdf4llm` + `rapidocr` + `onnxruntime` (PDF → Markdown con OCR), `langchain-aws` (extracción con un LLM en Bedrock), `fastapi` + `mangum` (API), `uvicorn` (para probar la API en local) y `streamlit` (aplicación web).

### Credenciales de AWS

El script usa la cadena de credenciales estándar de AWS: `aws login` / `aws configure`, variables de entorno (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`) o un perfil con `AWS_PROFILE`. La cuenta necesita permisos `s3:PutObject`, `s3:GetObject` y `s3:ListBucket` sobre el bucket `pipeline-fondos-datos-336154067472`.

## Etapa 1: descarga de documentos de Bestinver

Script: [`webscrapper/descargar_kids_bestinver.py`](webscrapper/descargar_kids_bestinver.py)

```bash
python webscrapper/descargar_kids_bestinver.py                       # sube a s3://pipeline-fondos-datos-336154067472/download/bestinver/<hoy>/
python webscrapper/descargar_kids_bestinver.py --fecha 20261119      # fuerza la carpeta de fecha (AAAAMMDD)
python webscrapper/descargar_kids_bestinver.py --bucket otro-bucket  # bucket distinto
python webscrapper/descargar_kids_bestinver.py --prefijo pruebas     # carpeta de gestora distinta dentro de download/
python webscrapper/descargar_kids_bestinver.py --delay 0.5           # segundos entre peticiones (por defecto 1.0)
```

### Cómo se analizó la web

1. **Listado de fondos.** En `https://www.bestinver.es/fondos-de-inversion/` el pie de página contiene una lista con todos los productos. La lista de fondos de inversión está en el XPath:

   ```
   /html/body/div[1]/footer/div[2]/div/div[1]/div/ul
   ```

   Cada enlace lleva a la página del fondo: `/fondos-de-inversion/<slug>/`.

2. **Documentos de cada fondo.** En la página de cada fondo hay una lista de documentos (datos fundamentales, ficha, folleto, reglamento, cuentas anuales, informes semestrales...): un `<ul class="module-documentation-list">` dentro de la sección `module-product-resume`. Se localiza con el XPath:

   ```
   //main/section[contains(@class, 'module-product-resume')]//ul[contains(@class, 'module-documentation-list')]
   ```

   Antes se usaba el XPath absoluto `/html/body/div[1]/div/main/section[4]/div[1]/div[2]/ul`, pero la web cambió y ahora la posición de la sección depende del fondo (`section[3]` en Bestinfond, `section[2]` en Latam, que tiene menos módulos). Por eso se busca por las clases y no por la posición (comprobado el 27/11/2026).

   Los enlaces apuntan directamente a PDFs en `/wp-content/uploads/`, por ejemplo
   `bestinfond_fi_datos_fundamentales.pdf`.

3. **Documentos que se descargan:** solo **"Datos fundamentales"** (KID) y **"Ficha del fondo"**.

Las páginas son HTML estático (no necesitan JavaScript), así que basta con `requests` + `lxml`; no hace falta Selenium ni Playwright.

### Qué hace el script

1. Descarga la página de listado y extrae los enlaces de la lista del footer (XPath anterior). Se queda solo con URLs del tipo `/fondos-de-inversion/<slug>/`.
2. Para cada fondo, abre su página, localiza la lista de documentos y selecciona los enlaces cuyo texto (normalizado: minúsculas, sin acentos) es exactamente `datos fundamentales` o `ficha del fondo`.
3. Comprueba al inicio que el bucket es accesible (si no, termina con error).
4. Descarga cada PDF en memoria y lo sube a S3 con `ContentType: application/pdf`, la URL original (`x-amz-meta-url-origen`) y el momento de la descarga en UTC (`x-amz-meta-fecha-descarga`) en los metadatos. Si se relanza el mismo día, los objetos se sobrescriben.
5. Muestra un resumen con los documentos descargados y los fallos.

**Respaldo:** si un XPath deja de encontrar nada (porque cambie la maquetación de la web), el script usa un selector más general (enlaces del footer a `/fondos-de-inversion/` o enlaces a `.pdf` dentro de `<main>`) y muestra un aviso.

### Salida

```
s3://pipeline-fondos-datos-336154067472/
└── download/
    └── bestinver/
        └── 20261119/
            ├── bestinfond_datos_fundamentales.pdf
            ├── bestinfond_ficha_fondo.pdf
            ├── bestinver-internacional_datos_fundamentales.pdf
            └── ...
```

Cada ejecución guarda los documentos en una carpeta con la fecha (`AAAAMMDD`), así se conserva el histórico de versiones de los KID. Nombre de cada fichero: `<slug-del-fondo>_<tipo>.pdf`.

### Resultados (ejecución del 19/11/2026)

- 24 enlaces en el footer, 22 de ellos fondos con documentos.
- **37 PDFs** subidos a `s3://curso-miax-pipeline-fondos/download/bestinver/20261119/` (se subieron inicialmente a `bestinver/20261119/` y se copiaron a `download/` al cambiar la estructura): 22 "Datos fundamentales" y 15 "Fichas del fondo".
- Sin ficha publicada en la web: Latam, Solidario y Bonos Institucional I–V.
- `Otros` y `SICAV Luxemburguesas` son páginas que agrupan varios productos y no tienen estos documentos.

## Etapa 1b: descarga de documentos de Azvalor

Script: [`webscrapper/descargar_kids_azvalor.py`](webscrapper/descargar_kids_azvalor.py)

```bash
python webscrapper/descargar_kids_azvalor.py                       # sube a s3://pipeline-fondos-datos-336154067472/download/azvalor/<hoy>/
python webscrapper/descargar_kids_azvalor.py --fecha 20261127      # fuerza la carpeta de fecha (AAAAMMDD)
python webscrapper/descargar_kids_azvalor.py --prefijo pruebas     # carpeta de gestora distinta dentro de download/
python webscrapper/descargar_kids_azvalor.py --delay 0.5           # segundos entre peticiones (por defecto 1.0)
```

Admite los mismos argumentos que el de Bestinver (`--bucket`, `--prefijo`, `--fecha`, `--delay`).

### Cómo se analizó la web

1. **Listado de fondos.** `https://www.azvalor.com/fondos/` redirige a `https://www.azvalor.com/fondos-de-inversion/`. El contenido principal tiene una tarjeta por fondo con un enlace «Saber más» a `/fondos-de-inversion/<slug>/`, en el XPath:

   ```
   /html/body/div/div[2]/div
   ```

   Los nombres completos («Azvalor Internacional FI»...) se toman del menú del header (`//header//nav//a[contains(@href, '/fondos-de-inversion/')]`). Los fondos de pensiones (`/fondos-de-pensiones/...`) no publican KID PRIIPs y no se descargan.

2. **Documentos de cada fondo.** En la ficha de cada fondo hay un bloque con «Ficha del producto», «Folleto completo» y «Folleto simplificado (DFP)», en el XPath:

   ```
   /html/body/div/div[2]/div/div[1]/div[3]/div/div[3]/div/div/div
   ```

   Los enlaces apuntan a `/wp-content/uploads/<año>/<mes>/` y **el nombre del PDF lleva la fecha del documento** (`DFP-Internacional-09.01.2026.pdf`, `5-DFP-Capital-31.12.2025-sef-v2.pdf`), así que la URL no se puede construir: se lee siempre del HTML. Unos `href` son relativos y otros absolutos; se resuelven con `urljoin`.

3. **Documentos que se descargan:** **«Folleto simplificado (DFP)»** (el KID) y **«Ficha del producto»**. Se guardan con los mismos tipos que en Bestinver, `datos_fundamentales` y `ficha_fondo`, para que las etapas 2 y 3 los traten igual. Si cambia el rótulo del KID, también se aceptan textos que empiecen por «folleto simplificado» o que contengan «(dfp)».

Las páginas son HTML estático: basta con `requests` + `lxml`.

**Respaldo:** si un XPath deja de encontrar nada, el script usa cualquier enlace a `/fondos-de-inversion/<slug>/` (listado) o cualquier enlace a `.pdf` fuera del header y del footer (documentos) y muestra un aviso.

### Salida

```
s3://pipeline-fondos-datos-336154067472/
└── download/
    └── azvalor/
        └── 20261127/
            ├── azvalor-internacional_datos_fundamentales.pdf
            ├── azvalor-internacional_ficha_fondo.pdf
            ├── azvalor-iberia-fi_datos_fundamentales.pdf
            └── ...
```

### Resultados (comprobación del 27/11/2026)

- 5 fondos de inversión: Internacional, Iberia, Blue Chips, Managers y Capital.
- **8 PDFs**: 5 «Folleto simplificado (DFP)» y 3 «Ficha del producto».
- Sin ficha publicada en la web: Blue Chips y Capital.

## Etapa 2: transformación de PDF a Markdown

Script: [`pdf_markdown/pdf_a_markdown.py`](pdf_markdown/pdf_a_markdown.py)

Convierte los PDF a Markdown con [PyMuPDF](https://pymupdf.readthedocs.io/) (`pymupdf4llm`), que conserva títulos, listas y **tablas** (las de costes y rentabilidades salen como tablas Markdown) y aplica **OCR** con RapidOCR en las páginas que lo necesitan. RapidOCR se instala con `pip` y no requiere nada más en el sistema; si no está, `pymupdf4llm` usa Tesseract si lo encuentra instalado.

Lee los PDF de `download/<gestora>/<AAAAMMDD>/` y sube cada `<slug>_<tipo>.pdf` como `markdown/<gestora>/<AAAAMMDD>/<slug>_<tipo>.md` (`ContentType: text/markdown`, con la clave del PDF en `x-amz-meta-pdf-origen`). No guarda nada en local.

```bash
python pdf_markdown/pdf_a_markdown.py                                  # todos los PDF de la última fecha de download/bestinver/
python pdf_markdown/pdf_a_markdown.py --fecha 20261119                 # una fecha concreta
python pdf_markdown/pdf_a_markdown.py bestinfond_datos_fundamentales.pdf   # solo esos ficheros de la carpeta
python pdf_markdown/pdf_a_markdown.py --claves download/bestinver/20261119/bestinfond_ficha_fondo.pdf  # por clave de S3
python pdf_markdown/pdf_a_markdown.py --prefijo azvalor                # PDF de Azvalor (por defecto, bestinver)
python pdf_markdown/pdf_a_markdown.py --prefijo otra-gestora --bucket otro-bucket
python pdf_markdown/pdf_a_markdown.py --ocr siempre                    # auto (por defecto) | siempre | nunca
python pdf_markdown/pdf_a_markdown.py --sobrescribir                   # regenera los .md que ya existan en S3
```

Si no se indica `--fecha`, usa la carpeta de fecha más reciente de `download/<gestora>/`. Los `.md` que ya existen en S3 se omiten salvo con `--sobrescribir`. Termina con un resumen de convertidos, omitidos y fallos. El OCR tarda unos segundos por página.

## Etapa 3: extracción de datos del KID

Script: [`structured_output/extractor_kid.py`](structured_output/extractor_kid.py)

Lee el Markdown de un KID de `markdown/<gestora>/<AAAAMMDD>/` (generado en la etapa 2) y extrae con un LLM en Amazon Bedrock (salida estructurada con Pydantic) el ISIN, nombre, gestora, SRI, periodo de mantenimiento y costes, cada uno con su **evidencia** literal. Después comprueba que cada evidencia aparece en el documento (ignorando la marca Markdown y los espacios) y sube el resultado a `extraction/<gestora>/<AAAAMMDD>/<slug>_datos_fundamentales.json`.

```bash
python structured_output/extractor_kid.py                              # KID de Bestinfond, última fecha de markdown/bestinver/
python structured_output/extractor_kid.py bestinver-renta bestvalue    # KID de esos fondos (slugs)
python structured_output/extractor_kid.py --todos                      # todos los *_datos_fundamentales.md de la carpeta
python structured_output/extractor_kid.py --fecha 20261119             # una fecha concreta
python structured_output/extractor_kid.py --prefijo azvalor --todos    # todos los KID de Azvalor (el fondo por defecto, bestinfond, es de Bestinver)
python structured_output/extractor_kid.py --claves markdown/bestinver/20261119/bestinfond_datos_fundamentales.md
```

Admite también `--bucket` y `--prefijo`. Formato del JSON:

```json
{
  "markdown_origen": "markdown/bestinver/20261119/bestinfond_datos_fundamentales.md",
  "modelo": "global.moonshotai.kimi-k3.1",
  "datos": { "isin": "ES0114673033", "isin_evidencia": "ISIN: ES0114673033", "sri": 4, "...": "..." },
  "verificacion_evidencias": { "isin": true, "sri": true, "...": true }
}
```

## Etapa 4: carga en PostgreSQL

Script: [`carga_bd/cargar_kids.py`](carga_bd/cargar_kids.py)

Carga los JSON de `extraction/<gestora>/<AAAAMMDD>/` en Aurora PostgreSQL con la **RDS Data API**. Lee también el PDF de `download/` para calcular su SHA-256 y recuperar la URL de origen y la fecha de descarga. Si no existen, crea:

- **`kids`**: una fila por documento, con los datos, sus evidencias, la verificación y el origen.
- **`kids_actuales`** (vista): el KID más reciente de cada ISIN.

**Sin duplicados:** la clave de `kids` es el SHA-256 del PDF (`hash_pdf`), que no depende de lo que extraiga el LLM ni de que el KID tenga fecha. Si el mismo PDF se procesa otra vez, se actualiza su fila y se conservan la primera y la última fecha de descarga. Si la gestora publica un PDF distinto, se guarda como otra versión. Las evidencias sin verificar no impiden la carga.

```bash
python carga_bd/cargar_kids.py --prefijo azvalor                   # última fecha
python carga_bd/cargar_kids.py --prefijo azvalor --fecha 20261129  # una fecha concreta
```

Admite también `--bucket` y `--claves`. En local necesita las variables de entorno `BD_CLUSTER_ARN` y `BD_SECRET_ARN` (salidas `bd_cluster_arn` y `bd_secret_arn` de Terraform) y `BD_NOMBRE` (`fondos`). Si Aurora está en pausa, espera a que se reactive.

## API HTTP

Código: [`api/app.py`](api/app.py) (rutas y respuestas) y [`api/consultas.py`](api/consultas.py) (consultas)

API de **solo lectura** con los datos de la vista `kids_actuales`, hecha con **FastAPI** y desplegada en la Lambda `pipeline-fondos-api` con una **Function URL** pública. [Mangum](https://mangum.fastapiexpert.com/) convierte las peticiones de la URL en peticiones de FastAPI. La URL es la salida `api_url` de Terraform y la documentación interactiva está en `/docs`.

| Ruta | Respuesta |
|---|---|
| `GET /salud` | Comprueba la Lambda, sin consultar la base de datos. |
| `GET /fondos` | `{"total": ..., "fondos": [...]}`, con los filtros opcionales `texto` (nombre, clase o ISIN), `fuente`, `sri_min`, `sri_max` y `gastos_max` (excluye los fondos sin ese dato). |
| `GET /fondos/{isin}` | Un fondo con las evidencias de todos los campos, su verificación, el modelo y el SHA-256 del PDF. |

Las dos rutas de fondos devuelven los campos del KID, la fuente, la URL de origen y la primera y la última descarga. Errores: 404 (no existe el ISIN), 422 (parámetro no válido), 405 (no se admiten escrituras), 500 (error al consultar la base de datos, sin detalles internos) y 503 (la base de datos se está reactivando).

**Costes con condiciones:** algunos costes dependen de una fecha o del tiempo que se mantiene la inversión. Por ejemplo, Azvalor Iberia tiene un 0 % de salida, pero un 3 % si se vende antes de un año. Por eso cada coste va junto al texto del KID del que se ha extraído (`costes_salida_pct` y `costes_salida_pct_evidencia`) y no se puede filtrar por los costes de entrada o salida. Que una verificación sea `false` no significa que el dato sea incorrecto, así que no se oculta ningún fondo.

### Decisiones

- **Function URL en lugar de API Gateway:** Aurora suele tardar unos 15 segundos en reactivarse, y 30 o más si lleva más de un día en pausa. API Gateway HTTP API corta las peticiones a los 30 segundos. Con la Function URL, la API puede reintentar durante unos 60 segundos (la Lambda tiene un límite de 120) y, si no basta, responde 503 con `Retry-After`. Además, la URL no tiene un coste adicional.
- **La API no es una etapa:** no está en `local.etapas` ni en Step Functions. Solo comparte con las etapas el repositorio de ECR (`local.repositorios`) y las etiquetas de imagen, así que el workflow la construye y despliega sin cambios. No usa `common/`: tiene su propio acceso a la base de datos, con una espera adaptada a una petición HTTP.
- **Permisos mínimos:** el rol de la Lambda solo puede escribir sus logs, usar la Data API en el clúster y leer el secreto del usuario de solo lectura. No puede leer el bucket ni el secreto del administrador. El SQL es fijo y los valores van como parámetros.
- **Sin concurrencia reservada:** la cuenta tiene un límite de 10 ejecuciones simultáneas y AWS exige dejar 100 sin reservar. La API comparte ese límite con el pipeline y con las demás Lambdas de la región.

Al ser pública, cualquiera puede llamar a la API y reactivar Aurora, que tiene un coste (con un máximo de 1 ACU). Para cerrar el acceso público, hay que poner `api_publica` en `false` ([`variables.tf`](terraform/variables.tf)) y desplegar: solo se aceptarán peticiones firmadas con permisos de IAM.

### Usuario de solo lectura

La API usa el usuario de PostgreSQL `api_lectura`, que solo puede leer la vista `kids_actuales`. La carga sigue usando el administrador. Con credenciales de administrador de AWS:

1. Terraform crea vacío el secreto `pipeline-fondos-bd-lectura`. La contraseña no pasa por Terraform, así que no queda en su estado.
2. Con las variables de entorno de la etapa 4 (`BD_SECRET_ARN` es el secreto del administrador), se ejecuta:

   ```bash
   python scripts/crear_usuario_lectura.py
   ```

El script genera la contraseña en memoria, crea el usuario con sus permisos y la guarda en el secreto sin mostrarla. A PostgreSQL solo le envía su verificador SCRAM. Si se vuelve a ejecutar, la renueva. También hay que ejecutarlo si se borra la vista, porque se perderían sus permisos (`CREATE OR REPLACE VIEW`, que usa la carga, los conserva).

### Prueba en local

Necesita `BD_CLUSTER_ARN` (salida `bd_cluster_arn`), `BD_SECRET_ARN` (salida **`bd_lectura_secret_arn`**) y `BD_NOMBRE` (`fondos`):

```bash
python -m uvicorn app:app --app-dir api --port 8000   # http://localhost:8000/docs
```

## Aplicación web

Código: [`dashboard/app.py`](dashboard/app.py) (página) y [`dashboard/cliente_api.py`](dashboard/cliente_api.py) (llamadas a la API)

Aplicación para explorar los fondos, hecha con **Streamlit** y desplegada con **ECS Express Mode** (Fargate). **Lee los datos solo de la API**: no accede a la base de datos, a S3 ni a Secrets Manager. Su única configuración es la variable de entorno `API_URL`, que Terraform toma de la Function URL de la API. La URL de la aplicación es la salida `dashboard_url`.

La página incluye:

- Un resumen y filtros por texto, fuente, SRI y gastos corrientes.
- Dos gráficos: los fondos por SRI y fuente, y el SRI frente a los gastos corrientes.
- Una tabla con los gastos corrientes junto a su evidencia.
- El detalle de cada fondo, con todos los campos del KID, la fuente, las descargas y el enlace al PDF. Un botón carga las evidencias de todos los campos y su verificación.

**Costes con condiciones:** los costes de entrada y salida solo aparecen en el detalle, junto a su evidencia, así que no se puede filtrar ni ordenar por ellos. Una evidencia podría no incluir todas las condiciones, porque algunas están en otro apartado del KID. Por eso **todos los fondos muestran un aviso general y su URL de origen** (con un enlace, si es `https`), y no se oculta ninguno por su verificación. Los textos extraídos se muestran sin interpretar Markdown ni HTML.

### Decisiones

- **ECS Express Mode:** crea el balanceador, el certificado HTTPS y la URL sin tener que definirlos uno a uno. Streamlit mantiene una conexión WebSocket con cada navegador y guarda las sesiones en memoria, así que necesita un proceso en marcha y no encaja bien en una Lambda. App Runner ya no admite clientes nuevos.
- **Una sola tarea (0,5 vCPU y 1 GB):** como las sesiones están en memoria, con varias tareas podrían perderse al cambiar de una a otra. A cambio, si la tarea falla, la web no está disponible hasta que ECS la sustituye. Durante un despliegue puede haber dos tareas.
- **Pocas llamadas a la API:** una llamada a `/fondos` sirve para todos los usuarios durante una hora (los filtros se aplican en memoria). Las evidencias de un fondo solo se piden al pulsar el botón y también se guardan una hora. La comprobación de estado (`/_stcore/health`) no llama a la API, así que no reactiva Aurora.
- **Errores:** la web espera hasta 130 segundos (la Lambda de la API se corta a los 120) y muestra un mensaje de carga. Los errores (503 con `Retry-After`, 429, tiempo agotado, respuestas que no son JSON...) no se guardan en la caché. Tampoco se repite la petición en la misma sesión hasta que el usuario pulsa **Reintentar**.
- **Permisos mínimos:** no hay rol de tarea, por lo que el código de la web no tiene permisos de AWS. El rol de ejecución solo descarga su imagen y escribe sus logs. El de infraestructura usa la política de AWS para Express Mode. El contenedor no se ejecuta como root.

### Coste y apagado

La web cuesta **unos 1,83 $ al día**, aunque no tenga visitas. Es una estimación para París, sin impuestos, que suma Fargate, el balanceador y 4 direcciones IPv4 públicas. No incluye el uso del balanceador (LCU), los logs, las alarmas, el tráfico, Aurora ni Lambda.

Para apagarla hay que poner `dashboard_activo` en `false` ([`variables.tf`](terraform/variables.tf)), revisar que el plan solo borre el servicio y desplegar. Después hay que comprobar en AWS que no queden tareas ni un balanceador. No se debe borrar el servicio desde la consola, porque el siguiente despliegue podría volver a crearlo. La API, Aurora y los datos no cambian. Si se vuelve a activar, **la URL puede cambiar**.

### Prueba en local

Se ejecuta desde `dashboard/`, para que Streamlit lea `.streamlit/config.toml`. No necesita credenciales de AWS. En PowerShell, con la URL de la salida `api_url`:

```powershell
cd dashboard
$env:API_URL = "https://<url-de-la-api>/"
python -m streamlit run app.py   # http://localhost:8501
```

## Ejecución en AWS Lambda

Cada etapa se empaqueta en su propia imagen Docker y se despliega como una función Lambda (la infraestructura se gestiona con Terraform, ver [Infraestructura](#infraestructura-terraform)):

| Etapa | Dockerfile | Función Lambda | Imagen en ECR (`336154067472.dkr.ecr.eu-west-3.amazonaws.com/...`) |
|---|---|---|---|
| 1. Descarga | `webscrapper/Dockerfile` | `pipeline-fondos-descarga` | `pipeline-fondos-webscrapper:<sha>` |
| 2. PDF → Markdown | `pdf_markdown/Dockerfile` | `pipeline-fondos-markdown` | `pipeline-fondos-pdf-to-markdown:<sha>` |
| 3. Extracción | `structured_output/Dockerfile` | `pipeline-fondos-extraccion` | `pipeline-fondos-structured-output:<sha>` |
| 4. Carga | `carga_bd/Dockerfile` | `pipeline-fondos-carga` | `pipeline-fondos-carga-bd:<sha>` |

Cada carpeta de etapa contiene:

- `Dockerfile`: copia `common/`, el script de la etapa y `app.py` en `${LAMBDA_TASK_ROOT}`. Se construye **desde la raíz del repo** (para poder copiar `common/`): `docker build -f pdf_markdown/Dockerfile .`
- `requirements.txt`: solo las dependencias de esa etapa, para que la imagen sea más pequeña. El `requirements.txt` de la raíz sigue siendo el del entorno local.
- `app.py`: `handler(event, context)`, que lee los parámetros del evento y llama directamente a la función de la etapa.

Cada script separa la lógica de la etapa en una función con parámetros normales; su `main()` solo lee la línea de comandos y la llama, igual que hace el `handler` con el evento:

| Etapa | Función | Claves del evento (todas opcionales) |
|---|---|---|
| 1 | `descargar_documentos(bucket, prefijo, fecha, delay)` del script de la gestora | `gestora` (`bestinver` o `azvalor`), `bucket`, `prefijo` (por defecto, la gestora), `fecha` (por defecto, el día de `time` o hoy), `delay`, `time` (hora programada del scheduler) |
| 2 | `convertir_pdfs(bucket, prefijo, fecha, ficheros, modo_ocr, idioma, sobrescribir, claves)` | `bucket`, `prefijo`, `fecha`, `ficheros` o `claves`, `ocr`, `idioma`, `sobrescribir` |
| 3 | `extraer_kids(bucket, prefijo, fecha, fondos, todos, claves)` | `bucket`, `prefijo`, `fecha`, `fondos`/`todos` o `claves` |
| 4 | `cargar_kids(bucket, prefijo, fecha, claves)` | `bucket`, `prefijo`, `fecha`, `claves` |

Los valores por defecto son los mismos que en la línea de comandos. Ejemplos:

```jsonc
{"fecha": "20261119"}                                                    // etapa 1 (Bestinver)
{"gestora": "azvalor", "fecha": "20261127"}                              // etapa 1 (Azvalor)
{"fecha": "20261119", "ocr": "auto", "sobrescribir": true,
 "ficheros": ["bestinfond_datos_fundamentales.pdf"]}                      // etapa 2
{"todos": true}                                                          // etapa 3: o "fondos": ["bestinver-renta"]
```

La Lambda devuelve el resumen que devuelve la función. Todas las etapas comparten estas claves (más detalle propio, como `convertidos` y `omitidos` en la etapa 2):

```jsonc
{"bucket": "pipeline-fondos-datos-336154067472", "prefijo": "bestinver", "fecha": "20261119",
 "claves": ["download/bestinver/20261119/bestinfond_datos_fundamentales.pdf", "..."],  // lo que deja listo la etapa
 "fallos": []}
```

### Ejecución programada (EventBridge Scheduler)

El schedule `descarga-bestinver-fondos` de **EventBridge Scheduler** (`cron(0 9 15 * ? *)`, zona horaria `Europe/Madrid`: el día 15 de cada mes a las 9:00) lanza la máquina de Step Functions `pipeline-fondos` (abajo) con este **Input**:

```json
{"time": "<aws.scheduler.scheduled-time>", "prefijo": "bestinver"}
```

La Lambda `pipeline-fondos-descarga` sirve para todas las gestoras: la clave `gestora` del evento elige el scraper (si falta, se usa `prefijo` cuando es una gestora conocida y, si no, `bestinver`; una gestora desconocida da `ValueError`). Por eso el Input anterior, que solo trae `prefijo`, descarga Bestinver. Cada invocación descarga **una sola gestora**, porque las etapas 2 y 3 trabajan sobre un único `prefijo`: para programar otra gestora hace falta **otro schedule** con su propio Input. Se añade en la variable `gestoras_adicionales` (gestora y expresión). Ahora incluye Azvalor, el día 15 a las 9:30 (`descarga-azvalor-fondos`), con este Input:

```json
{"time": "<aws.scheduler.scheduled-time>", "gestora": "azvalor"}
```

Scheduler sustituye `<aws.scheduler.scheduled-time>` por la hora programada (ISO 8601 en UTC) y el handler de la etapa 1 toma la carpeta de fecha del **día UTC de esa hora**, no del reloj: si el scheduler reintenta, escribe en la misma carpeta. Si el evento trae `fecha`, manda `fecha`. La expresión, la zona horaria y las gestoras son variables de Terraform (`programacion`, `zona_horaria`, `gestora` y `gestoras_adicionales`).

El handler de la etapa 1 también acepta el evento de una regla programada de EventBridge (`"detail-type": "Scheduled Event"`, con `time`): sus parámetros, si los hay, van en `detail`.

### Encadenamiento de etapas

La salida de cada etapa es un evento válido para la siguiente: con `claves`, la etapa 2 convierte solo los PDF que acaba de subir la etapa 1 (no toda la carpeta) y la etapa 3 extrae solo los KID de los `.md` de la etapa 2 (convertidos y omitidos; las fichas se ignoran). `claves` no se combina con `ficheros` (etapa 2) ni con `fondos`/`todos` (etapa 3). Si `claves` llega vacía, la etapa falla con `ErrorEtapa` (no hay nada que procesar). Los handlers aceptan el evento directo (invocación manual o Step Functions) o el sobre de Lambda Destinations (`{"responsePayload": ...}`), con `alm.evento_lambda`.

En AWS las encadena la máquina de estados **`pipeline-fondos`** (Step Functions con JSONata, definida en [`terraform/step_functions.tf`](terraform/step_functions.tf)):

```
Descarga ──> Markdown (Map: una invocación por PDF, hasta 5 a la vez) ──> Extraccion ──> Carga
```

- `Descarga` invoca la etapa 1 con la entrada de la ejecución.
- `Markdown` recorre las `claves` de la etapa 1 e invoca la etapa 2 con **un PDF por invocación** (así ninguna se acerca al límite de 15 minutos de Lambda por el OCR). Después junta las `claves` y los `fallos` de todas en un único evento.
- `Extraccion` invoca la etapa 3 con ese evento.
- `Carga` invoca la etapa 4 con los JSON extraídos. Los `fallos` de la salida final son solo los de la carga; los de las demás etapas se ven en la salida de cada una.

Cada tarea reintenta los errores transitorios del servicio Lambda; un `ErrorEtapa` o cualquier otro error del código hace fallar la ejecución. Para lanzarla a mano: consola de Step Functions → *Start execution* con, por ejemplo, `{"fecha": "20261119", "prefijo": "bestinver"}`.

Para lanzar todas las gestoras en una sola ejecución, un estado `Map` sobre `["bestinver", "azvalor"]` podría ejecutar en cada rama las cuatro tareas, con `{"gestora": <elemento>}` como entrada de la etapa 1 (no está implementado en `step_functions.tf`).

Los fallos de documentos sueltos no hacen fallar la invocación (el detalle queda en el resumen y en CloudWatch Logs). Un error que impide ejecutar la etapa sí la hace fallar: `ErrorEtapa` (bucket inaccesible, no hay carpeta de fecha o nada que procesar) o `ValueError` (fecha o modo de OCR no válidos). Por consola, esos mismos errores se muestran y el script termina con código 1.

## Infraestructura (Terraform)

Toda la infraestructura de AWS (región `eu-west-3`) se define con Terraform en [`terraform/`](terraform/). El estado está en S3 (`s3://pipeline-fondos-estado-336154067472/pipeline-fondos/terraform.tfstate`, con bloqueo por fichero `.tflock`).

| Fichero | Recursos |
|---|---|
| `etapas.tf` | Lista de etapas: carpeta, repositorio ECR, función Lambda, memoria, timeout y carpetas del bucket que lee y escribe. También la lista de repositorios (`local.repositorios`), que incluye los de la API y la aplicación web. |
| `s3.tf` | Bucket `pipeline-fondos-datos-336154067472` (con `prevent_destroy`) y su bloqueo de acceso público. |
| `ecr.tf` | Un repositorio ECR por etapa, otro para la API y otro para la aplicación web, con política de ciclo de vida (se conservan las 10 últimas imágenes). |
| `aurora.tf` | Aurora PostgreSQL Serverless v2 (se pausa cuando no se usa), con Data API, contraseña en Secrets Manager y sin acceso por red. |
| `api.tf` | API: Lambda, Function URL, rol, grupo de logs y secreto (vacío) del usuario de solo lectura. |
| `dashboard.tf` | Aplicación web: clúster y servicio de ECS Express Mode, roles de ejecución y de infraestructura, y grupo de logs. Express Mode gestiona fuera de Terraform el balanceador, el certificado y los grupos de seguridad. |
| `lambda.tf` | Las cuatro funciones Lambda de las etapas, de tipo imagen, y sus grupos de logs (retención de 30 días). |
| `iam.tf` | Un rol por etapa con permisos mínimos: `s3:ListBucket` en el bucket, lectura de la carpeta de la etapa anterior, lectura/escritura de la suya en la etapa 3, `bedrock:InvokeModel`; la etapa 4 solo lee del bucket y usa la Data API y el secreto de la base de datos. |
| `step_functions.tf` | Máquina de estados `pipeline-fondos` y su rol. |
| `scheduler.tf` | Schedules mensuales (uno por gestora) que lanzan la máquina de estados, y su rol. |
| `despliegue.tf` | Política `pipeline-fondos-despliegue`, asociada al rol `miax-github-deploy-fondos` de GitHub Actions, con los permisos para aplicar este Terraform. |
| `variables.tf`, `outputs.tf` | Variables (región, bucket, programación, paralelismo de la etapa 2, retención de logs...) y salidas. |

Terraform crea el bucket de datos y los demás recursos del pipeline. El bucket de estado, el proveedor OIDC de GitHub (compartido con otros proyectos) y el rol `miax-github-deploy-fondos` (exclusivo de este) se crean fuera de Terraform, que solo asocia al rol la política de despliegue.

Memoria y timeout de cada Lambda: descarga 256 MB y 5 min; Markdown 3008 MB y 15 min (por invocación se convierte un PDF); extracción 512 MB y 15 min; carga 256 MB y 5 min; API 512 MB y 2 min.

### Etiquetas de imagen

Cada imagen (de las etapas, de la API y de la aplicación web) se etiqueta con el **SHA del último commit que cambió su carpeta o `common/`**. Lo calcula [`terraform/etiquetas_imagen.sh`](terraform/etiquetas_imagen.sh), que genera la variable `etiquetas_imagen` en `terraform/imagenes.auto.tfvars.json` (no se versiona). Así, si solo cambia `pdf_markdown/`, solo cambia la etiqueta de esa etapa y Terraform solo actualiza esa Lambda; un cambio en `common/` cambia las seis (también las de la API y la web, aunque no lo usan). Solo cuenta lo que está commiteado.

### Desplegar desde cero

Resumen del orden. Los detalles están en los apartados siguientes y en el de cada pieza.

1. **Fuera de Terraform:** crear el bucket del estado, el proveedor OIDC de GitHub (si la cuenta no lo tiene) y un rol que GitHub Actions pueda asumir desde la rama `main` del repositorio. Poner esos nombres y la cuenta en [`versions.tf`](terraform/versions.tf), [`variables.tf`](terraform/variables.tf) y [`deploy.yaml`](.github/workflows/deploy.yaml).
2. **Repositorios e imágenes:** en local, con credenciales de administrador, generar las etiquetas, crear los repositorios de ECR (`terraform apply -target=aws_ecr_repository.etapa`) y construir y subir cada imagen desde la raíz del repo (`docker build --platform linux/amd64 --provenance=false -f <carpeta>/Dockerfile .`).
3. **Infraestructura:** `terraform apply` en local. Crea, entre otras cosas, la política que necesita el workflow. Aurora y el servicio de la web tardan varios minutos.
4. **Datos:** lanzar la máquina de Step Functions una vez por gestora, por ejemplo con `{"gestora": "azvalor"}`. Después se ejecuta sola cada mes. La carga crea la tabla `kids` y la vista `kids_actuales`.
5. **Usuario de la API:** `python scripts/crear_usuario_lectura.py` ([Usuario de solo lectura](#usuario-de-solo-lectura)). Necesita que exista la vista.
6. **URL:** `terraform output api_url` y `terraform output dashboard_url`.

A partir de ahí, cada push a `main` despliega con GitHub Actions. Si un cambio necesita permisos nuevos, la política de despliegue se aplica antes en local.

### Retomar tras la baja

El 3/12/2026 se borró con `terraform destroy` todo lo que gestiona Terraform (61 recursos), **datos incluidos** (bucket de datos y Aurora). Antes se quitaron en local, sin commitear, las protecciones que lo impiden: `deletion_protection` de Aurora, `prevent_destroy` del bucket, `force_delete` de ECR y los 30 días de recuperación del secreto. El código del repositorio las conserva, así que un despliegue nuevo vuelve a crearlas.

Situación después de la baja:

- **Siguen existiendo**, sin coste apreciable: el bucket del estado (con el estado vacío), el rol `miax-github-deploy-fondos` (sin la política `pipeline-fondos-despliegue`) y el proveedor OIDC de GitHub.
- **El workflow `Deploy` está desactivado** en GitHub, para que un push a `main` no vuelva a crear la infraestructura.
- **Copia del bucket de datos** (180 ficheros: PDF, Markdown y JSON de todas las fechas) en `descargas/copia-bucket-datos/`. Solo existe en local: no se versiona.

Para volver a desplegar:

1. Seguir [Desplegar desde cero](#desplegar-desde-cero) desde el paso 2 (el paso 1 sigue hecho). El paso 3 también recrea la política del rol de despliegue.
2. Datos, en lugar del paso 4 o además de él:
   - **Documentos nuevos:** lanzar la máquina de Step Functions una vez por gestora.
   - **Recuperar el histórico:** subir la copia (`aws s3 sync descargas/copia-bucket-datos s3://pipeline-fondos-datos-336154067472`) y cargar cada carpeta de `extraction/` en orden de fecha con `python carga_bd/cargar_kids.py --prefijo <gestora> --fecha <AAAAMMDD>`.
3. Crear el usuario de la API (paso 5).
4. Reactivar el workflow: `gh workflow enable deploy.yaml --repo diegomuGit/miax-aws-webscrapper-fondos`.
5. Las URL de la API y de la web serán otras: actualizar la tabla del principio con `terraform output`.

### Uso en local

Desde Git Bash, con credenciales de AWS con permisos de administrador:

```bash
bash terraform/etiquetas_imagen.sh > terraform/imagenes.auto.tfvars.json
cd terraform
terraform init
terraform plan
terraform apply
```

La política `pipeline-fondos-despliegue` (que da al rol `miax-github-deploy-fondos` permisos para leer el estado y gestionar IAM) se crea con el primer `apply` en local; si se cambian sus permisos y el workflow deja de tenerlos, hay que volver a aplicarla en local. Los permisos que necesite un recurso nuevo se aplican antes del push a `main`. El workflow puede consultar el secreto de la API, pero no leer la contraseña ni crear, cambiar o borrar el secreto: eso se hace en local.

Para la aplicación web, antes del primer push se aplican en local la política de despliegue, el clúster de ECS y los dos roles con sus permisos. El workflow crea el repositorio, la imagen, el grupo de logs y el servicio. El primer despliegue puede tardar bastante más que los de las Lambdas, porque espera a que el servicio esté estable.

Si se aplica en local con una etiqueta cuya imagen aún no está en ECR, la actualización de la Lambda falla: en el primer despliegue hay que crear antes los repositorios ECR y subir las imágenes a mano; después, basta con hacer push a `main` y dejar que el workflow las construya.

### Despliegue (GitHub Actions)

El workflow [`.github/workflows/deploy.yaml`](.github/workflows/deploy.yaml) se ejecuta en cada push a `main` (o a mano con *Run workflow*) y no permite dos ejecuciones a la vez. Se autentica en AWS por OIDC con el rol `miax-github-deploy-fondos` y tiene tres jobs:

1. **Preparar** (`preparar`): genera las etiquetas de imagen, aplica solo los repositorios de ECR (`terraform apply -target=aws_ecr_repository.etapa`, para que existan antes de subir imágenes) y comprueba qué etapas no tienen todavía en ECR la imagen con su etiqueta.
2. **Construir** (`construir`): con una matriz con esas etapas, construye cada imagen (desde la raíz del repo, para poder copiar `common/`) y la sube a ECR. Si todas las imágenes ya existen, no se ejecuta.
3. **Terraform apply** (`aplicar`): `terraform plan` y `apply` de toda la infraestructura. Solo se ejecuta si no ha fallado ninguna imagen.

Por tanto, un cambio en `terraform/` se aplica sin reconstruir imágenes; un cambio en la carpeta de una etapa, en `api/` o en `dashboard/` reconstruye y despliega solo esa imagen; uno en `common/`, todas; y un cambio en otros ficheros (README, `CLAUDE.md`...) termina con un plan sin cambios.

Para añadir una etapa: su carpeta con `Dockerfile`, una entrada en `local.etapas` (`terraform/etapas.tf`) con la misma clave que la carpeta y un repositorio ECR cuyo nombre empiece por `pipeline-fondos-` (el rol de despliegue solo puede gestionar los repositorios con ese prefijo) y, si se encadena, su estado en `terraform/step_functions.tf`.

## Limitaciones conocidas

- **Evidencias incompletas:** la verificación solo comprueba que el texto de la evidencia aparece en el KID, no que incluya todas las condiciones. El 1/12/2026 faltaba en dos fondos de Azvalor la comisión del 3 % por reembolsar antes de un año. Se corrigió pidiendo al modelo todo el texto de cada coste (commit `5edb0fb`) y volviendo a extraer Azvalor, pero no se puede garantizar que no vuelva a pasar. Además, algunas excepciones están en otro apartado del KID. Por eso la web avisa en todos los fondos y enlaza al PDF.
- **Sin revisión manual de cada dato:** no se ha comparado cada valor extraído con su PDF.
- **Primera consulta lenta:** Aurora se pausa a los 5 minutos sin uso y tarda en reactivarse. La API responde 503 si no lo consigue en unos 60 segundos.
- **Acceso público:** cualquiera puede llamar a la API o abrir la web y reactivar Aurora, que tiene un coste (como máximo 1 ACU). La API se puede cerrar con `api_publica = false`.
- **Concurrencia:** la cuenta admite 10 ejecuciones de Lambda a la vez, compartidas por el pipeline y la API.
- **Aplicación web:** usa una sola tarea, así que no está disponible mientras ECS la sustituye si falla. Cuesta unos 1,83 $ al día aunque no tenga visitas ([Coste y apagado](#coste-y-apagado)).
- **Posible error sin comprobar:** si una gestora publica un PDF nuevo y se vuelve a ejecutar el mismo día, la etapa 2 conserva el Markdown anterior (salvo con `--sobrescribir`), pero la etapa 4 calcula el SHA-256 del PDF nuevo. Se ha deducido del código, no se ha reproducido.
- **Sin pruebas automáticas** en el repositorio ni en el workflow.

## Próximas etapas

- [x] Extraer información de los KID descargados (PDF → Markdown → datos estructurados).
- [x] Leer los PDF de S3 y guardar los Markdown y los datos extraídos en S3.
- [x] Añadir una segunda gestora (Azvalor).
- [x] Cargar los datos en PostgreSQL sin duplicados.
- [x] Crear una API HTTP de solo lectura.
- [x] Crear la aplicación web, que lee los datos solo de la API.
- [ ] Añadir más gestoras (p. ej. Cobas AM).
