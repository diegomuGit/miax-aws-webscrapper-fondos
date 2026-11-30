"""Handler de AWS Lambda para la etapa 4 (carga de los KID en PostgreSQL).

Evento (todas las claves son opcionales):
    {"bucket": "pipeline-fondos-datos-336154067472", "prefijo": "bestinver", "fecha": "AAAAMMDD",
     "claves": ["extraction/<prefijo>/<fecha>/<slug>_datos_fundamentales.json", ...]}
Sin "claves" se cargan todos los JSON de la carpeta y, sin "fecha", los de la más reciente.
El resumen de la etapa 3 es un evento válido.
"""

from cargar_kids import cargar_kids
from common import almacenamiento_s3 as alm


def handler(event, context):
    event = alm.evento_lambda(event)
    return cargar_kids(
        bucket=event.get("bucket", alm.BUCKET_POR_DEFECTO),
        prefijo=event.get("prefijo", alm.PREFIJO_POR_DEFECTO),
        fecha=event.get("fecha"),
        claves=event.get("claves"),
    )
