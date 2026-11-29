"""
Descarga los documentos "Folleto simplificado (DFP)" (KID) y "Ficha del producto"
de todos los fondos de inversión de Azvalor y los guarda en S3.

Flujo:
  1. Abre https://www.azvalor.com/fondos-de-inversion/ (a donde redirige /fondos/) y lee
     las tarjetas de los fondos del contenido principal (XPath /html/body/div/div[2]/div).
     El nombre de cada fondo se toma del menú del header.
  2. Entra en la página de cada fondo y lee el bloque de documentos
     (XPath /html/body/div/div[2]/div/div[1]/div[3]/div/div[3]/div/div/div).
  3. Descarga los documentos cuyo texto coincide con los buscados y los sube
     a s3://<bucket>/download/<prefijo>/<AAAAMMDD>/<slug>_<tipo>.pdf.

El nombre de los PDF de Azvalor incluye la fecha del documento (p. ej.
DFP-Internacional-09.01.2026.pdf), así que la URL se lee siempre del HTML.
El KID se guarda con el tipo "datos_fundamentales", igual que en Bestinver, para que la
etapa 3 lo reconozca.

Las credenciales de AWS se toman de la configuración estándar
(aws configure / aws login, variables de entorno o perfil con AWS_PROFILE).

Uso:
    python descargar_kids_azvalor.py [--bucket pipeline-fondos-datos-336154067472]
                                     [--prefijo azvalor] [--fecha AAAAMMDD]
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

GESTORA = "azvalor"
BASE_URL = "https://www.azvalor.com/fondos-de-inversion/"

# Tarjetas de los fondos en el contenido principal (cada una con un enlace "Saber más")
XPATH_LISTA_FONDOS = "/html/body/div/div[2]/div"
# Enlaces con el nombre de cada fondo en el menú del header
XPATH_MENU_FONDOS = "//header//nav//a[contains(@href, '/fondos-de-inversion/')]"
# Bloque de documentos de la ficha de cada fondo
XPATH_LISTA_DOCUMENTOS = "/html/body/div/div[2]/div/div[1]/div[3]/div/div[3]/div/div/div"

# Texto del enlace (normalizado) -> tipo de documento (sufijo del fichero)
DOCUMENTOS_OBJETIVO = {
    "folleto simplificado (dfp)": "datos_fundamentales",
    "ficha del producto": "ficha_fondo",
}


def es_ficha_fondo(url: str) -> bool:
    """True si la URL es la página de un fondo concreto (/fondos-de-inversion/<slug>/)."""
    partes = scraping.partes_ruta(url)
    return len(partes) == 2 and partes[0] == "fondos-de-inversion"


def obtener_fondos(session: requests.Session) -> list[tuple[str, str]]:
    """Devuelve [(nombre, url)] de los fondos de inversión del listado."""
    arbol = scraping.obtener_arbol(session, BASE_URL)

    # Nombres del menú del header ("Azvalor Internacional FI"...), indexados por URL
    nombres = {}
    for a in arbol.xpath(XPATH_MENU_FONDOS):
        url = urljoin(BASE_URL, a.get("href"))
        nombre = " ".join(a.text_content().split())
        if es_ficha_fondo(url) and nombre:
            nombres.setdefault(url, nombre)

    contenedores = arbol.xpath(XPATH_LISTA_FONDOS)
    enlaces = contenedores[0].xpath(".//a[@href]") if contenedores else []
    if not any(es_ficha_fondo(urljoin(BASE_URL, a.get("href"))) for a in enlaces):
        # Respaldo por si cambia la maquetación: cualquier enlace a /fondos-de-inversion/<slug>/
        print("[aviso] XPath de la lista de fondos no encontrado, usando respaldo.")
        enlaces = arbol.xpath("//a[contains(@href, '/fondos-de-inversion/')]")

    fondos, vistos = [], set()
    for a in enlaces:
        url = urljoin(BASE_URL, a.get("href"))
        if not es_ficha_fondo(url) or url in vistos:
            continue
        vistos.add(url)
        fondos.append((nombres.get(url, scraping.slug_de_url(url)), url))
    return fondos


def tipo_documento(texto: str) -> str | None:
    """Tipo de documento para el texto normalizado de un enlace, o None si no interesa."""
    if texto in DOCUMENTOS_OBJETIVO:
        return DOCUMENTOS_OBJETIVO[texto]
    # Variantes del rótulo del KID ("Folleto simplificado", "DFP"...) por si cambia
    if texto.startswith("folleto simplificado") or "(dfp)" in texto or texto == "dfp":
        return "datos_fundamentales"
    return None


def obtener_documentos(session: requests.Session, url_fondo: str) -> dict[str, str]:
    """Devuelve {tipo: url_pdf} con los documentos objetivo del fondo."""
    arbol = scraping.obtener_arbol(session, url_fondo)
    listas = arbol.xpath(XPATH_LISTA_DOCUMENTOS)
    if listas:
        enlaces = listas[0].xpath(".//a[@href]")
    else:
        # Respaldo: cualquier enlace a PDF de la página fuera del header y del footer
        print("    [aviso] XPath de documentos no encontrado, usando respaldo.")
        enlaces = arbol.xpath(
            "//a[contains(@href, '.pdf')][not(ancestor::footer)][not(ancestor::header)]"
        )

    encontrados = {}
    for a in enlaces:
        tipo = tipo_documento(scraping.normalizar(a.text_content()))
        if tipo and tipo not in encontrados:
            encontrados[tipo] = urljoin(url_fondo, a.get("href"))
    return encontrados


def descargar_documentos(
    bucket: str = alm.BUCKET_POR_DEFECTO,
    prefijo: str = GESTORA,
    fecha: str | None = None,
    delay: float = 1.0,
) -> dict:
    """Descarga los documentos de todos los fondos de Azvalor y los sube a S3.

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
