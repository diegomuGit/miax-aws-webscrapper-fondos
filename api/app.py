"""API HTTP de solo lectura con los datos de los KID (FastAPI en AWS Lambda con Function URL).

No es una etapa del pipeline: lee de PostgreSQL lo que deja la etapa 4. Mangum convierte cada
petición de la Function URL en una petición de FastAPI.

En local (con las variables de entorno de consultas.py):
    python -m uvicorn app:app --app-dir api --port 8000
"""

from datetime import date, datetime
from typing import Annotated

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, HTTPException, Path, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse
from mangum import Mangum
from pydantic import BaseModel, Field

import consultas

DESCRIPCION = """
Datos de los KID (Documento de Datos Fundamentales) de fondos de inversión, extraídos con un LLM.

- **Costes con condiciones:** algunos costes dependen de una fecha o del tiempo que se mantiene la
  inversión. Lee siempre el porcentaje junto a su evidencia (`..._evidencia`), el texto del KID
  del que se ha extraído. Por eso no se puede filtrar por costes de entrada o de salida.
- **Verificación:** `true` indica que la evidencia se ha encontrado en el documento. `false` no
  significa que el dato sea incorrecto: hay que revisarlo en el PDF (`url_origen`).
- **Tiempo de respuesta:** la base de datos se pausa cuando no se usa. La primera consulta puede
  tardar un minuto; si responde 503, hay que repetirla pasados unos segundos.
"""

DESCRIPCION_EVIDENCIA = "Texto del KID del que se ha extraído el valor anterior, con sus condiciones"


class Fondo(BaseModel):
    """Datos del KID más reciente de un fondo. Los que no aparecen en el documento son null."""

    isin: str
    nombre_producto: str
    nombre_clase: str | None
    gestora: str
    fuente: str = Field(description="Web de la que se ha descargado el documento (p. ej. azvalor)")
    fecha_documento: date | None = Field(description="Fecha de validez del KID")
    sri: int = Field(description="Indicador resumido de riesgo, de 1 a 7")
    periodo_mantenimiento_anios: float | None
    gastos_corrientes_pct: float | None = Field(description="% anual")
    gastos_corrientes_pct_evidencia: str | None = Field(description=DESCRIPCION_EVIDENCIA)
    costes_entrada_pct: float | None = Field(description="%. Puede depender de una condición: ver su evidencia")
    costes_entrada_pct_evidencia: str | None = Field(description=DESCRIPCION_EVIDENCIA)
    costes_salida_pct: float | None = Field(description="%. Puede depender de una condición: ver su evidencia")
    costes_salida_pct_evidencia: str | None = Field(description=DESCRIPCION_EVIDENCIA)
    url_origen: str = Field(description="URL del PDF en la web de la gestora")
    primera_descarga: datetime
    ultima_descarga: datetime


class FondoDetalle(Fondo):
    """Datos de un fondo con las evidencias de todos los campos y su verificación."""

    evidencias: dict[str, str | None]
    verificacion: dict[str, bool] = Field(description="Si la evidencia de cada campo se ha encontrado en el KID")
    modelo: str = Field(description="Modelo de Bedrock que ha extraído los datos")
    hash_pdf: str = Field(description="SHA-256 del PDF, que identifica el documento")


class ListaFondos(BaseModel):
    total: int
    fondos: list[Fondo]


class Error(BaseModel):
    detail: str


ERRORES_BD = {
    500: {"model": Error, "description": "No se ha podido consultar la base de datos"},
    503: {"model": Error, "description": "La base de datos se está reactivando"},
}

app = FastAPI(title="API de fondos", version="1.0.0", description=DESCRIPCION)


@app.exception_handler(consultas.BaseDatosReactivandose)
def responder_reactivacion(request: Request, error: consultas.BaseDatosReactivandose) -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"detail": "La base de datos se está reactivando. Vuelve a intentarlo en unos segundos."},
        headers={"Retry-After": "15"},
    )


@app.exception_handler(ClientError)
@app.exception_handler(BotoCoreError)
def responder_error_bd(request: Request, error: Exception) -> JSONResponse:
    print(f"ERROR al consultar la base de datos: {error}")  # el detalle solo queda en los logs
    return JSONResponse(status_code=500, content={"detail": "No se ha podido consultar la base de datos."})


@app.get("/", include_in_schema=False)
def inicio() -> RedirectResponse:
    return RedirectResponse("/docs")


@app.get("/salud", summary="Comprobar que la API responde (no consulta la base de datos)")
def salud() -> dict[str, str]:
    return {"estado": "ok"}


@app.get("/fondos", summary="Listar y filtrar los fondos", responses=ERRORES_BD)
def listar_fondos(
    texto: Annotated[str | None, Query(min_length=1, max_length=100, description="Parte del nombre, la clase o el ISIN")] = None,
    fuente: Annotated[str | None, Query(min_length=1, max_length=50, description="Web de origen: bestinver o azvalor")] = None,
    sri_min: Annotated[int | None, Query(ge=1, le=7, description="SRI mínimo")] = None,
    sri_max: Annotated[int | None, Query(ge=1, le=7, description="SRI máximo")] = None,
    gastos_max: Annotated[
        float | None,
        Query(ge=0, le=100, description="Gastos corrientes máximos, en %. Excluye los fondos sin ese dato"),
    ] = None,
) -> ListaFondos:
    fondos = consultas.listar_fondos(
        texto=texto, fuente=fuente, sri_min=sri_min, sri_max=sri_max, gastos_max=gastos_max,
    )
    return ListaFondos(total=len(fondos), fondos=fondos)


@app.get(
    "/fondos/{isin}",
    summary="Ver un fondo con todas sus evidencias",
    responses={404: {"model": Error, "description": "No hay ningún fondo con ese ISIN"}} | ERRORES_BD,
)
def obtener_fondo(
    isin: Annotated[str, Path(pattern=r"^[A-Za-z]{2}[A-Za-z0-9]{9}[0-9]$", description="ISIN (12 caracteres)")],
) -> FondoDetalle:
    fondo = consultas.obtener_fondo(isin.upper())
    if fondo is None:
        raise HTTPException(status_code=404, detail="No hay ningún fondo con ese ISIN.")
    return FondoDetalle(**fondo)


# Punto de entrada de Lambda. FastAPI no usa aquí eventos de inicio ni de cierre (lifespan)
handler = Mangum(app, lifespan="off")
