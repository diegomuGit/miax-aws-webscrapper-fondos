"""Cliente de la API de fondos. Es el único acceso a datos de la aplicación web.

Solo necesita la variable de entorno API_URL. No reintenta: si algo falla, lanza ErrorApi con un
mensaje para el usuario, y el detalle técnico queda en los logs.
"""

import os
from urllib.parse import quote

import requests

# La API espera hasta unos 60 segundos a que Aurora se reactive y su Lambda se corta a los 120
TIEMPO_CONEXION = 5  # segundos
TIEMPO_RESPUESTA = 130  # segundos


class ErrorApi(RuntimeError):
    """No se han podido obtener los datos. El texto se muestra al usuario."""


def consultar(ruta: str) -> dict:
    """Hace una petición GET a la API y devuelve el JSON de la respuesta."""
    url_base = os.environ.get("API_URL", "").strip().rstrip("/")
    if not url_base:
        print("ERROR: falta la variable de entorno API_URL")
        raise ErrorApi("La aplicación no tiene configurada la dirección de la API.")

    try:
        respuesta = requests.get(
            f"{url_base}{ruta}", timeout=(TIEMPO_CONEXION, TIEMPO_RESPUESTA), allow_redirects=False,
        )
    except requests.Timeout as e:
        print(f"ERROR en {ruta}: {e}")
        raise ErrorApi("La API ha tardado demasiado en responder. Espera un momento y vuelve a intentarlo.") from e
    except requests.RequestException as e:
        print(f"ERROR en {ruta}: {e}")
        raise ErrorApi("No se ha podido conectar con la API.") from e

    if respuesta.status_code != 200:
        print(f"ERROR en {ruta}: HTTP {respuesta.status_code}")
        raise ErrorApi(mensaje_error(respuesta))

    try:
        datos = respuesta.json()
    except ValueError as e:
        print(f"ERROR en {ruta}: la respuesta no es JSON")
        raise ErrorApi("La API ha devuelto una respuesta que no se puede leer.") from e
    if not isinstance(datos, dict):
        print(f"ERROR en {ruta}: el JSON no es un objeto")
        raise ErrorApi("La API ha devuelto una respuesta con un formato inesperado.")
    return datos


def mensaje_error(respuesta: requests.Response) -> str:
    """Mensaje para el usuario según el código HTTP. No depende de que el cuerpo sea JSON."""
    if respuesta.status_code == 503:
        espera = respuesta.headers.get("Retry-After", "")
        # Retry-After también puede ser una fecha: solo se muestra si son segundos
        cuando = f"en unos {espera} segundos" if espera.isdecimal() else "en unos segundos"
        return f"La base de datos se está reactivando. Vuelve a intentarlo {cuando}."
    if respuesta.status_code == 429:
        return "La API está atendiendo demasiadas peticiones. Espera un momento y vuelve a intentarlo."
    if respuesta.status_code == 404:
        return "La API no ha encontrado los datos solicitados."
    return f"La API no ha podido responder (error {respuesta.status_code})."


def listar_fondos() -> list[dict]:
    """Todos los fondos. Los filtros se aplican en la aplicación, sin más llamadas a la API."""
    fondos = consultar("/fondos").get("fondos")
    if not isinstance(fondos, list):
        print("ERROR en /fondos: falta la lista de fondos")
        raise ErrorApi("La API ha devuelto una respuesta con un formato inesperado.")
    return fondos


def obtener_fondo(isin: str) -> dict:
    """Un fondo con las evidencias de todos sus campos y su verificación."""
    return consultar(f"/fondos/{quote(isin, safe='')}")
