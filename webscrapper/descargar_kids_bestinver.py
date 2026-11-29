"""
Descarga los documentos "Datos fundamentales" (KID) y "Ficha del fondo"
de todos los fondos de inversión de Bestinver y los guarda en S3.

Flujo:
  1. Abre https://www.bestinver.es/fondos-de-inversion/ y lee la lista de
     fondos del footer (XPath /html/body/div[1]/footer/div[2]/div/div[1]/div/ul).
  2. Entra en la página de cada fondo y lee la lista de documentos
     (ul.module-documentation-list dentro de la sección module-product-resume).
  3. Descarga los documentos cuyo texto coincide con los buscados y los sube
     a s3://<bucket>/download/<prefijo>/<AAAAMMDD>/<slug>_<tipo>.pdf.

Las credenciales de AWS se toman de la configuración estándar
(aws configure / aws login, variables de entorno o perfil con AWS_PROFILE).

Uso:
    python descargar_kids_bestinver.py [--bucket pipeline-fondos-datos-336154067472]
                                       [--prefijo bestinver] [--fecha AAAAMMDD]
                                       [--delay 1.0]
"""

import sys
from pathlib import Path
from urllib.parse import urljoin

import requests

# Carpeta del script en el path para importar `scraping` (que a su vez añade la raíz del repo)
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scraping  # noqa: E402
from common import almacenamiento_s3 as alm  # noqa: E402

GESTORA = "bestinver"
BASE_URL = "https://www.bestinver.es/fondos-de-inversion/"

XPATH_LISTA_FONDOS = "/html/body/div[1]/footer/div[2]/div/div[1]/div/ul"
# Lista de documentos de la ficha. Se localiza por clases y no por posición porque el número
# de secciones varía según el fondo (section[3] en Bestinfond, section[2] en Latam; antes, section[4]).
XPATH_LISTA_DOCUMENTOS = (
    "//main/section[contains(@class, 'module-product-resume')]"
    "//ul[contains(@class, 'module-documentation-list')]"
)

# Texto del enlace (normalizado) -> tipo de documento (sufijo del fichero)
DOCUMENTOS_OBJETIVO = {
    "datos fundamentales": "datos_fundamentales",
    "ficha del fondo": "ficha_fondo",
}


def obtener_fondos(session: requests.Session) -> list[tuple[str, str]]:
    """Devuelve [(nombre, url)] de los fondos listados en el footer."""
    arbol = scraping.obtener_arbol(session, BASE_URL)
    listas = arbol.xpath(XPATH_LISTA_FONDOS)
    if listas:
        enlaces = listas[0].xpath(".//a[@href]")
    else:
        # Respaldo por si cambia la maquetación: enlaces del footer a /fondos-de-inversion/<slug>/
        print("[aviso] XPath de la lista de fondos no encontrado, usando respaldo.")
        enlaces = arbol.xpath("//footer//a[contains(@href, '/fondos-de-inversion/')]")

    fondos, vistos = [], set()
    for a in enlaces:
        url = urljoin(BASE_URL, a.get("href"))
        nombre = " ".join(a.text_content().split())
        # Solo páginas concretas de fondo (/fondos-de-inversion/<slug>/)
        partes = scraping.partes_ruta(url)
        if len(partes) != 2 or partes[0] != "fondos-de-inversion":
            continue
        if url not in vistos:
            vistos.add(url)
            fondos.append((nombre, url))
    return fondos


def obtener_documentos(session: requests.Session, url_fondo: str) -> dict[str, str]:
    """Devuelve {tipo: url_pdf} con los documentos objetivo del fondo."""
    arbol = scraping.obtener_arbol(session, url_fondo)
    listas = arbol.xpath(XPATH_LISTA_DOCUMENTOS)
    if listas:
        enlaces = listas[0].xpath(".//a[@href]")
    else:
        # Respaldo: cualquier enlace a PDF de la página
        print("    [aviso] XPath de documentos no encontrado, usando respaldo.")
        enlaces = arbol.xpath("//main//a[contains(@href, '.pdf')]")

    encontrados = {}
    for a in enlaces:
        texto = scraping.normalizar(a.text_content())
        for objetivo, tipo in DOCUMENTOS_OBJETIVO.items():
            if texto == objetivo and tipo not in encontrados:
                encontrados[tipo] = urljoin(url_fondo, a.get("href"))
    return encontrados


def descargar_documentos(
    bucket: str = alm.BUCKET_POR_DEFECTO,
    prefijo: str = GESTORA,
    fecha: str | None = None,
    delay: float = 1.0,
) -> dict:
    """Descarga los documentos de todos los fondos de Bestinver y los sube a S3.

    `fecha` (AAAAMMDD) es la subcarpeta de destino; por defecto, hoy.
    Devuelve un resumen con la carpeta de destino, las claves subidas (`claves`) y los fallos;
    es el evento de entrada de la etapa 2 (`convertir_pdfs`).
    """
    return scraping.subir_documentos(
        obtener_fondos, obtener_documentos, list(DOCUMENTOS_OBJETIVO.values()),
        bucket, prefijo, fecha, delay,
    )


def main() -> int:
    return scraping.ejecutar_main(descargar_documentos, GESTORA, __doc__)


if __name__ == "__main__":
    sys.exit(main())
