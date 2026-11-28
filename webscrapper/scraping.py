"""Código común de los scrapers de gestoras (etapa 1).

Cada gestora tiene su script `descargar_kids_<gestora>.py` con lo que depende de su web
(URL de entrada, XPath y textos de los enlaces). Aquí queda lo que comparten: las peticiones
HTTP, la normalización de textos y el bucle que descarga los PDF y los sube a S3.
"""

import argparse
import re
import sys
import time
import unicodedata
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests
from botocore.exceptions import BotoCoreError, ClientError
from lxml import html

# Raíz del repo en el path para poder importar el paquete común al ejecutar los scripts directamente
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import almacenamiento_s3 as alm  # noqa: E402

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9",
}


def normalizar(texto: str) -> str:
    """Minúsculas, sin acentos y con espacios colapsados."""
    texto = unicodedata.normalize("NFKD", texto)
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", texto).strip().lower()


def nueva_sesion() -> requests.Session:
    """Sesión HTTP con el User-Agent de navegador."""
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def obtener_arbol(session: requests.Session, url: str) -> html.HtmlElement:
    resp = session.get(url, timeout=30)
    resp.raise_for_status()
    return html.fromstring(resp.content)


def descargar(session: requests.Session, url: str) -> bytes:
    """Descarga el PDF completo en memoria (son ficheros pequeños)."""
    resp = session.get(url, timeout=60)
    resp.raise_for_status()
    return resp.content


def partes_ruta(url: str) -> list[str]:
    """Segmentos no vacíos de la ruta de la URL."""
    return [p for p in urlparse(url).path.split("/") if p]


def slug_de_url(url: str) -> str:
    """Último segmento de la ruta: /fondos-de-inversion/<slug>/ -> <slug>."""
    return partes_ruta(url)[-1]


def subir_documentos(
    obtener_fondos: Callable[[requests.Session], list[tuple[str, str]]],
    obtener_documentos: Callable[[requests.Session, str], dict[str, str]],
    tipos: list[str],
    bucket: str,
    prefijo: str,
    fecha: str | None = None,
    delay: float = 1.0,
) -> dict:
    """Descarga los documentos de cada fondo y los sube a S3.

    `obtener_fondos` es la función de la gestora que devuelve [(nombre, url_de_la_ficha)] y
    `obtener_documentos` la que, dada la ficha, devuelve {tipo: url_pdf}. Antes de abrir la web
    se comprueba que el bucket es accesible. Se sube cada tipo de `tipos` como
    download/<prefijo>/<fecha>/<slug>_<tipo>.pdf, con la URL de origen y el momento de la
    descarga en los metadatos (`x-amz-meta-url-origen` y `x-amz-meta-fecha-descarga`).

    Devuelve el resumen de la etapa: `bucket`, `prefijo`, `fecha`, `carpeta`, `claves` (las
    subidas) y `fallos`. Es el evento de entrada de la etapa 2 (`convertir_pdfs`).
    """
    fecha = alm.comprobar_fecha(fecha) if fecha else date.today().strftime("%Y%m%d")
    carpeta_s3 = alm.carpeta(alm.CARPETA_DESCARGA, prefijo, fecha)
    s3 = alm.conectar(bucket)
    print(f"Destino: s3://{bucket}/{carpeta_s3}/\n")

    session = nueva_sesion()
    fondos = obtener_fondos(session)
    print(f"Encontrados {len(fondos)} fondos.\n")

    subidos, fallos = [], []
    for nombre, url in fondos:
        slug = slug_de_url(url)
        print(f"- {nombre} ({url})")
        time.sleep(delay)
        try:
            docs = obtener_documentos(session, url)
        except requests.RequestException as e:
            print(f"    [error] no se pudo abrir la página: {e}")
            fallos.append({"fondo": nombre, "detalle": "página"})
            continue

        for tipo in tipos:
            if tipo not in docs:
                print(f"    [sin documento] {tipo}")
                continue
            clave = f"{carpeta_s3}/{slug}_{tipo}.pdf"
            try:
                time.sleep(delay)
                contenido = descargar(session, docs[tipo])
            except requests.RequestException as e:
                print(f"    [error] descarga {tipo}: {e}")
                fallos.append({"fondo": nombre, "detalle": f"{tipo} (descarga)"})
                continue
            metadatos = {
                "url-origen": docs[tipo],
                "fecha-descarga": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            try:
                alm.escribir(s3, bucket, clave, contenido, "application/pdf", metadatos)
                print(f"    [ok] s3://{bucket}/{clave}")
                subidos.append(clave)
            except (BotoCoreError, ClientError) as e:
                print(f"    [error] subida {tipo}: {e}")
                fallos.append({"fondo": nombre, "detalle": f"{tipo} (subida S3)"})

    print(f"\nSubidos {len(subidos)} documentos a 's3://{bucket}/{carpeta_s3}/'.")
    if fallos:
        print(f"Fallos ({len(fallos)}):")
        for fallo in fallos:
            print(f"  - {fallo['fondo']}: {fallo['detalle']}")
    return {
        "bucket": bucket, "prefijo": prefijo, "fecha": fecha, "carpeta": carpeta_s3,
        "claves": subidos, "fallos": fallos,
    }


def ejecutar_main(descargar_documentos: Callable[..., dict], prefijo_por_defecto: str, doc: str) -> int:
    """`main()` común de los scrapers: lee la línea de comandos y llama a `descargar_documentos`."""
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bucket", default=alm.BUCKET_POR_DEFECTO, help="Bucket de S3 de destino")
    parser.add_argument("--prefijo", default=prefijo_por_defecto, help="Gestora (carpeta dentro de download/)")
    parser.add_argument(
        "--fecha", type=alm.fecha_valida, default=date.today().strftime("%Y%m%d"),
        help="Subcarpeta de fecha AAAAMMDD (por defecto, hoy)",
    )
    parser.add_argument("--delay", type=float, default=1.0, help="Segundos de espera entre peticiones")
    args = parser.parse_args()

    try:
        resumen = descargar_documentos(args.bucket, args.prefijo, args.fecha, args.delay)
    except alm.ErrorEtapa as e:
        print(f"[error] {e}")
        return 1
    return 1 if resumen["fallos"] else 0
