"""Carga en Aurora PostgreSQL (RDS Data API) los datos extraídos de los KID.

Lee los JSON de s3://<bucket>/extraction/<prefijo>/<AAAAMMDD>/ y, del PDF original en download/,
la URL de origen, la fecha de descarga y el contenido. El SHA-256 del PDF identifica el documento:
si se procesa dos veces, se actualiza su fila en lugar de duplicarla.

Necesita las variables de entorno BD_CLUSTER_ARN, BD_SECRET_ARN y BD_NOMBRE.

Uso:
    python carga_bd/cargar_kids.py --prefijo azvalor                   # última fecha
    python carga_bd/cargar_kids.py --prefijo azvalor --fecha 20261129  # una fecha concreta
"""

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path, PurePosixPath

import boto3
from botocore.exceptions import BotoCoreError, ClientError

# Raíz del repo en el path para poder importar el paquete común al ejecutar el script directamente
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import almacenamiento_s3 as alm  # noqa: E402

# Aurora se pausa cuando no se usa y puede tardar 30 segundos o más en reactivarse
INTENTOS_REACTIVACION = 24
ESPERA_REACTIVACION = 5  # segundos

# La Data API solo admite una sentencia por llamada
ESQUEMA = (
    """
    CREATE TABLE IF NOT EXISTS kids (
        hash_pdf text PRIMARY KEY,
        fuente text NOT NULL,
        isin text NOT NULL CHECK (length(isin) = 12),
        nombre_producto text NOT NULL,
        nombre_clase text,
        gestora text NOT NULL,
        fecha_documento date,
        sri smallint NOT NULL CHECK (sri BETWEEN 1 AND 7),
        periodo_mantenimiento_anios numeric,
        gastos_corrientes_pct numeric,
        costes_entrada_pct numeric,
        costes_salida_pct numeric,
        evidencias jsonb NOT NULL,
        verificacion jsonb NOT NULL,
        modelo text NOT NULL,
        url_origen text NOT NULL,
        primera_descarga timestamptz NOT NULL,
        ultima_descarga timestamptz NOT NULL,
        clave_pdf text NOT NULL,
        clave_json text NOT NULL,
        cargado_en timestamptz NOT NULL DEFAULT now()
    )
    """,
    # La versión más reciente del KID de cada ISIN
    """
    CREATE OR REPLACE VIEW kids_actuales AS
    SELECT DISTINCT ON (isin) *
    FROM kids
    ORDER BY isin, fecha_documento DESC NULLS LAST, ultima_descarga DESC, hash_pdf
    """,
)

# Columnas que se cargan y su tipo. Los parámetros se envían como texto y se convierten con CAST
COLUMNAS = {
    "hash_pdf": "text",
    "fuente": "text",
    "isin": "text",
    "nombre_producto": "text",
    "nombre_clase": "text",
    "gestora": "text",
    "fecha_documento": "date",
    "sri": "smallint",
    "periodo_mantenimiento_anios": "numeric",
    "gastos_corrientes_pct": "numeric",
    "costes_entrada_pct": "numeric",
    "costes_salida_pct": "numeric",
    "evidencias": "jsonb",
    "verificacion": "jsonb",
    "modelo": "text",
    "url_origen": "text",
    "primera_descarga": "timestamptz",
    "ultima_descarga": "timestamptz",
    "clave_pdf": "text",
    "clave_json": "text",
}
# Al repetir un documento se conservan la primera y la última fecha en que se descargó
AL_ACTUALIZAR = {
    "primera_descarga": "LEAST(kids.primera_descarga, EXCLUDED.primera_descarga)",
    "ultima_descarga": "GREATEST(kids.ultima_descarga, EXCLUDED.ultima_descarga)",
}
LISTA_COLUMNAS = ", ".join(COLUMNAS)
LISTA_VALORES = ", ".join(f"CAST(:{c} AS {tipo})" for c, tipo in COLUMNAS.items())
LISTA_CAMBIOS = ", ".join(
    f"{c} = " + AL_ACTUALIZAR.get(c, f"EXCLUDED.{c}") for c in COLUMNAS if c != "hash_pdf"
)
INSERTAR = f"""
    INSERT INTO kids ({LISTA_COLUMNAS})
    VALUES ({LISTA_VALORES})
    ON CONFLICT (hash_pdf) DO UPDATE SET {LISTA_CAMBIOS}, cargado_en = now()
    RETURNING (xmax = 0) AS insertado
"""


class BaseDatos:
    """Ejecuta sentencias con la Data API y espera si Aurora se está reactivando."""

    def __init__(self):
        try:
            self.conexion = {
                "resourceArn": os.environ["BD_CLUSTER_ARN"],
                "secretArn": os.environ["BD_SECRET_ARN"],
                "database": os.environ["BD_NOMBRE"],
            }
        except KeyError as e:
            raise alm.ErrorEtapa(f"falta la variable de entorno {e}") from e
        region = self.conexion["resourceArn"].split(":")[3]
        self.cliente = boto3.client("rds-data", region_name=region)

    def ejecutar(self, sql: str, valores: dict | None = None) -> dict:
        parametros = [
            {"name": nombre, "value": {"isNull": True} if valor is None else {"stringValue": str(valor)}}
            for nombre, valor in (valores or {}).items()
        ]
        for intento in range(1, INTENTOS_REACTIVACION + 1):
            try:
                return self.cliente.execute_statement(**self.conexion, sql=sql, parameters=parametros)
            except ClientError as e:
                if e.response["Error"]["Code"] != "DatabaseResumingException" or intento == INTENTOS_REACTIVACION:
                    raise
                print(f"  Aurora se está reactivando, reintento en {ESPERA_REACTIVACION} s")
                time.sleep(ESPERA_REACTIVACION)


def preparar_registro(s3, bucket: str, prefijo: str, clave_json: str) -> dict:
    """Fila de la tabla kids a partir del JSON de la etapa 3 y de su PDF original."""
    extraccion = json.loads(alm.leer(s3, bucket, clave_json))
    datos = extraccion["datos"]
    ruta = PurePosixPath(clave_json)
    clave_pdf = str(PurePosixPath(alm.CARPETA_DESCARGA, *ruta.parts[1:]).with_suffix(".pdf"))
    pdf, metadatos = alm.leer_con_metadatos(s3, bucket, clave_pdf)

    registro = {campo: valor for campo, valor in datos.items() if campo in COLUMNAS}
    evidencias = {
        campo.removesuffix("_evidencia"): valor
        for campo, valor in datos.items() if campo.endswith("_evidencia")
    }
    return registro | {
        "hash_pdf": hashlib.sha256(pdf).hexdigest(),
        "fuente": prefijo.strip("/"),
        "evidencias": json.dumps(evidencias, ensure_ascii=False),
        "verificacion": json.dumps(extraccion["verificacion_evidencias"], ensure_ascii=False),
        "modelo": extraccion["modelo"],
        "url_origen": metadatos["url-origen"],
        "primera_descarga": metadatos["fecha-descarga"],
        "ultima_descarga": metadatos["fecha-descarga"],
        "clave_pdf": clave_pdf,
        "clave_json": clave_json,
    }


def cargar_kids(
    bucket: str = alm.BUCKET_POR_DEFECTO,
    prefijo: str = alm.PREFIJO_POR_DEFECTO,
    fecha: str | None = None,
    claves: list[str] | None = None,
) -> dict:
    """Carga en la tabla kids los JSON de extraction/<prefijo>/<fecha>/ sin duplicar documentos.

    `fecha` por defecto es la más reciente. Con `claves` (la salida de la etapa 3) solo se cargan
    esos JSON. Devuelve un resumen con los JSON cargados (`claves`), cuántas filas son nuevas
    (`insertados`) o ya existían (`actualizados`) y los fallos.
    """
    s3 = alm.conectar(bucket)
    fecha = alm.resolver_fecha(s3, bucket, alm.CARPETA_EXTRACCION, prefijo, fecha)
    origen = alm.carpeta(alm.CARPETA_EXTRACCION, prefijo, fecha)
    print(f"Origen: s3://{bucket}/{origen}/\n")

    if claves is None:
        claves_json = alm.listar_claves(s3, bucket, origen, ".json")
    else:
        claves_json = []
        for clave in dict.fromkeys(claves):
            ruta = PurePosixPath(clave)
            if str(ruta.parent) == origen and ruta.suffix == ".json":
                claves_json.append(clave)
            else:
                print(f"AVISO: '{clave}' no es un JSON de s3://{bucket}/{origen}/, se ignora")
    if not claves_json:
        raise alm.ErrorEtapa(f"no hay ningún JSON que cargar en s3://{bucket}/{origen}/")

    bd = BaseDatos()
    try:
        for sentencia in ESQUEMA:
            bd.ejecutar(sentencia)
    except (BotoCoreError, ClientError) as e:
        raise alm.ErrorEtapa(f"no se puede preparar la base de datos: {e}") from e

    cargados, insertados, fallos = [], 0, []
    for i, clave in enumerate(claves_json, 1):
        nombre = PurePosixPath(clave).name
        print(f"[{i}/{len(claves_json)}] {nombre}")
        try:
            registro = preparar_registro(s3, bucket, prefijo, clave)
            respuesta = bd.ejecutar(INSERTAR, registro)
            insertados += int(respuesta["records"][0][0]["booleanValue"])
            cargados.append(clave)
        except Exception as error:  # un JSON que falle no debe parar el resto
            print(f"    ERROR: {error}")
            fallos.append({"fichero": nombre, "error": str(error)})
    if not cargados:
        raise alm.ErrorEtapa(f"no se ha podido cargar ningún JSON; primer error: {fallos[0]['error']}")

    actualizados = len(cargados) - insertados
    print("\nResumen:")
    print(f"  Cargados: {len(cargados)} ({insertados} nuevos, {actualizados} actualizados)")
    print(f"  Fallos: {len(fallos)}")
    return {
        "bucket": bucket, "prefijo": prefijo, "fecha": fecha, "origen": origen, "claves": cargados,
        "insertados": insertados, "actualizados": actualizados, "fallos": fallos,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bucket", default=alm.BUCKET_POR_DEFECTO, help="Bucket de S3")
    parser.add_argument("--prefijo", default=alm.PREFIJO_POR_DEFECTO, help="Gestora (carpeta dentro de cada etapa)")
    parser.add_argument(
        "--fecha", type=alm.fecha_valida,
        help="Carpeta de fecha AAAAMMDD (por defecto, la más reciente en extraction/)",
    )
    parser.add_argument("--claves", nargs="+", help="Claves de S3 de los JSON que se cargan")
    args = parser.parse_args()
    try:
        resumen = cargar_kids(args.bucket, args.prefijo, args.fecha, args.claves)
    except alm.ErrorEtapa as e:
        print(f"[error] {e}")
        return 1
    return 1 if resumen["fallos"] else 0


if __name__ == "__main__":
    sys.exit(main())
