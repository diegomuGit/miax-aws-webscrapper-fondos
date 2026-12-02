"""Aplicación web para explorar los fondos (Streamlit en ECS Express Mode).

No es una etapa del pipeline. Lee los datos solo de la API (cliente_api.py): no tiene acceso a la
base de datos, a S3 ni a Secrets Manager.

Los textos del KID los ha extraído un LLM. Se muestran con st.text, que no interpreta Markdown
ni HTML.

En local (con la variable de entorno API_URL):
    cd dashboard
    python -m streamlit run app.py
"""

import math
import unicodedata
from collections.abc import Callable
from datetime import UTC, date, datetime

import altair as alt
import pandas as pd
import streamlit as st

import cliente_api

DURACION_CACHE = 3600  # segundos. Los datos solo cambian cuando se ejecuta el pipeline
SIN_DATO = "No consta"
ESPERA = "Consultando los datos. Si la base de datos estaba en pausa, puede tardar hasta dos minutos…"
AVISO_COSTES = (
    "**Lee cada coste junto a su evidencia y compruébalo en el KID.** Un porcentaje puede depender de una "
    "fecha, de un plazo o de otra condición, y **en la evidencia puede faltar alguna**. Los datos se han "
    "extraído con un modelo de IA."
)

# Se asignan a las fuentes por orden alfabético, así que no cambian al filtrar. Los tres primeros
# se distinguen bien con daltonismo; en el gráfico de puntos, la fuente también cambia la forma
COLORES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]

ETIQUETAS = {
    "isin": "ISIN",
    "nombre_producto": "Nombre",
    "nombre_clase": "Clase",
    "gestora": "Gestora",
    "fecha_documento": "Fecha del KID",
    "sri": "Riesgo (SRI)",
    "periodo_mantenimiento_anios": "Periodo de mantenimiento recomendado",
    "gastos_corrientes_pct": "Gastos corrientes (anuales)",
    "costes_entrada_pct": "Costes de entrada",
    "costes_salida_pct": "Costes de salida",
}
COSTES = ["gastos_corrientes_pct", "costes_entrada_pct", "costes_salida_pct"]


# --- Datos ---------------------------------------------------------------------------------------

# La caché es común a todos los usuarios. Si la función lanza un error, no se guarda
@st.cache_data(ttl=DURACION_CACHE, show_spinner=ESPERA)
def listar_fondos() -> list[dict]:
    return cliente_api.listar_fondos()


@st.cache_data(ttl=DURACION_CACHE, max_entries=200, show_spinner=ESPERA)
def obtener_fondo(isin: str) -> dict:
    return cliente_api.obtener_fondo(isin)


def cargar(clave: str, funcion: Callable, *argumentos):
    """Llama a la función y devuelve su resultado, o None si falla.

    Streamlit vuelve a ejecutar el script con cada clic. El error se guarda en la sesión para no
    repetir la petición hasta que el usuario pulse «Reintentar».
    """
    errores = st.session_state.setdefault("errores", {})
    if clave not in errores:
        try:
            return funcion(*argumentos)
        except cliente_api.ErrorApi as e:
            errores[clave] = str(e)
    st.error(errores[clave])
    st.button("Reintentar", key=f"reintentar-{clave}", on_click=errores.pop, args=(clave, None))
    return None


# --- Formato -------------------------------------------------------------------------------------

def normalizar(texto: str) -> str:
    """Texto en minúsculas y sin acentos, para buscar."""
    descompuesto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in descompuesto if not unicodedata.combining(c))


def formatear_numero(valor: float | None, unidad: str) -> str:
    return SIN_DATO if valor is None else f"{valor:g} {unidad}".replace(".", ",")


def formatear_fecha(valor: str | None) -> str:
    return date.fromisoformat(valor).strftime("%d/%m/%Y") if valor else SIN_DATO


def formatear_momento(valor: str) -> str:
    return datetime.fromisoformat(valor).astimezone(UTC).strftime("%d/%m/%Y %H:%M UTC")


def enlace_seguro(url: str | None) -> str | None:
    """La URL del KID si es https; si no, None (no se enlaza)."""
    return url if url and url.startswith("https://") else None


def nombre_completo(fondo: dict) -> str:
    clase = f" · {fondo['nombre_clase']}" if fondo["nombre_clase"] else ""
    return f"{fondo['nombre_producto']}{clase} ({fondo['isin']})"


# --- Partes de la página -------------------------------------------------------------------------

def mostrar_filtros(fondos: list[dict], fuentes: list[str]) -> list[dict]:
    """Muestra los filtros y devuelve los fondos que los cumplen, sin llamar a la API.

    No se filtra por costes de entrada o salida: sin su condición, el porcentaje puede confundir.
    """
    gastos = [f["gastos_corrientes_pct"] for f in fondos if f["gastos_corrientes_pct"] is not None]
    # Máximo del filtro: el mayor gasto, redondeado hacia arriba a décimas
    tope = max(math.ceil(max(gastos, default=0) * 10) / 10, 0.1)

    columnas = st.columns(4)
    texto = normalizar(columnas[0].text_input("Nombre, clase o ISIN", max_chars=100).strip())
    elegidas = columnas[1].multiselect("Fuente", fuentes, placeholder="Todas")
    sri_min, sri_max = columnas[2].slider("Riesgo (SRI)", 1, 7, (1, 7))
    gastos_max = columnas[3].slider("Gastos corrientes máximos (%)", 0.0, tope, tope, step=0.1, format="%.1f")
    incluir_sin_gastos = columnas[3].checkbox("Incluir fondos sin ese dato", value=True)

    def cumple(fondo: dict) -> bool:
        gasto = fondo["gastos_corrientes_pct"]
        buscable = normalizar(f"{fondo['nombre_producto']} {fondo['nombre_clase'] or ''} {fondo['isin']}")
        return (
            texto in buscable
            and (not elegidas or fondo["fuente"] in elegidas)
            and sri_min <= fondo["sri"] <= sri_max
            and (incluir_sin_gastos if gasto is None else gasto <= gastos_max)
        )

    return [f for f in fondos if cumple(f)]


def mostrar_resumen(filtrados: list[dict], total: int) -> None:
    riesgos = [f["sri"] for f in filtrados]
    ultima = max(datetime.fromisoformat(f["ultima_descarga"]) for f in filtrados)
    columnas = st.columns(4)
    columnas[0].metric("Fondos", f"{len(filtrados)} de {total}")
    columnas[1].metric("Fuentes", len({f["fuente"] for f in filtrados}))
    columnas[2].metric("Riesgo (SRI)", f"{min(riesgos)} a {max(riesgos)}")
    columnas[3].metric("Última descarga (UTC)", ultima.astimezone(UTC).strftime("%d/%m/%Y"))


def mostrar_graficos(filtrados: list[dict], fuentes: list[str]) -> None:
    datos = pd.DataFrame({
        "Fondo": [nombre_completo(f) for f in filtrados],
        "Fuente": [f["fuente"] for f in filtrados],
        "SRI": [f["sri"] for f in filtrados],
        "Gastos": [f["gastos_corrientes_pct"] for f in filtrados],
        "Evidencia": [f["gastos_corrientes_pct_evidencia"] or SIN_DATO for f in filtrados],
    })
    color = alt.Color(
        "Fuente:N", title="Fuente",
        scale=alt.Scale(domain=fuentes, range=COLORES), legend=alt.Legend(orient="top"),
    )
    eje_sri = alt.X(
        "SRI:O", title="Riesgo (SRI)",
        scale=alt.Scale(domain=list(range(1, 8))), axis=alt.Axis(labelAngle=0),
    )

    barras = alt.Chart(datos).mark_bar(size=28, stroke="white", strokeWidth=2).encode(
        x=eje_sri,
        y=alt.Y("count():Q", title="Número de fondos", axis=alt.Axis(tickMinStep=1, format="d")),
        color=color,
        tooltip=["Fuente:N", "SRI:O", alt.Tooltip("count():Q", title="Fondos")],
    )
    puntos = alt.Chart(datos.dropna(subset=["Gastos"])).mark_point(
        size=110, filled=True, opacity=0.85, stroke="white", strokeWidth=1,
    ).encode(
        x=eje_sri,
        xOffset=alt.XOffset("Fuente:N", scale=alt.Scale(domain=fuentes)),  # para que una fuente no tape a otra
        y=alt.Y("Gastos:Q", title="Gastos corrientes (% anual)", scale=alt.Scale(zero=True)),
        color=color,
        shape=alt.Shape(
            "Fuente:N", title="Fuente",
            scale=alt.Scale(domain=fuentes), legend=alt.Legend(orient="top"),
        ),
        tooltip=["Fondo:N", "SRI:O", alt.Tooltip("Gastos:Q", title="Gastos (% anual)"), "Evidencia:N"],
    )

    izquierda, derecha = st.columns(2)
    izquierda.markdown("**Fondos por nivel de riesgo**")
    izquierda.altair_chart(barras)
    derecha.markdown("**Riesgo y gastos corrientes**")
    derecha.altair_chart(puntos)
    derecha.caption("Cada punto es un fondo, con su evidencia al pasar el ratón. Los que tienen los mismos datos se superponen.")


def mostrar_tabla(filtrados: list[dict]) -> None:
    """Tabla sin costes de entrada ni de salida, para que no se pueda ordenar por ellos."""
    tabla = pd.DataFrame([
        {
            "Fondo": f["nombre_producto"],
            "Clase": f["nombre_clase"],
            "ISIN": f["isin"],
            "Fuente": f["fuente"],
            "SRI": f["sri"],
            "Gastos corrientes (%)": f["gastos_corrientes_pct"],
            "Evidencia de los gastos": f["gastos_corrientes_pct_evidencia"],
            "KID": enlace_seguro(f["url_origen"]),
        }
        for f in filtrados
    ])
    st.dataframe(
        tabla,
        hide_index=True,
        placeholder="—",
        column_config={
            "Evidencia de los gastos": st.column_config.TextColumn(width="large"),
            "KID": st.column_config.LinkColumn(display_text="Abrir"),
        },
    )
    st.caption("Los costes de entrada y salida están en el detalle de cada fondo, junto a su evidencia.")


def mostrar_campo(contenedor, etiqueta: str, valor: str) -> None:
    contenedor.caption(etiqueta)
    contenedor.text(valor)


def mostrar_detalle(filtrados: list[dict]) -> None:
    fondos = {f["isin"]: f for f in filtrados}
    isin = st.selectbox("Elige un fondo", list(fondos), format_func=lambda i: nombre_completo(fondos[i]))
    fondo = fondos[isin]

    campos = [
        (ETIQUETAS["nombre_producto"], fondo["nombre_producto"]),
        (ETIQUETAS["nombre_clase"], fondo["nombre_clase"] or SIN_DATO),
        (ETIQUETAS["isin"], isin),
        (ETIQUETAS["gestora"], fondo["gestora"]),
        (ETIQUETAS["sri"], f"{fondo['sri']} de 7"),
        (ETIQUETAS["periodo_mantenimiento_anios"], formatear_numero(fondo["periodo_mantenimiento_anios"], "años")),
        (ETIQUETAS["fecha_documento"], formatear_fecha(fondo["fecha_documento"])),
        ("Fuente", fondo["fuente"]),
        ("Primera descarga", formatear_momento(fondo["primera_descarga"])),
        ("Última descarga", formatear_momento(fondo["ultima_descarga"])),
    ]
    for inicio in range(0, len(campos), 4):
        for columna, (etiqueta, valor) in zip(st.columns(4), campos[inicio:inicio + 4]):
            mostrar_campo(columna, etiqueta, valor)

    st.markdown("**Costes y su evidencia en el KID**")
    for columna, coste in zip(st.columns(3), COSTES):
        with columna.container(border=True):
            mostrar_campo(st, ETIQUETAS[coste], formatear_numero(fondo[coste], "%"))
            mostrar_campo(st, "Evidencia", fondo[f"{coste}_evidencia"] or SIN_DATO)

    st.warning(AVISO_COSTES)
    url = enlace_seguro(fondo["url_origen"])
    if url:
        st.link_button("Abrir el KID original (PDF)", url)
    else:
        mostrar_campo(st, "URL de origen del KID (no se enlaza porque no es https)", fondo["url_origen"])

    mostrar_evidencias(isin)


def mostrar_evidencias(isin: str) -> None:
    """Evidencias de todos los campos. Solo se piden a la API si el usuario pulsa el botón."""
    pedidos = st.session_state.setdefault("pedidos", set())
    if isin not in pedidos:
        st.button("Ver las evidencias de todos los campos", on_click=pedidos.add, args=(isin,))
        return

    detalle = cargar(f"detalle-{isin}", obtener_fondo, isin)
    if detalle is None:
        return

    st.markdown("**Evidencias de todos los campos**")
    st.caption(
        "«Encontrada» solo indica que el texto aparece en el KID, no que esté completo. "
        "«Sin confirmar» no significa que el dato sea incorrecto: compruébalo en el KID."
    )
    for campo, evidencia in detalle["evidencias"].items():
        encontrada = detalle["verificacion"].get(campo)
        estado = {True: "Encontrada", False: "Sin confirmar"}.get(encontrada, "Sin verificación")
        izquierda, derecha = st.columns([1, 3])
        mostrar_campo(izquierda, ETIQUETAS.get(campo, "Otro campo"), estado)
        derecha.text(evidencia or SIN_DATO)
    mostrar_campo(st, "Modelo que ha extraído los datos", detalle["modelo"])
    mostrar_campo(st, "SHA-256 del PDF", detalle["hash_pdf"])


def main() -> None:
    st.set_page_config(page_title="Explorador de fondos", page_icon="📊", layout="wide")
    st.title("Explorador de fondos")
    st.caption("Datos de los KID (Documento de Datos Fundamentales). Solo con fines educativos: no es asesoramiento.")

    fondos = cargar("fondos", listar_fondos)
    if fondos is None:
        return
    if not fondos:
        st.info("La API no tiene ningún fondo.")
        return

    st.warning(AVISO_COSTES)
    fuentes = sorted({f["fuente"] for f in fondos})
    filtrados = mostrar_filtros(fondos, fuentes)
    if not filtrados:
        st.info("Ningún fondo cumple los filtros.")
        return

    mostrar_resumen(filtrados, len(fondos))
    mostrar_graficos(filtrados, fuentes)
    st.subheader("Fondos")
    mostrar_tabla(filtrados)
    st.subheader("Detalle de un fondo")
    mostrar_detalle(filtrados)


main()
