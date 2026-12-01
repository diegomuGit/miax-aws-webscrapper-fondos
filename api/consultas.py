"""Consultas de la API sobre la vista kids_actuales, con la RDS Data API.

Usa el secreto del usuario api_lectura, que solo puede leer esa vista. El SQL es fijo y los valores
de los filtros se envían siempre como parámetros. PostgreSQL devuelve cada fila como JSON, así no
hay que convertir a mano los tipos de la Data API.

Necesita las variables de entorno BD_CLUSTER_ARN, BD_SECRET_ARN (el secreto de lectura, no el del
administrador) y BD_NOMBRE.
"""

import json
import os
import time
from functools import lru_cache

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

# Aurora se pausa cuando no se usa. La primera llamada la reactiva y falla con uno de estos errores:
# suele tardar unos 15 segundos, y 30 o más si lleva más de un día en pausa.
ERRORES_REACTIVACION = {"DatabaseResumingException", "DatabaseUnavailableException"}
ESPERA_MAXIMA = 60  # segundos
ESPERA_REACTIVACION = 3  # segundos entre intentos

# Cada coste va con su evidencia: algunos dependen de una condición que solo está en ese texto
COLUMNAS_FONDO = """
    isin, nombre_producto, nombre_clase, gestora, fuente, fecha_documento, sri,
    periodo_mantenimiento_anios,
    gastos_corrientes_pct,
    evidencias->>'gastos_corrientes_pct' AS gastos_corrientes_pct_evidencia,
    costes_entrada_pct,
    evidencias->>'costes_entrada_pct' AS costes_entrada_pct_evidencia,
    costes_salida_pct,
    evidencias->>'costes_salida_pct' AS costes_salida_pct_evidencia,
    url_origen, primera_descarga, ultima_descarga
"""
COLUMNAS_DETALLE = f"{COLUMNAS_FONDO}, evidencias, verificacion, modelo, hash_pdf"

# Condición SQL de cada filtro. Solo se usan estos textos; el valor va como parámetro (:nombre)
CONDICIONES = {
    "isin": "isin = CAST(:isin AS text)",
    "texto": "strpos(lower(concat_ws(' ', nombre_producto, nombre_clase, isin)), lower(CAST(:texto AS text))) > 0",
    "fuente": "fuente = CAST(:fuente AS text)",
    "sri_min": "sri >= CAST(:sri_min AS smallint)",
    "sri_max": "sri <= CAST(:sri_max AS smallint)",
    "gastos_max": "gastos_corrientes_pct <= CAST(:gastos_max AS numeric)",
}


class BaseDatosReactivandose(RuntimeError):
    """Aurora sigue reactivándose después de ESPERA_MAXIMA segundos."""


@lru_cache(maxsize=1)
def conectar() -> tuple:
    """Cliente de la Data API y parámetros de conexión (se crean en la primera consulta)."""
    conexion = {
        "resourceArn": os.environ["BD_CLUSTER_ARN"],
        "secretArn": os.environ["BD_SECRET_ARN"],
        "database": os.environ["BD_NOMBRE"],
    }
    region = conexion["resourceArn"].split(":")[3]
    # La Data API cancela las consultas a los 45 segundos, así que la lectura debe esperar algo más
    config = Config(connect_timeout=5, read_timeout=50, retries={"mode": "standard", "total_max_attempts": 2})
    return boto3.client("rds-data", region_name=region, config=config), conexion


def ejecutar(sql: str, valores: dict) -> list[dict]:
    """Ejecuta una consulta que devuelve una columna de texto con JSON. Espera si Aurora se reactiva."""
    cliente, conexion = conectar()
    parametros = [{"name": nombre, "value": {"stringValue": str(valor)}} for nombre, valor in valores.items()]
    limite = time.monotonic() + ESPERA_MAXIMA
    while True:
        try:
            respuesta = cliente.execute_statement(**conexion, sql=sql, parameters=parametros)
            return [json.loads(fila[0]["stringValue"]) for fila in respuesta["records"]]
        except ClientError as e:
            if e.response["Error"]["Code"] not in ERRORES_REACTIVACION:
                raise
            if time.monotonic() + ESPERA_REACTIVACION > limite:
                raise BaseDatosReactivandose("la base de datos se está reactivando") from e
            print(f"Aurora se está reactivando, reintento en {ESPERA_REACTIVACION} s")
            time.sleep(ESPERA_REACTIVACION)


def consultar(columnas: str, filtros: dict) -> list[dict]:
    """Filas de kids_actuales que cumplen los filtros indicados (los que son None no se aplican)."""
    valores = {nombre: valor for nombre, valor in filtros.items() if valor is not None}
    condiciones = " AND ".join(CONDICIONES[nombre] for nombre in valores) or "true"
    sql = f"""
        SELECT CAST(row_to_json(f) AS text)
        FROM (SELECT {columnas} FROM kids_actuales WHERE {condiciones}) AS f
        ORDER BY f.nombre_producto, f.isin
    """
    return ejecutar(sql, valores)


def listar_fondos(**filtros) -> list[dict]:
    return consultar(COLUMNAS_FONDO, filtros)


def obtener_fondo(isin: str) -> dict | None:
    filas = consultar(COLUMNAS_DETALLE, {"isin": isin})
    return filas[0] if filas else None
